# 安装与运行准备

本项目需要准备代码、场景资产、专家轨迹和控制器权重。本文中的 `/absolute/...` 是路径示例，请替换为实际安装位置。大型数据放在项目目录之外，供各轮评测共用。

## 1. 获取项目与代码依赖

在计划存放代码的工作目录中，克隆本项目的独立分支：

```bash
git clone --branch benchmark/humanoid-dojo --single-branch \
  https://github.com/zhanxch/RoboExperience.git RoboExperience-HumanoidDojo
cd RoboExperience-HumanoidDojo

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dataset,simulation]'
```

如果已经克隆本分支，直接进入项目目录执行安装步骤即可。以下命令中的路径需替换为实际位置。

经验图与检索核心已包含在本项目的 `src/roborag` 中，无需再次下载。另行获取 Benchmark 环境与评分代码：

```bash
git clone https://github.com/HumanoidDojo/HumanoidDojo-Benchmark.git /absolute/workspace/HumanoidDojo-Benchmark
```

本项目会检查依赖是否兼容。仍在本项目根目录执行下面的命令，自动读取项目配置并选择对应的依赖版本，无需手动填写版本号：

```bash
python3 - <<'PY'
import json
import subprocess
from pathlib import Path

config = json.loads(Path('src/roboexperience_dojo/compatibility.lock.json').read_text())
repositories = {
    'benchmark_commit': '/absolute/workspace/HumanoidDojo-Benchmark',
}
for key, directory in repositories.items():
    subprocess.run(['git', '-C', directory, 'checkout', config[key]], check=True)
PY
```

需授权的仓库使用具有访问权限的账号下载。

## 2. 下载四场景环境

