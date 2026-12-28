"""
llm.py —— 大模型调用的轻量封装 + 容错

只做一件事：把"调用模型"这件事包一层超时与重试。
支持 OpenAI 兼容端点（DeepSeek / 通义 / 智谱 / 本地 vLLM 均可）。
无 API Key 时进入离线模式：chat_json 会抛异常，由上层 Skill 自动降级到规则实现。
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    # dotenv 是可选依赖：缺失时直接读环境变量，不影响离线演示模式
    pass

# ---- 配置：全部来自 .env，给默认值方便快速上手 ----
API_KEY = os.getenv("LLM_API_KEY", "").strip()
BASE_URL = os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1").strip()
MODEL = os.getenv("LLM_MODEL", "deepseek-chat").strip()
TIMEOUT = float(os.getenv("LLM_TIMEOUT", "20"))
MAX_RETRIES = int(os.getenv("LLM_MAX_RETRIES", "2"))
# 可选：设置后固定采样温度（如评测脚本设为 "0" 以获得可复现结果）；默认不传，保持线上行为不变
TEMPERATURE = os.getenv("LLM_TEMPERATURE", "").strip()


def is_online() -> bool:
    """是否配置了真实模型。无 Key 时整个系统跑离线演示模式。"""
    return bool(API_KEY)


def _get_client():
    # 延迟导入，保证离线模式下没装 openai 也能跑
    from openai import OpenAI

    return OpenAI(api_key=API_KEY, base_url=BASE_URL, timeout=TIMEOUT, max_retries=0)


def chat(
    messages: list[dict[str, Any]],
    tools: list[dict[str, Any]] | None = None,
    tool_choice: str = "auto",
) -> Any:
    """
    带重试的对话调用，返回完整的 response 对象。
    超时或异常时重试 MAX_RETRIES 次，仍失败则抛出异常（由调用方决定降级策略）。
    """
    if not is_online():
        raise RuntimeError("OFFLINE_MODE")

    client = _get_client()
    kwargs: dict[str, Any] = {"model": MODEL, "messages": messages}
    if TEMPERATURE:
        kwargs["temperature"] = float(TEMPERATURE)
    if tools:
        kwargs["tools"] = tools
        kwargs["tool_choice"] = tool_choice

    last_err: Exception | None = None
    for attempt in range(1, MAX_RETRIES + 2):
        try:
            return client.chat.completions.create(**kwargs)
        except Exception as exc:  # 统一兜住超时/限流/网络错误
            last_err = exc
            if attempt <= MAX_RETRIES:
                print(f"  [容错] 模型调用第 {attempt} 次失败({type(exc).__name__})，重试中…")
                time.sleep(0.5 * attempt)
    raise last_err  # type: ignore[misc]


def chat_json(system: str, user: str) -> dict[str, Any]:
    """让模型输出严格 JSON，并解析为 dict。供各 Skill 内部使用。"""
    resp = chat(
        messages=[
            {"role": "system", "content": system + " 只输出 JSON，不要任何解释文字和 markdown 代码块。"},
            {"role": "user", "content": user},
        ]
    )
    content = resp.choices[0].message.content or "{}"
    # 去掉可能的代码块包裹
    content = content.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(content)
