# 等待建议时谁来维持运动

2026-12-29 · [协议 Transition 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) · [接入](../../framework.zh-CN.md#在等待期间维持局部闭环) · [逐组结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/summary.csv) · [引擎比较](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/comparison.json) · [模型超界](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/model-misses.csv) · [项目证据](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/projects.json)

**本组试验中，保持反馈的两条路径得到了相同的轨迹。** 等待 400 毫秒后，A 继续调节与平台在等待期代为调节，每个引擎都分别完成 16/16 场。若等待期保持初始的零驱动力，同样的 16 场都错过接手范围，4 场还越过了全程边界。普通 `ask` 完全可以配合合适的保持控制器。选择咨询的理由是局部闭环有能力继续维持动作。

同时有两个反例。撤销之后物体仍会运动。即使两个引擎给出相同任务结论，数值模型也可能遗漏实际轨迹。**PhysX 有 2/256 场越过预设的位置残差界限，全轨迹数值模型检查未通过。** 下文保留两个原始场次和额外复核。

## 控制路径与验收

一个 1 kg 的无阻尼滑台沿 X 轴移动。初始位置和速度的绝对值分别为 (4 mm, 75 mm/s) 或 (8 mm, 95 mm/s)，各取四种正负组合。无随机抽样。8 个初态 × 2 档物理步长 × 16 种情形 × 2 个引擎，共 512 场。相同条件成对比较，同一初态跨步长复用。各组包含故意制造的失效，汇总成功比例没有任务成功率含义。

- [控制与预测模型](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transition_model.py)以 10 ms 为一拍。编码器把位置、速度分别舍入到 1 μm、1 μm/s，命令为整数 mN。普通控制使用 `u = 16² (r − x) − 32 v`，其中长度以 mm 计。A 将参考位置保持在零。过渡历时至少 100 ms，参考位置分十拍升至 18 mm。B 按相同增益跟踪 18 mm。独立平台恢复使用增益 18² 和 36，参考位置为零。观测寿命为 24 ms。
- [仿真主机](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transition_host.py)按实际运行分别锁定环境和初态。每场只有一个委托。答复是指定时刻到达的一次推荐，不包含驱动命令。Rust [执行端](../../../examples/rust/wire/transition_lab.rs)使用真实的框架入口和模拟写入寄存器。每次写入、屏障及状态均与独立 Python 接收器比对。回执说明模拟写入已接受。物理推进在之后发生。主机和接收器同步执行，IPC 期间仿真时钟停住。
- 过渡选择的入口要求 `|x| ≤ 3.5 mm` 且 `|v| ≤ 40 mm/s`，并预留量化误差。还必须有已核算的过渡路线和前一拍责任解除依据。过渡开始后，要求从第 100 ms 起连续两次观测进入 `|x − 18| ≤ 3 mm` 且 `|v| ≤ 40 mm/s`，并有解除证明，才确认 B 接手。两类入口条件含义不同。
- 选择截止 620 ms，物理处置截止 1,320 ms，委托截止 1,500 ms。下次复核最多 10 ms，过渡最多 360 ms，恢复保留 500 ms。故最晚起步时刻为 **460 ms**。上层推荐在 450 ms 收到，460 ms 的新观测仍可使过渡开始。若推荐在 460 ms 才到，同拍观测不能使用。470 ms 已来不及保留完整余量，必须转入保护。早到的建议也可能因当前速度过大而等待。
- [场景与评分](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transition_lab.py)在开始过渡 550 ms 后对已确认接手的正常任务发出完成请求，再无驱动滑行 50 ms。中止后继续积分 500 ms。目标到位或恢复停稳分别相对 18 mm 和 0 mm 检查最后 50 ms 内每个物理采样点，要求位置误差 ≤1 mm、速度绝对值 ≤10 mm/s。全程边界为位置绝对值 ≤40 mm、速度绝对值 ≤400 mm/s。越界留下独立的 `violation`。退出另需屏障之后的独立证明。仿真真值供评分和离线复核使用，控制器接收编码器读数。

## 切换反例

每行数字均为**每个引擎**的结果，分母为该情形的 16 场。可在[汇总表](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/summary.csv)按情形查看最大位移。`max_post_mm` 指从最后一次普通控制结束的位置起算的最大绝对位移。

| 情形 | 观测结果 |
| --- | --- |
| 早答复、400 ms 咨询、450 ms 边界、平台维持的阻塞求助 | 各 16 场完成并退出。400 ms 两组在单个引擎内逐场物理轨迹完全相同，等待阶段分别由技能和平台承担 41 拍 |
| 460 ms 答复、沉默、旧支撑未证实 | 各 16 场都在 470 ms 转入恢复，任务未知。第三组已经收到建议，等待的是解除依据 |
| 80 ms 缺测、过渡首个候选提交前撤销 | 各 16 场均无过渡写入，恢复后退出。撤销组仍保留此前已提交的 A 动作 |
| 过渡 70 ms 或 100 ms 后撤销 | 各 16 场均由独立平台恢复，任务未知。两引擎中撤销后的最大位移分别不超过 2.15 和 4.58 mm |
| 扣住接手证明 | 16 场事后都进入过接手范围，均未放行 B。770 ms 过渡超时，随后恢复至原点 |
| 扣住退出证明 | 与 70 ms 撤销组的物理轨迹完全相同。16 场事后都停稳，但仍为 `retiring / unknown` |
| 同样在 70 ms 或 100 ms 撤销，另令制动失效 | 各 16 场都未恢复。70 ms 组在评分期内未越界，任务未知。100 ms 组全部越界，任务失败。两组均未交还 |
| 阻塞求助期间无驱动力 | 16 场均不能从当前位置切换。最终都停稳并可交还，任务保留 4 场失败及 12 场未知 |

每个引擎的退出阶段为 208 场 `closed`、48 场 `retiring`。恢复判定分别为 144 场通过、32 场失败、16 场缺证、64 场正常完成无须恢复。任务有 64 场成功、20 场失败、172 场未知。MuJoCo 普通写入 13,268 次，PhysX 为 13,266 次。平台保持和保护另计。

## 两个引擎与误差假设

MuJoCo 3.10.0 使用 RK4。Isaac Sim 6.3.0 中的 [PhysX 工作者](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/sim/physx_worker.py)使用离线 CPU 动力学，不渲染。两边都用 1 和 2 ms 步长，分别从自己的观测运行。256 对场景的任务结果、退出阶段、恢复判定及越界标志逐对一致。4 对早答复场景存在时间差，其中过渡起点有 2 对不同，实测接手时刻有 3 对不同，均相差 10 ms。两类差异有重叠。[逐项比较](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/comparison.json)保留程序摘要、引擎版本、初态和全部差异。

模型在采样点保留位置和速度误差的相关性。令 T 为控制周期，h 在 RK4 恒力模型中取零，在半隐式积分模型中取物理步长。使用 `v' = v + Tu`、`x' = x + Tv + T(T+h)u/2`。从过渡入口或恢复适用范围的初始矩形出发，逐拍传播线性反馈和量化误差，加入每拍任意前缀的位置残差 0.25 μm、速度残差 2 μm/s 的假设。检查区间内的速度和位移上界、力限幅、下一拍的恢复余量和终端停留区间。恢复适用范围为 `|x| ≤ 30 mm` 且 `|v| ≤ 190 mm/s`。失去反馈的反例可离开这一范围。计算使用浮点数，覆盖结论以模型和误差假设成立为前提。

[独立复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/check_transition.py)对每拍实际施加的力和全部物理子步检查残差。主动控制期间未见超界。撤销且制动失效后，PhysX 的 1 ms 组有 27 个采样点超界。初态 4 的 100 ms 撤销组从第 79 拍开始有 22 个点，初态 7 的 70 ms 撤销组从第 93 拍开始有 5 个点。最大位置残差约 0.275 μm。[全部超界点](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/model-misses.csv)均保留，原界限未调整。对应的两场恢复都失败，任务分别为失败和未知。

另用[无驱动短滑行](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transition_drift.py)隔离此现象。每场新建一个场景，单独滑行 10 ms。12 个初始距离 × 两个方向 × 四个速度 × 两档步长。速度含前述异常附近的样本，此组用于定位，不能估计故障概率。1 ms 时 20/96 超界，均为初始距离至少 31.25 mm、速度绝对值 65.18 或 96.05 mm/s 的组合。2 ms 时 0/96 超界。[逐场记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/drift.csv)中速度保持不变。尚未确认求解器内部原因或步长收敛。

## 三个领域项目给出的限制

[只读复核程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transition_evidence.py)和[来源摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transition/projects.json)按项目保留版本与分母。以下记录没有补造过渡时刻、授权或实机回执。

- **灵巧手**　Astra-hand `b949472` 的固定腕新样本为 160 对。1 kHz 位置内环不变，按需观察的主动调整和原位两组在 1 ms 下分别通过 40、25 场，0.5 ms 下为 15、50 场。前一组数字含离线分支选择。冻结 1 ms 的上层调整与拨笔选择后，主动组在 1、0.5、0.25 ms 下为 40、13、2 场，原 40 场只保留 1 场。旧配置的通过记录不能直接证明新配置仍能接手。另在人形机体原地等待的实验中，从夹稳姿态开始的 96 场在 1,700 ms 时仍有支撑，仅搭在拇指上的 96 场均已失去支撑。咨询前应先判断起手状态能否等到答案。
- **AGV**　工业单元符号仿真中，`cnc1.1` 在交接前撤销与提交后丢回执都保持未知，交接区仍被保留。前者盘在 A，后者第 8 拍的库存记录显示盘已到 B。新动作需要独立核对在途责任和实物归属。单资源咨询不能解除多车联锁。
- **AMBAC**　带载落脚 24 对记录中，原控制在 500、250 μs 下分别通过 5/12、9/12，带反馈修正均为 12/12。原控制另有 5 次撤销和 5 次否决，写入与回执计数相等也仍为未知。不能从这些记录推断中断后的姿态。另在接触组 `20270116` 十倍噪声条件下，固定试探 61/64 通过、3 场未知，调整及其半步长组各 64/64。它们是限定模型族的仿真，条件共用参数。

## 复核入口

下列命令从框架根目录运行。使用 Rust 2024 工具链和带 MuJoCo 3.10.0 的 Python。PhysX 另需[已经配置许可的本机环境](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/simulation.zh-CN.md)，可单独执行 MuJoCo 分支。输出目录必须是新目录，避免覆盖已有运行。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --workspace
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example transition_lab
python3 -B protocol/conformance.py --transition -- target/release/weftlark-transition
python3 -B protocol/conformance.py --transition -- python3 -B -m weftlark.transition
python3 -B -m tests.native.transition target/release/weftlark-transition

out=$(mktemp -d)
python3 -B -m examples.transition_lab --out "$out/mujoco"
python3 -B -m examples.transition_lab --physx --out "$out/physx"
python3 -B -m examples.transition_drift "$out/coast"
python3 -B -m examples.compare_transition "$out" "$out/paired"
python3 -B -m examples.check_transition "$out/mujoco" --replay target/release/examples/transition_lab
python3 -B -m examples.check_transition "$out/physx" --replay target/release/examples/transition_lab
```

默认审计核对原始结果、覆盖报告、回执、轨迹和证据，主动控制期间一旦超出模型便拒绝。加 `--strict-model` 要求连撤销后滑行也全部在界内，本组 PhysX 预期返回非零。加入 `--smoke` 的仿真入口只取一个初态与一个步长，保留全部 16 种情形。

本机目录为 `build/transition-validation/d5822fd/`。保留各引擎的运行归档、版本对象、逐场表和完整物理轨迹。Rust 二进制不同时应在新目录重跑，原始事件回放要求相同二进制。另在具有三个领域项目及本地输出的工作区运行 `python3 -B -m examples.transition_evidence` 核对历史材料。不同项目的本地扫描不属于独立框架的安装要求。

**验证范围**　一个执行资源、一份委托、预先核准的两种控制方式和一个过渡程序。没有训练、运行中更换技能版本、跨资源原子移交、现场服务接管、真机测试或硬实时承诺。模拟等待时长是注入的条件，不能用来估计上层模型实际推理耗时。
