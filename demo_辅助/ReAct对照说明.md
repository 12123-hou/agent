# ReAct 对照版说明

`react_version.py` 是把手写版 `main.py` 的"一次性规划 while 循环"升级成真正 **ReAct 循环**的对照实现。工具层（`skills.py`）和报告层（`main.build_report`）**完全复用、一行未改**——升级的只是"怎么决策"这一层。

---

## 一、两种规划方式的本质区别（面试核心论点）

| 维度 | 手写版 `main.py`（一次性规划） | ReAct 版 `react_version.py`（逐步推理） |
|---|---|---|
| 决策次数 | **一次**：`plan_offline` 扫一遍原文，一次性排出全部工具 | **每轮一次**：每步只决定"下一个工具 or 收尾" |
| 决策依据 | 只看**原始文本的关键词** | 看**到目前为止所有 Observation**（含工具结果） |
| 工具顺序 | 一开始就定死 `[extract, risk, sla]` | 看到抽取结果→才决定查风险→看到风险→才决定查 SLA |
| 能否中途调整 | 不能，计划排好就顺序执行完 | 能，每轮根据新观察重新决策，甚至提前收尾 |
| 可观测性 | 只有"决定调用哪些工具"一行日志 | 完整 **Thought / Action / Observation 轨迹**，逐步可审计 |
| 错误纠正 | 工具失败降级，但计划不变 | 未知工具作为 Observation 反馈，**下一轮自我纠正** |

一句话：**手写版是"先制定完整计划再执行"，ReAct 是"走一步、看一步、再想下一步"**。

---

## 二、ReAct 循环怎么转（T → A → O）

每一轮严格三步，然后回到 Thought：

```
Thought（思考）  基于已有观察推理，引用具体证据 —— "观察到订单X和负面词，该查风险了"
    ↓
Action（行动）  只选一个工具，或输出 Finish 收尾
    ↓
Observation（观察）  执行工具，结果成为下一轮的新证据
    ↓
（回到 Thought，直到信息充分）
```

三个关键设计：

1. **离线推理器 `think_offline`**：不是扫关键词一次性拍板，而是先看"有没有观察过"——没有就抽取；抽取后引用订单号和负面词决定查风险；看到风险结论后再决定查 SLA。每一步的 Thought 里都带上了上一步 Observation 里的**具体证据**（订单号、命中词、等待时长）。
2. **在线模式走"文本 ReAct"**：明确要求模型输出 `Thought:` / `Action:` 两段式，解析 `Action` 执行工具，再把结果以 `Observation:` 回填给模型——这是 ReAct 论文里的经典范式，和手写版的 function calling 形成对照。
3. **轨迹全程留痕**：`trajectory` 记录每一步三元组，最后完整打印。这就是生产级 Agent 里 "Trace / 可观测性" 的最小原型。

---

## 三、真实运行轨迹（本机离线实跑，非杜撰）

恶劣工单（`data/sample.txt`）——逐步推进，每步引用上一步证据：

```
[Step 1]
  T: 只有原始工单，还没有结构化信息 → 先抽取
  A: extract_info
  O: {order_ids:["202606120087"], amounts:["899"], ...}
[Step 2]
  T: 观察到订单 202606120087 已确认；原文出现『投诉、曝光、骗』→ 查风险
  A: risk_detect
  O: {emotion_level:"高", escalation_risk:true, hit_keywords:[...]}
[Step 3]
  T: 观察到『等了、小时、分钟』，客户对时效不满 → 查 SLA
  A: sla_check
  O: {sla_overdue:true, wait_duration:"24小时", promise_break:true}
[Step 4]
  T: 已观察 3 项结果，信息充分 → 收尾
  A: Finish
```

普通咨询（`"想问下订单什么时候发货"`）——依据观察提前收敛，只做 1 步抽取：

```
[Step 1] A: extract_info
[Step 2] T: 已观察到 1 项结果，无负面/时效信号 → A: Finish
```

**对比手写版**：恶劣工单在手写版里是**第 1 步就一次性调用 3 个工具**（`[规划] 决定调用：extract_info, risk_detect, sla_check`），没有"看到结果再决定"的过程。

---

## 四、面试讲解话术（可直接说）

> "我这个作业的主线是一次性规划；为了展示我理解更高级的 Agent，我做了一个 ReAct 对照版。
> 区别是：主线是扫一遍原文、一次性排好所有工具顺序；ReAct 版每轮只做一个决策——先根据**上一步工具返回的观察**思考，再决定下一个动作，看到结果再继续。
> 比如恶劣工单，ReAct 是先抽取、看到订单号和投诉词后才决定查风险、看到风险结论后才决定查 SLA；而普通咨询抽取完发现没有风险信号，直接收尾，少做无用功。
> 而且它保留了完整的 Thought-Action-Observation 轨迹——这就是生产级 Agent 里 Trace 可观测性的雏形。
> 关键是：**我只改了编排层，工具和报告一行没动**，说明 ReAct 升级的是决策方式，不是业务本身。"

**如果被追问"那 LangChain 的 create_react_agent 和你这个有什么区别"**：
> "框架那个是把 ReAct 循环封装成黑盒，代码少但轨迹和决策不可控；我这个是手写 ReAct，每一步的 Thought、Action、Observation 都是我自己定义和打印的，能看到、能改、能纠错——面试场景下更能证明我懂底层。"

---

## 五、验证结果（实测）

```
py_compile react_version.py        → 语法通过
mypy react_version.py              → Success: no issues found
离线实跑（恶劣工单）                → 4 步收敛，逐步引用观察证据，报告正确
离线实跑（普通咨询）                → 2 步收敛，只调 extract_info，未做无用功
报告结果                           → 与手写版完全一致（订单/金额/情绪/SLA/待办全对）
```

## 六、运行方式

```bash
python react_version.py                        # 读 data/sample.txt，离线模式零配置
python react_version.py --text "客户：..."      # 直接传文本
python react_version.py --no-save              # 不保存报告（默认存到 data/report_react.md）
# 配好 .env 里的 LLM_API_KEY 后自动切到在线文本 ReAct 模式
```

## 七、代码量参考

| 文件 | 行数 | 说明 |
|---|---|---|
| `react_version.py` | 271 | 独立对照版（含完整文档字符串与轨迹打印） |
| `main.py` + `skills.py` + `llm.py` | 506 | 手写主线（一次性规划） |
| `langchain_version.py` | 181 | LangChain 框架版（黑盒 ReAct） |

ReAct 版行数比手写主线少，是因为它**复用了工具层和报告层**，只实现了编排层——不是功能少了，恰恰是为了突出"只升级决策层"这个论点。
