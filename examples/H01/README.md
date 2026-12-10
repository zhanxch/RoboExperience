# H01 专家演示示例

本目录提供两条完整的 H01 抱箱演示，用于生成初始经验库。轨迹频率为 50 Hz，包含从初始状态到任务结束的记录。

| 示例 | 来源 episode | 轨迹帧数 | 采样图像数 |
|---|---:|---:|---:|
| `expert-01` | 5 | 522 | 22 |
| `expert-02` | 15 | 632 | 27 |

数据来自 [HumanoidDojo 专家数据集](https://huggingface.co/datasets/HumanoidLab/HumanoidDojo) 的 `Apartment/H01`。具体来源和处理说明保存在各示例的 `source.json` 中。

## 文件内容

每条演示包含完整 `trajectory.parquet`、压缩的场景状态、元数据、来源说明、采样图像以及可供经验构建器读取的 `demo.json`。

采样图像由记录状态经 Isaac RTX 实时渲染生成。来源记录标注任务成功；该标签仅说明演示的来源结果，不能替代目标评测环境中的成功判定。相机与状态的对应关系、采样范围保留在清单中。

## 构建经验库

配置模型 API 后，在项目根目录执行：

```bash
roboexperience-dojo build-experts \
  --manifest examples/H01/expert-01/demo.json examples/H01/expert-02/demo.json \
  --output /absolute/workspace/experience/H01
```

程序读取采样观测，生成阶段和 lessons，并保存 `bank.json` 与 `COMMITTED.json`。输出目录必须是新目录。

随后将任务配置中的 `experience_bank` 指向该 `bank.json`。模型检索专家经验后，依据当前观测生成动作；示例轨迹不作为动作重放程序。

安装与运行说明见 [项目 README](../../README.md)，清单格式见 [经验接口](../../docs/EXPERIENCE.md)。分发这些示例时应保留来源说明，并遵守数据集许可。