环境数据下载地址：[HumanoidLab/HumanoidDojo-Scenes](https://huggingface.co/datasets/HumanoidLab/HumanoidDojo-Scenes)。选择 `full40-render-control` 资源包，对应文件为 `scenes/v1.0/full40-render-control-assets.tar.gz`。

使用 Benchmark 提供的工具下载、组装并检查资源：

```bash
cd /absolute/workspace/HumanoidDojo-Benchmark

python3 tools/scenes.py download --bundle full40-render-control \
  --output /absolute/downloads/scenes \
  --token-file /absolute/private/hf-token

python3 tools/assemble_scene_bundle.py --bundle full40-render-control \
  --archive /absolute/downloads/scenes/full40-render-control-assets.tar.gz \
  --output /absolute/workspace/full40-delivery

python3 tools/prepare_scene_bundle.py verify \
  --delivery /absolute/workspace/full40-delivery
```

`--token-file` 指向保存 Hugging Face 访问凭据的文件；资源允许匿名下载时可以省略。下载工具会自动检查文件是否完整。组装输出应使用新目录，并预留压缩包和解压文件所需空间。

物理模型与初始状态在组装目录的嵌套压缩包中，需要再解压一次：

```bash
mkdir -p /absolute/workspace/physics
tar --zstd -xf /absolute/workspace/full40-delivery/bundle/resources/full40.tar.zst \
  -C /absolute/workspace/physics
```

解压后配置两个路径：

| 配置项 | 示例路径 | 内容 |
|---|---|---|
| `benchmark_bundle` | `/absolute/workspace/full40-delivery/bundle` | 环境代码、Isaac 场景、相机映射和控制器资源 |
| `scenes` | `/absolute/workspace/physics/full40` | 各任务的 `task.json`、`model.mjb` 和初始状态文件 |

任务目录使用 Benchmark 的运行源编号。程序会根据配置中的公开任务编号自动选择目录，请保持解压后的目录名不变。

Isaac 场景位于 `bundle/figure_dojo/`，相机和物体映射位于 `bundle/runtime_assets/humanoidbench/isaac_assets/`。更换安装位置时，按 Benchmark 的场景安装说明更新 USD 的资源引用，确保场景能找到模型和材质文件。

## 3. 配置 GR00T WBC 和 Isaac Sim

安装 [Isaac Sim 5.1](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/index.html)，并确保其 Python 环境能够导入 MuJoCo 3.3.1、ONNX Runtime、NumPy、SciPy 和 Pillow。保留 Isaac 自带的依赖组合，策略端的 MCP 和模型 SDK 安装在独立 Python 环境中。

模型进程通过 `ISAAC_PYTHON` 启动仿真进程：

```bash
export ISAAC_PYTHON="/absolute/path/to/isaac/python"
```

MuJoCo 负责物理，Isaac 使用 RTX 实时模式生成相机图像。正式评测需要支持 RTX 的 NVIDIA GPU。

底层控制使用 [GR00T WholeBodyControl](https://github.com/NVlabs/GR00T-WholeBodyControl)。从 Benchmark 仓库的 `resources/controller-acquisition.json` 获取下载地址，将以下权重放入 `bundle/runtime_assets/humanoidbench/models/groot_wbc/`：

| 文件 | 用途 |
|---|---|
| `GR00T-WholeBodyControl-Balance.onnx` | 平衡控制 |
| `GR00T-WholeBodyControl-Walk.onnx` | 移动控制 |

所有任务均使用这套 GR00T 控制接口。下载和使用权重时遵守其来源许可。

## 4. 准备专家经验

专家数据下载地址：[HumanoidLab/HumanoidDojo](https://huggingface.co/datasets/HumanoidLab/HumanoidDojo)。每个任务选择两条从初始状态到任务结束的完整演示，下载轨迹、对应相机视频、元数据和来源成功记录。

推荐只下载需要的文件。以下路径应替换为数据集中实际选中的文件：

```bash
python -m pip install huggingface_hub

export DEMO_PARQUET='selected-task/data/chunk-000/episode_000000.parquet'
export DEMO_VIDEO='selected-task/videos/chunk-000/observation.images.cam_head/episode_000000.mp4'
export DEMO_METADATA='selected-task/meta/*'

hf download HumanoidLab/HumanoidDojo --repo-type dataset \
  --include "$DEMO_PARQUET" "$DEMO_VIDEO" "$DEMO_METADATA" \
  --local-dir /absolute/data/expert-inputs
```

为第二条演示选择不同的轨迹和视频。确认任务名称、编号以及画面与轨迹的时间对应关系后，使用 README 中的 `import-lerobot` 和 `build-experts` 命令构建经验库。

仅体验 H01 时，可以直接使用项目自带的两条演示：

```bash
roboexperience-dojo build-experts \
  --manifest examples/H01/expert-01/demo.json examples/H01/expert-02/demo.json \
  --output /absolute/workspace/experience/H01
```

经验构建需要配置模型 API，环境变量和完整流程见 [README](../README.md)。

## 5. 仅安装 H01 示例环境

如果只运行 H01，可以下载较小的 `xr1-h01-741-v1` 资源包，对应文件为 `scenes/v1.0/xr1-h01-741-v1-assets.tar.gz`。它提供公寓场景、H01 模型和初始状态槽位 01。

在 Benchmark 源码目录执行：

```bash
python3 tools/scenes.py download --bundle xr1-h01-741-v1 \
  --output /absolute/downloads/scenes \
  --token-file /absolute/private/hf-token

python3 tools/assemble_scene_bundle.py --bundle xr1-h01-741-v1 \
  --archive /absolute/downloads/scenes/xr1-h01-741-v1-assets.tar.gz \
  --output /absolute/workspace/assembled-h01
```

准备好两份 GR00T 权重后，在本项目根目录组装运行环境：

```bash
python scripts/prepare_h01_runtime.py \
  --benchmark-source /absolute/workspace/HumanoidDojo-Benchmark \
  --h01-assets /absolute/workspace/assembled-h01 \
  --groot-weights /absolute/workspace/groot-weights \
  --output /absolute/workspace/h01-runtime
```

脚本会检查资源并建立运行目录。大型资产通过共享链接使用，因此请保留原始资产目录。H01 配置中的相关字段设置为：

```json
{
  "task": "H01",
  "trial": 1,
  "benchmark_bundle": "/absolute/workspace/h01-runtime/bundle",
  "scenes": "/absolute/workspace/h01-runtime/bundle/assets/full40"
}
```

以上为需要修改的字段，完整配置从 `configs/h01.example.json` 复制。运行其他任务时，需要准备对应的完整场景资源。

## 6. 配置与首次运行

在本项目根目录创建本地配置：

```bash
cp configs/h01.example.json configs/h01.local.json
```

填写场景和经验库路径。正式执行使用以下设置：

| 配置项 | 值或说明 |
|---|---|
| `controller` | `groot` |
| `execution_profile` | `legacy_full40`，执行配置的程序标识 |
| `camera` | `isaac` |
| `scoring_profile` | `phase_completion` |
| `max_model_calls` | `250` |
| `max_control_steps` | `9000`，对应 180 秒仿真时间 |
| `record_replay` | 默认 `false` |

关节范围和手掌运动学参数由程序根据当前机器人确定，无需填写 `base_limits` 或 `kinematics`。每轮实际使用的动作接口记录在 `interface.json` 中。

先运行一次基础设施检查：

```bash
python scripts/run_sequence.py --config configs/h01.local.json \
  --output /absolute/runs/H01/preflight-001 \
  --rounds 1 --smoke-steps 5 \
  --isaac-python "$ISAAC_PYTHON"
```

该检查执行短暂保持姿态动作，验证环境、相机、控制和结果保存，不调用 GPT，也不计入正式成绩。

准备完成后启动正式评测：

```bash
python scripts/run_sequence.py --config configs/h01.local.json \
  --output /absolute/runs/H01/batch-001 \
  --rounds 20 \
  --isaac-python "$ISAAC_PYTHON"
```

默认每任务 20 轮，也可设置 `--rounds N`（1–20）。每轮最多 250 次模型请求、9,000 个控制步，不设置任务墙钟上限。输出目录必须是新目录。

默认不生成完整视频和重渲染状态。结果查看、经验更新和中断恢复方式见 [README](../README.md)。

## 7. 更新已部署的代码

在本项目目录中获取分支更新：

```bash
git pull --ff-only origin benchmark/humanoid-dojo
python -m pip install -e '.[dataset,simulation]'
```

更新前结束正在运行的评测。若本地修改或分支状态阻止更新，先检查差异，不强制覆盖。本地 `.local.json` 配置、API 凭据和运行输出不提交到仓库。

代码更新后重新执行依赖选择步骤，确认外部资源和配置可用，再进行基础设施预检。已有批次的恢复程序会检查配置与实现是否兼容，不能通过覆盖记录绕过检查。
