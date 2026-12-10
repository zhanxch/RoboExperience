# RoboRAG: Interaction-Aware Retrieval-Augmented Manipulation

## HumanoidDojo 适配与评测

面向人形机器人操作任务的经验检索与自主评测框架。

本分支在原有 [RoboExperience](https://github.com/zhanxch/RoboExperience)  项目基础上增加 [HumanoidDojo-Benchmark](https://github.com/HumanoidDojo/HumanoidDojo-Benchmark) 的环境适配和测评代码。系统从两条完整专家演示中提取阶段经验，由 GPT-6-Astra high 根据实时观测检索经验、生成计划并调用动作工具，通过 **GR00T WBC** 控制 G1 机器人，最终由 Benchmark 原生物理观察器与阶段评分规则判定结果。

项目提供专家经验构建、环境与相机接入、运动学与动作转换、模型工具循环、阶段评分以及多轮评测。场景资产、专家数据集、GR00T 权重和 Isaac Sim 作为外部依赖安装；API 凭据通过环境变量配置。

## 核心文档

| 文档 | 内容 |
|---|---|
| [安装指南](INSTALL.md) | 依赖、场景与数据下载、控制器准备及首次运行 |
| [控制与观测接口](CONTROL_INTERFACE.md) | 模型工具、IK、GR00T WBC 与执行反馈 |
| [专家经验](EXPERIENCE.md) | 演示输入、阶段划分、lessons 与经验检索 |
| [任务与命令](TASK_COMMANDS.md) | 40 个任务的编号、环境、评分键及启动命令 |
| [评分与结果](SCORING.md) | 阶段分、成功条件、结果状态和统计 |
| [仓库主 README](../../README.md) | 返回 RoboExperience 双 benchmark 总览 |

多轮评测和中断恢复命令见本文的“运行与监控”部分。

## 核心架构与工作流

系统由策略进程与独立的仿真／渲染进程组成：

1. **经验构建**：读取完整专家轨迹的时间对齐观测，生成阶段划分和条件性 lessons，并通过 RoboExperience 构建可检索经验图。
2. **策略决策**：GPT 读取当前 RGB、本体状态和接触反馈，检索相关历史证据，记录面向当前环境的计划，再生成短动作段。
3. **动作执行**：工具层检查参数，利用 IK 辅助手掌目标求解，将 36 维指令交给 GR00T WBC 跟踪。每段执行后返回新的观测与执行回执。
4. **物理与视觉**：MuJoCo 负责物理仿真；Isaac Sim 同步机器人和物体状态，提供 RTX 实时 RGB-D。模型推理和经验检索期间物理暂停。
5. **评分与学习**：原生观察器采集阶段、约束及终态证据。每轮结果完整保存后生成执行 lessons，成功和失败经历写入新的任务经验库，供下一轮检索。

```text
两条专家演示 → 历史观测 → 阶段与 lessons → 任务经验图
                                             ↓ 检索
实时 RGB-D / 本体状态 / 手部是否接触 → GPT 决策 → 计划与动作参数
           ↑                                  ↓
           └──── 执行反馈 ← MuJoCo ← GR00T WBC ← command36 / IK
                              ↓
                     原生阶段评分与结果保存
                              ↓
                     执行 lessons → 下一轮经验库
```

策略端的 MCP 工具由 Python 模型循环直接调用；仿真端通过本地 Unix socket 接收请求。每轮创建新的 MuJoCo 环境并恢复指定冻结初态。同一串行 worker 复用独立的 Isaac 进程，恢复相同任务场景，或在任务入口变化时重新加载对应 USD。

### 模型工具接口

工具定义位于 [`legacy/tools.py`](../../src/roboexperience_dojo/legacy/tools.py) 和 [`legacy/planning.py`](../../src/roboexperience_dojo/legacy/planning.py)。

| 工具 | 主要输入 | 功能 |
|---|---|---|
| `observe` | 无 | 获取当前图像、本体状态、手部是否接触和控制反馈；不推进物理 |
| `measure_pixels` | `pixels`, `observation_id` | 测量模型指定的 1–8 个当前图像像素，返回可见表面在躯干坐标系中的位置 |
| `retrieve_evidence` | `goal`, `observation`, `mode`, `arm` | 按当前任务和情境检索计划级或动作级经验 |
| `read_action_reference` | `source`, `section` 等 | 展开专家阶段的历史证据和图像 |
| `read_development_experience` | `source`, `images` | 展开执行经历、反馈及 lessons |
| `record_plan` | `current_scene`, `steps`, `adaptation` | 记录当前计划和采用的经验引用；运动前必须完成 |
| `nominal_kinematics` | `side`, `delta_xyz`, `rotation_vector` | 查询名义手掌运动学及相对目标信息 |
| `solve_palm_target` | `side`, `position_torso`, `quaternion_wxyz`, `orientation` 等 | 求解手掌目标，返回候选 command36；不执行动作 |
| `execute_target` | `command`, `steps`, `intent`, `observation_id` | 从最近接受的 command36 插值到目标并执行 |
| `execute_chunk` | `actions`, `intent`, `observation_id` | 执行 1–100 行完整 command36，返回新观测和回执 |

当前观测与历史经验分别标记。隐藏物体真值、目标区域真值和评分内部证据仅用于环境评分及审计，不作为模型的观测输入。历史轨迹作为决策参考，动作由模型根据当前观测重新生成。

## 支持的任务与编号

接入四个场景、40 个公开任务，共 129 个评分阶段：

| 场景 | 公开编号 | 原生场景标识 | 任务范围 |
|---|---|---|---|
| 家庭 | H01–H10 | `reference_apartment` | 抱箱、物品搬运、开门、收纳及手脚协同 |
| 办公室 | O01–O10 | `office` | 文具操作、抽屉和柜门、推椅及白板擦除 |
| 零售 | R01–R10 | `retail` | 扫码、商品与购物篮搬运、冰柜及购物车操作 |
| 工厂 | I01–I10 | `factory` | 零件转移、纸箱搬运、仓库门及推车操作 |

## 环境准备

### 1. 依赖与资源

策略端要求 Python 3.10+。仿真端使用包含 Isaac Sim 5.1、MuJoCo 3.3.1 和 ONNX Runtime 的独立 Python 环境，并需要支持 RTX 渲染的 NVIDIA GPU。

| 资源 | 下载或源码地址 | 用途 |
|---|---|---|
| Benchmark | [HumanoidDojo-Benchmark](https://github.com/HumanoidDojo/HumanoidDojo-Benchmark) | 环境加载、任务映射、物理观察器和评分规则 |
| 环境数据 | [HumanoidDojo-Scenes](https://huggingface.co/datasets/HumanoidLab/HumanoidDojo-Scenes) | 四场景 USD、MuJoCo 模型及冻结初态 |
| 专家数据 | [HumanoidDojo](https://huggingface.co/datasets/HumanoidLab/HumanoidDojo) | 专家轨迹、视频与元数据 |
| 经验检索 | [RoboExperience](https://github.com/zhanxch/RoboExperience) | `make_graph` 与 `GraphRetriever` |
| 底层控制 | [GR00T WholeBodyControl](https://github.com/NVlabs/GR00T-WholeBodyControl) | Balance / Walk 策略和权重 |
| 渲染运行时 | [Isaac Sim 5.1](https://docs.isaacsim.omniverse.nvidia.com/5.1.0/installation/index.html) | RTX 实时相机 |

环境包为 `scenes/v1.0/full40-render-control-assets.tar.gz`。下载、组装、冻结初态解包及权重安装步骤见 [INSTALL.md](INSTALL.md)。需授权的资源使用对应服务的访问凭据。

### 2. 获取代码与安装

本适配已集成至 [RoboExperience](https://github.com/zhanxch/RoboExperience) 的 `main` 分支，同时也保留在专用分支 [`benchmark/humanoid-dojo`](https://github.com/zhanxch/RoboExperience/tree/benchmark/humanoid-dojo)。从 `main` 分支安装：

```bash
git clone https://github.com/zhanxch/RoboExperience.git RoboExperience
cd RoboExperience

python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[humanoid-dojo,dataset,simulation]'
```

同一项目内包含原有 `src/roborag` 经验图与检索核心，以及新增的 `src/roboexperience_dojo` 环境和评测适配。上述一次安装即可使用两部分代码，无需另外克隆或配置 RoboExperience。按照 [安装指南](INSTALL.md) 准备 Benchmark、场景和控制器资源。

`roboexperience-dojo` 是安装本项目时生成的命令行入口，指向 `roboexperience_dojo.cli:main`；它不是另一套项目。也可以用 `python -m roboexperience_dojo.cli` 调用相同接口。

推荐部署目录如下：

```text
workspace/
├── RoboExperience-HumanoidDojo/
│   ├── src/roborag/            # 原有经验图、检索与机器人框架
│   ├── src/roboexperience_dojo/ # HumanoidDojo 环境与评测适配
│   └── scripts/               # 原有入口与新增评测脚本
├── HumanoidDojo-Benchmark/     # Benchmark 环境与评分源码
├── full40-delivery/            # 组装后的运行资源
├── physics/full40/             # 物理模型与初始状态
├── experience/                 # 按任务组织的经验库
└── runs/                       # 评测输出
```

部署到新机器后，复制配置模板并填写该机器上的实际路径，同时配置 API 环境变量和 `ISAAC_PYTHON`。场景、控制器权重、已生成经验库和评测结果需要按需单独准备，Git 克隆只取得代码、文档及附带的 H01 专家示例。

`ISAAC_PYTHON` 指向可直接运行 Python 命令的 Isaac 解释器或启动器；策略进程通过该路径创建仿真 worker。先完成基础设施预检，再启动正式评测。

### 3. 配置模型 API

```bash
export GPT_BASE_URL="https://your-responses-endpoint.example/v1"
export GPT_API_KEY="your-api-key"
export GPT_MODEL="gpt-6-astra"
export GPT_REASONING_EFFORT="high"
export GPT_TIMEOUT_SECONDS="600"
export ISAAC_PYTHON="/absolute/path/to/isaac/python"
```

接口须支持 Responses 图像输入、结构化工具调用及所配置模型。密钥读取优先级为 `GPT_API_KEY` → `OPENAI_API_KEY` → `GPT_TOKEN` → `GPT_SK`；地址读取优先级为 `GPT_BASE_URL` → `OPENAI_BASE_URL`。凭据不写入项目配置或日志。[`.env.example`](../../.env.example) 提供变量模板，程序不自动加载 `.env` 文件。

### 4. 配置任务

```bash
cp configs/h01.example.json configs/h01.local.json
```

编辑资源路径后使用该配置。以下为完整示例，`/absolute/...` 均需替换为实际路径：

```json
{
  "benchmark_bundle": "/absolute/workspace/full40-delivery/bundle",
  "scenes": "/absolute/workspace/physics/full40",
  "task": "H01",
  "controller": "groot",
  "trial": 1,
  "experience_bank": "/absolute/workspace/experience/H01/bank.json",
  "camera": "isaac",
  "max_model_calls": 250,
  "max_control_steps": 9000,
  "record_replay": false,
  "save_observation_images": false,
  "scoring_profile": "phase_completion",
  "execution_profile": "legacy_full40"
}
```

| 字段 | 含义 |
|---|---|
| `benchmark_bundle` | 官方组装后的运行目录，包含代码、编号映射、USD 和控制器资源 |
| `scenes` | 冻结物理任务目录，其子目录使用运行源编号 |
| `task` | 公开任务编号，必须与经验库任务一致 |
| `trial` | 冻结初态槽位，范围 0–19；多轮入口每轮恢复同一指定槽位 |
| `experience_bank` | 已构建并提交的任务经验库 `bank.json` |
| `controller` | 固定为 `groot` |
| `camera` | 正式评测使用 `isaac` |
| `max_model_calls` | 每轮模型请求预算，包含可重试的失败请求 |
| `max_control_steps` | 每轮控制步预算；50 Hz 下 9,000 步对应 180 秒 |
| `record_replay` | 是否保存离线重渲染状态，默认 `false` |
| `scoring_profile` | 默认 `phase_completion`，使用原生阶段完成评分 |
| `execution_profile` | 正式执行配置标识 `legacy_full40` |

正式执行会保存必要的决策证据图用于 lessons，独立于 `save_observation_images` 这一兼容配置字段；该字段为 `false` 不会禁用决策证据。

## HumanoidDojo-Benchmark 接口

### 资源目录约定

```text
full40-delivery/bundle/
├── python/full40.py                 # 原生环境加载入口
├── task-numbering.json              # 公开编号与运行源编号映射
├── runtime_assets/tools/            # 原生物理观察器与评分组件
├── runtime_assets/humanoidbench/    # 仿真环境、GR00T 与视觉映射
└── figure_dojo/                     # Isaac 场景与任务 USD 入口

physics/full40/<运行源编号>/
├── task.json                       # 任务对象、场景和初始状态配置
├── model.mjb                       # 编译后的 MuJoCo 模型
└── initial-00.npz … initial-19.npz # 冻结初态
```

### 环境加载与生命周期

| 接口 | 输入与职责 | 输出或约束 |
|---|---|---|
| `BenchmarkInstallation(bundle, scenes)` | 读取外部运行目录和任务目录 | 检查依赖是否兼容，以及 40 个任务的编号是否正确对应 |
| `installation.task(task, trial)` | 公开编号、初态槽位 | 返回任务编号、场景及任务定义，并检查模型与初始状态是否匹配 |
| `installation.activate()` | 已验证的安装目录 | 加载原生 `python/full40.py` |
| 原生 `load_environment(spec)` | `task.json` 定义及模型路径 | 创建实际 `SceneEnv`、MuJoCo 模型和数据 |
| `restore_physics(env, case)` | 预设初始状态及其配置 | 恢复机器人、物体、控制、约束和任务扩展状态 |
| `NativeEnvironment` | 安装对象、任务、初态、渲染器及预算 | 组合 GR00T、相机、评分和可选状态记录器 |
| `NativeEnvironment.close(reason, invalid=...)` | 结束原因与运行有效性 | 完成评分并保存记录，再关闭环境 |

实现位于 [`benchmark.py`](../../src/roboexperience_dojo/benchmark.py)。正式模型入口通过 [`RemoteBackend`](../../src/roboexperience_dojo/legacy/remote.py) 使用以下操作：

- `state()` / `image()`：读取最近观测和图像。
- `measure_pixel(u, v)`：查询当前深度测量。
- `execute(rows)`：提交经过工具层检查的 command36 行，并等待明确执行回执。
- `finish(reason, invalid=False)`：结束回合，返回结果并确认记录已完整保存。

环境、相机与评分统一使用映射后的运行源编号。相机从对应任务 USD 建立视觉场景，根据 `dual_render.json` 同步机器人及任务物体；Isaac 仅负责渲染，物理由 MuJoCo 推进。

只读检查示例：

```bash
roboexperience-dojo inspect-benchmark \
  --bundle /absolute/workspace/full40-delivery/bundle \
  --scenes /absolute/workspace/physics/full40 \
  --task H01 --trial 1
```

该命令检查任务、模型和初始状态是否正确对应，不启动模型或推进仿真。资源缺失或配置不匹配时会提示错误。

### 评分接入

[`StageOnlyRuntime`](../../src/roboexperience_dojo/stage_runtime.py) 根据 `env.scene` 和 `env.task['id']` 选择官方 `SceneScoringObserver`，并以同一任务键初始化 `TaskScorer`。I01–I03 使用官方工业零件专用观察器。每个原生物理步调用 `capture_step()`，评分采样调用 `tick()`；满足原生结束条件后执行 `finish()`、冻结和 `finalize()`，再由原生 `_scored_outcome()` 分类结果。

评分采用 HumanoidDojo-Benchmark 的原生阶段规则，相关实现位于 [`vendor/phase_completion`](../../src/roboexperience_dojo/vendor/phase_completion)。

- 阶段完成获得该阶段完整预算，明确未完成为 0，未知保留 `null`。
- 有效失败保留已完成阶段的过程分；质量指标和重抓事件不扣分。
- 成功仍须满足原生终态和约束；过程分 100 不自动等于任务成功。
- 系统无效、缺测和待复核不以 0 分冒充有效失败。

结果状态包括 `PASS`、`FAIL`、`BUDGET_EXHAUSTED`、`ERROR`、`REVIEW` 和 `INTERRUPTED`，具体含义见 [任务评分说明](SCORING.md)。`full40_native` 可用于接入完整原生评分生命周期；本项目默认使用精简的 `phase_completion` 生命周期，保存阶段证据而不生成额外的运动质量记录。

## 经验库准备与检索

每个任务以两条不同的完整专家演示初始化。每条轨迹记录任务编号、任务说明、数据来源、起止帧及成功验证情况。经验提取由三个阶段组成：

1. 按时间窗口描述可见变化，保留证据帧引用。
2. 将演示划分为覆盖首尾的 2–8 个连续阶段，记录情境、动作意图和反馈。
3. 为各阶段生成 1–3 条 lessons，包含适用条件、建议、下次需检查的反馈和支持证据；分别标记观察事实、建议及原因假设。

阶段记录检查通过后，通过 RoboExperience 的 `make_graph` 构建经验图，并由 `GraphRetriever` 按任务与当前情境检索。阶段顺序表示历史执行顺序；策略依据当前观测选择和调整动作。经验构建与检索不更新模型权重。

### 使用附带的 H01 示例

仓库包含 [两条完整 H01 专家演示](../../examples/H01/README.md) 及采样图像，可直接生成经验库：

```bash
roboexperience-dojo build-experts \
  --manifest examples/H01/expert-01/demo.json examples/H01/expert-02/demo.json \
  --output /absolute/workspace/experience/H01
```

成功构建后产生 `bank.json` 和 `COMMITTED.json`。来源成功标签与当前 Benchmark 验证状态分别保存。

### 导入其他任务的专家轨迹

从 [HumanoidDojo 数据集](https://huggingface.co/datasets/HumanoidLab/HumanoidDojo) 获取同一公开任务的两条完整轨迹、对应视频和元数据。LeRobot 导入器需要 `ffmpeg` 和 `ffprobe`：

```bash
roboexperience-dojo import-lerobot \
  --parquet /absolute/data/episode_000000.parquet \
  --video /absolute/data/episode_000000.mp4 \
  --info /absolute/data/meta/info.json \
  --task H02 --instruction '把桌上的碗放进厨房水池' \
  --verification-label 'source-reported-success; current benchmark unverified' \
  --source-success true \
  --output /absolute/experience-input/H02-demo1
```

对另一条演示重复导入，使用独立的 `H02-demo2` 输出目录，然后构建：

```bash
roboexperience-dojo build-experts \
  --manifest /absolute/experience-input/H02-demo1/demo.json /absolute/experience-input/H02-demo2/demo.json \
  --output /absolute/workspace/experience/H02

roboexperience-dojo export-graphs \
  --bank /absolute/workspace/experience/H02/bank.json \
  --output /absolute/experience-graphs/H02
```

导入器检查机器人状态格式、视频帧数和帧率，确保数据与画面按时间对应。自定义数据格式可按 [经验接口](EXPERIENCE.md) 提供清单。明确失败的记录不能作为专家成功导入；正式构建需要明确来源成功标签，且保留其验证范围。

## 动作与底层控制

工具与进程调用约定见 [控制与观测接口](CONTROL_INTERFACE.md)。

GPT 通过工具生成手掌目标或完整关节指令。`solve_palm_target` 以最近接受的 command36 为基准，求解指定手臂的候选关节目标；模型随后通过执行工具提交动作。IK 支持保持姿态和自由姿态位置求解，不执行运动或替模型选择抓取点。

GR00T WBC 采用上下肢解耦控制：手部与手臂跟踪模型指定的目标，下肢由 Balance / Walk 策略实现平衡和移动；腰部名义关节通过 FK 转换为躯干姿态条件。运行时检查机器人几何与掌心偏移，并应用手臂动力学偏置补偿。

### command36 布局

关节角及朝向单位为 rad，移动速度为 m/s，身体高度为 m。下标采用 Python 半开区间：

```text
[ 0: 7] left_hand:  thumb_0, thumb_1, thumb_2, middle_0, middle_1, index_0, index_1
[ 7:14] right_hand: thumb_0, thumb_1, thumb_2, index_0, index_1, middle_0, middle_1
[14:21] left_arm:  shoulder_pitch, shoulder_roll, shoulder_yaw, elbow,
                  wrist_roll, wrist_pitch, wrist_yaw
[21:28] right_arm: shoulder_pitch, shoulder_roll, shoulder_yaw, elbow,
                  wrist_roll, wrist_pitch, wrist_yaw
[28:31] waist: roll, pitch, yaw
[31]    base_height
[32]    forward_velocity
[33]    lateral_velocity
[34]    turning_flag       # 0 或 1
[35]    target_yaw         # 世界坐标系朝向
```

控制频率为 50 Hz，MuJoCo 原生步长为 0.002 s，每个完整控制步包含 10 个物理步。单段允许 1–100 行指令。整段动作在执行前检查，拒绝动作不推进物理；原生终止可截断尚未执行的动作。传输后执行状态不确定时结束该轮，防止重复执行。

## 运行与监控

以下命令在本仓库根目录、已安装本包的策略 Python 环境中执行。配置路径必须有效，输出目录必须不存在。

### 1. 基础设施预检

```bash
python scripts/run_sequence.py \
  --config configs/h01.local.json \
  --output /absolute/runs/H01/preflight-001 \
  --rounds 1 --smoke-steps 5 \
  --isaac-python "$ISAAC_PYTHON"
```

预检使用保持姿态指令验证环境加载、相机、控制和结果保存，不调用 GPT，不计入正式任务成绩。

### 2. 单轮自主执行

```bash
roboexperience-dojo run \
  --config configs/h01.local.json \
  --output /absolute/runs/H01/single-001
```

单轮入口读取指定经验库并执行一次自主闭环，不自动提交轮间经验。

### 3. 多轮评测与经验更新

```bash
python scripts/run_sequence.py \
  --config configs/h01.local.json \
  --output /absolute/runs/H01/batch-001 \
  --rounds 20 \
  --isaac-python "$ISAAC_PYTHON"
```

`--rounds` 默认为 20，允许 1–20。该入口串行执行同一任务，各轮恢复同一冻结初态；任务独立运行时须使用独立输出目录。每轮结果完整保存并确认动作记录有效后，生成 lessons，将有效成功和失败经历加入经验库，再进入下一轮。

| 协议项 | 设置 |
|---|---|
| 模型 | `gpt-6-astra`，`high` |
| 单轮模型预算 | 250 次请求，包含 API 重试 |
| 单轮控制预算 | 9,000 控制步，即 180 秒仿真时间 |
| 任务墙钟上限 | 不设置 |
| 单次 API 请求超时 | 600 秒 |
| 推理等待期间 | 物理暂停 |
| 初态 | 每轮新环境，恢复配置指定的同一冻结槽位 |
| 经验更新 | 每轮有效结果保存后追加，下一轮读取 |

可重试 HTTP／网络异常与正常推理共用单轮调用预算。确定性鉴权错误、执行状态不确定及无效轮次会停止序列并保留证据。离线经验提取和轮后 lessons 的 API 用量独立记录。

### 4. 状态查看与恢复

```bash
python -m json.tool /absolute/runs/H01/batch-001/status.json
python -m json.tool /absolute/runs/H01/batch-001/results.json
```

若本轮仿真结果已完整保存，但 lessons 生成或经验更新中断，可恢复该阶段并继续后续轮次：

```bash
python scripts/resume_sequence.py \
  --output /absolute/runs/H01/batch-001 \
  --isaac-python "$ISAAC_PYTHON"
```

恢复前须确认原评测进程已经退出，同一批次只运行一个恢复进程。恢复程序检查已保存的结果、经验库和运行配置，先完成待处理的 lessons 与经验提交，再进入下一轮。已完成的物理轮次不会重新执行，已入库经历不会重复添加；记录不完整、执行状态不确定或运行配置不兼容时会停止并提示错误，不自动补跑无效轮次。

## 输出记录与存储

| 记录 | 内容 |
|---|---|
| `protocol.json` | 批次轮数、运行配置和经验更新方式 |
| `status.json` / `results.json` | 批次进度、逐轮状态、成功标志、控制步数和阶段分 |
| `run.json` / `binding.json` | 模型、经验库、公开／运行源编号及场景绑定 |
| `initial-state.json` / `provenance.json` | 初始状态、实际使用的环境与评分组件、控制频率 |
| `prompt.txt` / `tools.json` | 当前提示词与工具定义 |
| `mcp-calls.jsonl` / `actions.jsonl` | 工具调用、动作提交与实际执行记录 |
| `usage.jsonl` | 模型 token 用量、调用延迟和异常；缺失用量保留 `null` |
| `evidence/` / `scoring/` | 决策证据图、阶段变化和终止证据 |
| `result.json` / `SEALED.json` | 原生结果及记录保存完成的确认信息 |
| `reflection/` / `online-update.json` | 轮后 lessons 生成与经验提交状态 |

**视频和重渲染材料默认不生成。** 决策图像每个观测保存一份供 lessons 使用，API 日志不重复保存图片数据，更新后的经验库复用已有图片和记录。场景和控制器资源由各轮共用。

显式设置 `record_replay: true` 后，记录器保存初态、终态、50 Hz 紧凑状态及动态显示事件，用于离线恢复。后续渲染需要保留录制时使用的模型和场景资产。`restored_states()` 通过状态恢复及前向计算读取录制，不重新执行动作；这些材料不等同于逐物理步完整接触记录。

```bash
roboexperience-dojo verify-recording \
  --trajectory /absolute/runs/H01/batch-001/round-01/trajectory
```

## 仓库结构

```text
.
├── src/roboexperience_dojo/
│   ├── benchmark.py             # Benchmark 安装检查、环境与控制接入
│   ├── stage_runtime.py         # 原生阶段评分生命周期
│   ├── camera.py                # Isaac RTX 实时视觉同步
│   ├── dataset.py               # 专家轨迹导入
│   ├── experience.py            # 经验构建、图生成与检索
│   ├── recording.py             # 可选紧凑状态录制
│   ├── legacy/                  # 模型循环、MCP、IK、GR00T、IPC 与轮后学习
│   ├── vendor/phase_completion/ # 原生阶段评分代码和规则
│   ├── compatibility.lock.json # 运行依赖配置
│   └── task-numbering.json      # 任务编号映射
├── scripts/                     # 多轮执行、恢复及运行资源组装
├── configs/                     # 任务配置模板
├── examples/H01/                # 两条完整专家示例与来源记录
├── tests/humanoid_dojo/         # 单元测试和接口集成检查
└── docs/humanoid-dojo/          # 安装、经验格式及任务接口文档
```

项目许可及依赖声明见 [LICENSE](../../LICENSE) 和 [THIRD_PARTY_NOTICES.md](../../THIRD_PARTY_NOTICES.md)。场景、专家数据和控制器权重遵循各自来源的许可。
