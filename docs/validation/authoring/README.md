# 让编程智能体制作工具，让局部技能保留解法

2026-12-29 · [体系设计](../../harness.zh-CN.md) · [Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) · [首轮结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/authoring/results.json) · [复现脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tools/check_authoring.sh) · [离线复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/audit.py)

**最值得迁移的是发现解法的工具。** 同一工具对两台惯量不同的合成滑台分别拟合，所选动作表在 36 个正常条件中全部通过。直接互换两张表只通过 3 个。另做负载变化试验，每组用 3 次本地标定再选表，通过 60/64。三张候选中固定使用成绩最好的一张，通过 37/64。

当前 Codex 会话同时开发了实验、分析工具和评估代码。作者工具只读导出的材料，任务工作区没有现场入口、评分真值或保留集。复测在独立进程用固定判据进行。开发者看过台架设计，这次验证只说明软件边界和这批条件下的结果。没有证明开发者盲测、不同人员的组织独立性、任意代码隔离、模型自主发现率或上线资格。

后续[Codex CLI 实际接入试验](../codex/README.md)单独调用模型生成新的工具，沿用这里的台架和判据，并在同等练习次数下扩大负载范围。下文记录最初的交互式研究，两次生成方式与证据各自独立。

## 什么由谁完成

| 角色 | 本轮实际工作 |
| --- | --- |
| 编程智能体 | 在最初没有技能或分析工具的工作区阅读 3 条阶跃轨迹，制作 [shape.py](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/reference/shape.py)。另写 [combine.py](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/reference/combine.py)，读取旧知识和旧候选，产生新的组合方案 |
| 工作区 | 收纳工具、按观测拟合的振荡半周期、预测误差、适用条件、反例和候选动作表。每次交付绑定任务说明、输入和当前选择 |
| [局部提供者](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/study.py) | 在本机体的仿真条件下逐表练习。合格表中选择最坏归一化误差最小的一张。提交一项 `memory` 变化。记录形成它的实验和未选中的方案 |
| [验收和选择](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/plan.py) | 比较基线与候选，保留真实的失败、未知和求助。Rust 检查选择历史。只改变独占仿真实验的下一次默认装载 |
| [局部执行](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/policy.py) | 固定播放器从新目标和记忆表生成整组位置命令，固定监测器检查位置和缺测。动作不调用模型。独立[评分器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/judge.py)检查真实仿真位置和速度 |

初始目标、评分方式、监测器、播放器和动作表格式预先给定。工具根据观测拟合二阶递推关系，将目标拆成不同时间的增量，比较一次消振、重复消振和不同平滑长度。每份知识记录保留可推翻假设的条件。有限差分速度只用于预测，验收另取仿真速度。没有更新语言模型的权重。这里的局部学习是经验选表，知识内化体现在能把预测关系转为后续可独立执行的动作。

## 台架、来源与判据

