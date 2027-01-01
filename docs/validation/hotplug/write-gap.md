# 目录重读与不可撤回时刻

[共享时钟接入](dependencies.md) · [合成样例](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/write_gap.py) · [归档复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/check_write_gap.py) · [结果与输入摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/hotplug/write-gap.json)

**2026-12-30　单时钟域，离线合成。** 在 64 个工位共用上游、目录登记迟 1.5 ms、初查后 1 ms 才假定写入的条件下，写前重读同一目录最多仍漏过 **26** 个工位。若始终不登记，重读对这类故障没有帮助。每条样例的 `actual=null`，没有设备写入、实测延迟或生产许可。

## 判断漏过的条件

对每个工位分别取初查 `c = first_check_ns`、本次对照中最后还能阻止写入的检查 `b = last_block_ns`、假定不可撤回时刻 `w = hypothetical_write_ns`，有 `c ≤ b ≤ w`。每种检查位置都作独立判断，不消耗动作，也不能拼成一次获准的写入。

假设已选上游必须保持有效到 `w`，在 `f` 失效且不恢复。目录在 `f + L` 登记，同刻先登记再检查。**只看目录会漏过**，需要同时满足上游在 `w` 已失效且目录在 `b` 仍可访问。对依赖该源的工位，条件为

```text
b − L < f ≤ w
```

初查取 `b = c`，写前重读取 `b = w`。若未登记，条件只剩 `f ≤ w`。`directory_only_miss` 由回放端事后评分，用不到设备执行结果。故障真值和未来通知不进入当拍的判断。管理侧检测时刻没有独立记录，`detected_ns` 保留为空。

| 工位 1 的故障，通知延迟 1 ns | 在 w 重读目录 | 仅凭目录会漏过 | 假定即时独立互锁有效 |
| --- | --- | --- | --- |
| `w − 1 ns` | 同拍先登记，拒绝 | 否 | 目录已拒绝 |
| `w` | 可访问 | 是 | 否决 |
| `w + 1 ns` | 可访问 | 否 | 本项检查通过 |

[Rust 宿主样例](../../../examples/hotplug/src/bin/shared-dependencies.rs)分别保留目录答复 `access`、截至 `b` 的独立监视判断 `health` 与本次附加判断 `decision`。目录拒绝或已知失效则否决。此台架只提供截至当前的证明，`b < w` 时即使健康也保留未知。若复用初查报告或缺少监视证据，在 `w` 重查目录仍不能补证。五工位中取 `w = 7,500,000 ns` 且不登记，两种缺证情形各构造一对在 `w − 1 ns` 与 `w + 1 ns` 失效的记录。每对宿主的输入摘要、去除离线评分后的全部答复相同，工位 1 均未知。

**与 Use 2 的关系。** 五工位与机群反例仅核对 `Host::access`、`Continuity` 和 [`GuardMode::Atomic.covers(b, w − b, None)`](../../../src/usage/guard.rs)。这里的“即时互锁”模拟独立监视者在 `b` 当拍否决的能力，没有 `GuardMode::Interlock` 要求的后续保护证明。只有 `b = w` 才可能通过本例的原子时刻检查。两组样例都没有运行完整的 `GuardedAttempt`、授予许可或记录真实写入，不能据此声称已验证 Use 2 的完整执行链路。

## 同一次故障下比较三种检查位置

沿用[已有的 64 个初查时刻](dependencies.md)，种子 681103，`cnc1.1` 正常组重复号 0 至 63。下表每格是仅查目录漏过的工位数，分母均为 64。`f` 从绑定起点 5,000,000,000 ns 起算。全组共用上游，`w − c = 1 ms`，`L = 1.5 ms`。

| 选取故障时刻的方式 | f（ns） | 初查 | 初查后 0.5 ms | 写前重读 | 重读少漏 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 工位 01 初查时刻 | 7,351,197 | 31 | 24 | 15 | 16 |
| 初查漏过最多 | 7,633,226 | 37 | 24 | 17 | 20 |
| 中途复查漏过最多 | 8,133,226 | 36 | 36 | 23 | 13 |
| 写前重读漏过最多 | 8,594,938 | 31 | 27 | 26 | 5 |
| 同一时刻重读改善最多 | 7,583,138 | 35 | 24 | 14 | 21 |

各列峰值出现在不同的故障时刻，不能用 `37 − 26` 估计同次改善。对同一个 `f`，只有满足 `c < f + L ≤ w` 的工位能因重读补拦。沿这组时刻推算，最多补拦 21 个。若没有读写间隔，初查与重读重合，固定在工位 01 初查时刻失效时两者均漏过 22 个，与前一轮一致。

## 核对范围

- **独立推算。** 每个工位独用上游、每四个共用、全场共用，分别有 64、16、1 个源。81 个源 × 3 种读写间隔 × 7 种通知条件 × 2 种检查位置，共 3,402 组、126 行汇总。对每个整数纳秒的故障，从初查时间表二分查找区间 `[f − (w − c), f + L − (b − c))` 内的工位，未登记时无上界。只在集合可能变化的端点切段，覆盖从 0 到最后假定写入时刻。另在边界及相邻时刻等 50,985 个取值上按事件顺序复查。无间隔时与前轮 9 组对照各核两次。
- **宿主复核。** 五工位覆盖 73 种情景、810 次检查。另有 64 工位的 12 种情景，每个工位比较 3 个检查位置，共 2,304 次。各情景复用同一组时刻。独立互锁假设即时可见，未验证实际互锁、跨时钟误差、持续监督或现场可靠性。
- **历史协议记录。** 只读 SLAM 的 `first_use_93QYHz`，原归档、当前 Rust 和独立 Python 对 13 组共 33,915 条记录逐条一致。归档中的工位子集报告和 [station.json](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/hotplug/station.json) 逐字节一致。6,196 条子集已包含在 33,915 条中，不与故障推算和宿主检查相加。

## 离线复现

从框架根目录运行，检出锁定的协议子模块，使用 Rust 2024 工具链与 Python 3.10 以上版本，开启 Python 断言。第一段无需 SLAM 归档。打开最后输出的网页可切换情景和工位。

```sh
out=$(mktemp -d)
cargo build --locked --release --manifest-path examples/hotplug/Cargo.toml --target-dir target --bin shared-dependencies
python3 -B -m unittest tests.test_write_gap
python3 -B -m examples.write_gap target/release/shared-dependencies --save "$out/five.jsonl"
python3 -B tools/write_gap_view.py "$out/five.jsonl" "$out/five.html"
printf '%s\n' "$out/five.html"
```

同一终端继续运行第二段，需要保留指定归档。脚本只读取锁定的数据，不运行 SLAM 程序。网页用相对时刻，逐项记录保留合成时钟原值。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --workspace
python3 -B -m examples.check_write_gap ../SLAM-test/outputs/first_use_93QYHz target/release --trace "$out/paired.jsonl" > "$out/report.json"
cmp "$out/report.json" docs/validation/hotplug/write-gap.json
python3 -B tools/write_gap_view.py "$out/five.jsonl" "$out/replay.html" --fleet "$out/paired.jsonl"
printf '%s\n' "$out/replay.html"
```
