# RoboExperience (`refactor/v3-generalization`)

`refactor/v3-generalization` 分支实现了一套面向 **RoboDojo 双臂操作仿真（ARX X5）** 的经验驱动 Agent 执行框架：由单个持久化 Codex Agent 通过本地 **MCP（Model Context Protocol）** 工具观察现场图像与本体状态、按需查阅结构化历史示范经验库、编写面向当前场景的执行计划，并以 25 Hz 短动作段闭环控制机器人，最终由 RoboDojo 原生评价器判定任务结果。

> 说明：本分支从原始 v3 折衣工作流重构而来，并将完整示范查阅与执行流程扩展到 RoboDojo Generalization 任务集。为保持兼容性，源码包名（`roborag`）以及部分脚本/参数命名（如 `run_rag_mcp.py`、`--no-rag`）仍沿用历史名称，但当前实现不再采用早期双库/检索增强生成（RAG）路线，也不包含阶段门控或自动重放。

---

## 核心架构与工作流

每个仿真回合由三个协作进程组成（外加可选的只读监控进程）：

1. **仿真进程（`src/roborag/rag_sim.py`）**
   - 在 `sim_python`（Isaac Sim 5.1 + RoboDojo）下以无头模式运行双臂 ARX X5 环境。
   - 通过隔离临时工作目录中的 `obs/`（`head.png`、`wrist_l.png`、`wrist_r.png`、`state.json`）与 `inbox/` / `outbox/` 交换观测、动作和几何测量请求。
   - 仅暴露当前 RGB、相机标定与本体状态，不向策略暴露物体真值；任务终止与成败完全由原生评价器写入 `_result.json`。
2. **本地 MCP 服务（`src/roborag/mcp/`，兼容入口 `roborag.rag_mcp`）**
   - 在 `policy_python` + `.runtime/mcp`（`mcp==2.3.0`）下提供本地 Streamable HTTP `/mcp` 服务。
   - 负责加载任务经验库、校验工具参数、转发执行/测量请求并记录完整审计日志（`mcp-calls.jsonl`）。
3. **持久化 Agent 进程（`src/roborag/hexashell_agent.py`）**
   - 通过 `bwrap` 隔离挂载命名空间运行单个 Codex CLI 会话（`COMPARE_CODEX_BIN`），接入本地 `/mcp`。
   - Agent 仅可访问其临时工作目录及只读 Python 计算包，无法读取仓库源码、仿真器实现或评测真值。
4. **独立只读监控（`src/roborag/interaction_monitor.py`，可选）**
   - 在独立终端实时读取回合目录与交换区日志，展示当前计划、动作子目标、预期反馈和原生结果；不调用模型、不写工作目录，也不参与控制。

### 暴露的 MCP 工具

| 工具名 | 作用 | 说明 |
| --- | --- | --- |
| `observe` | 获取当前 RGB 与本体状态 | 支持 `head`、`wrist_l`、`wrist_r` 及 `calibration=true`；不推进仿真步数。 |
| `measure_scene` | 衣物边界/桌面平面几何测量 | **仅 `fold_clothes` 注册**，复用 HexaShell RGB 测量（`cloth_landmarks` / `table_xy`），不消耗控制步数。 |
| `retrieve_evidence` | 查询历史示范概览或片段 | 本地词法 + 显式条件匹配（无在线检索模型调用），默认返回 1–2 条参考（6,000 字符预算）；`arm` 兼容 `left`/`right`/`both`/`左臂`/`右臂`/`双臂`。 |
| `read_action_reference` | 按需展开指定示范片段 | 通过 `source=<graph_id>:<phase_id>` 和 `section`（`start`/`end`/`close`/`open`）展开历史前后状态、位移/夹爪摘要、历史头部图像；完整库支持 `include_actions=true` 读取原始 14D 动作。 |
| `record_plan` | 记录面向当前场景的计划 | 运动前必须调用；记录 `current_scene`、`steps`、`adaptation` 并落盘为 `gpt-plan.json`。不要求按历史示范节点顺序执行。 |
| `execute_chunk` | 执行短动作段并返回新观测 | 默认 `delta` 控制器，单次 **1–24 行**（25 Hz），支持三选一输入或 `return_home=true`。 |

### 动作执行协议（`--controller delta`，默认）

