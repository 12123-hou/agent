# 评测报告

- 运行时间：2026-12-28 17:20
- 模式：在线模型 | temperature=0 | 用例数：50

## 一、总体指标

| 指标 | 数值 |
|---|---|
| 用例级准确率（6 项全对） | 42/50 = 84.0% |
| 字段级准确率 | 290/300 = 96.7% |
| 降级率 | 0/50 = 0.0% |
| 异常数 | 0 |
| 总耗时 / 平均 / P95 | 503.0s / 10.1s / 14.2s |

## 二、逐字段准确率

| 字段 | 正确数 | 准确率 |
|---|---:|---:|
| `order_ids` | 50/50 | 100.0% |
| `amounts` | 50/50 | 100.0% |
| `emotion_level` | 45/50 | 90.0% |
| `escalation_risk` | 50/50 | 100.0% |
| `sla_overdue` | 48/50 | 96.0% |
| `promise_break` | 47/50 | 94.0% |

## 三、分类准确率

| 分类 | 用例数 | 全对数 | 准确率 | 字段准确率 |
|---|---:|---:|---:|---:|
| 高危投诉 | 8 | 7 | 87.5% | 97.9% |
| 普通咨询 | 9 | 9 | 100.0% | 100.0% |
| 物流催促 | 10 | 7 | 70.0% | 93.3% |
| 退款退货 | 8 | 7 | 87.5% | 95.8% |
| 过度承诺 | 7 | 6 | 85.7% | 97.6% |
| 混合复杂 | 8 | 6 | 75.0% | 95.8% |

## 四、失败明细（8 条）

| ID | 分类 | 差异字段 | 期望 → 实际 |
|---|---|---|---|
| E001 | 高危投诉 | promise_break | `promise_break`: False → True |
| E015 | 物流催促 | promise_break | `promise_break`: False → True |
| E016 | 物流催促 | emotion_level, sla_overdue | `emotion_level`: 低 → 中；`sla_overdue`: False → True |
| E020 | 物流催促 | emotion_level | `emotion_level`: 低 → 中 |
| E023 | 退款退货 | emotion_level, promise_break | `emotion_level`: 中 → 低；`promise_break`: False → True |
| E029 | 过度承诺 | emotion_level | `emotion_level`: 低 → 中 |
| E045 | 混合复杂 | emotion_level | `emotion_level`: 低 → 中 |
| E048 | 混合复杂 | sla_overdue | `sla_overdue`: True → False |
