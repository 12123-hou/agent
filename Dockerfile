# 客服业务分析 Agent —— HTTP 服务镜像
# 构建：docker build -t cs-agent-api .
# 运行：docker run -d -p 8000:8000 -e LLM_API_KEY=sk-xxx cs-agent-api

FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# 先装依赖（利用 Docker 层缓存：代码改动不会触发重装）
COPY requirements.txt requirements-api.txt ./
RUN pip install -r requirements-api.txt

# 再拷代码（业务逻辑保持原样，只多一个 api.py 外壳和 web/ 前端页）
COPY main.py skills.py llm.py api.py ./
COPY web ./web
COPY data ./data

# 非 root 运行
RUN useradd --create-home --uid 1000 appuser && chown -R appuser /app
USER appuser

EXPOSE 8000

# 健康检查：不依赖 curl，直接用 Python 探测 /health
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health', timeout=3)" || exit 1

# 单 worker：并发靠 api.py 里的信号量 + 线程池控制，多 worker 会让并发数翻倍
# 端口优先用平台注入的 $PORT（Render 等 PaaS 会指定），本地/直接 docker run 时回落到 8000
CMD ["sh", "-c", "exec uvicorn api:app --host 0.0.0.0 --port ${PORT:-8000} --workers 1"]