- `execute_chunk` 要求在 `actions`、`segments`、`targets` 中三选一（或在撤离物体后使用 `return_home=true` 将双臂归位）：
  - **`actions`**：直接提供 1–24 行 14 维 world `link6` delta 动作 `[L dx,dy,dz,rx,ry,rz,gripper, R dx,dy,dz,rx,ry,rz,gripper]`（平移单位 m，旋转为世界系旋转向量 rad，夹爪 `0`=闭合 / `1`=张开）。
  - **`segments`**：重复动作行的无损简写 `[{delta: [...14], repeat: N}, ...]`，总展开行数 ≤ 24。
  - **`targets`**：按指尖 TCP 目标段 `[{steps: N, left: {tcp_xyz, quaternion_wxyz, gripper}, right: {...}}]` 提交，由 `src/roborag/action_targets.py` 确定性换算（`link6` 局部 `+X` 方向 `0.145 m` 偏置）并线性插值编译为同等 14D delta 行，总步数 ≤ 24。
- **执行前校验与中止边界**：每臂单步平移范数 ≤ `0.035 m`、世界旋转向量范数 ≤ `0.35 rad`，超限或超长在执行前拒绝（不自动延长或拆包续跑）；执行中若实测平移跟踪误差超过 `4 cm`，自动中止该段剩余行并返回当前 RGB 与状态回执。
- `--controller tcp`（1–8 个绝对指尖 TCP 路点 + 局部 IK）仅保留为 `stack_blocks` 的早期实验选项。

---

## 支持的任务

`src/roborag/rag_tasks.py` 当前注册了 **11 个任务**（均支持 `standard` 与 `random` 两种场景变体，其中 `random` 对应 RoboDojo 的 `<task>_random`）：

| 任务 | 默认经验库路径 | 提示词组合 | 备注 |
| --- | --- | --- | --- |
| `fold_clothes` | `artifacts/fold-v3-full` | `prompts/fold_clothes.txt` + `prompts/robot.delta.txt` | 额外启用 `measure_scene` |
| `stack_blocks` | `data/graph-bank/v1` | `prompts/stack_blocks.delta.txt`（或 `.tcp.txt`） | 泛化批跑协议使用 `artifacts/generalization-v3-full/stack_blocks` |
| `stack_bowls` | `artifacts/generalization-v3-full/stack_bowls` | `prompts/<task>.txt` + `prompts/robot.generalization.delta.txt` | 9 个新增 Generalization 任务之一 |
| `pack_objects_into_box` | `artifacts/generalization-v3-full/pack_objects_into_box` | 同上 | 同上 |
| `hang_mugs` | `artifacts/generalization-v3-full/hang_mugs` | 同上 | 同上 |
| `sweep_blocks` | `artifacts/generalization-v3-full/sweep_blocks` | 同上 | 同上 |
| `pour_liquid_into_cup` | `artifacts/generalization-v3-full/pour_liquid_into_cup` | 同上 | 同上 |
| `make_toast` | `artifacts/generalization-v3-full/make_toast` | 同上 | 同上 |
| `arrange_largest_number` | `artifacts/generalization-v3-full/arrange_largest_number` | 同上 | 同上 |
| `sort_nesting_dolls_by_size` | `artifacts/generalization-v3-full/sort_nesting_dolls_by_size` | 同上 | 同上 |
| `store_laptop_and_headphones` | `artifacts/generalization-v3-full/store_laptop_and_headphones` | 同上 | 同上 |

> RoboDojo Generalization 完整名单（`experiments/robodojo-generalization-test-suite-v1.json`）共 12 个基础任务；其中 `push_T` 在 `experiments/generalization/remaining-v3-20261029.json` 中作为已完成外部参考登记，不在本分支 `rag_tasks.py` 的运行列表内。
>
> 如需适配新的 benchmark 或任务，可直接运行 `/goal 适配并优化 https://github.com/zhanxch/RoboExperience/tree/refactor/v3-generalization 到 <目标 benchmark/task>`。

---

## 环境准备

本分支依赖两个独立的 Python 环境（仿真器与策略端分离，避免修改 Isaac Sim 依赖）以及外部仿真资产和已登录的 Codex CLI：

1. **配置 `local.runtime.json`**
   复制模板并填入本机绝对路径（该文件已被 `.gitignore` 忽略）：
   ```bash
   cp local.runtime.example.json local.runtime.json
   ```
   字段说明：
   - `sim_python`：Isaac Sim 5.1 / RoboDojo 仿真 Python 解释器
   - `policy_python`：策略与 MCP Python 解释器（Python ≥ 3.10，需含 `h5py`、`numpy`、`scipy`、`Pillow`、`jsonschema`、`psutil` 等）
   - `upstream`：`vendor/RoboICL` 路径（含锁定的 RoboDojo / IsaacLab / cuRobo 子模块）
   - `assets`：RoboDojo 资产目录（需同步就位于 `data/Assets`）
   - `sim_library`：仿真环境的 `lib/` 目录（用于加载 `libstdc++.so.6`）