沿用[接口验证](../roboharness/README.md)中的 BinceQu 等人 [RoboHarness 932a6b1](https://github.com/BinceQu/RoboHarness/tree/932a6b11c04e432518743d6cabb0488d68804829)，直接使用两个原版 RobotClient、原版 DexEpisodeEvaluator 与 MuJoCo 3.10.0。自建的三方法服务只连接新建的独占仿真。每个 SDK 使用独立进程。给工具的轨迹经白名单导出，无需在作者环境运行仿真服务。此次没有启动公开任务服务器、官方排行榜评测、真机或其他项目实验。

- [A、B 两台合成滑台](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/bench.py) 分别使用 SharpaWave、ShadowHand 的客户端。名称只指客户端来源。两台都只有两根独立平移轴，基础质量分别为 80/125 g 与 155/210 g。零重力、从静止零位出发，刚度 17/23 N/m，阻尼 0.22/0.29 N·s/m。每次同时改变两根轴的质量比例。无随机数或渲染输入。
- 每个控制周期 50 ms，物理步长 2 ms。位置按 10 µm 量化。动作表每行两项，按目标的千分比缩放，取最近的 10 µm。总计 20 行，最后四行保持目标。单批最多 12 张表、消息最多 512 KiB 都是这项试验的预算。
- 850、900、950、1000 ms 四个采样点每轴误差均须不超过 300 µm，速度绝对值均须不超过 4000 µm/s。每个控制采样点的位置绝对值不超过 32 mm。未检查采样点之间的连续极值。
- 监测器只用下发前的量化位置。开环动作表可以被中断。零驱动增益时有回执却无法到位，预期第 17 次下发后求助并判失败。第 4 次下发后注入无读数，预期立即求助、任务结果未知。两种故障下都要禁止继续下发。故障试验通过是指识别和处置符合预期。
- 服务只随动作推进物理时间。中断时按最后一次实际推进的时刻完成交还。服务关闭且没有在途命令只证明该仿真资源退出。普通写入、过期证据和已经继续推进的回路不能使用暂停收尾路径。

## 一、从作者工作区到局部动作

两台各用 3 组输入，质量比例 0.95、1、1.05，原目标为 (12, −9) mm。工具分别给出 10、8 张候选，9、7 张通过全部练习。持有者按最大位置误差与最大速度各自除以限值后的较大值排序，再比较命令变化总量和原顺序。选中的两张表各 211 字节，字节数只含表。事后按照工具的预测做相同的误差排序，首选与实测选择一致。所以这组结果本身无法说明本地标定是否提高通过率。

每台用 6 个新质量比例与 3 个不同目标组合成 18 个正常条件，再加两个故障条件。两台各自通过全部 20 项比较。正常条件的最大位置误差分别为 8.23、16.85 µm，最大速度为 106.22、145.08 µm/s 以内。两台各有一次驱动失效判失败，一次观测中断判未知。

| 正常条件下的策略 | A 通过 / 18 | B 通过 / 18 | 合计 / 36 |
| --- | ---: | ---: | ---: |
| 原来的一次给足目标 | 0 | 0 | 0 |
| 接收者练习后选中的表 | 18 | 18 | 36 |
| 直接套用对方的表 | 0 | 3 | 3 |
| 12 拍匀速斜坡 | 0 | 0 | 0 |
| 16 拍五次多项式平滑运动 | 5 | 0 | 5 |

后三行是[追加对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/transfer.py)。另一台的旧交付会被拒绝。台架在另起的仿真中只移植表值，并重跑本机表作参照。两种平滑对照的 67 次失败中有 13 次没有局部求助，其中 7 次位置合格而速度超限，另 6 次最终位置超限。没有求助不足以判熟练。

[冷启动](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/cold.py)只复制已选行为、播放和验收程序、仿真适配器及运行库，仍需可信 SDK 与 MuJoCo 环境。新进程没有安装候选集、工具和笔记。另取 6 组条件通过 6/6。实验室随后回退到初始选择，这 6 组全部重新求助。

## 二、本地标定有多少价值

[新试验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/calibration.py)给作者两份历史候选与知识记录。作者用原预测各选一张表，再将两种消振响应与五拍移动平均组合成第三张表。没有提供这次负载的观测。三张表在标定前固定。实验另建仿真范围，绝大部分负载超出首轮适用域。

A 的基础质量分别乘以 0.8、1.0、1.2、1.4、1.6、1.8、2.0、2.2。每组先在 (9.5, −11.2) mm 目标上分别试每张表一次。选择器只读这 3 次评分。全部 8 组的选择都保存后才开始比较。每组使用 4 种新目标与相对基础质量上下 0.02 的两种变化。每个条件跑三张表，按保存的选择读取对应结果。一组无表可用时按整组未通过计，本次无弃用。

| 规则 | 通过 / 64 | 额外标定 |
| --- | ---: | ---: |
| 始终用 A 表 | 37 | 0 |
| 始终用 B 表 | 30 | 0 |
| 始终用组合表 | 36 | 0 |
| 每组先试三次再选表 | 60 | 24 |
| 事后知道每次结果再选表，作为这三张表的上界 | 60 | 无法部署 |

改善同时用到了现实条件的额外信息和 24 次标定成本。这里只比较三张固定表与同一批表中的局部选择。没有与获得相同信息的高层模型、自适应控制器或任意最优控制律比较。64 个条件共享 8 次分组选择，不能当作 64 次独立抽样。

## 三、验收失败重新触发工具使用

1. 最重组四次失败时，三张表均未通过，局部监测均未求助。独立验收拒绝了四次结果。失败保留在原比较中。
2. [复测方据此创建另一项任务](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/reopen.py)，在新的实验范围内给出三份阶跃轨迹和原始工具。复用 `shape.py` 生成 8 张候选。7 张通过练习，最后选中 207 字节的表。旧表只作仿真基线。
3. 另取 6 个质量比例和 4 个新目标。先前所选的 B 表通过 12/24，新表通过 24/24。两种故障另计，新表分别求助并判失败和未知。旧表 12 次普通失败中有 10 次局部未报警。新表通过不能证明监测缺陷消失。

## 复现与接入 Codex

本轮在当前交互式 Codex 会话内制作和运行了两个工具。保存后用独立脚本在空目录重跑，无需模型、联网或账号。未嵌套启动另一场 `codex exec`，也未部署 Agensh。初次在两个作者目录间复制同一工具。复现时第二个目录按交付摘要取回该工具。两种方式的表内容和结果一致，来源分别记作 `codex.interactive`、`reference.replay`。

准备可信的[原版 SDK 和评估器](../roboharness/README.md)、Rust 工具链、带 MuJoCo 的 Python 和离线构建依赖。在框架仓执行，指定新输出目录和本机绝对路径。

```sh
export ROBOHARNESS_ROOT=/path/to/RoboHarness
export WEFTLARK_SIM_PYTHON=/path/to/venv/bin/python
tools/check_authoring.sh build/authoring-lab
python3 -B -m examples.authoring.audit build/authoring-lab
```

单轮 591 场由初始 296 场、负载对照 216 场、再设计 79 场组成。初始组含 60 场采集与练习、80 场成对复测、12 场冷启动与回退和 144 场追加对照。再设计含 27 场采集与练习及 52 场成对复测。相同条件的多策略回放不增加独立条件数。原始记录保存在本机 `build/authoring-01` 和 `build/authoring-03`。使用 [audit.py](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/audit.py) 从命令、证据、选择历史与评分重查结果。

要尝试新解法，可以在构建后单独生成一个工作区。只把 `room` 交给作者，保留 `lab` 在受信接收侧。下面的命令展示接口。正式隔离需要分开挂载、限制授权与数据可见性。`workspace-write` 不能保证保留集对作者不可读。使用自己的智能体前，先确认获准向该服务提供工作区数据。

```sh
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
export MUJOCO_GL=egl
lab="$PWD/build/new-study"
room="$PWD/build/new-workspace"
"$WEFTLARK_SIM_PYTHON" -B -m examples.authoring.study "$ROBOHARNESS_ROOT" "$lab" prepare SharpaWave "$room"
```

在隔离的作者环境中可以直接用 Codex 打开 `room`。也可以使用 [Codex 的非交互命令](https://developers.openai.com/codex/noninteractive/)。模型只需按工作区任务创建候选，返回包由作者侧显式打包。

```sh
codex exec --cd "$room" --sandbox workspace-write --skip-git-repo-check --ephemeral \
  'Read AGENTS.md and TASK.md. Build and test your own tools. Leave the requested proposal.json.'
```

取得工作区导出的 `proposal.json` 后，在接收侧依次练习和复测。`--producer` 由接收方依据所见来源设置。只接受限额内的字节流。作者不得设置验收方或选择方。没有合格表或选中原表时，将这批结果记在 `declined/`。同一工作区可改进候选后重新练习。相同表组不会反复获得证据。只把一个候选送入留出复测。恢复测试会在这个实验档案里有意回退。

```sh
"$WEFTLARK_SIM_PYTHON" -B -m examples.authoring.study "$ROBOHARNESS_ROOT" "$lab" practice --producer codex.cli < proposal.json
"$WEFTLARK_SIM_PYTHON" -B -m examples.authoring.study "$ROBOHARNESS_ROOT" "$lab" review
"$WEFTLARK_SIM_PYTHON" -B -m examples.authoring.study "$ROBOHARNESS_ROOT" "$lab" restore
```
