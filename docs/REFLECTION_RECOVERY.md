# 经验生成中断后的恢复

多轮评测在每轮仿真结束后生成 lessons，并将有效成功或失败经历加入任务经验库。若仿真结果已完整保存，但模型请求或经验更新中断，可以恢复这一阶段，再继续剩余轮次。

## 适用条件

- 批次已有 `protocol.json`，记录原定配置和轮数。
- 已执行轮次具有完整的 `result.json` 和 `SEALED.json`。
- 待处理结果为 `PASS`、`FAIL` 或 `BUDGET_EXHAUSTED`。
- 对应的决策图像、动作记录和经验库仍可读取。
- 原评测进程已退出，模型 API 和 Isaac Python 已配置。

恢复程序会检查结果、经验库和运行配置是否对应。记录不完整、执行状态不确定或代码变更不兼容时，会停止并提示错误。

## 恢复命令

在本项目根目录、已配置 API 环境变量的策略 Python 环境中运行：

```bash
python scripts/resume_sequence.py \
  --output /absolute/runs/H01/batch-001 \
  --isaac-python "$ISAAC_PYTHON"
```

程序先处理尚未完成的 lessons 和经验更新，再启动下一轮环境。已完成的物理轮次不会重新执行；已加入经验库的经历也不会重复添加。同一批次只允许一个恢复进程。

## 查看处理状态

```bash
python -m json.tool /absolute/runs/H01/batch-001/status.json
```

| 文件或目录 | 用途 |
|---|---|
| `reflection/` | lessons 请求、返回内容和证据引用 |
| `reflection/recovery-*` | 后续恢复请求的记录 |
| `transport.json` | 区分连接、上传、等待响应和接收响应 |
| `online-update.json` | 经验更新是否完成、下一轮使用哪个经验库 |
| `results.json` | 已完成轮次的结果 |

轮后图像在传输时进行压缩，原始证据图保留。上传和响应等待分别记录，上传完成不等于模型已经生成结果。失败请求的记录保留，便于定位问题。

恢复入口用于已保存结果后的经验更新中断，不自动补跑无效或未完整记录的物理轮次。
