"""
skills.py —— 三个独立的业务 Skill 工具 + 注册表

每个 Skill 都是纯 Python 函数，输入输出都是 JSON-friendly 的 dict。
设计要点：
  1. 每个函数先尝试用 LLM 做智能抽取；失败/超时则自动降级到规则实现（容错）。
  2. 函数本身不感知 Agent 循环，可被任意顺序调用 —— 这就是"独立 Skill"。
  3. 注册表 SKILLS 把工具名映射到函数与元信息，供 main.py 的 function calling 使用。
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from llm import chat_json, is_online


# ---------------------------------------------------------------------------
# Skill 1：信息抽取
# ---------------------------------------------------------------------------
def _extract_info_rule(text: str) -> dict[str, Any]:
    """规则兜底：用正则抽取订单号、金额、时间等结构化字段。"""
    orders = re.findall(r"(?:订单号|订单|单号)[：:\s]*#?(\d{6,})", text)
    # 只认明确带"元/¥"的金额，避免把日期、订单号里的数字误当金额
    amounts = re.findall(r"[¥￥]\s*(\d+(?:\.\d+)?)\s*元?|(\d+(?:\.\d+)?)\s*元", text)
    amounts = [a or b for a, b in amounts]
    times = re.findall(r"(\d{1,2}:\d{2}|\d+月\d+日|\d{4}-\d{2}-\d{2})", text)
    # 客户诉求兜底：优先取客户的第一句陈述
    intent = "规则兜底：未能智能识别，请人工复核"
    for line in text.splitlines():
        if "客户：" in line:
            intent = line.split("客户：", 1)[1].strip()
            break
    return {
        "order_ids": orders,
        "amounts": amounts,
        "time_mentions": times,
        "customer_intent": intent,
        "_degraded": True,
    }


def skill_extract_info(text: str) -> dict[str, Any]:
    """从客服对话中抽取关键信息：订单号、金额、客户诉求等。"""
    if is_online():
        try:
            return chat_json(
                system=(
                    "你是信息抽取工具。从客服对话中抽取结构化信息，只输出 JSON，字段："
                    "order_ids(订单号数组), amounts(金额数组), time_mentions(时间数组), "
                    "customer_intent(客户核心诉求字符串)。没有的字段填空数组或空字符串。"
                ),
                user=text,
            )
        except Exception as exc:  # 超时/报错 → 降级
            print(f"  [容错] Skill1 LLM 调用失败({exc})，降级到规则实现")
    return _extract_info_rule(text)


# ---------------------------------------------------------------------------
# Skill 2：情感与风险识别
# ---------------------------------------------------------------------------
_NEGATIVE_WORDS = ["投诉", "曝光", "差评", "退款", "骗", "生气", "愤怒", "太差", "举报", "消协", "律师"]
_URGENT_WORDS = ["立刻", "马上", "现在", "今天", "加急", "等不及"]


def _risk_rule(text: str) -> dict[str, Any]:
    """规则兜底：关键词命中判断情绪烈度与升级风险。"""
    neg_hits = [w for w in _NEGATIVE_WORDS if w in text]
    urgent_hits = [w for w in _URGENT_WORDS if w in text]
    if len(neg_hits) >= 2 or "曝光" in neg_hits or "律师" in neg_hits:
        level = "高"
    elif neg_hits or urgent_hits:
        level = "中"
    else:
        level = "低"
    return {
        "emotion_level": level,
        "escalation_risk": len(neg_hits) >= 2,
        "hit_keywords": neg_hits + urgent_hits,
        "reason": f"规则兜底：命中负面词{len(neg_hits)}个、紧急词{len(urgent_hits)}个",
        "_degraded": True,
    }


def skill_risk_detect(text: str) -> dict[str, Any]:
    """识别客户情绪烈度与投诉升级风险。"""
    if is_online():
        try:
            return chat_json(
                system=(
                    "你是风控工具。判断客服对话中【客户】的情绪烈度与投诉升级风险，只输出 JSON，字段："
                    "emotion_level(高/中/低), escalation_risk(布尔), "
                    "hit_keywords(触发词数组), reason(简短原因)。\n"
                    "判定规则：\n"
                    "1. escalation_risk 仅在客户明确威胁向第三方或上级升级时为 true："
                    "客户直接声明「我要投诉/投诉你们/向主管投诉」、曝光/发帖/发到网上、媒体、"
                    "投诉到平台/消协/监管/12315、找律师/起诉/走法律程序、举报、要求主管介入。"
                    "仅提出退款/退货、给差评、催促、等不及、抱怨问题未解决，或客服单方面的承诺话术，"
                    "都不算升级风险，必须为 false。\n"
                    "2. emotion_level：高＝明确升级威胁、欺诈/骂人等强烈投诉；"
                    "中＝有可感知的不满、催促、等待焦虑或故障抱怨（等不及、麻烦尽快、给个说法、我要退款、我要差评、问题还没解决）；"
                    "低＝平和询问或纯业务诉求陈述（我要退货退款、怎么寄回、请问还在吗）。\n"
                    "3. 只依据客户发言判断，不要把客服的话当成客户情绪或升级意图。"
                ),
                user=text,
            )
        except Exception as exc:
            print(f"  [容错] Skill2 LLM 调用失败({exc})，降级到规则实现")
    return _risk_rule(text)


# ---------------------------------------------------------------------------
# Skill 3：SLA / 超时检测
# ---------------------------------------------------------------------------
def _sla_rule(text: str) -> dict[str, Any]:
    """规则兜底：查找"等了X小时/分钟"等超时描述。"""
    m = re.search(r"等了\s*(\d+)\s*(小时|分钟|天)", text)
    # 显式判空后再 .group()，避免类型检查器报 union-attr（PyCharm 也会高亮）
    overdue = bool(m and (m.group(2) == "天" or int(m.group(1)) >= 2))
    wait = f"{m.group(1)}{m.group(2)}" if m else "未提及"
    return {
        "sla_overdue": overdue,
        "wait_duration": wait,
        "promise_break": "马上" in text or "立刻" in text,
        "reason": "规则兜底：基于等待时长关键词判断",
        "_degraded": True,
    }


def skill_sla_check(text: str) -> dict[str, Any]:
    """检测响应超时与客服过度承诺。"""
    if is_online():
        try:
            return chat_json(
                system=(
                    "你是 SLA 检测工具。检查客服对话是否存在响应超时或过度承诺，只输出 JSON，字段："
                    "sla_overdue(布尔), wait_duration(等待时长字符串), "
                    "promise_break(是否过度承诺，布尔), reason(简短原因)。"
                ),
                user=text,
            )
        except Exception as exc:
            print(f"  [容错] Skill3 LLM 调用失败({exc})，降级到规则实现")
    return _sla_rule(text)


# ---------------------------------------------------------------------------
# 注册表：工具名 → 函数 / 描述 / 参数 schema
# ---------------------------------------------------------------------------
SKILLS: dict[str, dict[str, Any]] = {
    "extract_info": {
        "func": skill_extract_info,
        "description": "从客服对话中抽取订单号、金额、客户诉求等结构化信息。任何工单都应先调用它。",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "待抽取的客服对话原文"}},
            "required": ["text"],
        },
    },
    "risk_detect": {
        "func": skill_risk_detect,
        "description": "识别客户情绪烈度与投诉升级风险。当对话中出现负面情绪、投诉、退款等信号时调用。",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "待检测的客服对话原文"}},
            "required": ["text"],
        },
    },
    "sla_check": {
        "func": skill_sla_check,
        "description": "检测响应超时与客服过度承诺。当对话涉及等待时长、催促、承诺时限时调用。",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string", "description": "待检测的客服对话原文"}},
            "required": ["text"],
        },
    },
}


def build_tools_schema() -> list[dict[str, Any]]:
    """生成 OpenAI function calling 所需的 tools 参数。"""
    return [
        {
            "type": "function",
            "function": {
                "name": name,
                "description": meta["description"],
                "parameters": meta["parameters"],
            },
        }
        for name, meta in SKILLS.items()
    ]


def run_skill(name: str, text: str) -> dict[str, Any]:
    """按名称调用一个 Skill，含未知工具的兜底保护。"""
    if name not in SKILLS:
        return {"error": f"未知工具: {name}", "_degraded": True}
    try:
        return SKILLS[name]["func"](text)
    except Exception as exc:  # 最后一道防线：任何工具异常都不让主流程崩溃
        return {"error": f"工具 {name} 执行失败: {exc}", "_degraded": True}
