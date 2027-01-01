# 修改一个技能，多久能看见结果？

**历史计时。** 72 行数据采自 0.1 期间的 C++ 对照工具链。工具保留供可选开发使用，当前构建结果与耗时请在指定版本和本机环境重新测量。

[框架入口](../../../README.zh-CN.md) · [双资源示例](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/cpp/skills.cpp) · [原始 72 行数据](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/iteration/trials.csv) · [测量脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tools/measure_edit.py)

**本页验证 C++ 对照实现的开发工具。** 官方 Rust 框架使用 [Cargo](../../../README.zh-CN.md#快速修改和完整验证)。AI Agent 可选用 FTLC 快速检查能独立编译的 C++ 示例。 保留 `clang-repl` 用于在同一进程内逐步查看状态，正式构建、运行库接入和回归验证继续走 CMake、GCC 或 Clang。这里测量了编译器能节省的时间。没有测模型推理、修改正确率、仿真或整轮 Agent 的加速比。

## 如何选工具

| 正在做的事 | 建议入口 | 退出条件 |
| --- | --- | --- |
| 改一处技能表、判断式或求助分支 | `tools/ftlc.sh` | 检查诊断、模拟写入及验收结果。可执行文件每次都在新目录生成 |
| 观察撤销前后的状态或试一段新输入 | [交互工作台](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/cpp.zh-CN.md#用-clang-repl-试验) | 同时检查写入次数和屏障次数 |
| 使用特定 C++26 特性、厂商二进制库、共享库或 ASan | [CMake 构建](https://github.com/genglyu/weftlark-cpp#安装) | 在实际部署工具链和目标平台独立验证 |
| 改了协议行为或控制权判据 | [基础与 Scope 1 检查](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) | 对照独立实现、负例和预期轨迹，检查决策和模拟写入 |

FTLC 0.5.4 的默认 C++ 模式是 C++23。其 [C++26 模式与库差异](https://github.com/rysana-os/ftlc/blob/7773ef165f5602d729ad668c44235d5949c898c5/docs/differences.md)包括实验性契约和不同的标准库实现。它将所需源码一起编译，在本机生成静态 Linux 可执行文件，不能直接链接预编译的 `.o`、`.a` 或 `.so`。无需把它设成整个工程的 `CXX`。使用自己的运行库仍有目标平台约束。

## Agent 的一次修改

从框架根目录运行，工具由调用方提供。脚本依次检查环境变量 `FTLC`、`PATH` 中的 `ftlc` 和仓库本地的 `build/toolchain/bin/ftlc`。[FTLC 0.5.4 发布页](https://github.com/rysana-os/ftlc/releases/tag/0.5.4)中的 x64 Linux 编译器在本次测试中的 SHA-256 是 `34b5bee74a1f50a0aeea374d0bfaa38757973dea15dae98f3fb5132285d7d3f7`。仓库不分发编译器。

```sh
export FTLC=/absolute/path/to/ftlc-x64-linux
tools/ftlc.sh
python3 -B tools/measure_edit.py --ftlc "$FTLC"
```

[启动脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tools/ftlc.sh)直接编译当前示例。编译失败时读取标准错误中的 [JSON Lines 诊断](https://github.com/rysana-os/ftlc/blob/7773ef165f5602d729ad668c44235d5949c898c5/docs/agents.md)。`file`、`line`、`col` 定位错误，列从 1 开始按字节计。修改之前核对文件、当前内容和预期令牌。只有编译成功才执行。诊断位置有时是错误显现的位置。最初示例的局部 `send` 在两次委托调用处报告 `Resource` 到 `int` 的转换失败。将示例的辅助函数改名为 `send_event` 即可消除差异。无需修改运行时和协议。

测量脚本在临时副本中检查模拟设备的**实际写入**。先确认首值 10，改成 11 后再检查完整输出，随后故意引入未声明的标识符。接手后为 FTLC 补了一步，按诊断的字节位置在副本中将该标识符替换为预设值 12，重编后再次检查全部写入、求助顺序、底盘成功和手部未知。这个定向修复不计入计时，也没有测试模型自主修复。

可将上述检查加入 CTest。默认构建不需要 FTLC。

```sh
cmake -S . -B build/iteration -DBUILD_TESTING=ON -DWEFTLARK_TEST_FTLC=ON -DFTLC_EXECUTABLE="$FTLC"
cmake --build build/iteration --parallel
ctest --test-dir build/iteration -R '^ftlc[.]edit$' --output-on-failure
```

## 交接测量复核

2026-12-29，Intel Core Ultra 9 285K，Linux x86-64。框架 `4d60a7e` 的隔离副本使用上述函数改名，以 `-O0` 运行。每个工具各 24 轮，每轮轮转起始工具，使用独立工作目录和用户缓存目录，未清理系统页缓存。下表是从原始数据重新计算的中位数，括号内是第 23 个有序样本，按最近秩取第 95 百分位。单位为毫秒。

| 工具 | 首编至运行结束 | 修改一值至运行结束 | 非法标识符至诊断返回 |
| --- | ---: | ---: | ---: |
| FTLC 0.5.4 | 25.66 (29.41) | 21.18 (21.92) | 12.78 (13.41) |
| GCC 15.2.0 | 297.87 (303.51) | 251.00 (261.53) | 135.74 (142.98) |
| Clang 21.1.8 | 277.43 (286.42) | 237.60 (245.84) | 158.19 (166.00) |

FTLC 用默认 C++23 模式从源码整体构建。GCC 和 Clang 在原始比较中用 C++20，首编并行编译三个翻译单元。修改后只重编示例并复用核心对象再链接。诊断阶段不运行程序。按中位数计算，相对 GCC 和 Clang，FTLC 的单次修改分别节省约 230 和 216 毫秒。不同编译模式、链接策略和运行库都是该工作流的一部分。复测时可用 `--std 26` 单独改变 GCC 和 Clang 的模式，另存结果。

```sh
python3 -B tools/measure_edit.py --ftlc "$FTLC" --trials 24 --std 20 \
  --cxx "$(command -v g++)" --cxx "$(command -v clang++)" > build/iteration/local.csv
```

## 交叉检查

接入当前源码后，FTLC 的 `-O0` 和 `-O3` 各通过原生检查、基础协议 67 个案例 560 个事件、Scope 1 的 12 个案例 168 个事件，以及与 Python 对照的 21,514 条事件。后者为种子 20261229 至 20261252，含 11,789 次拒绝、632 次模拟写入。协议固定在 `7938efe`。这些检查不涉及真机。以下命令需要 `nlohmann/json.hpp` 3.11+ 所在的头文件目录。

```sh
set -eu
mkdir -p build/iteration
export JSON_INCLUDE=/absolute/path/to/include
for opt in 0 3
do
  "$FTLC" -O"$opt" -Icpp/include cpp/src/types.cpp cpp/src/runtime.cpp \
    "-DWEFTLARK_EXPECT_VERSION=\"$(head -1 protocol/VERSION)\"" \
    cpp/tests/runtime.cpp -o build/iteration/check
  build/iteration/check
  "$FTLC" -O"$opt" -Icpp/include -I"$JSON_INCLUDE" cpp/src/types.cpp cpp/src/runtime.cpp \
    cpp/tools/replay.cpp -o build/iteration/replay
  python3 -B protocol/conformance.py -- build/iteration/replay
  python3 -B protocol/conformance.py --scope -- build/iteration/replay --scope trial.1
  python3 -B -m tests.native.differential build/iteration/replay
done
```
