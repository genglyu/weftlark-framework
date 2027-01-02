# 织翎可选示例

**第一次接入**　[单轴反馈应用](feedback/README.md)有独立清单和锁文件，运行 `cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml` 即可。它和下述示例工作区分开构建，无须注册表缓存。

示例是框架的下游应用。核心和组件均可在没有本目录时构建。这里的命令从**仓库根目录**运行。示例工作区需要本机组件清单和 Cargo 索引，准备方法见[安装说明](../docs/installation.zh-CN.md)。

Rust 核心示例放在 [rust/core](rust/core)，对照的 [C++ 示例](https://github.com/genglyu/weftlark-cpp/blob/main/examples/skills.cpp) 在独立仓库通过 CMake 构建。原有的 Cargo 目标名和命令保持不变。新项目可参考[扩展命名](../docs/naming.md)与[贡献规范](../CONTRIBUTING.md)。

## 选一个例子

只想看动作程序与验收程序如何分开比较，可从[运料车的两条同观测轨迹](feedback/README.md#cross-review)开始。这个例子也有独立的构建入口。

临时运行用 `cargo run`。保留可执行程序用 [`cargo install`](https://doc.rust-lang.org/cargo/commands/cargo-install.html) 选定名称和安装前缀。

```sh
cargo run --manifest-path examples/Cargo.toml --locked --features core --example skills
cargo install --locked --path examples --features core --example skills --root "$PWD/build/demo"
build/demo/bin/skills
```

[双资源例](rust/core/skills.rs)里手部和底盘争用一个注意力名额。两者都交还了资源，只有底盘有足够的成功证据。

完整的策略、练习和对照程序由[总入口](https://github.com/genglyu/weftlark/blob/main/benchmarks/README.md)维护。这里的接口示例可独立构建。

[清单](Cargo.toml)用 [`required-features`](https://doc.rust-lang.org/cargo/reference/cargo-targets.html#the-required-features-field) 声明每个目标所需的特性。没有默认开启的组。按组编译可用 `cargo build --manifest-path examples/Cargo.toml --locked --features grove --examples`。

| 特性 | 示例名 | 用途 |
| --- | --- | --- |
| `core` | `skills`、`benchmark`、`periodic` | 双资源调度、内存循环、周期探针 |
| `core,component` | [`parallel_cell`](rust/component/parallel_cell.rs) | [并行采集与推演](../docs/parallel.zh-CN.md)，工位调用机器人，机器人内部调用手臂 |
| `component` | [`wrist_components`](rust/component/wrist.rs) | 换相机时封闭旧预览、保留失败清理并重新绑定 |
| `view` | [`inspect`](rust/view/inspect.rs) | 取景面板与一次性请求，不用枝境 |
| `grove` | [`partner_scope`](rust/grove/partner_scope.rs) | 用枝境复核对同伴动作的预测，保留未看到结果的分母，换搭档或标定后拒绝沿用 |
| `grove` | `roost`、`abstraction`、`depot`、[`rail_budget`](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/rail.md) | [枝境](../docs/grove.zh-CN.md)的策略比较、世界模型和物理仿真参数复用。演示程序另外用到 JSON 与 Wire |
| `wire` | `branch_selection`、`discriminate`、`identify_slide`、`method_choice`、`plan_review`、`recover_evidence`、`recover_pick`、`robo_harness`、`routine_pick`、`self_model`、`share_catalog`、`slide_memory`、`transition_lab` | [协议与应用对照](rust/wire)。全组编译前初始化协议子模块，`share_catalog` 会读取协议夹具 |

## 选独立应用

[雾谷接力](crossing/README.md)是本工作区内独立的应用包。它有自己的 `view` 开关。下列两个前缀分别保留无界面和可接操作台的版本。三维网页资产按该应用的说明另行构建。

```sh
cargo install --locked --path examples/crossing --root "$PWD/build/batch"
build/batch/bin/grove-crossing --batch
cargo install --locked --path examples/crossing --features view --root "$PWD/build/panel"
build/panel/bin/grove-crossing --watch < /dev/null
```

[热插拔应用](hotplug/README.md)保留独立工作区和锁，示范第三方怎样在框架外扩展。Python 研究示例从 [Python 仓](https://github.com/genglyu/weftlark-python)运行，安装 `weftlark` Python 包不会安装 `examples`。跨语言回放、仿真依赖和历史材料分别见[验证入口](../docs/validation.zh-CN.md)。
