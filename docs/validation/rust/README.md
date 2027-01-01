# 织翎 Rust 迁移与实时内核验证

**历史基线。** 本页的命令和计数对应迁移时期的 0.1 工作树。现行验证用[分组入口](../../validation.zh-CN.md)，不能把当时的时延与测量范围直接沿用到现在。

2026-12-29 · [接入指南](../../framework.zh-CN.md) · [C++ 对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/cpp.zh-CN.md) · [独立协议](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md) · [总记录](../../validation.zh-CN.md)

本次将 [Rust 核心](../../../src/lib.rs)和 [Rust 回放程序](../../../crates/replay/src/main.rs)设为官方框架。协议仍为 0.1 和可选 Scope 1，子模块固定在 [7938efe](https://github.com/genglyu/weftlark-protocol/tree/7938efe357ac33b02d4d4cd5c306b0e215548f0d)。支持自定义实现，不要求第三方使用 Rust。C++ 的库、头文件、CMake 包、回放程序及交互工具保持独立。

## 行为核对

[检查脚本](../../../tools/check.sh)在 Linux x86-64 上使用 Rust 1.101.0 及 1.97.1 分别通过。使用 Rust 1.101.0 另通过格式、Clippy、文档检查和 MuJoCo 3.10.0 集成测试。完整工作树需要检出协议子模块和 Cargo 锁定的依赖。`PYTHON` 可指定 Python 3.10+ 解释器。

```sh
cargo fmt --all --check
cargo clippy --workspace --locked --all-targets -- -D warnings
RUSTDOCFLAGS="-D warnings" cargo doc --locked --workspace --no-deps
WEFTLARK_SIM_PYTHON="$(command -v python3)" tools/check.sh
```

| 检查 | 结果 |
| --- | --- |
| 三个独立实现 | Rust、C++、Python 各通过基础 67/67 共 560 个事件，来源 12/12 共 168 个事件 |
| [扰动对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/differential.py) | 种子 20261229–20261252。Rust 与 Python、C++ 与 Python 分别对照 21,514 个事件，含 11,789 次拒绝和 632 次模拟写入，未发现差异 |
| [直接接口](../../../tests/execution.rs) | 异构驱动和审计、等待期限、新观测复核、代次切换、最大时间、全宽整数步长、来源隔离、同期限仲裁和过期拒绝。未发现失败 |
| [双资源技能](../../../examples/rust/core/skills.rs) | 同时求助，手先得到建议。各自三次模拟写入。底盘成功，手部未知，两者均已交还 |
| 既有工具 | 协议检查器 10 项、Python 原型 19 项、仿真集成 14 项通过。C++ 启用回放、MuJoCo、clang-repl 和 FTLC 时 CTest 14/14 通过 |

在 [e346278](https://github.com/genglyu/weftlark-rust/tree/e346278) 的 C++ 选择器复现同期限反例。依次注册机械臂、底盘、手，请求到期刻度为 40、40、30。只有两个名额时，手插到首位，旧实现将机械臂挤到底盘之后。[efe538c](https://github.com/genglyu/weftlark-rust/commit/efe538cf4d3eb4a3c6980ff4d33c0c9f2c254045) 改为顺移已排好的候选。两种框架均测试了手和机械臂入选。属于框架的同优先级排序约定，基础协议没有增加新要求。

## 历史存档与闭环仿真

下方两条命令只供保有原始记录并已切换到配套 0.1 检出目录的环境使用。可按[旧记录复核方法](../../validation.zh-CN.md#怎样复核旧记录)另建独立目录，将批次路径替换为原始记录的绝对路径。两种回放程序均须由该版源码构建。

先比对本机原始批次和入库的逐场表。通过[存档检查](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/check_rail.py)，为每场和每个适配器重新创建进程，仅送入本次的 JSON Lines 输入。逐条核对返回值、原有独立验收和逐场记录。以下两批覆盖 MuJoCo 和 Isaac Sim PhysX，从 C++ 实验记录中回放，未重新积分动力学。

| 存档 | 场数 | 事件 | 模拟写入 | 拒绝 | Rust 或 C++ 与原记录差异 |
| --- | ---: | ---: | ---: | ---: | ---: |
| [常规](../rail/README.md) | 4 筛选 + 1,512 评估 | 836,464 | 155,697 | 144 | 0 |
| [恢复](../recovery/README.md) | 336 | 277,177 | 51,530 | 0 | 0 |

```sh
python3 -B -m examples.check_rail build/rail-verification/a683ce89a2584aac80a6 --native --native build/full/weftlark-replay
python3 -B -m examples.check_rail build/rail-recovery/993c99a5a0f24170ae43 --native --native build/full/weftlark-replay
```

命令假设已构建 [C++ 回放程序](https://github.com/genglyu/weftlark-cpp#验证)，并保有原始压缩记录。单独的 `--native` 选取 Cargo 发布构建，带路径的 `--native` 增加指定的实现。新检出环境可以按[仿真复现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/simulation.zh-CN.md#复现)生成新批次。首次用默认 Rust 入口运行 MuJoCo 冒烟组，种子 424242、物理步长 1 ms，4 场筛选和 21 场评估共 14,948 个事件，2,803 次模拟写入，2 次拒绝。独立轨迹评分未发现错误放行。

### 迁移后重新运行 MuJoCo

重新克隆 [e87f957](https://github.com/genglyu/weftlark-rust/commit/e87f957a7a68a437a9240cd2724e3cfccb0a4bda) 及子模块，用空 Cargo 缓存完成 `cargo fetch --locked` 后断开 Cargo 的联网功能。`tools/check.sh` 包含的 Rust、Python 及可选 MuJoCo 检查均通过。另在原工作树的同一干净提交上，以默认 Rust 执行端重新运行以下两批。仿真步长为 0.5、1 和 2 ms，Python 3.14.4，MuJoCo 3.10.0。输入版本、环境、判据及可执行文件 SHA-256 见各批清单。

| 运行清单 | 种子 | 场数 | 事件 | 模拟写入 | 协议拒绝 | 误放行 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| [常规 2d96de6b8cad4acabd1a](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rust/full.json) | 2026122901–2026122912 | 4 筛选 + 756 评估 | 420,115 | 78,209 | 72 | 0 |
| [恢复 04934729aa424eb9b369](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rust/recovery.json) | 846001–846008 | 168 评估 | 138,608 | 25,768 | 0 | 0 |

新批次的 928 场、558,723 个事件逐条通过独立 Python 与两个原生回放程序的复核。[比较脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rust/compare.py)再核对原 C++ 记录中的 MuJoCo 子集。先检查批次归属及每次输入、回复的运行号，再移除各自生成的运行号。常规组的旧推演日志少两个字段，新记录必须满足 `expanded == false` 且 `initial_rmse_um == fit_rmse_um` 后才可按旧格式对照。其余记录字段、逐场表和汇总表一致，包含初态、控制观测、写入、动力学轨迹和结论。分别改变一条动作、将布尔回复替换为整数或改动两个新增字段的任一个，均触发比较失败。

```sh
python3 -B -m examples.rail --matrix full --output build/rust-migration
python3 -B -m examples.rail --matrix recovery --output build/rust-migration
python3 -B -m examples.check_rail FULL_BATCH --native --native build/full/weftlark-replay
python3 -B -m examples.check_rail RECOVERY_BATCH --native --native build/full/weftlark-replay
python3 -B docs/validation/rust/compare.py FULL_BATCH --raw build/rail-verification/a683ce89a2584aac80a6
python3 -B docs/validation/rust/compare.py RECOVERY_BATCH --raw build/rail-recovery/993c99a5a0f24170ae43
```

将 `FULL_BATCH` 和 `RECOVERY_BATCH` 换成各自打印的目录。原始压缩轨迹仅保存在实验机，省略 `--raw` 和其路径可与入库的 MuJoCo 表比较。新批次重复了既有条件，检验迁移一致性，不能推断新任务表现。PhysX 本次只复核已有记录。

## 依赖和跨目标执行

- 独立 Cargo 工程用路径依赖和空的离线缓存运行双资源示例，依赖树仅含应用与 `weftlark`。用同一方式交叉编译无标准库的写入调用方。工作区另一个成员负责 JSON，Linux CLI 动态依赖系统运行库。控制核心不依赖该程序。
- [独立探针](../../../tests/probe.rs)以无标准库、无全局分配器的程序链接运行。验证仅提交一次、先撤销再提交、平台拒写、三个资源请求有限注意力，以及 32 轴连续 64 拍的局部技能、模拟写入和同步审计。WebAssembly 无宿主导入，在 Node 22.22.1 执行。Cortex-M4 使用 Unicorn 2.1.4、pyelftools 0.32 和 64 KiB 模拟 RAM。两端各通过五个场景。ARM64 Linux 仅完成核心交叉编译。
- 以上不覆盖板级启动、中断、厂商库、特定 RTOS 或实际设备。实机应按编译目标复核栈和静态存储需求。第三方回调仍有可能阻塞或动态分配。

```sh
rustup target add aarch64-unknown-linux-gnu thumbv7em-none-eabihf wasm32-unknown-unknown
cargo build --locked -p weftlark --lib --release --target aarch64-unknown-linux-gnu
tools/check_freestanding.sh
```

## 实时系统的三种测量

### 控制计算

[benchmark](../../../examples/rust/core/benchmark.rs)用合成时间驱动观测、局部决策和最终模拟写入。Linux 7.0.0-48-generic、Intel Core Ultra 9 285K、Rust 1.101.0 release，开启溢出检查。绑定 CPU 2，未隔离系统任务。每种轴数每轮预热 10,000 拍，测量 100,000 拍。[五轮数据](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rust/benchmark.csv)中，22 轴全循环 P50 逐轮中位数为 85 ns，P99 为 95 ns。最大观测为 17,756 ns。这里不包括唤醒、JSON、设备或总线延迟。

```sh
cargo build --locked --release --examples
taskset -c 2 target/release/examples/benchmark
```

### 实时内核中的周期任务

运行 [QEMU/KVM 检查](../../../tools/check_rt_guest.py)，宿主为上述普通内核。每次新建 2 vCPU、512 MiB、无磁盘和网络的 x86-64 客体。使用 QEMU 10.2.1 和 Ubuntu `7.0.0-44-realtime`，每次读取 `/sys/kernel/realtime` 得到 1，双资源示例及 79 个基础与来源案例均通过。客体通过 `chrt` 给[周期示例](../../../examples/rust/core/periodic.rs)设置 `SCHED_FIFO` 优先级 10。此设置只用于客体实验。无硬件 I/O、无专门施加的系统负载、未锁页，未隔离宿主调度。

每轮发布 5,000 拍，22 轴、周期 1 ms，使用单调时钟与固定的计划起点，延误不改变后续计划。模拟写入需保留完整 250 µs 动作窗口，窗口末端必须严格早于下一计划时刻。醒来时已过期的拍只推进时钟。其余拍在最终提交前重新读钟。错过的拍计入分母，不追补。统计和打印均在循环后进行。

| [逐轮记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rust/guest.csv) | 发布 | 模拟写入 | 醒来已超期 | 窗口不足 | 写入后返回超期 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 首五次启动 | 25,000 | 24,993 | 3 | 4 | 0 |
| 后五次启动 | 25,000 | 24,998 | 2 | 0 | 0 |
| 合计 | 50,000 | 49,991 | 5 | 4 | 0 |

从计划时刻到处理完成，各轮 P99 为 44,401–219,645 ns，最大观测为 1,930,932 ns。最迟唤醒为 1,930,240 ns。`active_ns` 只计未跳过的拍从唤醒到完成的时长。前五轮只保存计数和分位数，后五轮增加[逐拍异常记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rust/exceptions.csv)，两次跳过均在其中。`missed_deadlines` 与跳过数有重叠，不能再加一次。

复核需要本地可读的 x86-64 实时内核镜像、KVM、QEMU、静态 BusyBox、cpio、chrt 与 glibc。脚本仅把指定的本机程序和依赖放入临时内存盘。QEMU、固件和 ROM 目录可用 `--qemu`、`--bios`、`--roms` 指定。内核与宿主独立，脚本不会安装或重启宿主内核。

```sh
cargo build --locked --release
cargo build --locked --release --examples
python3 -B tools/check_rt_guest.py --kernel /path/to/vmlinuz-7.0.0-44-realtime
```

### 真机时限仍待验证

[PREEMPT_RT 调度机制](https://docs.kernel.org/core-api/real-time/theory.html)作用于就绪和抢占延迟。[硬件、虚拟化和总线](https://docs.kernel.org/core-api/real-time/hardware.html)仍影响结果。目标机器要测量从采样、线程唤醒、执行端审批、驱动提交、总线传输直到设备生效的各段时间。按任务规定期限和处置方式，保留负载、丢帧、断联、热状态、缺页和退出证据。可用 [timerlat](https://docs.kernel.org/tools/rtla/rtla-timerlat.html) 辅助定位唤醒延迟。回调和设备适配器还应按 [ROS 实时程序设计](https://design.ros2.org/articles/realtime_background.html)检查分配、缺页和阻塞操作。通过虚拟机检查只证明该用户态路径可运行，不能给出最坏时限保证。
