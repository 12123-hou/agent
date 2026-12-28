"""
evaluate.py —— 评测集执行器（阅卷老师）

读 eval/cases.json，逐条把 text 喂给 run_agent()，把生成的报告解析成 6 个字段，
与人工标注的 expected 逐项比对，输出总体/分类准确率、降级率、耗时与失败明细。

用法：
    python eval/evaluate.py                  # 跑全 50 条，结果写入 eval/result.md
    python eval/evaluate.py --limit 5        # 先跑前 5 条快速验证脚本
    python eval/evaluate.py --offline        # 强制离线规则模式，跑基线对比
    python eval/evaluate.py --out xxx.md     # 自定义结果文件路径
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import re
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))  # 让脚本在任意工作目录下都能导入根目录的 main / llm / skills
CASES_PATH = ROOT / "eval" / "cases.json"
DEFAULT_OUT = ROOT / "eval" / "result.md"

FIELDS = (
    "order_ids",
    "amounts",
    "emotion_level",
    "escalation_risk",
    "sla_overdue",
    "promise_break",
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="客服业务分析 Agent 评测脚本")
    parser.add_argument("--limit", type=int, default=0, help="只跑前 N 条（0=全部）")
    parser.add_argument("--offline", action="store_true", help="强制离线规则模式（清空 LLM_API_KEY）")
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="Markdown 结果文件路径")
    parser.add_argument("--json-out", default="", help="可选：逐条明细 JSON 输出路径")
    return parser.parse_args()


def parse_report(report: str) -> dict[str, Any]:
    """从 Markdown 报告里抠出 6 个与 expected 同构的字段。"""
    def line(prefix: str) -> str:
        m = re.search(rf"^- {prefix}：(.+)$", report, re.M)
        return m.group(1).strip() if m else ""

    orders = line("订单号")
    amounts = line("涉及金额")
    emo = re.search(r"情绪烈度：\*\*(.+?)\*\*", report)
    return {
        "order_ids": [] if orders in ("", "未识别") else [x.strip() for x in orders.split(",")],
        "amounts": (
            []
            if amounts in ("", "未识别")
            else [re.sub(r"[元¥￥块\s]", "", x) for x in amounts.split(",")]
        ),
        "emotion_level": emo.group(1).strip() if emo else "未知",
        "escalation_risk": line("升级风险") == "是",
        "sla_overdue": line("响应超时") == "是",
        "promise_break": line("过度承诺") == "是",
    }


def evaluate_case(case: dict[str, Any]) -> dict[str, Any]:
    """跑一条用例并返回比对结果；异常被兜住，不让整批评测中断。"""
    import main  # 延迟导入：确保上方的环境变量设置先生效

    start = time.perf_counter()
    buf = io.StringIO()
    error = ""
    try:
        with contextlib.redirect_stdout(buf):
            report = main.run_agent(case["text"], verbose=False)
        got = parse_report(report)
    except Exception as exc:  # 单条失败不影响其余用例
        report, got = "", {}
        error = f"{type(exc).__name__}: {exc}"
    elapsed = time.perf_counter() - start

    expected = case["expected"]
    diff = (
        {k: (expected[k], got.get(k)) for k in FIELDS if expected[k] != got.get(k)}
        if not error
        else {k: (expected[k], None) for k in FIELDS}
    )
    return {
        "id": case["id"],
        "category": case["category"],
        "expected": expected,
        "got": got,
        "diff": diff,
        "degraded": "规则兜底" in report,
        "elapsed": elapsed,
        "error": error,
        "log_tail": buf.getvalue()[-400:] if error else "",
    }


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


def render_markdown(rows: list[dict[str, Any]], meta: dict[str, Any]) -> str:
    total = len(rows)
    ok_cases = sum(1 for r in rows if not r["diff"])
    field_total = total * len(FIELDS)
    field_ok = sum(len(FIELDS) - len(r["diff"]) for r in rows)
    degraded = sum(1 for r in rows if r["degraded"])
    errors = sum(1 for r in rows if r["error"])
    elapsed_list = [r["elapsed"] for r in rows]

    lines = [
        "# 评测报告",
        "",
        f"- 运行时间：{meta['time']}",
        f"- 模式：{meta['mode']} | temperature={meta['temperature']} | 用例数：{total}",
        "",
        "## 一、总体指标",
        "",
        "| 指标 | 数值 |",
        "|---|---|",
        f"| 用例级准确率（6 项全对） | {ok_cases}/{total} = {ok_cases / total * 100:.1f}% |",
        f"| 字段级准确率 | {field_ok}/{field_total} = {field_ok / field_total * 100:.1f}% |",
        f"| 降级率 | {degraded}/{total} = {degraded / total * 100:.1f}% |",
        f"| 异常数 | {errors} |",
        f"| 总耗时 / 平均 / P95 | {sum(elapsed_list):.1f}s / {sum(elapsed_list) / total:.1f}s / {p95(elapsed_list):.1f}s |",
        "",
        "## 二、逐字段准确率",
        "",
        "| 字段 | 正确数 | 准确率 |",
        "|---|---:|---:|",
    ]
    for key in FIELDS:
        hit = sum(1 for r in rows if key not in r["diff"])
        lines.append(f"| `{key}` | {hit}/{total} | {hit / total * 100:.1f}% |")

    by_cat: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in rows:
        by_cat[r["category"]].append(r)
    lines += ["", "## 三、分类准确率", "", "| 分类 | 用例数 | 全对数 | 准确率 | 字段准确率 |", "|---|---:|---:|---:|---:|"]
    for cat, items in by_cat.items():
        c_ok = sum(1 for r in items if not r["diff"])
        c_field_ok = sum(len(FIELDS) - len(r["diff"]) for r in items)
        c_field_total = len(items) * len(FIELDS)
        lines.append(
            f"| {cat} | {len(items)} | {c_ok} | {c_ok / len(items) * 100:.1f}% | "
            f"{c_field_ok / c_field_total * 100:.1f}% |"
        )

    failed = [r for r in rows if r["diff"]]
    lines += ["", f"## 四、失败明细（{len(failed)} 条）", ""]
    if not failed:
        lines.append("全部通过，无失败样本。")
    else:
        lines += ["| ID | 分类 | 差异字段 | 期望 → 实际 |", "|---|---|---|---|"]
        for r in failed:
            if r["error"]:
                lines.append(f"| {r['id']} | {r['category']} | 异常 | {r['error']} |")
                continue
            parts = [f"`{k}`: {v[0]} → {v[1]}" for k, v in r["diff"].items()]
            lines.append(f"| {r['id']} | {r['category']} | {', '.join(r['diff'])} | {'；'.join(parts)} |")

    if degraded:
        lines += [
            "",
            "## 五、降级样本",
            "",
            "以下用例触发了规则兜底（`degraded=true`）：" + "、".join(r["id"] for r in rows if r["degraded"]),
        ]
    return "\n".join(lines) + "\n"


def main() -> None:
    args = parse_args()

    # 关键：必须在 import llm / main 之前设置环境变量。
    # llm.py 在模块加载时读取 LLM_TEMPERATURE 与 LLM_API_KEY，
    # 固定 temperature=0 可消除同一条用例两次跑出不同结果的采样波动。
    os.environ["LLM_TEMPERATURE"] = "0"
    if args.offline:
        os.environ["LLM_API_KEY"] = ""

    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))
    if args.limit > 0:
        cases = cases[: args.limit]

    print(f"评测启动：{len(cases)} 条 | 模式={'离线规则' if args.offline else '在线模型'} | temperature=0")
    rows = []
    for idx, case in enumerate(cases, 1):
        r = evaluate_case(case)
        rows.append(r)
        flag = "✅" if not r["diff"] else f"❌ {len(r['diff'])} 项差异"
        print(f"  [{idx:02d}/{len(cases)}] {r['id']} {r['category']} {r['elapsed']:.1f}s {flag}")
        if r["error"]:
            print(f"      异常: {r['error']}")
            if r["log_tail"]:
                print("      " + r["log_tail"].replace("\n", "\n      "))

    meta = {
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "mode": "离线规则" if args.offline else "在线模型",
        "temperature": os.environ["LLM_TEMPERATURE"],
    }
    result = render_markdown(rows, meta)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(result, encoding="utf-8")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")

    ok = sum(1 for r in rows if not r["diff"])
    print("\n" + "=" * 56)
    print(f"用例级准确率：{ok}/{len(rows)} = {ok / len(rows) * 100:.1f}%")
    print(f"字段级准确率：{sum(len(FIELDS) - len(r['diff']) for r in rows) / (len(rows) * len(FIELDS)) * 100:.1f}%")
    print(f"降级率：{sum(1 for r in rows if r['degraded']) / len(rows) * 100:.1f}%")
    print(f"结果已写入：{out}")
    print("=" * 56)


if __name__ == "__main__":
    main()
