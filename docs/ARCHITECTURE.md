# 模块边界

策略、环境、评分和经验构建分别由以下模块负责。完整使用方法见 [README](../README.md)。

| 文件 | 职责 |
|---|---|
| `api.py` | 模型 API 环境变量与请求配置 |
| `legacy/model_loop.py`, `api_recovery.py`, `context.py` | Responses 调度、共享重试预算、上下文压缩、token 日志 |
| `legacy/tools.py`, `planning.py`, `schemas.py` | 10 个 MCP 工具、结构化计划和参数转换 |
| `legacy/controller.py`, `decoupled.py`, `staged_groot.py`, `control.py` | 插值、腰部 FK、GR00T 高度缓变和手臂偏置补偿 |
| `legacy/model_validation.py`, `nominal_ik.py`, `kinematics_tool.py` | 从当前机器人适配参数并校验；FK/IK |
| `legacy/remote.py`, `worker.py`, `backend.py` | 独立原生进程、动作确认、RGB-D/手部是否接触/身体状态；错误执行不盲重试 |
| `experience.py`, `legacy/extraction.py` | 两条专家演示、多模态总结与 lessons |
| `legacy/bank.py`, `online.py` | 经验呈现/检索及按任务更新经验库 |
| `benchmark.py`, `stage_runtime.py` | 环境与初态检查、原生观察器、阶段评分 |
| `camera.py` | 常驻 Isaac RTX 实时镜像；场景复位保留 Kit 渲染图，不推进物理 |
| `scripts/run_sequence.py` | 多轮串行、初态检查、结果保存及轮间经验更新 |
| `recording.py` | 显式开启的紧凑重渲染状态；默认关闭 |

模型进程可以使用普通 Python；Isaac 通过显式 `ISAAC_PYTHON` 指向独立运行时。MCP 的线程处理只访问原生 IPC，不直接在线程中运行 Kit。API 凭据不传给物理/渲染子进程。每轮记录完整保存后才更新经验并开始下一轮。任务成功与否完全由所选原生评分生命周期确定。
