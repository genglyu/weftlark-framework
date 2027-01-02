# 织翎验证入口

[设计与维护方针](decisions.zh-CN.md) · [协议检查器](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) · [逐批历史摘录](https://github.com/genglyu/weftlark/blob/main/reports/validation-history.zh-CN.md) · [框架接入](framework.zh-CN.md)

实验记录、历史复现和跨仓对照由[总入口](https://github.com/genglyu/weftlark/blob/main/reports/README.md)维护。框架检验只需本仓和固定的协议。

## 从干净检出开始

在框架根目录运行。只检查[最小核心](installation.zh-CN.md)用 `tools/check.sh core`，仅需 Rust 和 Cargo。完整检查还需要 Python 3.10+。锁定的组件依赖中，`sha2` 0.11.3 要求 Rust 1.88+。本次没有测最低可用版本。本机已有项目工具链时可先执行 `. ./build/rust/env`。

```sh
git submodule update --init --recursive
git submodule status -- protocol
tools/check.sh docs
cargo fetch --manifest-path crates/Cargo.toml --locked
cargo fetch --manifest-path examples/Cargo.toml --locked
cargo fetch --manifest-path examples/hotplug/Cargo.toml --locked
tools/check.sh components
tools/check.sh current
```

| 入口 | 检查什么 | 需要什么 |
| --- | --- | --- |
| `tools/check.sh docs` | 目录、文档路径、协议派生文件、智能体入口、只读接口与导出结果。用[完整检查](reference.md#验证或更新资料)校验每份 HTTP 响应的结构 | Python 3.10+、锁定的协议。完整检查另装开发验证器，无需 Rust、网络服务或设备 |
| `tools/check.sh core` | 核心离线构建、默认存储与 `alloc` 两组测试 | 根清单、锁、源码和测试。无需协议、Python、组件及示例 |
| [`tools/check.sh proofs`](verification.md) | 四组 Rust 有界验证与可达性检查，单独运行。协议证明另用 `python3 -B protocol/formal/mutations.py` | Rust 检查用 Python 和 Kani 0.69.0。协议检查用 Python 和 Lean 4.24.0。均不影响最小安装 |
| [`tools/check.sh components`](../tools/checks/components.py) | 包与示例命名、工作区边界、裁剪后核心、下游应用、组件依赖和示例按需安装 | Rust、Python、组件与示例的本机 Cargo 缓存。全程离线 |
| [`tools/check.sh current`](../tools/check.sh) 或 `tools/check.sh` | Rust 工作区、示例、协议与文档检查 | 已检出协议、Python 标准库、Cargo 依赖。无需实验记录或其他语言实现 |
| [Python 仓](https://github.com/genglyu/weftlark-python) · `tools/check.sh current` | 安装包源码、独立读端和协议对读 | Python 3.10+、协议子模块、临时 Unix 套接字 |
| Python 仓 · `tools/check.sh integration` | Rust 与 Python 联合复核，含热插拔和原始证据比对 | [递归检出](repositories.md#cross-language-checks)及对应的 Rust 工具链 |
| Python 仓 · `tools/check.sh records` | 用当前实现复核选定原件和预期输出 | 与各自归档分开，检查程序退出状态与源码摘要 |
| Python 仓 · `WEFTLARK_SIM_PYTHON=/path/to/python tools/check.sh sim` | 原生绑定、监督、发现、外设接入、交接与推演 | 带 MuJoCo 的 Python、[绑定的独立构建依赖](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)和示例输入 |
| [C++ 仓](https://github.com/genglyu/weftlark-cpp) · CTest | 核心、可选示例与协议对读。另有 Python 仓 `tools/check.sh cpp` | CMake、C++20。选择回放后需要 nlohmann_json，协议测试另需 Python |
| [`tools/check_freestanding.sh`](../tools/check_freestanding.sh) | Rust 核心在无系统库和全局分配器时的链接与模拟写入 | WebAssembly 和 Cortex-M4 目标、Node.js、[指令仿真依赖](../tools/check_thumb.py) |

`current`、`records` 和 `sim` 使用检出的协议。核心、组件、示例和独立下游各用自己的锁。仿真绑定另按[仿真接入](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)准备依赖。记录缺失应标记未复核，不用当前输出代替原件。

## 记录索引

[按历史批次查阅](https://github.com/genglyu/weftlark/blob/main/reports/validation.zh-CN.md#记录索引) · [复核各版本](https://github.com/genglyu/weftlark/blob/main/reports/README.md)。
