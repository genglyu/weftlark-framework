# Use 2 · 写入前后的连续条件复核

[协议](../../../protocol/USE2.md) · [字段表](../../../protocol/use2.json) · [Rust 核心](../../../src/usage/guard.rs) · [Rust 回放](../../../crates/wire/src/usage.rs) · [Python 回放](../../../examples/lifecycle_peer.py) · [目录通知晚到的反例](../hotplug/write-gap.md)

**2026-12-30　织翎 0.2，协议 `55ec57a`，离线合成。** 如果 50 ns 时条件成立，最迟到 60 ns 才会写入，执行端如何判断缺了哪段证据？以下检查把历史观测、未来保护、写入事实和后续监督分开核对。所有时刻和回执由案例构造，没有设备写入。

## 1　两种实现读取同一份手工标注

[协议案例](../../../protocol/use2-cases.json)预先给出每份输入的期望决定及写入报告。[检查器](../../../protocol/conformance.py)展开字段改动和摘要引用，不调用任一框架实现来生成答案。Rust 和独立 Python 各符合 **116/116** 项预期。37 份必须拒绝为 `invalid_use`，另外 79 份的首次检查为 26 通过、20 失败、33 未知。[协议自检](../../../protocol/test_use2.py)另核对理由覆盖和标识归属。

| 案例 | 改变的条件 | 两种实现的结果 |
| --- | --- | --- |
| USE2-01 | 上游连续观测到 50 ns，检查到写入耗时上界为 10 ns，保护在 61 ns 到期 | 允许继续，60 ns 的合成写入得到确认，两次监督通过 |
| USE2-05 | 保护在 60 ns 到期，记录却显示 55 ns 已经写入 | 排他终点未覆盖最迟写入，初查为 `guard_uncovered`。保留 `written / denied`，较早的写入不能补发许可 |
| USE2-20、21 | 在 50 ns 核查，观测分别止于 49、51 ns | 两者都是 `guard_gap`。前者少了 1 ns，后者声称看到了未来 |
| USE2-45 | 首次写入获确认，监督时授权中断 | 先报 `guard_lost`，随后为 `inactive`，恢复不能重启旧候选 |

同轮 Use 1 的 74 个原有案例也分别通过。端口显式选择版本。已选 Use 2 的端口在缺证后禁止退回 Use 1 重试。

## 2　生成记录与故障组合

[交叉复核程序](../../../tests/native/use2.py)保留 [Use 1 案例 USE-01](../../../protocol/use-cases.json) 的事实、首用与三次监督，重新生成 Use 2 意图、守卫和证据。每项都比较两种实现返回的完整记录，拒绝重复键，区分布尔值与整数。生成过程枚举固定取值，没有随机抽样。

| 分组 | 输入数 | 核对方式 |
| --- | ---: | --- |
| 观测和保护端点 | 108 | 三个时间偏移 × 四个检查点 × 观测终点与保护终点各取临界值及前后 1 ns。偏移为 0、2⁵³ + 1、2⁶³ − 1 − 100,000,000 ns |
| 同源长名称 | 9 | 2、257、1,024 个同前缀长名，各加两个短名并逆序插入。分别测试全通过、最后一个长名缺证、多项故障并存 |
| 版本或字段错误 | 4 | Use 1 记录、错误版本、重复键和未安装的名称均被拒绝 |
| [逐字段替换](../../../tests/native/lifecycle.py) | 2,052 | 在含三个守卫的记录中逐项填入空值、布尔值、容器或数值边界等，逐条比较两种实现 |

以上 **2,173** 条回复一致。前三组另有独立预期，逐字段替换组只核对实现间的一致性。反向再把完整 Use 2 记录和只改回版本号的记录交给 Use 1，两种实现都拒绝这 2 条输入。

**多故障优先级另计。** 三个同源守卫各有八种状态，首用或三次监督中任选一次注入，共 `8³ × 4 = 2,048` 组。每个守卫还可带有优先级较低的缺陷。独立判据从预设故障中先取已知失败，再取未知，同级按原始 ASCII 名称取最小项。两种实现与独立判据逐项相符。

- 在注入点，`guard_changed` 与 `guard_lost` 各 592 次。缺报告、只查目录、观测区间有误、连续性未知、后续保护不足各 172 次。四组无故障。
- 511 组在首次检查时拒绝，但所给记录仍声称写入，均为 `written / denied`。其余 1,537 组的首次写入均获确认，后续故障保留这个事实。故障后再给齐证据，剩余监督仍为 `inactive`。
- 通过的检查按原事实与监督期限核对 `next_ns`，依次为 50、58、65、72 ms。拒绝时核对具体条件名且无下一次期限。

