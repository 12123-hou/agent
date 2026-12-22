"""
langchain_version.py —— LangChain 对照实现

与手写版（main.py + skills.py + llm.py 共 494 行）功能对等，
用 LangChain 标准抽象重写，直观展示"框架省了多少代码、又藏了多少细节"。

依赖（比手写版的 2 个包多得多）：
    pip install langchain langchain-openai langgraph python-dotenv

运行（必须配 Key，无离线模式 —— 这是与手写版的一个重要差异）：
    cp .env.example .env   # 填入真实 Key
    python langchain_version.py

对照关系：
    手写版 llm.py 的超时/重试/JSON 清洗   →  ChatOpenAI + 框架内部处理
    手写版 skills.py 的注册表 + schema    →  @tool 装饰器（自动生成 schema）
    手写版 main.py 的 while 规划循环      →  create_react_agent 一行（黑盒）
    手写版的三层容错                      →  工具内规则兜底 + 框架回调（粒度变粗）

关键差异（面试可讲）：
  1. 工具函数从"LLM 智能版 + 规则兜底版"简化为纯规则实现——因为"智能决策"
     上移到了 Agent 层，由 agent 决定调哪个工具，工具本身只做确定性的事。
  2. 规划循环消失，交给 create_react_agent——代码少了，但决策日志不再由我们控制。
  3. 没有离线模式：框架版必须有 LLM 才能规划，手写版零配置就能演示。
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from langchain_core.tools import tool
from langchain_openai import ChatOpenAI
from langgraph.prebuilt import create_react_agent

load_dotenv()

ROOT = Path(__file__).parent


# ===========================================================================
# 三个工具：@tool 装饰器自动生成 function calling schema
# 对照手写版 skills.py 的 194 行：这里省掉了注册表配置和 parameters schema 声明。
# ===========================================================================
@tool
def extract_info(text: str) -> dict:
    """从客服对话中抽取订单号、金额、客户诉求等结构化信息。任何工单都应先调用它。"""
    orders = re.findall(r"(?:订单号|订单|单号)[：:\s]*#?(\d{6,})", text)
    amounts = re.findall(r"[¥￥]\s*(\d+(?:\.\d+)?)\s*元?|(\d+(?:\.\d+)?)\s*元", text)
    amounts = [a or b for a, b in amounts]
    intent = "未识别"
    for line in text.splitlines():
        if "客户：" in line:
            intent = line.split("客户：", 1)[1].strip()
            break
    return {"order_ids": orders, "amounts": amounts, "customer_intent": intent}


@tool
def risk_detect(text: str) -> dict:
    """识别客户情绪烈度与投诉升级风险。出现负面情绪、投诉、退款信号时调用。"""
    neg = ["投诉", "曝光", "差评", "退款", "骗", "生气", "愤怒", "太差", "举报", "消协", "律师"]
    hits = [w for w in neg if w in text]
    level = "高" if (len(hits) >= 2 or "曝光" in hits or "律师" in hits) else ("中" if hits else "低")
    return {"emotion_level": level, "escalation_risk": len(hits) >= 2, "hit_keywords": hits}


@tool
def sla_check(text: str) -> dict:
    """检测响应超时与客服过度承诺。涉及等待时长、催促、承诺时限时调用。"""
    m = re.search(r"等了\s*(\d+)\s*(小时|分钟|天)", text)
    overdue = bool(m) and (m.group(2) == "天" or int(m.group(1)) >= 2)
    return {
        "sla_overdue": overdue,
        "wait_duration": (m.group(1) + m.group(2)) if m else "未提及",
        "promise_break": "马上" in text or "立刻" in text,
    }


TOOLS = [extract_info, risk_detect, sla_check]


# ===========================================================================
# 创建 Agent：一行替代手写版 main.py 的 45 行 while 规划循环
# 代价：规划过程变成黑盒，决策日志不再由我们直接控制。
# ===========================================================================
def build_agent():
    llm = ChatOpenAI(
        model=os.getenv("LLM_MODEL", "deepseek-chat"),
        api_key=os.getenv("LLM_API_KEY", ""),
        base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"),
        temperature=0,
    )
    return create_react_agent(llm, TOOLS)


# ===========================================================================
# 报告生成：这块业务逻辑两种版本几乎一样 —— 说明框架省不掉业务代码
# ===========================================================================
def build_report(results: dict) -> str:
    info = results.get("extract_info", {})
    risk = results.get("risk_detect", {})
    sla = results.get("sla_check", {})

    lines = ["# 客服工单分析报告（LangChain 版）", ""]
    lines.append("## 一、关键信息")
    lines.append(f"- 订单号：{', '.join(info.get('order_ids') or []) or '未识别'}")
    lines.append(f"- 涉及金额：{', '.join(info.get('amounts') or []) or '未识别'} 元")
    lines.append(f"- 客户诉求：{info.get('customer_intent') or '未识别'}")
    lines.append("")
    lines.append("## 二、风险识别")
    lines.append(f"- 情绪烈度：**{risk.get('emotion_level', '未知')}**")
    lines.append(f"- 升级风险：{'是' if risk.get('escalation_risk') else '否'}")
    lines.append(f"- 命中词：{', '.join(risk.get('hit_keywords') or []) or '无'}")
    lines.append("")
    lines.append("## 三、SLA 检测")
    lines.append(f"- 响应超时：{'是' if sla.get('sla_overdue') else '否'}")
    lines.append(f"- 等待时长：{sla.get('wait_duration', '未知')}")
    lines.append(f"- 过度承诺：{'是' if sla.get('promise_break') else '否'}")
    lines.append("")
    lines.append("## 四、待办清单")

    todos = []
    if risk.get("escalation_risk"):
        todos.append("[紧急] 30 分钟内由主管介入，防止投诉升级")
    if sla.get("sla_overdue"):
        todos.append("[高] 补发致歉并说明超时原因")
    if sla.get("promise_break"):
        todos.append("[中] 核对客服承诺，避免二次失信")
    if info.get("order_ids"):
        todos.append(f"[中] 核实订单 {info['order_ids'][0]} 的处理进度并回访")
    todos.append("[常规] 归档本工单，纳入服务质量复盘")
    for i, t in enumerate(todos, 1):
        lines.append(f"{i}. {t}")

    lines.append("")
    lines.append("> 数据来源：LangChain Agent 工具调用（规划由框架完成）")
    return "\n".join(lines)


# ===========================================================================
# 主入口
# ===========================================================================
def main() -> None:
    if not os.getenv("LLM_API_KEY", "").strip():
        print("错误：LangChain 版需要 LLM_API_KEY，且不提供离线模式。")
        print("请复制 .env.example 为 .env 并填入真实 Key 后重试。")
        raise SystemExit(1)

    text = (ROOT / "data" / "sample.txt").read_text(encoding="utf-8")

    print("\n" + "=" * 56 + "\nLangChain Agent 启动\n" + "=" * 56)
    agent = build_agent()
    # 一行调用，内部封装了完整的 ReAct 循环（思考→选工具→执行→再思考）
    result = agent.invoke({"messages": [{"role": "user", "content": f"请分析以下客服对话：\n{text}"}]})

    # 从框架返回的 messages 中提取工具结果（手写版是直接存 results 字典）
    results = {}
    for msg in result["messages"]:
        name = getattr(msg, "name", None)
        if getattr(msg, "type", None) == "tool" and name:
            try:
                results[name] = json.loads(msg.content)
            except (json.JSONDecodeError, TypeError):
                results[name] = {"raw": str(msg.content)}

    print(f"\n[工具调用结果] {json.dumps(results, ensure_ascii=False, indent=2)}")
    report = build_report(results)
    print("\n" + "=" * 56 + "\n最终报告\n" + "=" * 56)
    print(report)

    out = ROOT / "data" / "report_langchain.md"
    out.write_text(report, encoding="utf-8")
    print(f"\n[已保存] 报告写入 {out}")


if __name__ == "__main__":
    main()
