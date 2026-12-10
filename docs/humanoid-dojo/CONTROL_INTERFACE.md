# 控制与观测接口

模型通过 MCP 工具读取当前状态、记录计划并提交短动作段。所有任务使用 GR00T WBC；MuJoCo 负责物理，Isaac Sim 提供 RTX 实时图像。

## 决策与执行

```text
读取观测 → 检索经验 → 记录计划 → 生成 command36 → 检查参数 → 执行动作 → 返回观测
```

`execute_chunk` 接收完整的 command36 指令行；`execute_target` 接收一个目标及步数，由工具生成插值指令。单次执行 1–100 个控制步。模型推理、经验检索和几何查询不推进物理。

| 接口内容 | 说明 |
|---|---|
| 控制频率 | 50 Hz |
| 物理步长 | 0.002 秒，每个完整控制步包含 10 个物理步 |
| 手部与手臂 | 跟踪模型指定的关节目标 |
| 腰部 | 名义关节通过正向运动学转换为躯干姿态条件 |
| 下肢 | GR00T Balance / Walk 策略负责平衡和移动 |
| 身体移动 | command36 提供高度、前向速度、侧向速度和目标朝向 |
| 运行限制 | 从当前机器人与控制接口读取，记录在每轮 `interface.json` 中 |

完整的 36 维指令顺序和工具参数见 [HumanoidDojo README](README.md)。

## IK 辅助

`nominal_kinematics` 查询手掌运动学；`solve_palm_target` 根据躯干坐标系下的手掌目标求解指定手臂的关节角。

求解以最近接受的完整指令为基准，支持保持姿态和自由姿态的位置求解。返回值是候选 command36，不会直接驱动机器人。模型需检查求解结果，再调用执行工具。IK 不负责选择抓取点，也不保证避碰。

## 观测与反馈

模型可获得当前 RGB 图像、机器人关节与身体状态、最近接受的控制目标、跟踪反馈和手部是否接触。`measure_pixels` 将模型指定的当前图像像素转换为可见表面的三维位置。

隐藏物体位置和评分内部证据由仿真与评分模块使用，不进入模型观测。历史经验标记为历史证据，供模型参考。

## 动作检查与错误处理

执行前检查整段动作的维数、数值范围、步数和观测编号。被拒绝的动作不会推进物理。任务结束时，执行器停止剩余动作并返回实际执行情况。

如果通信中断导致实际执行情况无法确认，该轮结束并保留记录，不自动重发动作。重试模型请求不会重放已执行的物理动作。

## 进程接口

策略端通过 `RemoteBackend` 与独立的仿真 worker 通信：

| 方法 | 功能 |
|---|---|
| `state()` / `image()` | 获取最近一次机器人状态与图像 |
| `measure_pixel(u, v)` | 读取当前图像位置的深度测量 |
| `execute(rows)` | 提交动作并等待执行确认 |
| `finish(reason, invalid=False)` | 完成评分和记录保存 |

源码位于 [`legacy/remote.py`](../../src/roboexperience_dojo/legacy/remote.py)、[`legacy/backend.py`](../../src/roboexperience_dojo/legacy/backend.py) 和 [`legacy/controller.py`](../../src/roboexperience_dojo/legacy/controller.py)。
