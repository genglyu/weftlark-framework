# 协议 0.2 在不同规模下的行为

**2026-12-29**　[行为规范](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md) · [规模与组合](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md) · [接入](../../framework.zh-CN.md)

[协议 ae52e95](https://github.com/genglyu/weftlark-protocol/tree/ae52e95acf9794b0d54dca21925ad437ebf83741) 使用独立的 M 路数值输入和 N 路输出。二者都由能力表确定。以下都是离线试验和模拟写入，未驱动硬件。增加规模不增加权限。

## 验收与反例

| 试验 | 结果 |
| --- | --- |
| Rust、Python 和 C++ 基础回放 | 各 73/73 案例，644 事件。Scope 1 各 12/12，168 事件。Rust 和 Python 的 Lock 1 各 30/30。Rust 的 Learning 1 为 28/28 |
| [不同维度](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.json) | M → N 为 0 → 1、1 → 52、257 → 1、33 → 33、3 → 4,097、2,049 → 17。覆盖同前缀长名、重名、输入和输出长度、末项越界和步幅超限。各组只有一次整组写入 |
| [Rust 动态缓冲](../../../tests/dimensions.rs) | 1 → 65,537、65,537 → 1、0 → 513。非法委托、错长快照、空候选、末轴超限、重复提交均拒绝。每组完整写入一次，逐项核对 |
| [跨进程大向量](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/dimensions.py) | 模拟飞行 25 路 + 8 项、接地 29 路 + 4 项以及 52 轴。65,537 路输入 → 1 轴和 3 路输入 → 65,537 项也各只写一次。最大一条回复为 459,574 字节（不计换行）。Rust 和 C++ 各自与独立 Python 比较所有返回值。仅检验报文，未宣称存在这种机构 |
| 观测时效 | 采样区间 [2,4] 与 [10,10] 合并，寿命 10，提交窗口到 12 时按严格时限拒绝。不同上下文或时钟不能直接合并 |
| 注意力 | 513 个资源，运行时提供 77 个槽位。先比较期限，同期限保留注册顺序。零槽也执行到期退出，下一拍不能选中已退出的委托 |
| 差分回放 | 种子 20261229–20261252。21,514 个事件，11,789 次拒绝、632 次写入，Rust 和 C++ 各自与 Python 对照 |
| 无操作系统 | 无导入 WebAssembly 和 Unicorn Cortex-M4 指令模拟各通过六组[探针](../../../tests/probe.rs)，含 1 → 52 的末项错误与整组提交。ARM64 Linux 仅编译核心 |

**内存影响**　Cortex-M4 平坦内存模型可用 64 KiB RAM。开发时给三个单轴资源都预留 32 路输入输出，调度探针一度超出内存。改用每个资源 `Inline<1>` 后，在原预算下约触及 12,976 字节栈。双手 `Inline<52,1>` 约 32,736 字节，32 路输入和 32 路输出约 35,208 字节。数值按 RAM 填充图案估算，包含测试代码和复制临时量，不能推断任意流程或中断的栈上界。

## 主机测量

Linux 7.0.0-48-generic x86_64，Core Ultra 9 285K，rustc 1.101.0 和 GCC 15.2.0，Release。每组预热 10,000 拍，记录 100,000 拍。两张表等长，Rust 按实际规模特化。只计进程内观测、局部提议和内存提交。普通主机有并行负载，单次测量仅检查成本随规模的变化。

| 轴数 | Rust p50 / p99，ns | C++ p50 / p99，ns |
| ---: | ---: | ---: |
| 1 | 70 / 72 | 246 / 266 |
| 22 | 107 / 109 | 189 / 210 |
| 32 | 106 / 132 | 205 / 231 |
| 52 | 155 / 163 | 313 / 333 |
| 257 | 413 / 432 | 778 / 825 |

完整分位数见 [Rust](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/dimensions/rust.csv) 和 [C++](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/dimensions/cpp.csv)。另测 [22 轴周期探针](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/dimensions/periodic.txt)，1 ms 周期，5,000 拍均按时提交，最大完成偏移 665,212 ns。这里不含传感器、外部通信、设备延迟和硬实时保证。

```sh
tools/check.sh
cargo test --locked --release -p weftlark --features alloc --test dimensions
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example benchmark
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example periodic
cmake --build build/comparison
ctest --test-dir build/comparison --output-on-failure
build/comparison/weftlark-bench
python3 -B -m tests.native.dimensions build/comparison/weftlark-replay
tools/check_freestanding.sh
cargo build --locked -p weftlark --lib --release --target aarch64-unknown-linux-gnu
```

[构建先决条件](../../../README.zh-CN.md)和[交叉目标](../rust/README.md)另列。`tools/check.sh` 本次另传 `WEFTLARK_SIM_PYTHON` 运行直线推送的 MuJoCo 集成测试。
