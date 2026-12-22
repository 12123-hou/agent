# 客服业务分析 Agent

一个零框架、纯 Python 手写的业务分析 Agent：接收零散的客服对话，自动抽取信息、识别风险、检测 SLA，输出**结构化分析报告 + 待办清单**。附带 FastAPI 接口、网页前端和 Render 一键部署配置。

> 用途：AI 应用工程师面试 Demo，所有能力均可运行验证。

---

## 目录

1. [项目简介](#1-项目简介)
2. [快速开始](#2-快速开始)
3. [目录结构](#3-目录结构)
4. [HTTP 服务与前端](#4-http-服务与前端)
5. [部署步骤](#5-部署步骤)
6. [环境变量一览](#6-环境变量一览)
7. [注意事项](#7-注意事项)
8. [设计说明](#8-设计说明)
9. [更多文档](#9-更多文档)

---

## 1. 项目简介

| 能力 | 实现 |
|---|---|
| 零散资料 → 结构化报告 + 待办 | `main.py` 主循环，输出 Markdown 报告 |
| ≥2 个独立 Skill 工具 | 3 个：信息抽取 `extract_info`、风险识别 `risk_detect`、SLA 检测 `sla_check` |
| 自主规划调用顺序 | 在线走 LLM function calling，离线走关键词规划器 |
| 基础容错 | 模型重试、Skill 失败降级规则、未知工具兜底，共三层 |
| 可演示环境 | 命令行 + HTTP 接口 + 网页前端（粘贴对话即出报告） |

**无 API Key 也能跑**：自动进入离线模式，用规则兜底完成全链路，报告会标注数据来源。

## 2. 快速开始

```bash
# 1) 命令行版（离线即可运行，零依赖）
python main.py
python main.py --text "客户：等了 3 小时还没发货，我要退款！"
python react_version.py        # ReAct 逐步推理对照版

# 2) 网页版（本地服务 + 浏览器访问）
pip install -r requirements-api.txt
python api.py                  # 打开 http://127.0.0.1:8000
```

在线模式：复制 `.env.example` 为 `.env` 并填入 `LLM_API_KEY`（DeepSeek / 通义 / 智谱等 OpenAI 兼容端点均可）。

## 3. 目录结构

```
agent_demo/
├── main.py              # Agent 主循环 + 命令行入口 + 报告生成
├── skills.py            # 3 个 Skill 函数 + 注册表 + function calling schema
├── llm.py               # 模型封装：超时 / 重试 / JSON 解析 / 离线检测
├── react_version.py     # ReAct 对照版（Thought → Action → Observation）
├── langchain_version.py # LangChain 对照版（仅作对比，不用于部署）
├── api.py               # FastAPI 封装层（HTTP 服务，复用上面的业务逻辑）
├── web/index.html       # 前端单页（无外部依赖）
├── data/sample.txt      # 演示用客服对话
├── requirements.txt     # 命令行版依赖：openai + python-dotenv
├── requirements-api.txt # 服务版依赖：+ fastapi / uvicorn / python-multipart
├── Dockerfile           # 容器镜像
├── render.yaml          # Render Blueprint 部署配置
├── .dockerignore
├── .env.example         # 环境变量模板
└── README.md
```

## 4. HTTP 服务与前端

| 接口 | 说明 |
|---|---|
| `GET /` | 前端单页：粘贴 / 上传对话，直接看报告 |
| `GET /health` | 健康检查，返回模式与并发上限 |
| `POST /api/analyze` | 请求体 `{"text": "客服对话原文"}` |
| `POST /api/analyze/file` | 上传 `.txt/.md/.log`（字段名 `file`） |
| `GET /docs` | Swagger 交互文档 |

响应示例：

```json
{
  "report": "# 客服工单分析报告 ...",
  "mode": "online",
  "degraded": false,
  "elapsed_ms": 3200
}
```

```bash
curl -X POST http://127.0.0.1:8000/api/analyze \
  -H "Content-Type: application/json" \
  -d '{"text": "客户：耳机三天就坏了，我要投诉！订单号 202606120087，花了 899 元，等了 24 小时没人理"}'
```

## 5. 部署步骤

### 5.1 本地 Docker

```bash
docker build -t cs-agent-api .
docker run -d -p 8000:8000 -e LLM_API_KEY=sk-xxx cs-agent-api
# 打开 http://127.0.0.1:8000；不传 LLM_API_KEY 则走离线规则模式
```

### 5.2 部署到 Render（推荐，Blueprint 一键）

仓库里已有 `render.yaml`，Render 会自动建好 Docker Web Service。

1. 把 `agent_demo/` 推到 GitHub / GitLab（**确认没有提交 `.env`**）
2. Render 控制台 → **New → Blueprint** → 选择仓库
3. 按弹窗填写环境变量：`LLM_API_KEY`（模型 Key，必填）、`SERVICE_API_KEY`（留空 = 公开访问）
4. 等构建、健康检查通过，得到 `https://<服务名>.onrender.com/`，直接发给面试官

`render.yaml` 关键配置：`runtime: docker`、`plan: free`、`region: singapore`、`healthCheckPath: /health`、`autoDeploy: true`。

### 5.3 手动在 Render 建服务（不用 Blueprint 时）

| 配置项 | 填写值 |
|---|---|
| Service Type | Web Service |
| Runtime | Docker |
| Root Directory | `agent_demo`（若仓库根目录就是它则留空） |
| Dockerfile Path | `./Dockerfile` |
| Health Check Path | `/health` |
| Region / Instance | Singapore / Free |
| Env Vars | `LLM_API_KEY=sk-xxx`，其余见下方 |

### 5.4 其他平台

任何支持 Docker 的平台（Railway、Fly.io、阿里云 / 腾讯云服务器）都能直接运行：镜像监听 `${PORT:-8000}`，平台注入 `PORT` 即可；没有注入则默认 8000。

## 6. 环境变量一览

| 变量 | 默认值 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 空 | 模型 Key；为空则离线规则模式 |
| `LLM_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI 兼容端点 |
| `LLM_MODEL` | `deepseek-chat` | 模型名 |
| `LLM_TIMEOUT` | `20` | 单次模型调用超时（秒） |
| `LLM_MAX_RETRIES` | `2` | 模型调用失败重试次数 |
| `SERVICE_API_KEY` | 空 | 设置后接口需带 `X-API-Key` 头（页面「高级」里填） |
| `MAX_CONCURRENCY` | `4` | 同时执行分析的最大请求数（Render 免费实例建议 2） |
| `REQUEST_TIMEOUT` | `120` | 单次分析总超时（秒），超时返回 504 |
| `MAX_TEXT_CHARS` | `20000` | 输入文本字符上限，超出返回 422 |
| `MAX_FILE_BYTES` | `1048576` | 上传文件字节上限，超出返回 413 |

## 7. 注意事项

**密钥与安全**
- `.env` 不要推到 Git 仓库、不要打进镜像（`.dockerignore` 已排除）；密钥在平台控制台的环境变量里填写
- Key 一旦泄露立即去模型控制台吊销轮换
- `SERVICE_API_KEY` 留空时页面和接口对所有人开放，只适合演示；正式使用请设置

**离线模式与降级**
- 没配 `LLM_API_KEY`、或模型调用连续失败时，系统自动降级到规则实现，**不会报错中断**，但结果质量会下降
- 响应里的 `degraded: true`（页面上的黄色提示条）表示“结果含规则兜底”，生产场景应据此决定是否人工复核
- 演示时如果想展示“在线模型分析”，记得在部署平台填入有效的 Key，页面顶部状态会变为「在线 · 模型驱动」

**Render 平台特性**
- 免费套餐闲置约 15 分钟休眠，**首次打开冷启动需 30~60 秒**，属正常现象，别误以为挂了
- 免费实例 CPU / 内存有限，`MAX_CONCURRENCY` 建议 2
- 服务监听平台注入的 `$PORT`（Dockerfile 已写 `${PORT:-8000}`），不要改成写死端口
- 容器只跑 1 个 worker：并发由应用内信号量控制，多 worker 会让并发上限翻倍
- 容器无状态、不持久化报告；重启 / 重新部署后历史数据不保留

**请求与模型**
- `REQUEST_TIMEOUT` 应大于 `LLM_TIMEOUT × (LLM_MAX_RETRIES + 1) × 最大步数`，否则模型还没重试完请求就先超时了；默认 120s 对 8 步分析略紧，长对话可适当调大或调小 `LLM_TIMEOUT`
- 输入有长度上限（默认 2 万字符），超长对话请先截断或分段
- 不要在 `main.py` 里写死任何密钥；部署入口用 `api.py`，**不要用 `langchain_version.py`**（依赖多、无离线模式）

**中国大陆访问**
- `*.onrender.com` 在部分地区访问不稳定，面试演示前先自己打开预热一次；也可改用国内服务器 `docker run`

## 8. 设计说明

| 题目要求 | 本项目实现 |
|---|---|
| 接收零散资料 → 抽取 / 识别风险 → 报告 + 待办 | `main.py` 主循环，输出 Markdown 报告 |
| ≥2 个独立 Skill | 信息抽取、情感风险识别、SLA 检测 3 个 |
| 自主规划调用顺序 | 在线 LLM function calling；离线关键词规划器，按资料特征择需调用 |
| 基础容错 | 模型重试、Skill 降级规则、未知工具兜底 |
| 禁止纯提示词 / 拖拽平台 | 纯 Python 手写循环、注册表与调度 |

三个 Skill：`extract_info`（所有工单第一步）、`risk_detect`（出现投诉 / 曝光 / 退款等信号）、`sla_check`（出现等待时长 / 催促 / 承诺时限）。每个 Skill 优先调 LLM，失败或超时自动降级到规则实现。

为什么不用 LangChain：手写循环让每一步（规划 → 调用 → 回填 → 再规划）都可见、可控、能讲透；详见 `LangChain对照说明.md`。

## 9. 更多文档

- `代码详解.md` —— 三个源文件逐行讲解 + 面试高频考点
- `执行流程走读.md` —— 跟着程序运行顺序一步步走读
- `面试讲解稿.md` —— 架构 → 亮点 → 现场演示的逐字稿
- `简历项目介绍.md` —— 简历用多版本描述 + 诚实边界
- `ReAct对照说明.md` / `LangChain对照说明.md` —— 两种对照实现
- `代码讲解播放器.html` —— 交互式讲解页（逐行高亮 + 语音朗读）