2. **外部运行依赖**
   - `vendor/HexaShell`：提供运动学适配器和折衣视觉测量工具。
   - `bwrap`（`/usr/bin/bwrap`）：隔离运行 Agent 进程。
   - 已登录的 Codex CLI：通过环境变量 `COMPARE_CODEX_BIN` 指定可执行文件路径（未设置时默认回退到 `/home/zxc/.local/bin/codex`）。

3. **安装独立的 MCP 依赖**
   仅安装到 `.runtime/mcp`，不影响仿真环境：
   ```bash
   <policy_python> -m pip install --target .runtime/mcp -r experiments/rag-mcp-requirements.txt
   ```

---

## 经验库准备与校验

当前默认使用**完整示范经验库**（`BankStore`，包含 `bank.json`、`graphs/*.json`、`execution-index.json` 及对应的校验后 TRAIN HDF5 轨迹）。历史裁剪版独立 SOP 包（`SOPStore`，含 `manifest.json`）仅保留为显式 `--bank` 对照选项。

### 1. Generalization 任务：下载示范、构建并预检经验库

**单任务流程：**

```bash
# 1) 下载固定版本 TRAIN 示范（默认校验 LFS SHA256）
<policy_python> scripts/fetch_demonstrations.py \
  --task stack_bowls --episodes 0,1,2

# 2) 构建完整覆盖的经验库（离线调用标注并生成检索索引）
<policy_python> scripts/build_graph_bank.py \
  --manifest data/runtime-data/stack_bowls/train/sources-0-1-2.json \
  --output artifacts/generalization-v3-full/stack_bowls \
  --model gpt-6-astra --effort xhigh --require-full-coverage

# 3) 离线预检（验证 SHA256、阶段全覆盖、14D 动作块与相机帧可读性）
<policy_python> scripts/verify_generalization_bank.py \
  --task stack_bowls \
  --bank artifacts/generalization-v3-full/stack_bowls \
  --output results/generalization-stack_bowls-bank-preflight.json
```

**批量准备 9 个新增 Generalization 任务：**

```bash
# 批量下载 9 个任务的 TRAIN 0,1,2 示范
<policy_python> scripts/prepare_generalization_sources.py \
  --output runs/gen-sources

# 在指定前置批次结束后顺序构建 9 个任务的完整经验库
<policy_python> scripts/prepare_generalization_banks.py \
  --sources runs/gen-sources \
  --after-batch runs/<previous-batch> \
  --output runs/gen-banks
```

### 2. `fold_clothes`：恢复完整 v3 经验库

若本机保留原始 v3 回合日志与 TRAIN 数据，可通过下述脚本逐字节恢复 `artifacts/fold-v3-full`：

```bash
<policy_python> scripts/restore_v3_evidence.py \
  --baseline-episode /path/to/original-v3/seed1-standard-l0 \
  --data /path/to/data
```

### 3. 本地经验库浏览与重建索引（可选）

```bash
python3 scripts/graph_bank.py reindex --bank artifacts/generalization-v3-full/stack_bowls --data-root data
python3 scripts/graph_bank.py serve --bank artifacts/generalization-v3-full/stack_bowls --port 8772
```

---

## 运行与监控

以下命令均在仓库根目录使用 `<policy_python>` 执行；输出目录必须不存在（拒绝覆盖已有实验记录）。

### 1. 运行单个回合（`scripts/run_rag_mcp.py`）

```bash
# 示例一：运行 Generalization 任务（例如 stack_bowls）
<policy_python> scripts/run_rag_mcp.py \
  --task stack_bowls --variant standard --layout 0 --seed 1 \
  --controller delta --model gpt-6-astra --effort xhigh \
  --max-wall-seconds 5400 \
  --output runs/stack_bowls-s1-std-l0

# 示例二：运行 fold_clothes
<policy_python> scripts/run_rag_mcp.py \
  --task fold_clothes --variant standard --layout 0 --seed 1 \
  --controller delta --model gpt-6-astra --effort xhigh \
  --max-wall-seconds 1800 \
  --output runs/fold-s1-std-l0
```

常用参数：
- `--bank <path>`：显式指定经验库目录（默认按任务自动选择；也可传入归档的 SOP 包目录）。
- `--no-rag`：无经验对照组开关，保持完全相同的机器人接口和规划流程，但 `retrieve_evidence` 返回空经验。

### 2. 运行冻结的 50 场景 Generalization 评测（`scripts/run_generalization_task.py`）

该脚本严格读取 `experiments/generalization/remaining-v3-20261029.json` 与 `experiments/generalization/cases-seed1-50.json`（seed 1，standard 25 例 + random 25 例），并在启动前强制检查工作区无未提交改动、经验库预检文件通过、以及源码/配置/资产/TRAIN 数据 SHA256 一致性：

```bash
<policy_python> scripts/run_generalization_task.py \
  --task stack_blocks \
  --tag gen-stack_blocks-v3
```