这些数量是输入组合次数。各组复用同一基础记录，不能据此估计现场故障率或最大容量。

## 3　宿主如何核对已选依赖

[宿主接入测试](../../../crates/wire/tests/guarded_host.rs)的 8 项均通过。[安装入口](../../../crates/wire/src/membership/host/guarded.rs)沿[合成接球方案](../../../protocol/capability-cases.json)逐一核对五个步骤。`catch` 和 `memory` 使用快照，`jaw`、`bridge` 和上游相机的只读 `beam` 需要持续证据。将直接声明写入资源 `hand.left` 的 `jaw` 误分为快照，安装即被拒绝。

目录可访问时，仅有相机目录读数仍会被拒绝，执行端回调不会运行。即使回调成功，缺少写入回执时结果仍为 `unknown / unobserved`，不能开始监督。已确认写入后，上游在 130 ns 缺证，监督报告 `guard_missing` 并返回完整的上游长名。131 ns 恢复仍为 `inactive`。

下表四种情况下，`Host::access` 在检查时均成功。相机成员何时到期会改变最终判断。首次还要覆盖完整动作周期，监督只计算本次处置的耗时上界。

| 检查 | 必须覆盖到 | 到此刻即到期 | 晚 1 ns 到期 |
| --- | --- | --- | --- |
| 首次使用 | 100 + 14 + 3 = 117 ns | 拒绝 | 118 ns 通过 |
| 监督 | 120 + 14 = 134 ns | 拒绝 | 135 ns 通过 |

在 118 ns 到期的这个例子中，单看 Use 的事实和监督周期，首次检查给出的 `next_ns` 是 140 ns。若等到那时才唤醒，成员早已到期。调度还须跟踪 `Host::next_deadline()` 和独立保护的期限，给处置生效留足时间。

被拒后给同一成员续期，旧候选仍为 `inactive`。另一个宿主持有相同组合摘要也不能使用原绑定。相机退出后任务保留原占用。以上均为本机被动回调，未检查真实相机和驱动。

## 4　Rust 与无标准库目标

[原生接口](../../../tests/guarded_usage.rs)直接检查安装错误、三种保护方式、整数上界、冲突顺序、监督中断和事实过期。Use 2 与 [Use 1](../../../tests/usage.rs) 各 6 项，禁用默认特性后调试和发布构建均通过。

[无分配器探针](../../../tests/probe.rs)的第 11 号入口复用两种版本的边界检查。Use 2 在 40 ms 检查，耗时上界 1 ns，保护终点分别取 40,000,001 与 40,000,002 ns，得到未知和通过。两次都未提供写入回执，写入状态保持未知。

- WebAssembly 模块无宿主导入，在 Node 22.22.1 上通过全部 12 项探针。
- [Cortex-M4 指令仿真](../../../tools/check_thumb.py)用 Unicorn 2.1.4、pyelftools 0.32 和 64 KiB 模拟 RAM，通过相同 12 项。第 11 号入口的栈填充值变化约 3,096 字节，包含两版检查与编译器临时值。该观测不能作为栈空间上界。
- ARM64 Linux 只交叉编译核心。上述检查未验证板级时序、中断、监视者的独立性、证据原件或物理互锁。

## 复核命令

在框架根目录运行，检出所锁定的协议子模块，保持 Python 断言开启。本次使用 Linux x86-64、Rust 1.101.0 和 Python 3.14.4。下列命令使用默认 Cargo 输出目录。

```sh
git submodule status -- protocol
cargo build --locked --release -p weftlark-wire --bin weftlark-use
python3 -B protocol/conformance.py --use2 --case USE2-05 --emit | target/release/weftlark-use --use2
python3 -B protocol/conformance.py --use2 --case USE2-05 --expect
python3 -B protocol/conformance.py --use2 -- target/release/weftlark-use --use2
python3 -B protocol/conformance.py --use2 -- python3 -B examples/lifecycle_peer.py use2
python3 -B -m tests.native.use2 target/release/weftlark-use
cargo test --locked --release -p weftlark --no-default-features --test usage --test guarded_usage
cargo test --locked --release -p weftlark-wire --test guarded_host
```

两条 `cargo test` 命令去掉 `--release` 可复核调试构建。[框架全检](../../../tools/check.sh)包含两种实现的协议案例和差分测试。跨目标另需安装 Rust 的 `wasm32-unknown-unknown`、`thumbv7em-none-eabihf`、`aarch64-unknown-linux-gnu` 目标，准备 Node、Unicorn 和 pyelftools。

```sh
tools/check_freestanding.sh
cargo build --locked --release -p weftlark --lib --no-default-features --target aarch64-unknown-linux-gnu
```
