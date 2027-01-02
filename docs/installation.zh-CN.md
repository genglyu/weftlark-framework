# 按需安装织翎

[框架接入](framework.zh-CN.md) · [示例目录](../examples/README.md) · [组件检查](validation.zh-CN.md) · [界面插件](interaction.zh-CN.md)

**只要控制库，在仓库根目录执行 `cargo build --locked --offline --release` 即可。** 根包是 Rust 库，应用通过 Cargo 依赖使用。`cargo install` 用于选择要放进 `bin/` 的程序。示例与框架共用一个 Git 版本，分别管理构建依赖。协议保持单独版本。

## 选库

假定应用和框架目录相邻。最小应用的 `Cargo.toml` 只需 `[dependencies]` 下的 `weftlark` 一行。下例还演示了如何在应用里给组件宿主、枝境和面板各设一个开关。删去可选依赖时同步删去对应的特性。

```toml
[dependencies]
weftlark = { path = "../weftlark-rust" }
weftlark-component = { path = "../weftlark-rust/crates/component", optional = true }
weftlark-grove = { path = "../weftlark-rust/crates/grove", optional = true }
weftlark-view = { path = "../weftlark-rust/crates/view", optional = true }

[features]
default = []
services = ["dep:weftlark-component"]
rehearse = ["dep:weftlark-grove"]
panel = ["dep:weftlark-view"]
```

在应用中用 `#[cfg(feature = "panel")]` 包住界面入口。这样 `cargo build`、`cargo build --features rehearse` 和 `cargo build --features rehearse,panel` 可以交付三种组合。应用为自己的构建保留锁文件。可直接参照[过桥应用](../examples/crossing/Cargo.toml)的 `view` 开关。

| 用途 | 选择 | 引入的依赖与限制 |
| --- | --- | --- |
| 按拍运行技能、处理委托和写入前检查 | [weftlark](../Cargo.toml) | `no_std`，默认固定存储，无第三方依赖。动态存储显式开启 `alloc` |
| 检查串行任务进展和测量依赖 | [weftlark-supervision](../crates/supervision/Cargo.toml) | 可选 `no_std` 库，只依赖核心。无分配器路径见[滑台示例](../examples/feedback/README.md)中的监督工具。示例应用使用标准库 |
| 运行时装配和撤下服务 | [weftlark-component](../crates/component/Cargo.toml) | 标准库与核心。只在协议对照测试中用到 JSON。可单独接入，无异步运行时依赖 |
| 做策略推演 | [weftlark-grove](../crates/grove/Cargo.toml) | 标准库与核心。没有渲染器、协议解析器或物理引擎。MuJoCo 与 Omniverse 的接入另见[仿真说明](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md) |
| 产生面板、核对一次性请求 | [weftlark-view](../crates/view/Cargo.toml) | 标准库、核心、[JSON 解析](../crates/json/src/lib.rs)与 `serde_json`。不依赖枝境、Wire、`sha2`、Node 或浏览器 |
| 离线处理协议记录、装载与校验 | [weftlark-wire](../crates/wire/Cargo.toml) | 开启核心 `alloc`，使用 JSON 和摘要库。只需要一项工具时用 `--bin` 指名 |
| 回放 JSON Lines | [weftlark-replay](../crates/replay/Cargo.toml) | 使用 Wire 和模拟写入端 |
| 组合、展示和对照 | [示例工作区](../examples/Cargo.toml) | 仅应用依赖框架。自有特性决定编译哪些目标。三维前端另行安装 |

