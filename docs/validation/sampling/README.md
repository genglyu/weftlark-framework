# 何时值得看一眼

2026-12-29 · [Sampling 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md) · [独立复算程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/hand_sampling.py) · [配对结果与输入摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/sampling/hand.json) · [Astra-hand 快照](https://github.com/genglyu/Astra-hand/tree/6a95ac857c041f40cb310d4553a8762cc5bd59eb)

**先问剩余动作能改变什么，再解释采样次数。** 固定腕转笔的 1,152 场中，至少 203 场在决定接法前已不可逆违规。局部程序对这些场次全部跳过拍摄。这个下界来自事后检查，不能作为模型当时已知道违规的证据。

本页只读 13 张已入库的仿真表。逐场按种子和条件匹配，核对分母、重复编号及安全、整圈、惯性段和接稳的联合判据。各组来自不同实验，不能把分母相加或跨组排名。早期评分没有协议执行记录。新版采样规则的时间试验使用单独的合成案例，没有补造历史中的授权、观测或回执。

## 从五类手部试验提取的约束

| 哪项假设受到检验 | 对照及逐场差异 | 对织翎的影响 |
| --- | --- | --- |
| [单帧识别](https://github.com/genglyu/Astra-hand/blob/6a95ac8/research/pen/THUMB_ONCE.md)是否有用 | 较强气流、1 ms 步长的同 128 场。原动作 49、重调固定 47、只调接笔时间 57、带图像选接法 65、错配图像 50。已有偏差检查中，重心向下偏一像素后降至 47 | 保留重调固定、错配对照及标定范围。这里没有证明比单独调时间稳定地更好 |
| [局部选择](https://github.com/genglyu/Astra-hand/blob/6a95ac8/research/pen/THUMB_ATTENTION.md)要不要视觉 | 第二批 1,536 对。每场一帧通过 995，局部规则拍 311 帧通过 1,003，挽回 10、退步 2 | 区分局部请求、实际拍摄和高层求助。保留旧版本条件，这批来自 0.1 |
| [传感器误差](https://github.com/genglyu/Astra-hand/blob/6a95ac8/research/pen/THUMB_RELIABLE.md)与动作漏救 | 同一批 768 个条件，固定一帧通过 497。线性漂移时拍 169 帧通过 499。快速漂移时拍 513 帧通过 494，三个退步种子 `1800055 / 1801113 / 1803116` 均没拍 | 分开估计输入质量、相对动作风险和任务结果。这一组仅对决策输入注入误差 |
| [位置内环也受扰](https://github.com/genglyu/Astra-hand/blob/6a95ac8/research/pen/THUMB_TIMING.md)时能否沿用判断 | 1,152 场。自主择时从 685 降至 545。受扰条件下固定 350 ms 通过 548。自主择时相对固定挽回 2、退步 5，拍 198 帧 | 记录误差进入哪条通路。采样窗口、有效干预时间、回退和动作表整体复测。不能从少拍 82.8% 推出成功率无损 |
| [交接及末端放行](https://github.com/genglyu/Astra-hand/blob/6a95ac8/research/weftlark/README.md)是否等于成功 | 见下方 224 场。碰撞后和首次交接越界后都出现过在线确认 | 保留阶段、全程历史和独立验收。没有退出证据不能凭在线完成信号交还 |

## 分开考察感知时间和动作时间

本节用 12 个独立的合成问题先比较 Rust 和 Python 的判定。按 350、360 ms 两个拍摄时刻，10、15、25 ms 三个处理延迟，6、7 ms 两种响应预算交叉。将 370 ms 作为接法选择时刻，取原动作库最早出现不同指令的 376 ms 作为保持原轨迹的保守边界。这里的 6 ms 和 7 ms 用于检验预算边界。它们和 25 ms 的可选观测寿命都是试验设定，未测量硬件响应。假设时钟误差为零，按时处理完成的图像质量合格。

随后按这张时间表重新查同一初态的已执行轨迹。已拍但来迟时采用配对的关节策略。原策略跳过的 954 场保留，另核实其接法和结果都与关节组相同。未重新积分物理环境或向运行者提供未来信息。

| 处理延迟 | 响应预算 | 赶上选择且可干预 | 选择时尚未就绪 | 来不及改变动作 | 配对通过数 |
| --- | --- | ---: | ---: | ---: | ---: |
| 10 ms | 6 ms | 198 | 0 | 0 | 545 / 1,152 |
| 15 ms | 6 ms | 80 | 118 | 0 | 529 / 1,152 |
| 25 ms | 6 ms | 0 | 198 | 0 | 521 / 1,152 |
| 10 ms | 7 ms | 0 | 0 | 198 | 未知 |

最后一行连备用动作是否赶得上也需重新核实，不能沿用旧分数。上表没有证明 376 ms 以后任何动作都无法补救。

## 恢复局部判断后还要检查什么

另核对了[拨笔前试探与异常复核](https://github.com/genglyu/Astra-hand/blob/6a95ac8/research/pen/THUMB_PROBE.md)。新策略正常组 768 场通过 669 场。102 次异常触发拍照并求助，其中 26 次核准拨笔、76 次选择接法。每次等待与复核合计 11 拍无新写入。移走笔和冲突支撑读数两个条件各 48 个初态，两种复核方式均暂缓拨笔。保留原任务未通过的结果，不能认定已经完成重规划。

另在同一批 48 个初态做短暂中断对照。在 90 ms 求助，101 ms 恢复局部判断，收到 `support.recheck` 的技能还要检查 105–109 ms 连续五次支撑。核对表中的五次最小值和最大值，读数都须在 0.12–0.155 N。中断持续至 96 或 104 ms，两组各从 0/48 提高到 42/48。持续至 107 或 125 ms，两组都不拨笔。轻重异常也均暂缓。初始穿透的 `miss` 组未用作拒绝有效的证据。所有时刻和阈值都属于该实验。

## 交接与任务结果

| 原始任务 | 物理通过且在线确认 | 漏确认 | 误放行 | 两者均否 |
| --- | ---: | ---: | ---: | ---: |
| 取笔五圈，仅 `run=sweep/sensor` | 136 | 16 | 11 | 29 |
| 三次交币 | 8 | 0 | 1 | 23 |

转笔的 `confirmed` 是 `success` 和 `sensor_stop` 的交集。交币的 `outcome=confirmed` 只有在线报告的含义。`desk/0` 在 8,121 ms 出现碰撞，`coin/slippery_coin_04` 首次交接偏离目标。终点报告不能抹去两项早先违规。上表的物理通过指历史仿真评分，224 场的协议结论都为 `unknown`。另见基础案例 `C4-03` 和 `C4-04`。

## 复核

使用含上述提交的 Astra-hand 本地仓库。只执行 `git show` 读取已提交的表，既不依赖该仓库当前工作树，也不装载任何手部脚本。去掉 `--check` 可打印所有结果、额外丢失的种子和源文件摘要。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --workspace --locked --release
python3 -B -m examples.hand_sampling ../Astra-hand --check docs/validation/sampling/hand.json
python3 -B protocol/conformance.py --sampling -- target/release/weftlark-sampling
python3 -B protocol/conformance.py --sampling -- python3 -B -m weftlark.sampling
```
