# 任务评分与结果说明

本项目使用 HumanoidDojo-Benchmark 的原生任务规则与物理观察器，覆盖 40 个任务、129 个评分阶段。任务对应关系见 [任务与命令](TASK_COMMANDS.md)。

## 阶段分

每个任务的阶段分值由 Benchmark 规定，总分为 100。阶段完成情况由物理观察器判断：

| 阶段情况 | 得分 |
|---|---|
| 确认完成 | 该阶段的完整分值 |
| 确认未完成 | 0 |
| 证据不足或无法判断 | `null` |

所有阶段均可判定时，过程分为各阶段得分之和。若存在未知阶段，完整过程分保留为空；已确认部分的得分单独记录。质量指标和重抓事件不扣分。

有效失败可保留已经完成阶段的分数。正式得分还要求回合有效并完成评价流程；系统异常和待复核记录不能直接填成 0。

## 成功判定

阶段分与任务成功分别记录。成功要求所有阶段完成，并满足原生终态和约束条件。即使过程分达到 100，也不能跳过最终状态检查。

模型的文字判断、动作意图或计划完成声明不作为成功依据。

## 评分调用流程

1. 配置中的公开任务编号转换为 Benchmark 的运行源编号。
2. 加载对应环境和初始状态，以同一任务键创建物理观察器与评分器。
3. 每个物理步采集证据，并按评分采样频率更新阶段状态。
4. 达到结束条件或执行预算后，完成原生评分流程。
5. 保存任务结果、阶段得分、结束原因和相关证据。

I01–I03 使用 Benchmark 的工业零件专用观察器。评分接入代码位于 [`stage_runtime.py`](../../src/roboexperience_dojo/stage_runtime.py)，原生评分实现位于 [`vendor/phase_completion`](../../src/roboexperience_dojo/vendor/phase_completion)。

## 结果状态

| 状态 | 含义 |
|---|---|
| `PASS` | 原生判定成功 |
| `FAIL` | 有效执行结束，但任务未成功 |
| `BUDGET_EXHAUSTED` | 达到模型请求或仿真执行预算 |
| `ERROR` | 环境、模型接口或记录流程异常，无法作为正常任务结果 |
| `REVIEW` | 需要补充证据或人工复核 |
| `INTERRUPTED` | 执行被中断 |

## 查看结果

每轮查看 `result.json` 中的 `native_success` 和 `native_score.official_score`。详细阶段记录位于 `native_score.phases`，批次摘要保存在 `results.json`。

```bash
python -m json.tool /absolute/runs/H01/batch-001/results.json
python -m json.tool /absolute/runs/H01/batch-001/round-01/result.json
```

汇总时同时说明计划轮数、已完成轮数、成功数、预算耗尽数及异常数。保留缺失分数为空，并注明平均分使用的有效样本数。
