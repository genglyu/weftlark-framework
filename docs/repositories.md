# 织翎仓库与版本选择 · Weftlark repositories

要实现协议，从协议仓选定版本与所需扩展。要运行现有实现，从对应语言仓的安装说明开始。各仓独立发版，同一版本号不保证覆盖范围相同。

| 仓库 | 交付内容 | 最小入口 |
| --- | --- | --- |
| [weftlark](https://github.com/genglyu/weftlark) | 总入口、理论与研究问题 | [兼容范围](https://github.com/genglyu/weftlark/blob/main/COMPATIBILITY.md) |
| [weftlark-protocol](https://github.com/genglyu/weftlark-protocol) | 语言无关的规则、字段、案例、数学模型和检查器 | `python3 -B reference.py --case C4-01` |
| [weftlark-rust](https://github.com/genglyu/weftlark-rust) | 官方推荐实现、Rust 组件和原生桥接 | `cargo build --offline --locked --release` |
| [weftlark-cpp](https://github.com/genglyu/weftlark-cpp) | C++20 对照库、CMake 安装与可选回放 | `cmake -S . -B build/core && cmake --build build/core` |
| [weftlark-python](https://github.com/genglyu/weftlark-python) | Python 研究包、独立读端、联合回放和仿真编排 | `python3 -B -m weftlark both --summary` |

## 当前开发范围

Rust 是当前主实现。C++ 和 Python 的实现、接口和依赖锁保持冻结。可运行历史版本做对照。总入口[锁定的提交](https://github.com/genglyu/weftlark/blob/main/COMPATIBILITY.md)分别记录各仓实际依赖。Rust 继续前进时，不顺带升级 Python 引用的 Rust 子模块。比较前核实实际版本。

跨语言共用的任务、环境、练习配置、参试程序、技能包和[实验记录](https://github.com/genglyu/weftlark/blob/main/reports/README.md)在[总入口](https://github.com/genglyu/weftlark/blob/main/benchmarks/README.md)。本仓只维护 Rust 框架、接口示例与实现测试。新策略在总入口练习和复测。独立实现按共同支持的协议对读，移植同一策略另比较逐拍决定。

## 命名和依赖方向

协议仓使用 `weftlark-protocol`，独立实现使用 `weftlark-<language>`，语言后缀采用约定的小写名。[`weftlark`](https://github.com/genglyu/weftlark) 汇集理论、总体路线和跨仓版本说明。每个实现各自维护清单、示例、自动检查和支持范围。协议标识、Cargo 包名 `weftlark`、Python 导入名 `weftlark` 和 CMake 目标 `weftlark::runtime` 保持原样。[扩展命名规则](naming.md)另行约定。

每个实现通过 `protocol/` 固定规范。核心库或纯 Python 包可单独使用。协议案例在对应子模块运行。Python 的联合回放另锁定 `rust/`，其中的 `rust/protocol/` 应与直接引用的协议相同。Rust 和 C++ 构建均无需检出 Python 仓。Git 子模块只提供显式选择的源码版本，不把另一种语言的运行时加入默认构建。

## 已有检出和旧研究

Rust 主仓在 GitHub 上从 `weftlark-framework` 原地改名。短名 `weftlark` 已由总入口使用。旧检出若曾从短名克隆，先检查 `git remote -v`，确认有 Rust 的 Cargo 清单和原提交历史再改地址。建议本地目录也使用 `weftlark-rust/`，同步调整下游 Cargo 路径、构建脚本、环境变量和编辑器工作区。在原检出目录执行以下命令，使用 SSH 的项目可将地址换为 `git@github.com:genglyu/weftlark-rust.git`。下游若以 Git 子模块或 Git 依赖引用旧名，也要更新相应清单并检查锁文件。

```sh
git remote set-url origin https://github.com/genglyu/weftlark-rust.git
git remote get-url origin
git submodule sync --recursive
git submodule status --recursive
```

[分仓前的完整快照](https://github.com/genglyu/weftlark-rust/tree/6bbb2d82e223c7742966d1deb2807e26155b1de7)保存原 `cpp/`、`weftlark/`、混合构建和研究命令。当时 `docs/validation/` 的记录按各自指定的提交、外部原件和条件解释。重现旧命令使用相应快照。当前回归按[验证入口](validation.zh-CN.md)选择。

## Cross-language checks

Run the following commands from a fresh **Python repository** checkout with Git, Python 3.10+ and a recent Rust toolchain. Record both implementation commits and the protocol revision. Use `git submodule status --recursive` to spot local substitutions before comparing results.

```sh
git submodule update --init --recursive
git submodule status --recursive
tools/check.sh current
tools/check.sh integration
tools/check.sh records
```

The optional Rust examples `identify_slide`, `recover_pick` and `recover_evidence` read their reviewed recipes as data from this Python checkout. The runner sets `WEFTLARK_PYTHON_ROOT`. When invoking the binaries directly, run them here or set that variable to the absolute checkout path. Missing or changed recipe bytes block input processing. No recipe is executed by the Rust reader.

To compare C++, build its optional [replay executable](https://github.com/genglyu/weftlark-cpp#验证) against the same protocol revision. In the Python checkout run `tools/check.sh cpp /absolute/path/to/weftlark-replay`. The matching cases establish only the behavior of those readers for the tested inputs.
