# 客服业务分析 Agent

零框架、纯 Python 手写的业务分析 Agent：把零散客服对话变成**结构化分析报告 + 待办清单**。
AI 应用工程师面试 Demo，可本地运行、可网页演示、可公网访问。

> 公网演示：腾讯云轻量应用服务器 `http://<公网IP>:8000`（部署完成后替换成真实地址），或本地 `http://127.0.0.1:8000`

## 核心能力

| 能力 | 实现 |
|---|---|
| 3 个独立 Skill | `extract_info` 信息抽取 · `risk_detect` 风险识别 · `sla_check` SLA 检测 |
| 自主规划 | 在线由 LLM function calling 决定调哪些工具、什么顺序；无 Key 自动切离线规则模式 |
| 五层容错 | 模型重试 → 规划层切离线 → 参数坏 JSON 降级 → Skill 降级规则 → 调度兜底与 MAX_STEPS |
| 降级可观测 | 所有降级打 `_degraded`，贯穿报告尾注、API `degraded` 字段、前端黄条提示 |
| 双入口 | 命令行 `main.py` / 网页 `api.py + web/index.html` |

## 快速运行

```bash
# 1) 安装依赖（仅在线 / 网页模式需要，离线演示零依赖）
pip install -r requirements-api.txt

# 2) 配置模型 Key（可选；不配也能跑离线规则模式）
#    把 .env.example 复制为 .env，填入 LLM_API_KEY

# 3) 命令行跑一次
python main.py

# 4) 网页版：浏览器打开 http://127.0.0.1:8000
python api.py
```

常用命令：

```bash
python main.py --text "客户：等了 3 小时还没发货，我要退款！"
python main.py --no-save
python react_version.py     # ReAct 逐步推理对照版
```

## 目录结构

```
agent_demo/
├── main.py / skills.py / llm.py   # 核心：主循环、三 Skill、模型封装
├── api.py / web/index.html        # HTTP 服务与前端单页
├── react_version.py               # ReAct 对照版
├── data/sample.txt                # 演示工单
├── Dockerfile / render.yaml       # 容器与 Render 部署配置
├── requirements*.txt / .env.example
├── eval/                          # 50 条评测集、阅卷脚本与迭代记录
└── demo_辅助/                      # 讲解文档、面试稿、简历介绍、LangChain 对照
```

## 部署

**腾讯云轻量应用服务器（推荐，无域名/免备案，直接 IP 访问）**

1. 控制台 → **轻量应用服务器 → 新建**：镜像选 `Docker CE`，地域就近，最低档（2核2G）即可
2. 服务器详情 → **防火墙 → 添加规则**：`TCP:8000`，来源 `0.0.0.0/0`（演示用；正式可收紧）
3. SSH 登录服务器。国内拉 Docker Hub 慢的话，先配置腾讯云内网镜像加速：

```bash
sudo tee /etc/docker/daemon.json <<'EOF'
{"registry-mirrors": ["https://mirror.ccs.tencentyun.com"]}
EOF
sudo systemctl restart docker
```

然后执行：

```bash
git clone https://github.com/12123-hou/agent.git
cd agent
docker build -t cs-agent-api .

docker run -d --name cs-agent --restart unless-stopped -p 8000:8000 \
  -e LLM_API_KEY=你的DeepSeek-Key \
  -e LLM_BASE_URL=https://api.deepseek.com/v1 \
  -e LLM_MODEL=deepseek-chat \
  cs-agent-api
```

> GitHub 拉取不稳定时，可把项目目录打包（排除 `.env`、`.git`）用 `scp` 上传到服务器再 `docker build`。

4. 验证：`curl http://<公网IP>:8000/health` 应返回 `"mode": "online"`；浏览器打开 `http://<公网IP>:8000` 即网页版，`/docs` 为接口文档。
5. 演示结束不用了记得在控制台**关停/销毁**，避免持续计费；如需长期对外，可加 `-e SERVICE_API_KEY=自定义密钥` 并绑定域名（域名需备案）。

**Render Blueprint（备选）**

