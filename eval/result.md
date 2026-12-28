# 评测报告

- 运行时间：2026-12-28 16:11
- 模式：在线模型 | temperature=0 | 用例数：50

## 一、总体指标

| 指标 | 数值 |
|---|---|
| 用例级准确率（6 项全对） | 36/50 = 72.0% |
| 字段级准确率 | 280/300 = 93.3% |
| 降级率 | 0/50 = 0.0% |
| 异常数 | 0 |
| 总耗时 / 平均 / P95 | 538.2s / 10.8s / 15.1s |

## 二、逐字段准确率

| 字段 | 正确数 | 准确率 |
|---|---:|---:|
| `order_ids` | 50/50 | 100.0% |
| `amounts` | 50/50 | 100.0% |
| `emotion_level` | 42/50 | 84.0% |
| `escalation_risk` | 42/50 | 84.0% |
| `sla_overdue` | 48/50 | 96.0% |
| `promise_break` | 48/50 | 96.0% |

## 三、分类准确率

| 分类 | 用例数 | 全对数 | 准确率 | 字段准确率 |
|---|---:|---:|---:|---:|
| 高危投诉 | 8 | 7 | 87.5% | 97.9% |
| 普通咨询 | 9 | 9 | 100.0% | 100.0% |
| 物流催促 | 10 | 1 | 10.0% | 76.7% |
| 退款退货 | 8 | 7 | 87.5% | 97.9% |
| 过度承诺 | 7 | 5 | 71.4% | 95.2% |
| 混合复杂 | 8 | 7 | 87.5% | 95.8% |

## 四、失败明细（14 条）

| ID | 分类 | 差异字段 | 期望 → 实际 |
|---|---|---|---|
| E001 | 高危投诉 | promise_break | `promise_break`: False → True |
| E012 | 物流催促 | emotion_level | `emotion_level`: 中 → 低 |
| E013 | 物流催促 | escalation_risk | `escalation_risk`: False → True |
| E014 | 物流催促 | emotion_level, escalation_risk | `emotion_level`: 中 → 高；`escalation_risk`: False → True |
| E015 | 物流催促 | escalation_risk | `escalation_risk`: False → True |
| E016 | 物流催促 | emotion_level, sla_overdue | `emotion_level`: 低 → 中；`sla_overdue`: False → True |
| E017 | 物流催促 | emotion_level | `emotion_level`: 中 → 低 |
| E018 | 物流催促 | escalation_risk, sla_overdue | `escalation_risk`: False → True；`sla_overdue`: True → False |
| E019 | 物流催促 | emotion_level, escalation_risk | `emotion_level`: 中 → 高；`escalation_risk`: False → True |
| E020 | 物流催促 | emotion_level, escalation_risk | `emotion_level`: 低 → 中；`escalation_risk`: False → True |
| E023 | 退款退货 | promise_break | `promise_break`: False → True |
| E029 | 过度承诺 | emotion_level | `emotion_level`: 低 → 中 |
| E033 | 过度承诺 | escalation_risk | `escalation_risk`: False → True |
| E047 | 混合复杂 | emotion_level, escalation_risk | `emotion_level`: 中 → 高；`escalation_risk`: False → True |