Cargo 可以在同一次构建中[合并依赖特性](https://doc.rust-lang.org/cargo/reference/resolver.html#features)。例如把 Wire 和控制库链接到同一个程序，最终核心会带 `alloc`。要求无分配器的端侧程序应单独构建，检查自身 `cargo tree -e features` 和目标产物。离线工具可放在另一个进程。

## 选程序

以下命令从框架根目录分别运行。`--root` 把安装限制在指定前缀，互不需要预装。示例的 `core` 特性属于示例包。

```sh
cargo install --locked --path crates/replay --root "$PWD/build/local-tools"
cargo install --locked --path crates/wire --bin weftlark-lock --root "$PWD/build/local-tools"
cargo install --locked --path examples --features core --example skills --root "$PWD/build/local-tools"
```

常规的 `git clone` 仍会取回同仓的示例源码。只交付核心源码时可从干净检出运行 `cargo package --locked --offline -p weftlark`，取 `target/package/weftlark-0.2.0.crate`。这是本地源码包，解包后作为路径依赖。包内保留 MIT 许可，无需发布到公共注册表。也可以直接交付根目录的 `LICENSE`、根清单、根锁文件和 `src/` 下的 Rust 源码。

### 从原工作区迁移

旧版在根目录用 `-p` 同时选择组件或示例。现在每次从根目录发起命令时先选择清单。根目录的 `--workspace` 只覆盖核心。构建默认写入所选工作区下的 `target/`。现有 Python 读端和比对脚本约定共用产物时，使用 `--target-dir target` 或导出绝对路径 `CARGO_TARGET_DIR`。

```sh
cargo build --manifest-path crates/Cargo.toml --locked -p weftlark-component
cargo build --manifest-path crates/Cargo.toml --locked -p weftlark-grove
cargo build --manifest-path crates/Cargo.toml --locked --release --target-dir target --bin weftlark-use
cargo run --manifest-path examples/Cargo.toml --locked --features view --example inspect
cargo run --manifest-path examples/crossing/Cargo.toml --locked --release -- --batch
```

已有集成若从 `target/release/` 同时寻找回放程序和协议检查器，例如 AMBAC 的接入脚本，在框架根目录执行下面的命令。旧目录中遗留的程序可能属于上一版，请按当前锁文件重新构建。

```sh
cargo build --manifest-path crates/Cargo.toml --locked --release --target-dir target \
  -p weftlark-replay -p weftlark-wire --bins
```

AMBAC 的 `--common` 对照还使用 `target/release/examples/` 下的两个程序。可以只为这项实验加装它们。

```sh
cargo build --manifest-path examples/Cargo.toml --locked --release --target-dir target \
  --features wire,grove --example self_model --example abstraction
```

**没有编译某个包，Cargo 仍可能要读取它的清单。** [工作区](https://doc.rust-lang.org/cargo/reference/workspaces.html)共用锁文件。[解析依赖](https://doc.rust-lang.org/cargo/reference/resolver.html#features)时还会考虑可选特性。仅减少默认成员，旧版在空缓存下仍因缺少 `serde_json` 而无法离线构建核心。因此[根包](../Cargo.lock)、[组件](../crates/Cargo.lock)和[示例](../examples/Cargo.lock)各有自己的锁。

- 只有核心承诺在根目录空缓存构建。只引用核心和枝境或组件宿主的独立下游也可以空缓存构建。
- 组件工作区可整套去掉 `examples/`。安装示例时保留组件清单，首次离线前按[验证入口](validation.zh-CN.md)预取。过桥默认只编译应用、枝境、核心，但示例工作区仍需注册表索引和 Wire 清单。
- 协议一致性检查和读取协议夹具的示例需要 `git submodule update --init --recursive`。Python 绑定、外部热插拔样例各自锁定。C++ 对照的[示例安装](https://github.com/genglyu/weftlark-cpp/blob/main/docs/cpp.zh-CN.md#在其他工程里使用)单独选择。

## Cordis 在织翎中的位置

**官方推荐在非实时侧按需使用 [Rust 组件宿主](components.zh-CN.md)。** Cordis 等已有运行时可以在应用侧接入，适配器负责保留 [Component 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/component-v1.md) 需要的实例、依赖、调用和清理记录。安装决定交付哪些代码。生命周期管理决定当前有哪些服务可用。织翎的委托和证据决定哪个执行端此刻能做什么。三者分别核对。

以插入一只新相机为例。操作台可以等相机服务就绪再显示取景面板。相机断开时撤下该面板和依赖它的功能，已发布的旧操作作废。另一台相机即使用同名服务补位，原有外参、观察用途和旧授权都不能自动沿用。相关执行端要重新核对来源、成员代次与时限。旧相机仍在途的动作和退出义务单独处理。无关的能力可以继续运行。

| 宿主遇到的事 | 借鉴承影的做法 | 织翎目前的实现和边界 |
| --- | --- | --- |
| 插件加载次序正确，服务尚未就绪 | 分开记录装配顺序、服务注入与异步就绪 | [Board](../crates/view/src/lib.rs)同步核对必需依赖，缺少时拒绝挂载。组件宿主允许先登记，等依赖就绪后再显式开始 |
| 仅有可选的视图服务下线 | 让订阅归属单独的子插件，仅撤下受影响的部分 | [界面插件](interaction.zh-CN.md)支持依赖级联撤下与废止操作。宿主接收异步回报，执行器由应用选择 |
| 更换提供者、重启或清理超时 | 给实例记录独立状态，按所有者关闭订阅和排队工作 | [成员绑定](../crates/wire/src/membership/host.rs)和[依赖失效检查](../src/capability.rs)仍需重验。插件卸载回调不能充当设备停止或清场证据 |
| 高级智能临时增加诊断工具 | 在 Robo Harness 或操作台进程按服务契约加载 | 工具只能提交建议和证据。进程隔离、资源上界和授权仍由宿主提供。控制循环无需 JavaScript 运行时 |

早期静态核对承影 `chengying-framework` 的 `d7de4ca6` 工作树。`packages/kernel-cordis-runtime/package.json` 固定 `@deepseek-ai/cordis` 4.1.0。`src/composition/atomic-switch.test.ts` 分别检查仅声明先后次序与显式注入服务，提供者移除后两种依赖方行为不同。`src/composition/lifecycle-graph.test.ts` 覆盖异步就绪与清理失败。另见 [DeepSeek 所用 Cordis 来源](https://github.com/deepseek-ai/deepseek-harness/blob/master/vendor/README.md)、[插件入口](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/user/develop/basic/index.md)与[服务注入示例](https://github.com/cordisplugins/dsh-cordis/blob/main/README.md)。

若后续提供 Cordis 适配器，先在独立宿主复测服务迟到、同名换代、只撤一个可选功能、旧操作重放与清理超时。验收时分别检查其余功能能否继续、旧请求是否失效、旧实例责任是否保留。[两种 Rust 运行时的对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/components/README.md)独立于组件工作区。未运行 TypeScript Cordis 或实测设备时限。
