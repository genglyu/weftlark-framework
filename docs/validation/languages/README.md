# 织翎的实现语言、设备依赖和局部反馈

[框架接入](../../framework.zh-CN.md) · [协议设计先例](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md) · [Agent 快速编译](../iteration/README.md) · [原始推送实验](../rail/README.md)

**建议把平台访问与决策分开。** 平台提供带时间、单位、坐标系、误差和来源的观测，技能返回候选或求助。最终写入方在提交时重新检查控制权和时效。平台负责执行、拒绝和超时处置。协议允许替换技能的实现语言，新的设备仍要核对能力和测量条件。

| 技术 | 适合当前织翎的职责 | 需要承担的成本 |
| --- | --- | --- |
| [Python](https://packaging.python.org/en/latest/tutorials/installing-packages/) | 规划、模型推演、训练、离线对照和普通技能。仓库已有 [pyproject.toml](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/pyproject.toml) 和独立实现 | 虚拟环境、包安装和原生扩展有各自的平台条件。先量完整循环，再决定是否迁移 |
| Rust 与 [Cargo](https://doc.rust-lang.org/cargo/guide/) | 官方[控制核心](../../../src/lib.rs)与[回放适配器](../../../crates/replay/src/main.rs)已采用 Rust。可将不依赖系统服务的决策编成 [no_std](https://doc.rust-lang.org/embedded-book/intro/no-std.html) | 要明确可用的依赖、内存策略、错误处理和设备适配。跨语言边界还需约定数据布局与生命周期 |
| [Blood](https://github.com/anomalyco/blood) | 试验可替换的观测服务、差分验证和独立技能。自带 `blood pkg` 和锁文件 | 官方标为 early pre-alpha，1.0 前不承诺向后兼容，所有权检查仍有已知缺口。当前只用于可复验的独立试验 |
| C++ | 保留[独立控制权与最终写入对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/cpp/include/weftlark/runtime.hpp)和现有厂商 SDK 接入方式。可用 FTLC 加快独立示例迭代 | 目标工具链、标准库与部署平台需要配套。保持公开头文件的最低要求，避免把库内部对象当成跨语言协议 |

## Rust 在机器人中的使用

[Pollen Robotics 的 Orbita3D](https://pollen-robotics.github.io/orbita3d_control/)用 Rust 实现正逆运动学、串行或 EtherCAT 通信以及执行器控制，另提供 C 接口。[HULKs](https://hulks.de/code/)用 Rust 开发人形足球机器人的框架。这些项目提供了两种部署范围的参考，未在本机重建，也不能由此估算行业占比。

[ROS 2 客户端说明](https://github.com/ros2/ros2_documentation/blob/rolling/source/ROS-Framework/About-Client-Libraries.rst)列出主要客户端 C++、Python 和社区维护的 Rust 等接口。[rclrs](https://github.com/ros2-rust/ros2_rust)支持发布订阅、服务及动作。已有驱动可以继续使用原生接口。织翎的 [ROS 2 替换试验](../transport/README.md)以 `rclpy` 传递字节，在主机上独立运行 Rust 检查器。它没有测试 `rclrs` 或设备端时限。

以下是离线选型实验。四份短程序都**没有写设备的能力**。对照只覆盖一个局部规则，未实现新的协议适配器。常规框架构建不依赖本目录的工具。

## 同一个技能，换一种实现

[原始记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rail/manifest.json)的批次为 `a683ce89a2584aac80a6`。从 `nominal.retained`、`medium.retained`、`heavy.retained`、`shift.retained` 各取 72 场。每个条件使用相同的 12 个种子 2026122901–2026122912，覆盖 MuJoCo 与 PhysX、0.5、1、2 ms 三档物理步长。控制周期 10 ms。仅取开始到首次求助或局部执行完毕的片段，求助后的指导与恢复另行评价。

[提取脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/extract.py)把每拍编码器读数作为输入。每个实现从零开始独立更新自己的设定值和慢速状态。已记录的下一次提议、求助和激活时刻只用于比对。实验中用 `2 × 设定值 + 慢速标志` 表示决策，`-1` 表示求助。输入中另加 288 个 `-1000000` 分隔符复位，只在本实验有效。动态库用 C 调用约定传递 32 位有符号值与调用者拥有的独立缓冲区。

[Python](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/measure.py)、[C++](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/rail.cpp)、[Rust](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/rust/src/lib.rs)、[Blood](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/blood/main.blood) 均匹配 **288 场、32,888 拍、72 次求助**，其中 214 场发生局部减速。每种实现还单测了滞后 −9,501、−9,500、8,579、8,580、9,500、9,501 µm 六个边界输入。三个编译型实现还用相同输入通过了 [WebAssembly 回放](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/wasm.js)，每个模块的宿主导入表为空。Rust 在此目标启用 `no_std`。这项检查没有启动物理引擎，没有计入重规划、设备交互或任务验收。

### 局部程序学到了什么

[提取器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/sim/qualification.py)预先规定取告警前两拍的滞后，并用恢复后三次相同步幅辨认已有程序。第一次经验在 140 ms 给出 22,400 − 13,820 = 8,580 µm，后三拍对应 `gentle` 的 700 µm。通过三次独立复验后才留下[程序卡](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rail/card.json)。

- 在副本上把该编码器读数增加 100 µm，提取值变为 8,480 µm。将恢复后三拍改成 600 µm 后，因没有匹配的程序而拒绝提取。
- 把 72 场 `heavy.review` 的受助记录分别送入同一提取器，得到 50 个不同的候选阈值，范围为 8,401–9,029 µm，全部是 `gentle`。它是本版 [normal 唯一可选的更慢程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/sim/skill.py)。这些候选只用于分析，未替换原程序卡，也未独立取得资格。
- 换到抓取、转笔等任务，需重新定义技能能观察什么、能改变什么、何时求助、如何验收。上述结果未证明跨任务学习，也没有证明阈值最优。

## Blood 能具体帮助什么

[两个模拟编码器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/blood/source.blood)实现同一 `Encoder` 服务。`decide` 用 `needs` 声明所需读数，测试用 `provide` 选择提供方。当前命令为 22,400 µm，读数 13,821 µm 时下个候选是 24,000 µm，读数 13,820 µm 时切入慢速，候选改为 23,100 µm。部署适配器还需要真实的采样与时效证据。

[差分测试](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/blood/boundary_tests.blood)的参考值由固定状态下的三个预期结果直接给出。使用 [verify](https://github.com/anomalyco/blood/tree/5e39bf1df33b6f948a10ad29dc8060682bf0233d/pkg/verify) 和种子 20261229，在 ±11,000 µm 内抽取 4,096 个滞后，得到 `Sampled`。另一项测试故意把触发点推迟到 9,500 µm，在 0–11,000 µm 内查找分歧，并将反例缩至 8,580 µm。测试同时核对失败类别和双方候选。固定状态的抽样不保证所有轨迹均正确。

[锁文件](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/blood/package.lock)把测试依赖固定到 Blood v0.0.26 对应的提交。它与协议[参考文献第 23 项](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md#tools)阅读的源码快照不同。单独试用 Blood 只需运行以下命令，首次获取依赖需要联网。

```sh
cd docs/validation/languages/blood
blood pkg fetch --frozen
blood check --frozen --offline
blood test --frozen --offline
```

## 调用位置对开销的影响

2026-12-29，Intel Core Ultra 9 285K，Linux x86-64，绑定 CPU 2，未隔离其他系统任务。CPython 3.14.4，Clang 21.1.8 C++26，Rust 与 Cargo 1.97.1，Blood 0.0.26。主机使用发布优化和提前分配的输入输出。左列每次回放只调用一次整批函数，右列由 Python 推进循环，原生版本每拍用 `ctypes` 调一次。Blood 每次调用后还立即查询异常状态。

| 实现 | 整批执行，ns/拍 | Python 逐拍驱动，ns/拍 |
| --- | ---: | ---: |
| Python | 102.31 | 103.69 |
| C++ | 2.96 | 300.89 |
| Rust | 3.32 | 300.72 |
| Blood | 2.88 | 370.71 |

每种方式预热 3 次，按固定种子打乱实现顺序取 [25 轮样本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/languages/samples.json)。整批原生每轮 40 遍，其余每轮 2 遍。每轮总时长除以遍数和实际决策拍数，表中为这些均值的中位数。包含复位和输出写入，排除读取、解析、预分配、编译和结果比对。不同编译器和调用方式的工作量不同。这里不能推断语言的普遍排名、单拍尾延迟或硬实时保证。

**对部署的建议**是让实时侧用新观测逐拍反馈，在同一进程或控制器中完成密集计算。Python 传递目标、参数、异常或复核请求。批量输入限于离线回放，真实控制中不能为了降低调用成本而等待未来观测。

## 去掉操作系统之后还需要什么

使用 `readelf -d` 检查本次 Linux 动态库，三者均有对 `libc` 的直接依赖。C++ 还列出 `libstdc++`、`libm` 和 `libgcc_s`，Rust 还列出 `libgcc_s` 和动态加载器，Blood 还列出动态加载器。这里只记录指定链接命令的产物，工具链与选项会改变依赖。

**以下是 0.1 的历史测试。** 当时用[同一份探针](https://github.com/genglyu/weftlark-rust/tree/e346278b8cde18d323d13d0b599fc2761ffc0b4d/docs/validation/languages/targets)编译框架 `a6b00e8` 的 `src/runtime.cpp` 和 `src/types.cpp`，检查模拟设备正常写入一次、先撤销再提交时拒绝且零写入，两条路径均收到一次屏障通知。该探针只声明执行轴，向 0.2 提交观测时会缺少独立的输入声明。五个测试文件随原工具链留在 `e346278`，该提交的 C++ 核心与 `a6b00e8` 相同。现行 Rust 目标检查见 [check_freestanding.sh](../../../tools/check_freestanding.sh)，C++ 对照见 [CTest](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/CMakeLists.txt)。

- WebAssembly 使用 WASI 的 C++ 头文件和静态 C 库，异常终止映射为陷阱，[运行前检查](https://github.com/genglyu/weftlark-rust/blob/e346278b8cde18d323d13d0b599fc2761ffc0b4d/docs/validation/languages/targets/check-probe.js)宿主导入为空。执行仍需要 WebAssembly 引擎。
- Cortex-M3 目标使用 `arm-none-eabi`，链接测试用内存与终止函数，Unicorn 提供指令模拟和内存。ELF 无未解析符号。未覆盖启动、调度、真实外设、物理退出或目标板时限。

## 复现入口

从框架根目录执行。两组脚本各在 `build/` 下生成独立输出。第一组使用 [完整双引擎批次](../rail/README.md#复核与限制) 的逐场压缩记录，仓库仅保留清单和逐场摘要。先按上文取得 Blood 的测试依赖。需要 Clang、Cargo、Rust 的 `wasm32-unknown-unknown` 目标、`wasm-ld`、Node.js 和 Python。本机用 Node.js 22.22.1。`taskset` 的核号按当前机器调整。

```sh
BLOOD_CPU=generic taskset -c 2 docs/validation/languages/run.sh \
  build/rail-verification/a683ce89a2584aac80a6
```

第二组独立验证两个目标，不需要原始轨迹或 Blood。脚本采用 Ubuntu 的软件包布局，传入系统根下的 `usr` 目录。需要 Clang 21、LLD 21、`wasi-libc`、`libc++-21-dev-wasm32`、`libc++abi-21-dev-wasm32`、`libstdc++-arm-none-eabi-dev` 14.2.1、`libnewlib-dev`、`binutils-arm-none-eabi`、Python 的 Unicorn 2.1.4 和 pyelftools 0.32。Clang 和 LLD 命令需位于 `PATH`。

```sh
legacy=$(mktemp -d)
git archive e346278b8cde18d323d13d0b599fc2761ffc0b4d | tar -x -C "$legacy"
(cd "$legacy" && docs/validation/languages/targets/run.sh /usr)
```
