# 任务、环境与测评命令

公开编号用于配置与经验池；运行源编号仅用于原生资源和评分。

链路：`config.task` → 官方 `public_to_runtime` → `scenes/<运行源编号>/task.json` → 原生 `load_environment(spec)` → `model.mjb`/冻结初态 → `SceneScoringObserver(env.task.id)` → `TaskScorer(env.task.id)` → 原生 `_scored_outcome`。不按公开编号直接拼接原生任务目录。

MuJoCo加载真实模型和物理状态，Isaac按同一运行编号加载任务USD；全部任务使用GR00T WBC。默认评分采用Benchmark 的原生阶段评分规则，适配层负责精简记录和生命周期。

共40个任务、129个评分阶段。I01–I03使用官方 `factory_scoring_20261123` 物理观察器，其余使用主观察器。运行前需安装对应任务的场景资产。

| 公开编号 | 任务指令（原生rubric） | 场景 | 环境目录/评分任务键 | 原生阶段 | 测评命令 |
|---|---|---|---|---|---|
| H01 | 抱起桌面上的纸箱 | reference_apartment | H01 | H01-01～H01-03 | `run_task H01` |
| H02 | 把桌上的碗放进厨房水池 | reference_apartment | H02 | H02-01～H02-03 | `run_task H02` |
| H03 | 握住灶台上平底锅的把手，将锅放到身后的餐桌上并松手 | reference_apartment | H03 | H03-01～H03-03 | `run_task H03` |
| H04 | 弯腰打开洗衣机门 | reference_apartment | H07 | H07-01～H07-03 | `run_task H04` |
| H05 | 扶正倾倒的洗手液瓶 | reference_apartment | H04 | H04-01～H04-03 | `run_task H05` |
| H06 | 抓起床上直立的小熊玩偶，放到旁边桌上 | reference_apartment | H05 | H05-01～H05-03 | `run_task H06` |
| H07 | 把餐桌水杯搬到客厅沙发边几 | reference_apartment | H06 | H06-01～H06-03 | `run_task H07` |
| H08 | 打开冰箱，取出苹果放进水池 | reference_apartment | H08 | H08-01～H08-04 | `run_task H08` |
| H09 | 拿起桌上瓶子，脚踩垃圾桶踏板，将瓶子投入桶内 | reference_apartment | H10 | H10-01～H10-04 | `run_task H09` |
| H10 | 将左侧台灯桌上的小熊玩偶放入凳子上的收纳箱，再双臂抱箱放到书桌上 | reference_apartment | H09 | H09-01～H09-04 | `run_task H10` |
| O01 | 把桌上白板擦磁吸到白板 | office | O03 | O03-01～O03-03 | `run_task O01` |
| O02 | 把桌上胶带卷放进收纳筐 | office | O01 | O01-01～O01-03 | `run_task O02` |
| O03 | 从桌上抓起马克笔 | office | O02 | O02-01 | `run_task O03` |
| O04 | 取出斜靠的文件盒，放到办公桌 | office | O04 | O04-01～O04-03 | `run_task O04` |
| O05 | 双手抱起三层抽屉柜上的收纳筐，放到前方三把绿色椅子围着的会议桌上，放稳并松手 | office | O05 | O05-01～O05-03 | `run_task O05` |
| O06 | 打开左侧靠墙木质打印机桌柜的右抽屉，拿出大号订书机 | office | O08 | O08-01～O08-03 | `run_task O06` |
| O07 | 推动靠窗工位的轮式人体工学椅到另一办公桌 | office | O06 | O06-01～O06-03 | `run_task O07` |
| O08 | 打开文件柜，单手取出文件盒 | office | O07 | O07-01～O07-03 | `run_task O08` |
| O09 | 拿起桌上的白板擦，擦除白板上的 Robot | office | O10 | O10-01～O10-03 | `run_task O09` |
| O10 | 捡起地上轻靠垫，放到会议椅 | office | O09 | O09-01～O09-03 | `run_task O10` |
| R01 | 用扫码枪扫描箱子顶部条形码，光轴有效命中即可。 | retail | R08 | R08-01 | `run_task R01` |
| R02 | 抓住并提起购物篮 | retail | R03 | R03-01～R03-03 | `run_task R02` |
| R03 | 把柜台盒装商品放进旁边购物篮 | retail | R01 | R01-01～R01-03 | `run_task R03` |
| R04 | 把货架瓶装饮料放进旁边购物篮 | retail | R02 | R02-01～R02-03 | `run_task R04` |
| R05 | 从靠近收银台的一排货架取盒装商品，放到收银台 | retail | R04 | R04-01～R04-03 | `run_task R05` |
| R06 | 把柜台饮料放到身后货架的预留空位 | retail | R05 | R05-01～R05-04 | `run_task R06` |
| R07 | 弯腰提起地上购物篮，放到收银台 | retail | R06 | R06-01～R06-04 | `run_task R07` |
| R08 | 打开带把手冰柜门，取饮料放到柜台 | retail | R07 | R07-01～R07-04 | `run_task R08` |
| R09 | 弯腰取出货架最下层盒装商品，放到靠墙购物篮里 | retail | R09 | R09-01～R09-03 | `run_task R09` |
| R10 | 将购物车推到收银台停靠区，将车内两个盒装商品放到收银台 | retail | R10 | R10-01～R10-06 | `run_task R10` |
| I01 | 从面对靠右墙零件桌时左侧的带毂链轮宽浅料盒中取出一个平放零件，放入旁边唯一小推车上的接收盒 | factory | I01 | I01-01～I01-03 | `run_task I01` |
| I02 | 从面对靠右墙零件桌时左侧的多孔气动歧管宽浅料盒中取出一个平放零件，放入旁边唯一小推车上的接收盒 | factory | I02 | I02-01～I02-03 | `run_task I02` |
| I03 | 从面对靠右墙零件桌时左侧的桥形安装架宽浅料盒中取出一个平放零件，放入旁边唯一小推车上的接收盒 | factory | I03 | I03-01～I03-03 | `run_task I03` |
| I04 | 打开门并进入仓库 | factory | I06 | I06-01～I06-03 | `run_task I04` |
| I05 | 把货架纸箱抱到传送带 | factory | I04 | I04-01～I04-03 | `run_task I05` |
| I06 | 从传送带右侧双臂抱起中号纸箱，放到右侧货柜第二层的预留空位 | factory | I05 | I05-01～I05-04 | `run_task I06` |
| I07 | 抱起码垛上的中号纸箱，放到货架上 | factory | I07 | I07-01～I07-03 | `run_task I07` |
| I08 | 推四轮手推车到传送带旁 | factory | I08 | I08-01～I08-03 | `run_task I08` |
| I09 | 三个零件依次入筐，筐放双层小车上层，再推车到零件桌旁 | factory | I09 | I09-01～I09-06 | `run_task I09` |
| I10 | 双臂抱起传送带最左端的中号纸箱，搬到码垛右上角朝俯视图上方边缘外移10厘米的最上层指定空位，放稳并松手 | factory | I10 | I10-01～I10-03 | `run_task I10` |

