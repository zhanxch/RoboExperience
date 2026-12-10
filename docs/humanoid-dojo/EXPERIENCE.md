# 专家经验接口

`import-lerobot` 是一种输入转换方式，经验构建器本身只依赖下面的清单。路径可相对于清单目录；文件检查字段由导入器自动生成。自定义清单也需根据实际文件生成这些字段。每条演示必须从第 0 帧覆盖到 `frame_count - 1`，至少提供 3 个样本，建议默认 40 个；不要把一个转移动作当成完整任务。

```json
{
  "schema": "roboexperience-dojo.demo.v1",
  "task": "H02",
  "instruction": "把桌上的碗放进厨房水池",
  "frame_count": 5,
  "frequency_hz": 50,
  "verification_label": "source-reported-success; not native reverified",
  "source_outcome": {"success": true},
  "sources": [{"path": "episode.parquet", "sha256": "<由文件计算>"}],
  "frames": [
    {"frame": 0, "time_s": 0.00, "image": "0.png", "image_sha256": "<由图片计算>"},
    {"frame": 2, "time_s": 0.04, "image": "2.png", "image_sha256": "<由图片计算>"},
    {"frame": 4, "time_s": 0.08, "image": "4.png", "image_sha256": "<由图片计算>"}
  ]
}
```

上例只展示字段结构，不是一条可用专家演示。`task` 必须是公开编号，核对 Benchmark `task-numbering.json` 后填写；来源内部编号应在自己的来源清单中保留。

`source_outcome.success` 可以是 `true` 或 `null`。明确失败 `false` 会拒绝；`null` 不能自动升级为成功；当前构建入口要求已有明确来源成功标签，否则先完成独立审核。无论来源如何标注，构建器均保存 `current_benchmark_validated: false`，演示来源标签不代替目标环境的实际评分。

构建流程由三个提示词实现，原文位于 `src/roboexperience_dojo/legacy/expert_stages_prompts.py` 的 `OBSERVE`、`PHASES`、`LESSONS`。第一步按时间窗口描述可见变化并引用供给帧；第二步生成覆盖首尾且无间隙的 2–8 个阶段；第三步为各阶段生成 1–3 条 lessons。每条含：

- `kind`：`observed_fact`、`recommendation` 或 `hypothesis`。
- `statement`：观察结论或建议。
- `applies_when`：适用的可观察情境。
- `check_next_time`：再次使用时要验证的反馈。
- `evidence_frames`：该阶段起点或终点证据帧。

输出结构、连续性、引用范围均校验。`COMMITTED.json` 只有两条演示全部完成构建后才产生；部分失败目录保留诊断，不能被当成完整经验库读取或静默覆盖。重新构建使用新目录。

经验库只复制用于提取/检索的采样图片、阶段描述和来源记录，不复制完整视频、Parquet 或动作序列。加载时使用 RoboExperience 的 `make_graph`，产生阶段节点及 cue/action/feedback 子节点；lessons 作为带来源的历史反馈返回，不作为强制动作。`next` 边表示历史时间顺序，不是强制任务程序。

检索为上游的词汇/条件匹配方法；这里没有训练新权重或增加向量嵌入服务。没有把不兼容的专家状态/动作拿来做 command36 距离排序。读取的阶段带前后图片和验证标签，模型随后重新观察并生成新动作。

专家构建调用也需要 API 预算：每个离线阶段使用 600 秒期限、最多 250 次传输尝试；专家提取使用流式响应和 5,000 输出 token 上限，执行后的 lessons 使用 8,000 上限。这是离线反思预算，与正式一轮 250 次决策请求分别记录。已完成阶段可从解析结果恢复，失败尝试不覆盖；日志去掉重复图像 base64，token 用量单独记录。

多轮入口在原生结果完整保存并通过动作来源核对后，以记录的计划边界切分执行经历，调用 `legacy/lessons_prompts.py` 中的提示词。引用校验通过后生成新 `bank-*.json` 及 `.committed.json`，下一轮才能看到这次经历；错误、记录未完整保存和执行不确定的轮次不进入可检索库。成功和失败均按轮更新，不等待整批结束。
