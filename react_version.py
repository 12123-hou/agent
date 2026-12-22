"""
react_version.py —— ReAct 对照版：把 main.py 的"一次性规划"升级为真正的 ReAct 循环

【与手写版 main.py 的本质区别】
  main.py（一次性规划）：
      plan_offline(text, done) 扫一遍原文关键词 → 一次性排出全部工具 [extract, risk, sla]
      → for 循环执行完 → 出报告。决策只看原文，工具结果不参与后续决策。

  react_version.py（ReAct 逐步推理）：
      每一轮只做一个决策，严格走 T → A → O 三步：
        Thought     —— 基于"到目前为止的所有观察"推理下一步（引用上轮 Observation 的证据）
        Action      —— 只选一个工具，或输出 Finish 收尾
        Observation —— 执行工具，结果作为下一轮 Thought 的新证据
      → 回到 Thought，直到信息充分。全程轨迹留痕，可审计、可纠错。

【刻意保持的部分】
  工具层（skills.py）和报告层（main.build_report）完全复用，一行不改。
  这说明 ReAct 升级的是"怎么决策"，不是"业务工具本身"——面试时的核心论点。

【两种模式】
  · 在线（有 Key）：用文本 ReAct 提示词，模型输出 Thought/Action，解析后执行。
  · 离线（无 Key）：基于观察的规则推理器，同样逐步推进、引用证据，零配置可演示。

运行：
    python react_version.py                       # 读 data/sample.txt，离线模式
    python react_version.py --text "客户：..."     # 直接传文本
    python react_version.py --no-save              # 不保存报告
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from llm import chat, is_online
from skills import SKILLS, run_skill

# 报告层与路径常量直接复用手写版——体现"只升级编排层"
from main import ROOT, build_report

MAX_STEPS = 10  # ReAct 每轮只做一个动作，步数上限比手写版放宽；仍是防死循环安全阀

NEGATIVE_WORDS = ["投诉", "曝光", "差评", "退款", "骗", "生气", "愤怒", "太差", "举报", "消协", "律师"]
TIMING_WORDS = ["等了", "小时", "分钟", "天", "马上", "立刻", "加急"]


# 在线 ReAct 系统提示：要求模型输出可解析的 Thought / Action 两段式文本
REACT_SYSTEM_PROMPT = (
    "你是客服业务分析 Agent，严格按照 ReAct 范式工作：交替进行思考(Thought)与行动(Action)。\n"
    "每一轮只输出两行，格式固定：\n"
    "Thought: 基于目前已有的观察，说明你判断的依据和下一步的理由（要引用具体证据）\n"
    "Action: 工具名 或 Finish\n"
    "可选工具只有三个：extract_info（抽取订单号/金额/诉求）、risk_detect（情绪与升级风险）、"
    "sla_check（响应超时与过度承诺）。\n"
    "规则：\n"
    "1. 第一轮先抽取信息；后续每轮都要依据上一轮 Observation 里的事实来决定。\n"
    "2. 每轮只能选一个工具，不要一次选多个。\n"
    "3. 当三项分析都完成、或信息已足够时，Action 输出 Finish 收尾。\n"
    "4. 系统会把工具结果作为 Observation 回给你，然后你继续下一轮。不要自己编 Observation。"
)


# ---------------------------------------------------------------------------
# 离线推理器：基于"已有观察"决定下一步（不是扫一遍原文拍脑袋）
# ---------------------------------------------------------------------------
def think_offline(
    text: str, observations: dict[str, dict[str, Any]]
) -> tuple[str, str | None]:
    """
    离线 Thought 生成器：返回 (thought, action)。action=None 表示 Finish。
    关键：每一步的 thought 都引用已有观察的具体内容，体现"边做边想"。
    """
    # 观察 0：用户给的原始工单，就是 ReAct 的"初始观察"
    if not observations:
        return (
            "当前只有原始工单，还没有任何结构化信息。按 ReAct 第一步，"
            "先调用 extract_info 抽取订单号、金额与客户诉求，为后续判断提供证据。",
            "extract_info",
        )

    info = observations.get("extract_info", {})
    risk = observations.get("risk_detect", {})

    # 观察 1：抽取结果 + 原文负面信号 → 决定是否评估风险
    negative_hits = [w for w in NEGATIVE_WORDS if w in text]
    if "risk_detect" not in observations and negative_hits:
        evidence = "、".join(negative_hits[:3])
        order = (info.get("order_ids") or ["未知订单"])[0]
        return (
            f"观察抽取结果：订单 {order} 已确认；原始对话出现『{evidence}』等负面信号，"
            "存在投诉升级隐患。下一步调用 risk_detect 评估情绪烈度。",
            "risk_detect",
        )

    # 观察 2：上一轮的风险结论 + 时效线索 → 决定是否查 SLA
    timing_hits = [w for w in TIMING_WORDS if w in text]
    if "sla_check" not in observations and (timing_hits or risk.get("escalation_risk")):
        evidence = "、".join(timing_hits[:3]) or "上轮已确认升级风险"
        return (
            f"观察上一轮：出现 {evidence}，客户对时效明显不满。"
            "下一步调用 sla_check 核查是否响应超时或存在过度承诺。",
            "sla_check",
        )

    # 观察 3：三项齐全 → 依据全部观察收尾
    done = "、".join(observations.keys())
    degraded = [k for k, v in observations.items() if v.get("_degraded")]
    note = f"其中 {', '.join(degraded)} 为规则兜底，报告会标注来源。" if degraded else ""
    return (
        f"已观察到 {len(observations)} 项结果（{done}），信息足以支撑报告与待办清单。"
        f"按 ReAct 约定输出 Finish 收尾。{note}",
        None,
    )


# ---------------------------------------------------------------------------
# 在线推理器：文本 ReAct 解析
# ---------------------------------------------------------------------------
def parse_action(content: str) -> tuple[str, str | None]:
    """从模型的两段式文本里解析出 Thought 与 Action。"""
    thought = ""
    action: str | None = None
    for line in content.splitlines():
        low = line.strip().lower()
        if low.startswith("thought:"):
            thought = line.strip().split(":", 1)[1].strip()
        elif low.startswith("action:"):
            raw = line.strip().split(":", 1)[1].strip().strip("`\"' ")
            raw = raw.split("(")[0].strip()  # 容忍 Action: tool(args) 写法
            if raw.lower() in {"finish", "final answer", "final_answer", "done", "none", ""}:
                action = None
            else:
                action = raw
    return thought, action


def think_online(messages: list[dict[str, Any]]) -> tuple[str, str | None, str]:
    """返回 (thought, action, 原始文本)；原始文本用于回填对话历史。"""
    resp = chat(messages=messages)
    content = resp.choices[0].message.content or ""
    thought, action = parse_action(content)
    return thought, action, content


# ---------------------------------------------------------------------------
# 轨迹打印：ReAct 的可观测性核心
# ---------------------------------------------------------------------------
def print_trajectory(trajectory: list[dict[str, Any]]) -> None:
    print("\n" + "=" * 60)
    print("ReAct 决策轨迹（Thought → Action → Observation）")
    print("=" * 60)
    for rec in trajectory:
        print(f"\n[Step {rec['step']}]")
        print(f"  T（思考）: {rec['thought']}")
        print(f"  A（行动）: {rec['action']}")
        obs = rec["observation"]
        obs_text = obs if isinstance(obs, str) else json.dumps(obs, ensure_ascii=False)
        print(f"  O（观察）: {obs_text[:240]}{'…' if len(obs_text) > 240 else ''}")


# ---------------------------------------------------------------------------
# ReAct 主循环
# ---------------------------------------------------------------------------
def run_agent(text: str, verbose: bool = True) -> str:
    mode = "在线（文本 ReAct 推理）" if is_online() else "离线（基于观察的推理器）"
    print(f"\n{'=' * 60}\nReAct Agent 启动 · 模式：{mode}\n{'=' * 60}")

    observations: dict[str, dict[str, Any]] = {}
    trajectory: list[dict[str, Any]] = []
    messages: list[dict[str, Any]] = []

    if is_online():
        messages = [
            {"role": "system", "content": REACT_SYSTEM_PROMPT},
            {
                "role": "user",
                "content": f"原始工单（这是你的第 0 个观察）：\n{text}\n\n请输出 Thought 和 Action。",
            },
        ]

    for step in range(1, MAX_STEPS + 1):
        print(f"\n--- 第 {step} 步：Thought → Action → Observation ---")

        # ① THOUGHT + ACTION：每轮只做一个决策
        content = ""
        if is_online():
            thought, action, content = think_online(messages)
        else:
            thought, action = think_offline(text, observations)

        print(f"  [思考 Thought] {thought}")
        print(f"  [行动 Action] {action or 'Finish'}")

        # ② 收敛判断：模型/推理器认为信息够了 → 收尾
        if action is None:
            print("  [观察 Observation] ——（无需工具，信息已充分）")
            trajectory.append(
                {"step": step, "thought": thought, "action": "Finish", "observation": "—"}
            )
            print("\n  [收敛] 信息充分，ReAct 循环结束。")
            break

        # ③ OBSERVATION：执行选中的那一个工具（ReAct 每轮只做一件事）
        if action in SKILLS:
            observation = run_skill(action, text)
        else:
            # 未知工具（多见于在线模型幻觉）不崩，把错误作为观察反馈，下一轮自我纠正
            observation = {"error": f"未知工具 {action}", "_degraded": True}
            print(f"  [容错] 未知工具 {action}，把错误作为观察反馈，下一步自我纠正")

        print(f"  [观察 Observation] {json.dumps(observation, ensure_ascii=False)}")
        observations[action] = observation
        trajectory.append(
            {"step": step, "thought": thought, "action": action, "observation": observation}
        )

        if is_online():
            # 把本轮输出与工具结果回填，供下一轮 Thought 参考——这就是"观察驱动"
            messages.append({"role": "assistant", "content": content})
            messages.append(
                {
                    "role": "user",
                    "content": f"Observation: {json.dumps(observation, ensure_ascii=False)}\n"
                    "请基于这个观察继续输出 Thought 和 Action。",
                }
            )

        if verbose:
            print(f"  [已知观察] {list(observations.keys())}")

    else:
        print(f"\n[警告] 达到最大步数 {MAX_STEPS}，强制收尾")

    # 打印完整轨迹——面试演示时这是"自主规划 + 可审计"的直接证据
    print_trajectory(trajectory)

    report = build_report(observations)
    print("\n" + "=" * 60 + "\n最终报告（报告层复用手写版）\n" + "=" * 60)
    print(report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="ReAct 客服业务分析 Agent（对照版）")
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
        out = ROOT / "data" / "report_react.md"
        out.write_text(report, encoding="utf-8")
        print(f"\n[已保存] 报告写入 {out}")


if __name__ == "__main__":
    main()
