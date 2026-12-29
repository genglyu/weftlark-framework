# 织翎 · Weftlark

[English](README.md) · [织翎协议](protocol/SPEC.md) · [参考文献](protocol/REFERENCES.md) · [框架接入](docs/framework.zh-CN.md) · [体系设计](docs/architecture.zh-CN.md) · [验证记录](docs/validation.zh-CN.md)

**织翎研究机器人如何把任务交给局部技能，在异常时集中注意力，并凭独立证据判断任务结果。** 本仓库提供官方推荐框架。控制核心使用 C++，支持用 `clang-repl` 交互试验。任务板、求解器、技能内部算法和厂商驱动可以独立选择。

## 两个仓库，各自发版

| 入口 | 用途 |
| --- | --- |
| [weftlark-protocol](https://github.com/genglyu/weftlark-protocol) | 规定委托、求助与恢复、最终写入和验收。提供字段、预期轨迹和第三方检查工具。 |
| [weftlark-framework](https://github.com/genglyu/weftlark-framework) | 提供 [C++ 运行时](include/weftlark/runtime.hpp)、[双资源示例](examples/skills.cpp)、[独立 Python 对照](examples/python_peer.py) 和原有研究原型。 |

`protocol/` 是固定提交的 Git 子模块。第三方可只依赖协议。协议 0.1 目前是离线互操作草案，相同版本还需要匹配技能、控制模式、轴序、单位、时钟和证据条件。私有仓库的访问权分别管理。

使用[来源约束 Scope 1](protocol/SCOPE.md)可在进入基础时钟前隔离不同实验、仿真与物理来源。C++ 提供[类型化检查](include/weftlark/scope.hpp)，回放适配器的 `--scope RUN` 只接收指定的仿真运行。它不会生成物理执行凭据。

[实现语言与设备依赖](docs/validation/languages/README.md)比较 Python、C++、Rust 和 Blood 的局部决策，包含可单独运行的 Blood 测试和跨目标验证。常规构建无需安装这些实验工具。

## 运行推荐框架

需要 CMake 3.21+ 和至少支持 C++20 的编译器。构建默认使用工具链和 CMake 共同识别的最高模式，依次尝试 C++26、23、20。C++26 支持仍在完善，可用 `-DCMAKE_CXX_STANDARD=23` 固定版本。公开头文件保持 C++20 兼容。默认测试使用 Python 3.10+ 标准库。只使用控制核心可以关闭测试和示例。

```sh
git clone --recurse-submodules git@github.com:genglyu/weftlark-framework.git
cd weftlark-framework
git submodule update --init --recursive
cmake -S . -B build/local -DCMAKE_BUILD_TYPE=Release
cmake --build build/local --parallel
ctest --test-dir build/local --output-on-failure
build/local/weftlark-demo
```

已有工作树从更新子模块那行开始。示例中手部和底盘同时求助，只有一个注意力名额。手部截止更早，先获得建议。两者都要重新观察、经本地技能确认后才能继续。独立合成验收给出底盘成功、手部未知。两个设备都已交还资源。

## 快速修改和完整验证

推荐 AI Agent 用可选的 [FTLC](docs/validation/iteration/README.md) 快速编译能独立运行的 C++ 示例。将 `FTLC` 设为编译器路径，运行 `tools/ftlc.sh`。若已在 `PATH` 中提供 `ftlc`，可直接运行。脚本输出结构化编译诊断，只访问模拟设备。需要预编译厂商库或特定 C++26 特性时，直接使用目标平台的工具链。正式回归继续使用 CMake。

使用可选的 `clang-repl`，可修改 [局部技能](tools/follow.hpp) 后直接运行下一条轨迹。交互环境只使用内存中的模拟设备。独立启动默认使用 C++26，可设 `WEFTLARK_CXX_STANDARD=23` 或 `20`。CTest 会传入本次构建所选的模式。

```sh
tools/repl.sh < tools/skill.repl
tools/repl.sh < tools/revoke.repl
```

跨语言回放工具另需 `nlohmann_json` 3.11+ 的 CMake 配置。JSON 解析用于离线回放和仿真实验。若已安装 `clang-repl`，可额外打开 `-DWEFTLARK_TEST_REPL=ON`。

```sh
cmake -S . -B build/full -DCMAKE_BUILD_TYPE=Release \
  -DWEFTLARK_BUILD_REPLAY=ON -DWEFTLARK_BUILD_BENCHMARK=ON
cmake --build build/full --parallel
ctest --test-dir build/full --output-on-failure
python3 -B protocol/conformance.py -- build/full/weftlark-replay
python3 -B protocol/conformance.py -- python3 -B examples/python_peer.py
python3 -B protocol/conformance.py --scope -- build/full/weftlark-replay --scope trial.1
python3 -B protocol/conformance.py --scope -- python3 -B examples/python_peer.py --scope trial.1
python3 -B -m examples.bridge build/full/weftlark-replay
build/full/weftlark-bench
```

## 全仿真推送实验

[实验设计与复现](docs/simulation.zh-CN.md) · [双引擎结果](docs/validation/rail/README.md) · [超出模型范围后的恢复](docs/validation/recovery/README.md)

[推送示例](examples/rail.py)将 C++ 最终写入接到接触仿真上。另一个 MuJoCo 模型负责推演，局部技能根据自己的下发与编码器历史形成减速规则，独立工位测量负责验收。每条事件另由 Python 对照实现复核。在上述回放适配器构建完成后，从仓库根目录用独立 Python 环境运行。

```sh
python3 -m pip install '.[simulation]'
python3 -B -m examples.rail --native build/full/weftlark-replay
```

将输出目录代入 `python3 -B -m examples.check_rail BATCH` 可离线复核。默认仅运行 MuJoCo。在已配置许可和本机 Isaac Sim 6.3.0 Docker 镜像的环境中可追加 `--engines both`。追加 `--matrix full` 可运行全部配对种子和步长。启用回放适配器后，另设 `-DWEFTLARK_SIM_PYTHON=/绝对路径/python` 即可在 CTest 中运行 MuJoCo 集成测试。推演和通信期间仿真时钟暂停，实验不测实时性能。

## 保留的 Python 研究原型

```sh
python3 -B -m weftlark hand
python3 -B -m weftlark base --jsonl
python3 -B -m weftlark both --summary
python3 -B -m unittest
```

[运动参考和局部反馈](docs/control.md)研究单项技能如何根据可用观测生成候选。手部每 2 ms、底盘每 20 ms 计算一次。两者各有 9 次决策、6 份独立观测、7 个候选和 2 次拒绝。[桥接示例](examples/bridge.py)将候选送往 C++ 最终写入检查，保留拒绝和未知结果。`python3 -m pip install .` 安装 Python 包与 `weftlark` 命令。

## 研究边界

织翎的名字取自鸟衔枝筑巢和人用熟悉针法织出新花纹这两个画面。长期目标是从少量示范理解意图，通过练习减少指导，在条件变化时重新观察或求助。当前包括合成轨迹、接触仿真和有限的局部规则提取，尚无通用训练、真机验收、分布式互锁或端到端实时保证。平台须自行验证最终写入、物理退出和测量可信度。
