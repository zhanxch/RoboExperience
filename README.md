# RoboExperience

**Experience-guided in-context robot control across manipulation benchmarks.**

RoboExperience 是一套面向具身操作任务的经验图构建、检索与闭环 Agent 控制框架（核心 Python 包名为 `roborag`）。它从历史专家示范中提取结构化阶段经验与条件性 lessons，在闭环控制中让策略模型按需检索历史证据、记录面向当前场景的执行计划，并通过本地工具接口以短动作段控制机器人，最终由各 Benchmark 原生评价器判定任务结果。

> 方法背景与研究随笔见 [docs/essay.md](docs/essay.md)（English）。

---

## 已适配 Benchmark 总览

`main` 分支同时包含核心经验框架（`src/roborag`）以及以下两个 Benchmark 的完整适配：

| Benchmark | 机器人与控制接口 | 任务规模 | 核心包 / 入口 | 完整文档 | 独立分支 |
| --- | --- | --- | --- | --- | --- |
| **RoboDojo** | 双臂 ARX X5，25 Hz `delta` / `tcp` 短动作段 + Isaac Sim 5.1 | 11 个任务（`fold_clothes`、`stack_blocks` + 9 个 Generalization 任务，含 `standard`/`random` 变体） | `src/roborag/`<br>`scripts/run_rag_mcp.py`<br>`scripts/run_generalization_task.py`<br>`scripts/run_rag_batch.py` | [RoboDojo 指南](docs/robodojo.md) | [`refactor/v3-generalization`](https://github.com/zhanxch/RoboExperience/tree/refactor/v3-generalization) |
| **HumanoidDojo** | G1 人形机器人，IK 辅助 + 36 维指令 + GR00T WBC + MuJoCo / Isaac Sim RTX | 40 个公开任务（`H`/`O`/`R`/`I` 四场景、129 个原生评分阶段，含两条 H01 专家示例） | `src/roboexperience_dojo/`<br>`roboexperience-dojo` CLI<br>`scripts/run_sequence.py`<br>`scripts/resume_sequence.py` | [HumanoidDojo 指南](docs/humanoid-dojo/README.md) | [`benchmark/humanoid-dojo`](https://github.com/zhanxch/RoboExperience/tree/benchmark/humanoid-dojo) |

---

## 分支说明

- **`main`**（默认分支）：统一主线，同时适配 **RoboDojo** 与 **HumanoidDojo**，通过可选依赖与测试目录隔离确保两个 Benchmark 互不干扰。
- **`refactor/v3-generalization`**：RoboDojo 双臂操作 v3 泛化评测专用分支（保持原状态不变）。
- **`benchmark/humanoid-dojo`**：HumanoidDojo 专用分支（合入自 [PR #1](https://github.com/zhanxch/RoboExperience/pull/1)，聚焦 HumanoidDojo 单一部署视图）。

---

## 快速开始

### 1. 克隆仓库

```bash
git clone https://github.com/zhanxch/RoboExperience.git
cd RoboExperience
```

核心包 `roborag` 保持零强制第三方依赖，按目标 Benchmark 选择对应的可选依赖组安装：

- **仅运行纯 Python 核心 / 合成示例**：无需额外依赖，`PYTHONPATH=src python3 -m roborag.demo`
- **RoboDojo 策略侧（MCP 服务）**：`pip install -e '.[robodojo]'`（或使用仓库原有的 `.runtime/mcp` 离线目录，详见 [docs/robodojo.md](docs/robodojo.md)）
- **HumanoidDojo 完整适配与评测**：`pip install -e '.[humanoid-dojo,dataset,simulation]'`

---

### 2. RoboDojo（双臂 ARX X5）

详细架构、MCP 工具协议、11 个任务列表与建库/批跑流程见 **[docs/robodojo.md](docs/robodojo.md)**。

```bash
# 1. 复制并配置本机仿真与策略路径（已被 .gitignore 忽略）
cp local.runtime.example.json local.runtime.json

# 2. 单回合运行示例
<policy_python> scripts/run_rag_mcp.py \
  --task stack_bowls \
  --variant standard --layout 0 --seed 1 \
  --controller delta --model gpt-6-astra --effort xhigh \
  --output runs/stack_bowls-s1-std-l0

# 3. 50 场景标准泛化评测（standard 25 + random 25）
<policy_python> scripts/run_generalization_task.py \
  --task stack_blocks --tag gen-stack_blocks-v3
```

相关归档与设计文档：[docs/architecture.md](docs/architecture.md)、[docs/graph-bank.md](docs/graph-bank.md)、[docs/rag-mcp.md](docs/rag-mcp.md)、[docs/runtime.md](docs/runtime.md)、[docs/experiments.md](docs/experiments.md)、[docs/results.md](docs/results.md)。

---

### 3. HumanoidDojo（G1 人形机器人，40 任务）

详细依赖、场景与专家数据下载、GR00T WBC 权重准备、40 任务启动命令与恢复流程见 **[docs/humanoid-dojo/README.md](docs/humanoid-dojo/README.md)**：

| 文档 | 内容 |
| --- | --- |
| [安装指南](docs/humanoid-dojo/INSTALL.md) | 依赖、场景与数据下载、控制器准备及首次运行 |
| [控制与观测接口](docs/humanoid-dojo/CONTROL_INTERFACE.md) | 模型工具、IK、GR00T WBC 与执行反馈 |
| [专家经验](docs/humanoid-dojo/EXPERIENCE.md) | 演示输入、阶段划分、lessons 与经验检索 |
| [任务与命令](docs/humanoid-dojo/TASK_COMMANDS.md) | 40 个任务的编号、环境、评分键及启动命令 |
| [评分与结果](docs/humanoid-dojo/SCORING.md) | 阶段分、成功条件、结果状态和统计 |

```bash
# 1. 安装 HumanoidDojo 适配依赖
python3 -m venv .venv && source .venv/bin/activate
python -m pip install -e '.[humanoid-dojo,dataset,simulation]'

# 2. 使用随仓库附带的两条 H01 专家演示构建经验库（需配置 API 环境变量）
roboexperience-dojo build-experts \
  --manifest examples/H01/expert-01/demo.json examples/H01/expert-02/demo.json \
  --output /absolute/workspace/experience/H01

# 3. 运行多轮评测（支持 scripts/resume_sequence.py 断点恢复）
python scripts/run_sequence.py \
  --config configs/h01.local.json \
  --output /absolute/runs/H01/batch-001 \
  --rounds 20 \
  --isaac-python "$ISAAC_PYTHON"
```

---

## 离线测试

两套测试互不干扰，可分别或统一运行：

```bash
# RoboDojo 单元测试与 v3 工具契约检查（需 mcp==2.3.0）
PYTHONPATH=src:.runtime/mcp <policy_python> -m unittest discover -s tests -v

# HumanoidDojo 单元测试与接口集成检查（需 .[test]；缺少 mujoco 时自动跳过 MuJoCo 用例）
pytest tests/humanoid_dojo -v

# 全量运行（RoboDojo + HumanoidDojo）
pytest -v
```

---

## 仓库结构

```text
.
├── src/
│   ├── roborag/                 # 经验图、检索核心与 RoboDojo MCP/仿真/批跑框架
│   └── roboexperience_dojo/     # HumanoidDojo G1 适配、IK/GR00T 控制与原生阶段评分
├── scripts/                     # RoboDojo（run_rag_* / build_*）与 HumanoidDojo（run_sequence.py 等）脚本
├── prompts/                     # RoboDojo 11 任务说明与 delta/tcp 控制协议提示词
├── configs/                     # HumanoidDojo 任务配置模板（h01/h02.example.json）
├── examples/H01/                # HumanoidDojo 两条完整 H01 专家示例与来源记录
├── experiments/                 # RoboDojo Generalization 评测清单与协议
├── web/graph-bank/              # 本地经验库浏览前端
├── results/                     # RoboDojo 离线回放、预检与历史审计记录
├── tests/
│   ├── test_*.py                # RoboDojo 核心与 v3 契约测试（unittest）
│   └── humanoid_dojo/           # HumanoidDojo 适配与评分测试（pytest）
└── docs/
    ├── essay.md                 # 研究随笔
    ├── robodojo.md              # RoboDojo 完整使用指南
    ├── humanoid-dojo/           # HumanoidDojo 完整使用与接口文档
    └── *.md                     # RoboDojo 设计、验证与历史文档
```

---

## 适配更多 Benchmark

如需将 RoboExperience 适配到新的 Benchmark 或任务，可参考现有 `src/roborag`（RoboDojo）与 `src/roboexperience_dojo`（HumanoidDojo）的经验图接入方式，或直接执行 `/goal 适配并优化 https://github.com/zhanxch/RoboExperience 到 <目标 benchmark/task>`。

## 许可与致谢

- 许可与第三方依赖声明见 [LICENSE](LICENSE)、[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 与 [LICENSES/GR00T-WBC.txt](LICENSES/GR00T-WBC.txt)。
- 感谢 [@kangjiaxu639](https://github.com/kangjiaxu639) 在 [PR #1](https://github.com/zhanxch/RoboExperience/pull/1) 中贡献 HumanoidDojo Benchmark 适配与评测代码。
