"""
main.py —— Agent 主循环 + 命令行入口

这是整个 Demo 的大脑。核心是一个 while 循环：
    观察资料 → 规划下一步(调哪个工具 / 还是收尾出报告) → 执行工具 → 汇总 → 再规划
直到规划器判断"信息够了"，输出最终的结构化报告 + 待办清单。

两种运行模式：
  · 在线模式（配了 LLM_API_KEY）：用大模型的 function calling 自主规划工具调用。
  · 离线模式（无 Key）：用关键词启发式规划器，同样能演示完整链路与决策日志。
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from llm import chat, is_online
from skills import SKILLS, build_tools_schema, run_skill

ROOT = Path(__file__).parent
MAX_STEPS = 8  # 防止死循环的安全阀


# ---------------------------------------------------------------------------
# 规划器
# ---------------------------------------------------------------------------
SYSTEM_PROMPT = (
    "你是客服业务分析 Agent。目标：阅读客服对话，调用工具完成信息抽取、风险识别、SLA 检测，"
    "最后输出一份结构化报告和待办清单。规则：\n"
    "1. 任何工单都先调用 extract_info。\n"
    "2. 发现负面情绪/投诉/退款信号时调用 risk_detect。\n"
    "3. 发现等待时长/催促/承诺时限时调用 sla_check。\n"
    "4. 当你认为信息已充分，不要再调用工具，直接用自然语言总结（系统会自动转成报告）。\n"
    "每次只调用必要的工具，体现自主判断。"
)


def plan_offline(text: str, done: set[str]) -> list[str]:
    """
    离线规划器：基于关键词决定调用哪些工具及顺序。
    done 记录已调用过的工具，避免重复（体现"自主规划顺序 + 去重"）。
    """
    plan: list[str] = []
    if "extract_info" not in done:
        plan.append("extract_info")  # 第一步总是先抽取
    negative = any(w in text for w in ["投诉", "曝光", "退款", "生气", "差评", "律师", "举报"])
    timing = any(w in text for w in ["等了", "小时", "分钟", "天", "马上", "立刻", "加急"])
    if negative and "risk_detect" not in done:
        plan.append("risk_detect")
    if timing and "sla_check" not in done:
        plan.append("sla_check")
    return plan


def plan_online(
    messages: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str]:
    """
    在线规划器：让 LLM 通过 function calling 自主决定调用哪些工具。
    返回 (tool_calls, final_text)。tool_calls 非空表示要执行工具，否则表示收尾。
    """
    resp = chat(messages=messages, tools=build_tools_schema(), tool_choice="auto")
    msg = resp.choices[0].message
    calls: list[dict[str, Any]] = []
    if msg.tool_calls:
        # 关键：必须先把模型这条「带 tool_calls 的 assistant 消息」存入历史。
        # 否则后面 append 的 role=tool 结果找不到对应的 tool_calls，OpenAI 会报 400:
        # "Messages with role 'tool' must be a response to a preceding message with 'tool_calls'"
        # 只保留 API 必需的字段，避免 model_dump() 带出兼容端点不认识的额外字段。
        messages.append(
            {
                "role": "assistant",
                "content": msg.content,
                "tool_calls": [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {
                            "name": tc.function.name or "",
                            "arguments": tc.function.arguments or "{}",
                        },
                    }
                    for tc in msg.tool_calls
                ],
            }
        )
        for tc in msg.tool_calls:
            # 模型可能输出非法 JSON 或不是对象的参数；解析失败时降级为空参数，
            # 由 run_skill 兜底、run_agent 回退原文，不让主流程崩溃
            fallback = False
            try:
                parsed = json.loads(tc.function.arguments or "{}")
                if isinstance(parsed, dict):
                    args: dict[str, Any] = parsed
                else:
                    args, fallback = {}, True
            except (json.JSONDecodeError, TypeError):
                print(f"  [容错] 工具 {tc.function.name} 参数不是合法 JSON，降级为空参数")
                args, fallback = {}, True
            calls.append(
                {"id": tc.id, "name": tc.function.name or "", "args": args, "fallback": fallback}
            )
    return calls, msg.content or ""


# ---------------------------------------------------------------------------
# 报告生成
# ---------------------------------------------------------------------------
def build_report(results: dict[str, dict[str, Any]]) -> str:
    """把各工具的产出汇总成一份结构化 Markdown 报告 + 待办清单。"""
    info = results.get("extract_info", {})
    risk = results.get("risk_detect", {})
    sla = results.get("sla_check", {})

    lines = ["# 客服工单分析报告", ""]
    lines.append("## 一、关键信息")
    lines.append(f"- 订单号：{', '.join(info.get('order_ids') or []) or '未识别'}")
    lines.append(f"- 涉及金额：{', '.join((a if any(u in a for u in ('元', '¥', '￥')) else a + ' 元') for a in map(str, info.get('amounts') or [])) or '未识别'}")
    lines.append(f"- 客户诉求：{info.get('customer_intent') or '未识别'}")
    lines.append("")
    lines.append("## 二、风险识别")
    level = risk.get("emotion_level", "未知")
    lines.append(f"- 情绪烈度：**{level}**")
    lines.append(f"- 升级风险：{'是' if risk.get('escalation_risk') else '否'}")
    lines.append(f"- 判断依据：{risk.get('reason', '无')}")
    lines.append("")
    lines.append("## 三、SLA 检测")
    lines.append(f"- 响应超时：{'是' if sla.get('sla_overdue') else '否'}")
    lines.append(f"- 等待时长：{sla.get('wait_duration', '未知')}")
    lines.append(f"- 过度承诺：{'是' if sla.get('promise_break') else '否'}")
    lines.append("")
    lines.append("## 四、待办清单")

    todos: list[str] = []
    if risk.get("escalation_risk"):
        todos.append("[紧急] 30 分钟内由主管介入，防止投诉升级")
    if sla.get("sla_overdue"):
        todos.append("[高] 补发致歉并说明超时原因，跟进客户情绪")
    if sla.get("promise_break"):
        todos.append("[中] 核对客服承诺，避免二次失信")
    if info.get("order_ids"):
        todos.append(f"[中] 核实订单 {info['order_ids'][0]} 的处理进度并回访")
    todos.append("[常规] 归档本工单，纳入服务质量复盘")
    for i, t in enumerate(todos, 1):
        lines.append(f"{i}. {t}")

    degraded = any(v.get("_degraded") for v in results.values())
    lines.append("")
    lines.append(f"> 数据来源：{'部分规则兜底（离线/降级模式）' if degraded else '模型智能分析'}")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Agent 主循环
# ---------------------------------------------------------------------------
def run_agent(text: str, verbose: bool = True) -> str:
    mode = "在线（LLM function calling）" if is_online() else "离线（关键词规划器）"
    print(f"\n{'='*56}\nAgent 启动 · 模式：{mode}\n{'='*56}")

    results: dict[str, dict[str, Any]] = {}
    done: set[str] = set()
    messages: list[dict[str, Any]] = []
    plan_fallback = False  # 规划层整体失败后，后续步骤不再反复请求模型

    if is_online():
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"请分析以下客服对话：\n{text}"},
        ]

    for step in range(1, MAX_STEPS + 1):
        print(f"\n--- 第 {step} 步 ---")

        # 1) 规划：决定要调用哪些工具（在线走 LLM，离线走启发式）
        # 先统一声明 calls 类型：两个分支若各自推断，元素类型会被合并成
        # Any | str | dict[str, str]，导致下游 name 不可哈希。显式标注可消除。
        calls: list[dict[str, Any]] = []
        if is_online() and not plan_fallback:
            try:
                calls, final_text = plan_online(messages)
                if not calls:
                    print("  [规划] 信息已充分，收尾输出报告")
                    break
                names = [str(c["name"]) for c in calls]
            except Exception as exc:
                print(f"  [容错] 规划阶段模型调用失败({type(exc).__name__}: {exc})，切换离线规划器")
                plan_fallback = True

        if plan_fallback or not is_online():
            names = plan_offline(text, done)
            if not names:
                print("  [规划] 信息已充分，收尾输出报告")
                break
            calls = [
                {"name": n, "args": {"text": text}, "fallback": plan_fallback}
                for n in names
            ]

        print(f"  [规划] 决定调用：{', '.join(names)}")

        # 2) 执行工具 + 容错
        for c in calls:
            # 显式收窄类型：确保 name/text 是 str，避免联合类型污染
            name = str(c["name"])
            raw_args = c.get("args") or {}
            args: dict[str, Any] = raw_args if isinstance(raw_args, dict) else {}
            tool_text = str(args.get("text", text))
            print(f"  [执行] 调用 Skill: {name}")
            result = run_skill(name, tool_text)
            if c.get("fallback") and isinstance(result, dict):
                result["_degraded"] = True  # 参数解析降级也要让下游看到
            results[name] = result
            done.add(name)

            if is_online() and not plan_fallback:
                # 把工具结果回填给模型，供下一轮规划参考
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": c.get("id", ""),
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        if verbose:
            print(f"  [结果] {json.dumps(results, ensure_ascii=False, indent=2)}")

    else:
        print(f"\n[警告] 达到最大步数 {MAX_STEPS}，强制收尾")

    report = build_report(results)
    print("\n" + "=" * 56 + "\n最终报告\n" + "=" * 56)
    print(report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="客服业务分析 Agent Demo")
    parser.add_argument("--file", default="data/sample.txt", help="客服对话输入文件")
    parser.add_argument("--text", help="直接传入对话文本（覆盖 --file）")
    parser.add_argument("--no-save", action="store_true", help="不保存报告到文件")
    args = parser.parse_args()

    if args.text:
        text = args.text
    else:
        path = ROOT / args.file
        if not path.exists():
            print(f"错误：找不到输入文件 {path}", file=sys.stderr)
            sys.exit(1)
        text = path.read_text(encoding="utf-8")

    report = run_agent(text)

    if not args.no_save:
        out = ROOT / "data" / "report.md"
        out.write_text(report, encoding="utf-8")
        print(f"\n[已保存] 报告写入 {out}")


if __name__ == "__main__":
    main()