### 3. 自定义批量运行（`scripts/run_rag_batch.py`）

支持 `--cases-file` 或 `--variants` / `--layouts` / `--seed`，并发度 `--parallel {1,2}`（自动检查单卡空闲显存 ≥ 11,000 MiB 且在运行期间校验源码/经验库无漂移）：

```bash
<policy_python> scripts/run_rag_batch.py \
  --task stack_bowls \
  --bank artifacts/generalization-v3-full/stack_bowls \
  --cases-file experiments/generalization/cases-seed1-50.json \
  --controller delta --parallel 2 \
  --model gpt-6-astra --effort xhigh \
  --max-wall-seconds 5400 \
  --output runs/stack_bowls-batch
```

### 4. 只读监控与回合汇总

在另一终端实时跟踪运行中回合（去掉 `--follow` 则输出当前快照）：

```bash
PYTHONPATH=src <policy_python> -m roborag.interaction_monitor runs/stack_bowls-s1-std-l0 --follow
```

汇总多个已完成或中断回合的结果与成本统计（缺失评分与未上报用量不会被补零）：

```bash
<policy_python> scripts/summarize_rag_mcp.py runs/ep1 runs/ep2 --output results/summary.json
```

### 回合输出文件

每个回合目录独立保存完整可审计证据：
- `run.json`：运行参数、Git commit、提示词/布局/源码/经验库 SHA256。
- `gpt-plan.json`：Agent 记录的最新任务计划。
- `mcp-calls.jsonl`：全部 MCP 工具请求与返回记录。
- `observations/`、`commands.jsonl`、`actions.jsonl`：观测图像、动作段指令与每步跟踪误差日志。
- `agent-prompt.txt`、`agent-events.jsonl`、`agent-exit.json`：完整提示词、Codex 原生事件流与 token 用量。
- `simulator.log`、`mcp-server.log`：仿真与 MCP 进程日志。
- `result.json`（仅在取得完整原生评价后写入）或 `exit.json`（异常/中断时写入）。

---

## 离线测试

安装 `.runtime/mcp` 后，可无需仿真器或在线模型直接运行单元测试与 v3 工具契约检查：

```bash
PYTHONPATH=src:.runtime/mcp <policy_python> -m unittest discover -s tests -v
```

测试覆盖 MCP 工具顺序与 schema 契约（`tests/fixtures/v3-contract.json`）、动作目标编译与限幅校验、经验库/SOP 包读取、Generalization 11 任务提示词与默认库配置、批次调度以及只读监控行为。

---

## 仓库结构

```text
.
├── src/roborag/
│   ├── mcp/                  # MCP 服务与工具定义（evidence/observations/planning/motion/session/schemas）
│   ├── rag_runner.py         # 单回合三进程编排器（sim + MCP + Codex agent）
│   ├── rag_sim.py            # RoboDojo / Isaac Sim 无头仿真桥接
│   ├── rag_tasks.py          # 11 个任务与提示词组装
│   ├── episode_batch.py      # 有界并发批跑调度、显存门控与源码防漂移
│   ├── action_targets.py     # TCP 目标段到 14D link6 delta 的确定性编译
│   ├── rag_execution.py      # delta/tcp 动作校验与底层执行
│   ├── graph_bank.py         # 示范阶段图构建与发布
│   ├── graph_retrieval.py    # 本地经验检索与上下文打包
│   ├── graph_chunks.py       # 示范动作窗口索引与 start/end/close/open 选择
│   ├── graph_server.py       # BankStore 与本地经验库 Web API
│   ├── sop_store.py          # 默认经验库解析与归档 SOP 包读取
│   ├── hexashell_agent.py    # bwrap 隔离的持久化 Codex CLI 启动器
│   ├── scene_measurements.py # fold_clothes 视觉几何测量适配
│   ├── rag_accounting.py     # 回合控制步数与成本统计
│   └── interaction_monitor.py# 独立只读交互监控
├── scripts/                  # 命令行入口（单跑、批跑、示范下载、建库、预检、汇总与历史验证）
├── prompts/                  # 各任务说明与 delta/tcp 控制协议提示词
├── experiments/              # Generalization 50 场景清单、评测协议与 MCP 依赖清单
├── tests/                    # 离线单元测试与 v3 契约夹具
├── web/graph-bank/           # 本地经验库浏览前端
├── results/                  # 离线回放、预检与历史审计记录（JSON）
└── docs/                     # 历史研究设计与早期验证文档（归档参考）
```

> 注：仓库中保留了若干早期原型模块与脚本（如 `scripts/run_episode.py`、`src/roborag/memory.py`、`src/roborag/retrieval.py`、`docs/architecture.md` 等）作为历史归档，不属于当前 `refactor/v3-generalization` 主运行路径。
