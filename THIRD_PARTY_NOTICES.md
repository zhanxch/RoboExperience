# 第三方依赖与许可声明

## HumanoidDojo-Benchmark

环境状态恢复代码和视觉接入使用 [HumanoidDojo-Benchmark](https://github.com/HumanoidDojo/HumanoidDojo-Benchmark) 的环境与相机接口。包内 `vendor/phase_completion/` 包含其阶段评分代码及规则，仅调整模块导入路径。相关来源记录随代码保存。

以下许可声明适用于这些代码：

```text
MIT License

Copyright (c) 2026 HumanoidDojo

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## RoboExperience

本分支保留 [RoboExperience](https://github.com/zhanxch/RoboExperience) 原有源码及历史。经验图与检索器位于同一项目的 `src/roborag`；新增适配层直接导入这些模块。原有代码及来源声明随项目保留。

## GR00T WholeBodyControl

[GR00T WholeBodyControl](https://github.com/NVlabs/GR00T-WholeBodyControl) 的代码和模型权重遵循其各自许可。

`legacy/interpolation.py` 基于 GR00T 的 `InterpolationPolicy` 和 `PoseTrajectoryInterpolator`，保留 Apache-2.0 许可。完整声明见 [LICENSES/GR00T-WBC.txt](LICENSES/GR00T-WBC.txt)。本代码仓库不分发 ONNX 权重或 NVIDIA 运行时。

## 场景与专家数据

HumanoidDojo 场景、材质、模型、专家轨迹以及 Isaac Sim 由各自来源提供。项目中的 H01 示例保留来源说明；使用或分发示例时应遵循数据集许可。大型场景资产和 Isaac Sim 不包含在本代码仓库中。

## 接口实现

`legacy/` 提供模型工具、运动学、GR00T 接入和经验更新实现。相关代码来源与适配信息保存在同目录的 `source-manifest.json` 中。
