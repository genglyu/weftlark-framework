# Use 2 · 写入前后的连续条件复核

[协议](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) · [字段表](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.json) · [Rust 核心](../../../src/usage/guard.rs) · [Rust 回放](../../../crates/wire/src/usage.rs) · [Python 回放](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/lifecycle_peer.py) · [目录通知晚到的反例](../hotplug/write-gap.md)

**2026-12-30　织翎 0.2，协议 `8044411`，离线合成。** 如果 50 ns 时条件成立，最迟到 60 ns 才会写入，执行端如何判断缺了哪段证据？以下检查把历史观测、未来保护、写入事实和后续监督分开核对。所有时刻和回执由案例构造，没有设备写入。协议从 `55ec57a` 到本版补充了 C3 派发和 C4 退出的核查要求，Use 2 的字段表和手工标注未变。

## 1　两种实现读取同一份手工标注

[协议案例](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2-cases.json)预先给出每份输入的期望决定及写入报告。[检查器](https://github.com/genglyu/weftlark-protocol/blob/main/conformance.py)展开字段改动和摘要引用，不调用任一框架实现来生成答案。Rust 和独立 Python 各符合 **116/116** 项预期。37 份必须拒绝为 `invalid_use`，另外 79 份的首次检查为 26 通过、20 失败、33 未知。[协议自检](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_use2.py)另核对理由覆盖和标识归属。

| 案例 | 改变的条件 | 两种实现的结果 |
| --- | --- | --- |
| USE2-01 | 上游连续观测到 50 ns，检查到写入耗时上界为 10 ns，保护在 61 ns 到期 | 允许继续，60 ns 的合成写入得到确认，两次监督通过 |
| USE2-05 | 保护在 60 ns 到期，记录却显示 55 ns 已经写入 | 排他终点未覆盖最迟写入，初查为 `guard_uncovered`。保留 `written / denied`，较早的写入不能补发许可 |
| USE2-20、21 | 在 50 ns 核查，观测分别止于 49、51 ns | 两者都是 `guard_gap`。前者少了 1 ns，后者声称看到了未来 |
| USE2-45 | 首次写入获确认，监督时授权中断 | 先报 `guard_lost`，随后为 `inactive`，恢复不能重启旧候选 |

同轮 Use 1 的 74 个原有案例也分别通过。端口显式选择版本。已选 Use 2 的端口在缺证后禁止退回 Use 1 重试。

## 2　生成记录与故障组合

[交叉复核程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/use2.py)保留 [Use 1 案例 USE-01](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v1-cases.json) 的事实、首用与三次监督，重新生成 Use 2 意图、守卫和证据。每项都比较两种实现返回的完整记录，拒绝重复键，区分布尔值与整数。生成过程枚举固定取值，没有随机抽样。

| 分组 | 输入数 | 核对方式 |
| --- | ---: | --- |
| 观测和保护端点 | 108 | 三个时间偏移 × 四个检查点 × 观测终点与保护终点各取临界值及前后 1 ns。偏移为 0、2⁵³ + 1、2⁶³ − 1 − 100,000,000 ns |
| 同源长名称 | 9 | 2、257、1,024 个同前缀长名，各加两个短名并逆序插入。分别测试全通过、最后一个长名缺证、多项故障并存 |
| 版本或字段错误 | 4 | Use 1 记录、错误版本、重复键和未安装的名称均被拒绝 |
| [逐字段替换](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/lifecycle.py) | 2,052 | 在含三个守卫的记录中逐项填入空值、布尔值、容器或数值边界等，逐条比较两种实现 |

以上 **2,173** 条回复一致。前三组另有独立预期，逐字段替换组只核对实现间的一致性。反向再把完整 Use 2 记录和只改回版本号的记录交给 Use 1，两种实现都拒绝这 2 条输入。

**多故障优先级另计。** 三个同源守卫各有八种状态，首用或三次监督中任选一次注入，共 `8³ × 4 = 2,048` 组。每个守卫还可带有优先级较低的缺陷。独立判据从预设故障中先取已知失败，再取未知，同级按原始 ASCII 名称取最小项。两种实现与独立判据逐项相符。

- 在注入点，`guard_changed` 与 `guard_lost` 各 592 次。缺报告、只查目录、观测区间有误、连续性未知、后续保护不足各 172 次。四组无故障。
- 511 组在首次检查时拒绝，但所给记录仍声称写入，均为 `written / denied`。其余 1,537 组的首次写入均获确认，后续故障保留这个事实。故障后再给齐证据，剩余监督仍为 `inactive`。
- 通过的检查按原事实与监督期限核对 `next_ns`，依次为 50、58、65、72 ms。拒绝时核对具体条件名且无下一次期限。

这些数量是输入组合次数。各组复用同一基础记录，不能据此估计现场故障率或最大容量。

## 3　宿主如何核对已选依赖

[宿主接入测试](../../../crates/wire/tests/guarded_host.rs)的 8 项基础测试均通过。[安装入口](../../../crates/wire/src/membership/host/guarded.rs)沿[合成接球方案](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1-cases.json)逐一核对五个步骤。`catch` 和 `memory` 使用快照，`jaw`、`bridge` 和上游相机的只读 `beam` 需要持续证据。将直接声明写入资源 `hand.left` 的 `jaw` 误分为快照，安装即被拒绝。

目录可访问时，仅有相机目录读数仍会被拒绝，执行端回调不会运行。即使回调成功，缺少写入回执时结果仍为 `unknown / unobserved`，不能开始监督。已确认写入后，上游在 130 ns 缺证，监督报告 `guard_missing` 并返回完整的上游长名。131 ns 恢复仍为 `inactive`。

下表四种情况下，`Host::access` 在检查时均成功。相机成员何时到期会改变最终判断。首次还要覆盖完整动作周期，监督只计算本次处置的耗时上界。

| 检查 | 必须覆盖到 | 到此刻即到期 | 晚 1 ns 到期 |
| --- | --- | --- | --- |
| 首次使用 | 100 + 14 + 3 = 117 ns | 拒绝 | 118 ns 通过 |
| 监督 | 120 + 14 = 134 ns | 拒绝 | 135 ns 通过 |

在 118 ns 到期的这个例子中，单看 Use 的事实和监督周期，首次检查给出的 `next_ns` 是 140 ns。若等到那时才唤醒，成员早已到期。调度还须跟踪 `Host::next_deadline()` 和独立保护的期限，给处置生效留足时间。

被拒后给同一成员续期，旧候选仍为 `inactive`。另一个宿主持有相同组合摘要也不能使用原绑定。相机退出后任务保留原占用。以上均为本机被动回调，未检查真实相机和驱动。

## 4　C3 候选的原始时限、取消和 C4 证据

[原生接口](../../../tests/guarded_usage.rs)的 6 项检查覆盖安装错误、三种保护方式、整数上界、冲突顺序、监督中断和事实过期。[使用边界测试](../../../tests/usage.rs)保留原有 6 项，另加以下 6 项 C3、C4 场景。禁用默认特性后，调试与发布构建均通过。平台用内存记录模拟提交和处置。

| 输入和动作 | 预期与实测 |
| --- | --- |
| 委托区间为 `[10, 120)` ns。样本时间 14 ± 2 ns，寿命 10 ns，16 ns 收到，17 ns 接受候选，候选在 60 ns 到期 | [`Resource::pending_window`](../../../src/runtime.rs) 返回原委托区间和 22 ns 的采样截止。20 ns 提交、周期 2 ns，因恰好触及 22 ns 而报 `StaleSample`。到期后读取原窗口不会续期。新样本到达即清除旧候选 |
| 最早采样为 `MAX_TIME − 14`，寿命为 `MAX_TIME` | 原始采样截止为 `u64::MAX − 15`。该值可超过时钟范围，候选和委托仍各自受限。动作正好结束于委托截止时被拒绝 |
| 依次改动资源、任务、代次或序号，然后用完整键取消候选 2 | [`Endpoint::cancel_candidate`](../../../src/binding.rs) 仅在第一次精确匹配时返回真。提交 2 报 `NoCandidate`，重提 2 报 `SequenceOrder`。提交 3 后，动作期间取消后继 4 仍可确认 3。平台仅收到 3，取消没有触发额外动作或处置 |
| 第 7 代撤销并凭退出证据关闭，第 8 代以相同序号 1 重新提交候选 | 迟到的第 7 代取消请求未移除新候选。平台只收到第 8 代的提交和第 7 代的撤销处置 |
| `deliver_after` 附加占用到 7 ns | 6 ns 提交被拒，7 ns 通过，动作到 9 ns 结束。8 ns 提交后继时，即使传入的附加期限是 0、7 或 8 ns，仍报 `Overlap` |
| 本地动作到 6 ns 结束，附加期限为 7 ns。9 ns 收到证据 | 采样为 7 ± 1 ns 时，最早时刻为 6 ns，验收和退出均报 `EarlyProof`，仍可记入违规。误差为零时两者通过。附加期限为零时也不能用 5 ns 的证据提前验收或退出 |

`occupied_until_ns` 由受信调用方逐次提供。最终验收和退出同时要求采样下界不早于处置屏障、本地动作结束时刻及附加期限。记录违规仍须满足来源、时序和新鲜度约束。

## 5　把宿主和 C3 写入端连起来

[写入端测试](../../../crates/wire/tests/guarded_host/writer.rs)用[受保护的写入端](../../../crates/wire/src/membership/host/guarded/writer.rs)封装两轴 C3 接收器。合成夹爪以 `[7, -11]` µm 为位置候选，动作周期为 3 ns。分别核对最后检查时刻 `b`、提交给模拟平台的时刻 `d` 和回执所称的写入时刻 `w`。

调试与发布构建分别通过 `guarded_host` 的 **40/40** 项。按 Rust 测试函数计数，第 3 节的宿主基础检查占 8 项，写入端主文件 20 项，跨代回执和隔离 5 项，重复报告 2 项，异常回调 5 项。下表和后续说明选取其中的关键分支。

**安装与占用。** 同一宿主上，成员 `kit` 第 1 代已安装 `hand.left`，重复安装得到 `Collision`，即使已丢弃原写入端也一样。该成员可另装 `hand.right`。离开后以第 2 代加入，可以重新安装左手写入端，原组合 `grip` 的占用仍在。这项检查只覆盖单个宿主内的成员代次和资源名。它不能证明不同宿主、进程或设备别名背后只有一个物理写入端。

| 测试条件 | 结果 |
| --- | --- |
| 交换轴序、删掉一轴或换用其他委托和动作序号 | 即使新意图有独立批准，仍不能匹配原候选。直接送入 `Event::Commit` 被拒绝 |
| `b = 100` ns，耗时上界 14 ns | `d = 100`、114 ns 时各调用平台一次，99、115 ns 时不调用。迟到的有效读时仍会推进 C3 时钟 |
| 采样在 100 ns，`d = 100` ns | 寿命 17 ns 时拒绝，18 ns 时通过。即使本次提交很快，样本仍需覆盖最迟使用加完整动作周期，即 117 ns |
| `d = 114` ns，回执缺失或声称 `w = 113` ns | 分别报未知和 `WrittenBeforeDispatch`。两者均不能进入监督 |
| `d = 100` ns，105 ns 撤销，107 ns 平台再次否决 | 迟到回执中的 `w = 103`、104 ns 可确认早先的写入，105、106 ns 与第一次撤销冲突。所有情况都停止监督并保留占用 |
| `d = 100` ns，`w = 110` ns | 下一候选在 112 ns 提交被拒，113 ns 才通过。动作间隔从回执中的写入点计算 |
| `w = 114` ns，动作在 117 ns 结束 | 监督截止为 116 或 117 ns，下一候选均被阻止。截止为 118 ns 时可继续。原截止恰为 117 ns，在 114 ns 成功复核并延长监督也可继续 |

**验收与退出分开。** 若 `w = 110` ns 已确认，C4 证据的采样下界须达到 113 ns。没有回执时按最迟可能写入的 114 ns 加完整周期，直到 117 ns 才能接受独立退出证据，任务结果仍保留未知。两组分别测试早 1 ns、恰在边界但有 ±1 ns 误差，以及恰在边界且无误差。只有最后一种达到了相应的下界。即使这个执行端已退出，宿主仍保留 `hand.left` 的组合占用。

在迟到回执例中，115 ns 收到采于 113 ns 的证据。此时缺少写入确认，验收和退出都未通过。随后回执确认 110 ns 已写入。在 116 ns 重核同一份证据即可通过，模拟平台总共只被调用一次。

**意外写入的时刻未知。** 前一候选已获确认，后一候选因监视缺证被拒，独立记录却声称发生了写入且没有时刻。写入端保留 `written / denied`，禁止沿用前一次的确认验收或退出。补齐同一意图的写入时刻后，修正前的证据仍不能清场。模拟补报 137 和 139 ns 两种写入，分别以 141 和 142 ns 采集的新证据完成退出，结果仍为未知。模拟平台只收过第一条命令，第二条冲突记录由测试构造。

**退出后收到旧回执。** [换代测试](../../../crates/wire/tests/guarded_host/writer/late.rs)让第 7 代在 111 ns 结束任务，117 ns 凭独立证据退出。119 ns 核对迟到的写入记录。第 8 代可能已受理，也可能还没受理。两种顺序下分别检验以下两种写入时刻。

- `w = 110` ns 在结束任务之前。旧写入获确认，第 8 代可在 119 ns 提交，模拟平台共收到两次命令。
- `w = 118` ns 与旧退出记录冲突，动作还会占用至 121 ns。写入端和同一宿主都隔离 `hand.left`，`access` 与 `prepare_use` 报 `Isolated`。新委托和已准备的候选都不能继续。若新委托已受理，仍可撤销并凭独立证据退出，隔离保持。宿主未隔离 `hand.right`，原组合的占用仍在，模拟平台共收到一次命令。

另将旧成员移除，在 118 ns 提交全组清场材料，再以新成员实例绑定任务 `next`。将同一冲突分别放在首次检查取证、派发读时钟和启动后监督取证的回调里。前两种情况均在提交前拒绝，第三种保留已发生的提交并拒绝本次监督。新平台分别被调用 0、0、1 次。三种情况下资源仍由 `next` 占用。

若原对象已回收，受信管理端可显式调用 [`Host::isolate`](../../../crates/wire/src/membership/host.rs)。对 `hand.left` 首次调用返回真，重复调用返回假。使用左手的 `next` 被拒，共用相机但不使用左手的 `inspect` 仍可访问。另建宿主，在成员加入前导入同一隔离记录，也能拒绝安装左手并允许安装右手。这两项都由测试显式传入资源名，没有验证持久化存储、跨宿主传播或实际停机。

**旧回执的写入时刻早于退出，也要检查动作区间。** [两项重复报告测试](../../../crates/wire/tests/guarded_host/writer/reports.rs)分别先报未知、先报 `w = 100` ns，凭独立证据于 125、103 ns 退出。随后补报或改报的时刻为 124、102 ns，加上周期后分别到 127、105 ns。两者均晚于已用的退出依据，即便后一例的两次报告都在原派发窗口内，仍须隔离该资源。两个案例中都只调用过一次平台。

**回调中断。** [回调异常测试](../../../crates/wire/tests/guarded_host/writer/unwind.rs)用 `catch_unwind` 在同一进程中捕获 Rust 回调的 `panic`。读取时钟或调用平台写入时发生异常，平台写入回调分别进入 0 次和 1 次。即使随后收到写入记录，也只能保留 `written / denied`，无法开始监督。监督回调中断后，同一委托的后继候选不能继续。撤销处置中断仍保留首次撤销时刻，切换上下文时处置中断仍停用原安装。这里没有模拟进程终止、断电或设备自行恢复。

## 6　无标准库目标

[无分配器探针](../../../tools/freestanding.rs)的第 11 号入口复用两种版本的边界检查，并执行第 4 节中取消候选 2 和后继 4 的场景。Use 2 在 40 ms 检查，耗时上界 1 ns，保护终点分别取 40,000,001 与 40,000,002 ns，得到未知和通过。两次都未提供写入回执，写入状态保持未知。

- WebAssembly 模块无宿主导入，在 Node 22.22.1 上通过全部 12 项探针。
- [Cortex-M4 指令仿真](../../../tools/check_thumb.py)用 Unicorn 2.1.4、pyelftools 0.32 和 64 KiB 模拟 RAM，通过相同 12 项。在隔离副本中只改 `cancel_exact_candidate_once` 的内联容量，实际输入和输出各一路。依次以 `Inline<1, 1>`、`Inline<32, 32>`、`Inline<1, 1>` 重建，第 11 号入口栈填充值变化约为 6.4、32.4、6.4 KiB，三次均通过 12 项。数值包含整项探针与编译器临时值，不能作为栈空间上界。
- ARM64 Linux 只交叉编译核心。上述检查未验证板级时序、中断、监视者的独立性、证据原件或物理互锁。

## 复核命令

在框架根目录运行，检出所锁定的协议子模块，保持 Python 断言开启。本次使用 Linux x86-64、Rust 1.101.0 和 Python 3.14.4。下列命令使用默认 Cargo 输出目录。

```sh
git submodule status -- protocol
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-wire --bin weftlark-use
python3 -B protocol/conformance.py --use2 --case USE2-05 --emit | target/release/weftlark-use --use2
python3 -B protocol/conformance.py --use2 --case USE2-05 --expect
python3 -B protocol/conformance.py --use2 -- target/release/weftlark-use --use2
python3 -B protocol/conformance.py --use2 -- python3 -B examples/lifecycle_peer.py use2
python3 -B -m tests.native.use2 target/release/weftlark-use
cargo test --locked --release -p weftlark --no-default-features --test usage --test guarded_usage
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test guarded_host
```

两条 `cargo test` 命令去掉 `--release` 可复核调试构建。[框架全检](../../../tools/check.sh)包含两种实现的协议案例和差分测试。跨目标另需安装 Rust 的 `wasm32-unknown-unknown`、`thumbv7em-none-eabihf`、`aarch64-unknown-linux-gnu` 目标，准备 Node、Unicorn 和 pyelftools。

```sh
tools/check_freestanding.sh
cargo build --locked --release -p weftlark --lib --no-default-features --target aarch64-unknown-linux-gnu
```
