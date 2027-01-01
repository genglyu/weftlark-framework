# 织翎框架命名指南 · Naming extensions

[仓库命名](https://github.com/genglyu/weftlark/blob/main/ECOSYSTEM.md) · [文档索引](README.md) · [开发流程](../CONTRIBUTING.md) · [协议命名规则](https://github.com/genglyu/weftlark-protocol/blob/main/CONTRIBUTING.md) · [组件宿主](components.zh-CN.md) · [语言路线](../ROADMAP.md#语言支持路线)

**应用先给需要的能力取名，再选择由谁提供。** 左腕相机从 A 换成 B 时，“我需要左腕视角”没有变。设备、标定、待完成的读取和当前授权都要分开处理。这样，上层工作流可以继续引用同一逻辑位置，执行端仍能拒绝发给旧实例的请求。

This is a convention for new framework code and downstream projects. Preserve wire tokens verbatim, map them explicitly to native symbols and keep instance identity separate. A compatible third-party implementation may use its own code layout.

## 一次换相机涉及哪些名称

下面是给应用作者的示例。只使用各接口已定义的字段。表中的名称不组成一份新报文。

| 需要表达的事实 | 建议写法 | 换装时怎样处理 |
| --- | --- | --- |
| 谁维护代码 | 第三方包 `acme-wrist-camera`，仓内模块 `wrist_camera` | 用自己的组织前缀。更新包时重新核对相容范围 |
| 逻辑服务在哪 | `acme.camera.wrist-left` | 同一位置可沿用。右腕另取 `acme.camera.wrist-right`。两者可同时存在 |
| 能提供什么接口 | `acme.capture-frame` | 两只相机可共享接口。核对坐标系、单位、采样、延迟与实际能力。含义不兼容时换契约标识 |
| 哪个技能、哪版实现 | `skill = acme.locate-part`，`revision = r7` | 同一技能可以沿用。程序或行为参数变更时另记版本。安装和标定变化要更新相应上下文 |
| 哪个实例接受调用 | 由宿主返回的 [Instance](../crates/component/src/lib.rs) | 同名重装也取得新实例，重新选择依赖后再启用。旧调用只能向原实例结算 |
| 哪一次执行有效 | `resource`、`task`、`generation` 和该次候选 `seq` | 按委托和连接代次重新核实。调用成功、命令生效和独立验收分别取证 |

**选择名称时先确定命名域。** 一个封闭宿主内可以直接使用 `wrist`，如[腕部相机示例](../examples/rust/component/wrist.rs)。跨项目共享时建议使用稳定的小写组织前缀，点号区分领域或角色，短横线组合词。服务名用名词，技能用动作和对象，例如 `acme.locate-part`。除非型号或位置属于接口语义，名称不包含机器序列号、时间戳、作者、版本或 `latest`。显示名可本地化。

协议里的 token 必须逐字保留。`wrist-left`、`wrist_left` 和 `Wrist-Left` 可以同时出现。不可根据同一个语言符号反推原名。接收端遇到名称冲突时显式拒绝或要求选择，不要静默覆盖。

Rust 的 [Id::new](../src/types.rs) 对超过 32 字节的合法 token 返回 `Error::Capacity`。可选的 [Names](../crates/wire/src/names.rs) 用动态分配的符号表完整保存长名。不同表可能给不同名称分配相同编号。调用方须保留原表并在同一张表中解析句柄。跨进程传原始名称，不传本地句柄。无法容纳完整标识时拒绝接入，禁止截断。

## 仓库、包与协议名

[织翎仓库](repositories.md)用 `weftlark-protocol` 和 `weftlark-<language>` 区分职责，语言后缀采用 `rust`、`cpp`、`python`。仓库名不写入技能、端口、行为版本或实例身份。其他语言待确定实现范围和工具链后再建仓。

## 同一个技能怎样映射到四种语言

对外传递的技能名始终是字符串 `"acme.locate-part"`。下表以实现函数和类型为例，说明代码作者可怎样命名。C++ 和 Python 当前有各自的实现范围。Lisp 一行是未来接口的设计样例，方言、包名及工具链尚待选定。

| 环境 | 包或命名空间 | 类型与函数示意 | 文件示意 |
| --- | --- | --- | --- |
| Rust | 包 `acme-locate-part`，导入 `acme_locate_part` | `PartLocator`、`locate_part` | `src/locate_part.rs` |
| C++ | `acme`，公开头文件放在组织目录 | `PartLocator`、`locate_part` | `include/acme/locate_part.hpp`、`src/locate_part.cpp` |
| Python | 分发包 `acme-locate-part`，导入 `acme_locate_part` | `PartLocator`、`locate_part` | `acme_locate_part/locate_part.py` |
| Lisp（拟议） | 以 `acme` 为组织前缀 | `part-locator`、`locate-part` | `locate-part.lisp`（示意） |

映射应有反向测试。例如给两份只差连字符与下划线的输入，经过读入、查找、序列化后应各自回到原串。Lisp 适配器要把外部名称留作字符串，不能让符号读取、大小写转换或求值改变输入含义。字段 `sampled_ns` 在代码里可以用对应的强类型，在基础回放里仍按十进制字符串收发。

### 在本机核对

从框架根目录运行。按[安装指南](installation.zh-CN.md)准备可选工作区依赖。第一条检查短名和超出内联容量的长名，第二条在内存中演示预览调用结清、面板清理失败时保留旧相机，以及重试后的重新选择。

```sh
cargo test --manifest-path crates/Cargo.toml --locked -p weftlark-wire --lib names::tests
cargo run --manifest-path examples/Cargo.toml --locked --features component --example wrist_components
```

## 官方框架中的代码约定

| 内容 | 推荐规则 | 已有位置 |
| --- | --- | --- |
| Rust 库和命令 | 根包 `weftlark`。可选库在 `crates/<name>/`，包名 `weftlark-<name>`，导入使用下划线。命令用 `weftlark-<action>` 或既有专题名 | [组件](../crates/component/Cargo.toml) · [回放](../crates/replay/Cargo.toml) |
| 源文件和测试 | Rust 模块、C++ 文件、Python 模块和函数用 `snake_case`。类型和 Rust 的 trait、枚举变体用 `UpperCamelCase`。Rust 和 Python 常量用 `SCREAMING_SNAKE_CASE`。测试名描述条件和结果 | [长名称往返](../crates/wire/src/names.rs) |
| Rust 示例 | `examples/rust/<feature>/<name>.rs` 或 `<name>/main.rs`。注册 `snake_case` 目标名并声明 `required-features`。独立应用自带清单 | [示例清单](../examples/Cargo.toml) · [独立应用](../examples/hotplug/README.md) |
| 文档和验证 | 主题用小写英文与短横线。英文或双语页为 `<topic>.md`，中文专页为 `<topic>.zh-CN.md`。验证资料在 `docs/validation/<topic>/` 交代版本和复现入口 | [复核方法](validation.zh-CN.md) |

应用自有的插件放在下游仓库，按其发行习惯命名。每个扩展交代提供的接口、直接依赖、允许操作、换代和清理行为。试运行时至少覆盖一次正常调用、一次同名替换后旧票被拒和一次缺失退出证据。[可选组件](components.zh-CN.md)和[独立热插拔应用](../examples/hotplug/README.md)给出可运行路径。