## 命令前提与配置

先按 [安装指南](INSTALL.md) 下载/组装场景、配置API环境变量和Isaac Python，并为每个任务准备两条专家经验的bank.json。下面的 `/absolute/...` 都需替换；它们不是已创建的本地配置或经验库。

每个 `/absolute/configs/<公开编号>.local.json` 复制 `configs/h01.example.json` 后修改以下字段，其余预算/GR00T/阶段评分设置保留：

```json
{
  "task": "H09",
  "benchmark_bundle": "/absolute/workspace/full40-delivery/bundle",
  "scenes": "/absolute/workspace/physics/full40",
  "experience_bank": "/absolute/experience/H09/bank.json"
}
```

这是需要修改的字段节选，不是完整配置。这里 `task` 与经验库都必须是公开编号 H09，不能改成H10；程序自己加载原生H10。`trial` 沿用示例槽位1，每轮新建物理环境并恢复同一冻结初态。

先只读检查资源绑定（不启动模型或推进物理）：

```bash
roboexperience-dojo inspect-benchmark \
  --bundle /absolute/workspace/full40-delivery/bundle \
  --scenes /absolute/workspace/physics/full40 --task H09 --trial 1
```

上表命令使用下面的函数；先设置实际路径，且输出批次目录必须不存在：

```bash
export ISAAC_PYTHON="/absolute/path/to/isaac/python"
run_task() {
  python scripts/run_sequence.py \
    --config "/absolute/configs/$1.local.json" \
    --output "/absolute/runs/$1/batch-001" \
    --rounds 20 --isaac-python "$ISAAC_PYTHON"
}
# 例如：run_task H09
```

请在本项目根目录执行上述命令。默认每轮250次模型请求、9000控制步（180秒）、无任务墙钟上限；RTX实时渲染；重渲染材料默认关闭。

多轮、续测和模型入口会检查经验池与任务编号是否一致。运行后可通过 `binding.json`、`provenance.json` 和 `result.json` 查看实际加载的任务、环境和评分结果。