1. Render 控制台 → **New + → Blueprint** → 选择本仓库（自动读取 `render.yaml`，`plan: free`）
2. 填 `LLM_API_KEY`（DeepSeek 等 OpenAI 兼容端点），`SERVICE_API_KEY` 留空即免密公开
3. **Apply**，构建通过后打开分配的 `https://<服务名>.onrender.com`，免费版闲置会休眠，先点一次预热再发给面试官

**本地 Docker**

```bash
docker build -t cs-agent-api .
docker run -d -p 8000:8000 -e LLM_API_KEY=sk-xxx cs-agent-api
# 镜像监听 ${PORT:-8000}，任何支持 Docker 的平台都能直接跑
```

**临时公网演示（免注册，面试现场救急）**

不注册任何云平台时，可用 Windows 自带 OpenSSH 开一条 60 分钟临时隧道，无需账号：

```powershell
# 终端 1：启动本地网页服务
python api.py

# 终端 2：开临时隧道，输出 https://xxxx.run.pinggy-free.link
ssh -tt -o StrictHostKeyChecking=no -o ServerAliveInterval=30 -p 443 -R0:localhost:8000 a.pinggy.io
```

免费版域名随机、60 分钟后过期、关闭终端即失效，适合当场演示，不适合写进简历长期链接。若 `cloudflared tunnel --url http://localhost:8000` 返回 429（出口 IP 被限流），直接用本方式即可。

## 环境变量

| 变量 | 默认值 | 说明 |
|---|---|---|
| `LLM_API_KEY` | 空 | 模型 Key；为空则离线规则模式 |
| `LLM_BASE_URL` | `https://api.deepseek.com/v1` | OpenAI 兼容端点 |
| `LLM_MODEL` | `deepseek-chat` | 模型名 |
| `LLM_TIMEOUT` / `LLM_MAX_RETRIES` | `20` / `2` | 单次超时（秒）/ 重试次数 |
| `LLM_TEMPERATURE` | 空 | 可选；设为 `0` 固定采样温度（评测脚本自动设置，保证结果可复现） |
| `SERVICE_API_KEY` | 空 | 设置后接口需带 `X-API-Key` 头；留空 = 免鉴权 |
| `MAX_CONCURRENCY` / `REQUEST_TIMEOUT` | `4` / `120` | 并发上限 / 单次分析总超时（秒） |
| `MAX_TEXT_CHARS` / `MAX_FILE_BYTES` | `20000` / `1048576` | 输入字符上限 / 上传文件字节上限 |

## 注意事项

- **密钥**：`.env` 不进 Git、不进镜像（`.gitignore` 与 `.dockerignore` 已排除）；密钥只在运行平台控制台填写
- **冷启动**：Render 免费版闲置 15 分钟后休眠，首次访问需 30–60 秒唤醒，属正常现象
- **降级提示**：报告尾注「部分规则兜底」或接口 `degraded: true`，表示结果含规则兜底成分，建议人工复核
- **演示入口**：用 `api.py` 或 `main.py`；不要运行 `demo_辅助/langchain_version.py`（仅作对照，依赖多且无离线模式）

## 评测与迭代

`eval/` 内含 50 条人工标注客服工单（`cases.json`）与零依赖阅卷脚本（`evaluate.py`），量化准确率与降级率：

```bash
python eval/evaluate.py                  # 在线跑 50 条，输出 eval/result.md
python eval/evaluate.py --offline        # 离线规则基线
```

| 版本 | 用例级准确率 | 字段级准确率 | 升级风险准确率 | 物流催促类 |
|---|---:|---:|---:|---:|
| v1 基线 | 72.0% | 93.3% | 84.0% | 10.0% |
| v2 收紧 `risk_detect` Prompt | 82.0% | 96.0% | 98.0% | 70.0% |
| v3 补「我要投诉」信号 | **84.0%** | **96.7%** | **100.0%** | **70.0%** |

改动与前后对比见 `eval/README.md`、`eval/result_baseline.md`、`eval/result.md`。

## 更多资料

讲解与面试材料统一放在 `demo_辅助/`：`代码详解.md`、`面试讲解稿.md`、`简历项目介绍.md`、`ReAct对照说明.md`、`langchain_version.py`。
