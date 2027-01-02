# 车停稳了吗？让程序设计者自己寻找缺失的证据

[原停靠挑战](README.md) · [在应用里接入](../../../examples/feedback/README.md#evidence-window) · [分层计数](station-counts.csv) · [逐类转变](station-transitions.csv) · [Evidence Window 1](https://github.com/genglyu/weftlark-protocol/blob/115ec73cf31844a7dc696153c4cb581e4d82170b/profiles/execution/evidence-window-v1.md)

后续研究另问[沿用原车硬件能否判清](probe.md)，区分原输入、同帧增加参照和改变观察期限。

**原档没有这五次读数。** 只重算旧记录，3,072 次停靠中原先未决的 1,907 次仍然未决。按原初态和扰动重跑，仿真工位加装读头，能正确判清其中 **1,904 次**。保持原先的 36 条指令和 43 帧观测，全部 1,602 次实际成功、49 次已有成功确认和 1,116 次正确拒绝均保留。没有修复上一轮从初版变为 v2 时损失的动作能力。

**English summary.** A fresh design agent had the old program, simulator, development inputs and two rounds of counterexamples. It proposed a separate station scale and five post-motion readings. Replaying the same starts with the simulated instrument resolved 1,904 of 1,907 previous abstentions. Under every tested combination of bounded sensor errors, 1,893 were always resolved correctly. There were no observed false accepts, false rejects or regressions within that error model. A hidden 1 mm offset caused errors. This is a discrete simulation with no device or real-time validation.

## 谁在什么时候知道什么

2027-01-02。以原挑战的动作 2、验收 2 为基线，目标是解释原有未知，维持原任务、时限和两类错误判据。程序作者是一次新的编码智能体会话，未继承先前讨论。授权资料为原任务定义、模拟器和接口、v2 源码、512 个开发起点及两轮各 1,024 个挑战起点与原评分。只给出目标及可提出可实施改动的权限。没有给出旧报告、成对反例的解释、增设设备建议或数据精度。

作者在收到裁判反馈前，提出两种歧义和一套测量方案。独立裁判先冻结基线、三层抽样规则和新种子，后按首案冻结测量条件与十种对照。作者在开发材料上试了区间收窄和逐拍重算两个版本，只提交后者。开评前原 v2 源文件逐字节保留为候选程序前缀。分工依靠各会话的读取约定，未做进程级保密隔离。只有一次独立设计，不能估计其他模型自主发现这套方法的概率。

- **为什么原来的信息不够。** 在允许的整数范围内，起点平移、相机零偏反向平移，有时整条相机和编码器记录都不变。另一个问题在采样时序。编码器积分后，末拍仍可能发生外力，此时相机可能只看见更早的位置。
- **为什么选这五拍。** 每拍 50 ms，第 36 拍后断驱。第 39 至 42 拍必须每拍位置绝对值 ≤ 5 mm，速度绝对值 ≤ 0.5 mm/拍。按仿真积分规则，运动后的第 38 至 42 拍位置包含四个连续位移。独立零点约束绝对位置，末拍锁存也覆盖最后的外力。真实连续系统不能直接把这种位移当瞬时速度。
- **怎样从计数验收。** [读头](../../../examples/feedback/examples/docking/station/sensor.rs)只在 ±20 mm 内有效。每次报告 `round(10 × x) + e`，半格向远离零方向舍入。`x` 以 mm 表示，`e` 取 −1、0、1 格。有效计数的总位置误差界为 ±0.15 mm。缺失不给约束。动作程序看不到读头。仿真真值只在传感器生成器和独立评分侧使用。
- **如何处理多解。** [新验收程序](../../../examples/feedback/examples/docking/policies/station.rs)沿用原有相容动力学搜索。对每一组动力学，最后一个有效计数限制整数起点，随后按原顺序前向重算，核对每个计数、同一个相机偏差及原判据。所有相容解释都通过或都失败才能作出确定回答。混合结论保留未知，空集另报冲突。假设包括离散整数起点、固定外参、有限动力学参数和最多一次外力。

## 先分清判对和停准

两组各有常规、压力、条件变化三层，每层 1,024 个起点。新组另取同分布种子。测试集对作者未公开，原组已经在上轮使用。表中误放分母为真失败，误拒分母为真成功。

| 五拍取证 | 原未知 | 新确认成功 | 新确认失败 | 仍未知（真成 / 真败） | 误放 | 误拒 | 原正确转错或未知 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原组 | 1,907 | 1,552 | 352 | 1 / 2 | 0 / 1,470 | 0 / 1,602 | 0 / 1,165 |
| 新组 | 1,935 | 1,551 | 378 | 2 / 4 | 0 / 1,480 | 0 / 1,592 | 0 / 1,137 |

原组确认成功从 49 增至 1,601，新组从 39 增至 1,590。两组原有实际成功和失败均逐起点不变。独立裁判用另一份动力学实现按原指令复算指令对应的状态和逐帧输入。开发、挑战一、挑战二的未知分别从 424、1,024、851 减到 0、3、83。挑战参与过设计，不能并入留出。

**两种无新读数的对照。** 候选没有有效值时调用旧验收。另作事后消融，强制枚举原有全部候选起点并保留新程序的相机舍入复核，仍不给读头值。8,704 个起点只改变了第二批挑战的第 138、139 号，两次均由未知转为正确拒绝。两批 3,072 个起点的变化都需要新增读数。

## 多读几拍值得吗

同一行任务使用相同运动和相同误差序列。读头是被动设备，五拍方案在第 38 拍就开始锁存。第 42 拍才知道原判是否未知，所有起点都支付了取样成本。

| 原组条件 | 尝试 / 有效值 | 判清原未知 | 仍未知 |
| --- | ---: | ---: | ---: |
| 未采集 | 0 / 0 | 0 | 1,907 |
| 只读第 42 拍 | 3,072 / 2,841 | 1,455 | 452 |
| 只读第 41、42 拍 | 6,144 / 5,755 | 1,895 | 12 |
| 读五拍，末拍失效 | 15,360 / 11,962 | 1,424 | 483 |
| 读五拍，全部失效 | 15,360 / 0 | 0 | 1,907 |
| 五拍按约定误差采集 | 15,360 / 14,803 | 1,904 | 3 |

两拍节省 60% 的采集次数，代价是原组多 9 个未知，新组多 7 个。这个比较只对冻结分布成立。五个有符号 16 位计数加五位有效标志，紧凑打包需 11 字节，未计身份、时钟、校验和传输开销。作者在本机对开发和挑战的 2,560 条已生成记录重复三轮，单批验收耗时中位数从 49.83 增至 77.96 ms。这里没有增加运动拍，额外验收计算仍有成本。仿真假定同步、同拍可读、软件耗时不推进仿真时钟。未证明设备采集、处理或制动能及时完成。

## 判不清时能否给出反例

对于原组剩下的三例和新组剩下的六例，裁判都找到了同层合法成败对。[九对回归](../../../examples/feedback/examples/docking/station.rs)分别重跑两次，逐帧核对相机、编码器、指令和五个读头值。其中四对连读头噪声序列也相同。原压力组第 211 号仅将滑行速度保留系数从 0.64 改成 0.63，五个读数仍为 50、50、50、49、51。四拍最大位置误差却从 5.007927 变为 4.996796 mm，刚好跨过判据。对这份输入强行给出确定答案，必在其中一种情形下出错。诊断反例没有加入评分分母。

**事后穷举读头误差。** 对每个起点固定其他条件，遍历五拍全部 3⁵ 种误差，量程外仍缺测。两组合计 1,492,992 次验收，计入量程外产生的相同输入。每个起点只计一次，原有确定答案全部保留，无误放或误拒。穷举限于读头误差，其他输入仍是抽样。

| 原判未知 | 243 种都判对 | 有的仍未知 | 每种都未知 |
| --- | ---: | ---: | ---: |
| 原组 1,907 | 1,893 | 12 | 2 |
| 新组 1,935 | 1,919 | 14 | 2 |

新条件变化组第 724 号在固定正、负偏差下都能判对，逐拍改变误差却有 6 种组合给出未知。只测两个端点会漏掉这种情况。

**误差假设失效。** 把每拍误差换成未报告的固定 +1 mm，原组出现 37 次误放和 37 次误拒。换成 −1 mm 则有 28 次误放和 50 次误拒。这两个条件故意违反声明，不能用于正常放行。空集告警能发现部分矛盾，偏差也可能让错误解释独自留下。必须独立核实基准、锁存相位与误差界。标定无据时停止引用该组证据。没有设备部署、标定或换版许可。

## 复现

在 Rust 仓根使用支持 2024 edition 和 let 链的工具链。本次复核使用 rustc 和 Cargo 1.101.0，未测最低版本。示例无需外部包。以下完整审计另需 Python 3.10+ 标准库，协议投影需要固定的协议子模块。

```sh
cargo build --locked --release --offline --manifest-path examples/feedback/Cargo.toml --example docking --target-dir target
target/release/examples/docking --station holdout
target/release/examples/docking --station fresh
cargo test --locked --release --offline --manifest-path examples/feedback/Cargo.toml --example docking
python3 -B tools/checks/docking.py --audit-station target/release/examples/docking
python3 -B tools/checks/docking.py --audit-sweep target/release/examples/docking
python3 -B protocol/checks/test_evidence_window.py -- target/release/examples/docking --check-window
```

`--station` 后可选 `practice / round1 / round2 / holdout / fresh`，默认 `holdout`。挑战输入沿用[生成器](../../../tools/checks/docking.py)，例如 `python3 -B tools/checks/docking.py round1 | target/release/examples/docking --station round1`。末尾加 `--cases` 导出逐场读数和新旧回答，`--recheck` 仅做相机复核，`--sweep` 输出每个起点在 243 种误差下的三值计数。`--cases` 中缺值为空，`conflicts` 在汇总时也计入未知，`lost_correct` 同时统计原正确通过和正确拒绝的损失。

原输入沿用[上一轮生成规则](README.md#复现)。新组种子 `0xef7395d5b729ff6c`，分层顺序不变。独立读头噪声流为 SplitMix64，种子 `0xffa18dc78a62e0c5`。按上述五批顺序每个起点依次取五次，故障和缺测照常消耗。同一起点各种模式共用噪声，固定偏差组以指定值替代。所有结果是已公开的复测材料。

程序作者的冻结候选 SHA-256 为 `605bf5585a3522bdd4e943f69db51414ae5d37ad41e467de3c9cd37fa8d56bce`。公开示例复用原搜索和监督库，按输出核对。Linux、rustc 1.101.0 下，十种条件共 87,040 项、8,704 次相机复核、两组合计 6,144 行穷举计数分别与独立裁判逐字节相同。摘要和表格核对见[开发检查器](../../../tools/checks/docking.py)。这验证冻结程序的结果，不复现智能体的设计过程。
