"""
api.py —— FastAPI 封装层：把命令行 Agent 变成 HTTP 服务

只做"外壳"，业务逻辑一行不碰（main.py / skills.py / llm.py 保持原样）：
  GET  /                  前端页面（web/index.html，提交对话看报告）
  GET  /api/info          服务说明
  GET  /health            健康检查（部署平台探活用）
  POST /api/analyze       JSON {"text": "..."} -> 分析报告
  POST /api/analyze/file  上传 .txt/.md 文本文件 -> 分析报告

可选环境变量（都有默认值，不配也能跑）：
  SERVICE_API_KEY   设置后要求请求头 X-API-Key 匹配，否则 401（不设则免鉴权）
  MAX_CONCURRENCY   同时执行分析的最大请求数，默认 4
  REQUEST_TIMEOUT   单次分析超时秒数，默认 120
  MAX_TEXT_CHARS    输入文本最大字符数，默认 20000
  MAX_FILE_BYTES    上传文件最大字节数，默认 1MB

本地启动：python api.py        或   uvicorn api:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import os
import time
from pathlib import Path

from fastapi import Depends, FastAPI, File, Header, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

from llm import is_online
from main import run_agent

# ---------------------------------------------------------------------------
# 配置（全部从环境变量读，带默认值）
# ---------------------------------------------------------------------------
SERVICE_API_KEY = os.getenv("SERVICE_API_KEY", "").strip()
MAX_CONCURRENCY = int(os.getenv("MAX_CONCURRENCY", "4"))
REQUEST_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT", "120"))
MAX_TEXT_CHARS = int(os.getenv("MAX_TEXT_CHARS", "20000"))
MAX_FILE_BYTES = int(os.getenv("MAX_FILE_BYTES", str(1024 * 1024)))
WEB_INDEX = Path(__file__).parent / "web" / "index.html"  # 前端单页

# 并发闸门：超过 MAX_CONCURRENCY 的请求排队等待，避免把模型接口打爆
_semaphore = asyncio.Semaphore(MAX_CONCURRENCY)

app = FastAPI(
    title="客服业务分析 Agent API",
    version="1.0.0",
    description="零散客服对话 -> 自主调用工具分析 -> 结构化报告 + 待办清单",
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # 演示用；生产按实际前端域名收紧
    allow_methods=["*"],
    allow_headers=["*"],
)


# ---------------------------------------------------------------------------
# 鉴权（可选）：只有配了 SERVICE_API_KEY 才校验
# ---------------------------------------------------------------------------
def require_key(x_api_key: str | None = Header(default=None)) -> None:
    if SERVICE_API_KEY and x_api_key != SERVICE_API_KEY:
        raise HTTPException(status_code=401, detail="缺少或错误的 X-API-Key")


# ---------------------------------------------------------------------------
# 请求 / 响应模型
# ---------------------------------------------------------------------------
class AnalyzeRequest(BaseModel):
    text: str = Field(
        ...,
        min_length=1,
        max_length=MAX_TEXT_CHARS,
        description="客服对话原文",
    )

    @field_validator("text")
    @classmethod
    def _not_blank(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("text 不能为空或只有空白字符")
        return v


class AnalyzeResponse(BaseModel):
    report: str        # Markdown 报告（含待办清单）
    mode: str          # online = LLM 驱动；offline = 关键词离线模式
    degraded: bool     # True 表示结果含规则兜底成分，建议人工复核
    elapsed_ms: int    # 端到端耗时（毫秒）


# ---------------------------------------------------------------------------
# 核心：跑一次分析（并发控制 + 超时 + 统一出参）
# ---------------------------------------------------------------------------
async def analyze(text: str) -> AnalyzeResponse:
    async with _semaphore:
        started = time.perf_counter()
        try:
            # run_agent 是同步阻塞函数，丢到线程池里跑，不卡事件循环
            report = await asyncio.wait_for(
                asyncio.to_thread(run_agent, text, False),
                timeout=REQUEST_TIMEOUT,
            )
        except asyncio.TimeoutError:
            raise HTTPException(
                status_code=504,
                detail=f"分析超时（>{REQUEST_TIMEOUT:g}s），请缩短输入或稍后重试",
            )
        elapsed_ms = int((time.perf_counter() - started) * 1000)

    return AnalyzeResponse(
        report=report,
        mode="online" if is_online() else "offline",
        degraded="规则兜底" in report,  # 报告尾部的数据来源标注
        elapsed_ms=elapsed_ms,
    )


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def index():
    """首页：直接返回前端单页（web/index.html）。"""
    if WEB_INDEX.exists():
        return FileResponse(WEB_INDEX)
    return api_info()


@app.get("/api/info")
def api_info() -> dict:
    return {
        "service": "客服业务分析 Agent API",
        "endpoints": {
            "GET /": "前端页面",
            "GET /health": "健康检查",
            "POST /api/analyze": 'JSON {"text": "客服对话原文"}',
            "POST /api/analyze/file": "上传 .txt/.md 文件（字段名 file）",
            "GET /docs": "自动生成的接口文档",
        },
    }


@app.get("/health")
def health() -> dict:
    return {
        "status": "ok",
        "mode": "online" if is_online() else "offline",
        "max_concurrency": MAX_CONCURRENCY,
        "max_text_chars": MAX_TEXT_CHARS,
    }


@app.post("/api/analyze", response_model=AnalyzeResponse, dependencies=[Depends(require_key)])
async def analyze_text(req: AnalyzeRequest) -> AnalyzeResponse:
    return await analyze(req.text)


@app.post("/api/analyze/file", response_model=AnalyzeResponse, dependencies=[Depends(require_key)])
async def analyze_file(file: UploadFile = File(...)) -> AnalyzeResponse:
    name = (file.filename or "").lower()
    if not name.endswith((".txt", ".md", ".log")):
        raise HTTPException(status_code=400, detail="仅支持 .txt / .md / .log 文本文件")

    raw = await file.read(MAX_FILE_BYTES + 1)
    if len(raw) > MAX_FILE_BYTES:
        raise HTTPException(status_code=413, detail=f"文件超过 {MAX_FILE_BYTES} 字节上限")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status_code=400, detail="文件不是 UTF-8 编码，请转码后重试")

    text = text.strip()
    if not text:
        raise HTTPException(status_code=422, detail="文件内容为空")
    if len(text) > MAX_TEXT_CHARS:
        raise HTTPException(status_code=413, detail=f"文本超过 {MAX_TEXT_CHARS} 字符上限")
    return await analyze(text)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("api:app", host="0.0.0.0", port=8000)
