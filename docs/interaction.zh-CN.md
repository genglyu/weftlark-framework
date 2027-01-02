# 可选的界面和人工介入

[协议中的职责](https://github.com/genglyu/weftlark-protocol/blob/main/guides/interaction.md) · [Rust 接口](../crates/view/src/lib.rs) · [通用取景例](../examples/rust/view/inspect.rs) · [雾谷接力](../examples/crossing/README.md) · [复核记录](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/interaction.md)

织翎应用可以完全没有显示器。需要人参与时，先确定人正在看**哪一次决定**，当时看得到什么，允许改变什么。应用把这一刻的可见事实交给插件，把收到的提议送回原来的仲裁处。显示一条建议、受理一次点击、真的采取行动及观测到后果，各有自己的记录。

## 从一个取景请求开始

```sh
cargo run --manifest-path examples/Cargo.toml --locked --release --features view --example inspect
```

取景程序只给插件一个数，剩余两次观察。插件提出“请求换个角度”和“解除占用”两个按钮，宿主本次只开放前者。默认输出可操作页、只读页和撤下消息，共八行。加 `-- --receive` 后，程序发出前三行，等待该进程本次菜单的一条 A2UI 操作。受理后输出只读页并关闭。操作人只请求换角度，因此剩余观测数仍是二。系统没有收到相机实际采样的证明。

这个[示例](../examples/rust/view/inspect.rs)可脱离枝境使用。它依赖 `weftlark-view` 和普通 Rust 标准库，不必启动浏览器。部署选项如下。

| 需要什么 | 接法 | 额外代价 |
| --- | --- | --- |
| 端侧控制或离线批次 | 只用 `weftlark` 或 `weftlark-grove` | 不依赖界面包，控制核心保留 `no_std` |
| 只读检查 | 非实时宿主调用 `Board::publish(&public, None)` | 装载可信插件，序列化可见内容 |
| 操作建议 | 给 `publish` 传入当前 `Offer`，从 `submit` 取回 `Intent` | 宿主核实身份、版本、时限和单次消费，领域另验决定 |
| 交互推演 | 在 `Branch::pending` 返回的决定处生成可见模型，按合法选择 `decide` | 可选复制分支、比较结果和保留记录 |
| 三维或其他专用视图 | 把同一版场景投影交给专用渲染器，点击再指向已发布的操作 | 只在查看端安装图形依赖，基础文字界面可独立操作 |

[组件工作区](../crates/Cargo.toml)提供 `weftlark-view`，[示例工作区](../examples/Cargo.toml)提供 `grove-crossing`。根目录即使加 `--workspace` 也只构建核心。过桥例的 `view` 特性单独启用。界面和协议工具共用[严格 JSON 解析器](../crates/json/src/lib.rs)，可以单独接入界面而不引入整套读写工具。协议不指定渲染器、ROS 2、消息总线或插件语言。详见[安装与 Cordis 取舍](installation.zh-CN.md)。

## 写一个插件

1. **给出可见数据。** 应用定义 `S`，只放本次获准的投影。保留必要的采集时刻、代次、对象、用途、缺测和假设。生产端不要向客户端交付隐藏字段再靠遮罩掩盖。不同角色需要不同的投影和入口。
2. **装配面板。** 实现 `Plugin<S>`，用 `id` 和 `requires` 声明稳定名称与直接依赖。先 `mount` 提供者。重复名称和依赖未就绪会失败。`render(&S)` 返回 `Panel`，可含标题、正文及动作名与文案。按语义名映射操作，不能根据翻译后的文本决定执行内容。
3. **绑定决定。** 给每次启动、每条独立会话新的 `Board::new(stream)`。封闭旧入口后再发新整页。`Offer` 绑定操作者、分支、决定、接收端时钟的 `[since, until)` 和有序的可选项。任务、运行、成员、权限或证据变化时由宿主立即 `revoke` 并换代。切勿在一个已消费决定上重发相同许可。可见快照和菜单由同一版领域状态产生。
4. **接收请求。** 在可信入口获取操作者和当前时间，重新从所属任务计算 `current`。用 `submit(raw, actor, now, current.as_ref())` 核对当前选项、来源组件、会话、分支和决定。首个通过者消费这块面板上**所有**并列选择。记录返回的 `Intent` 和领域处理结果。多客户端和自主策略竞争时，宿主需在同一处串行处理撤销、消费和新决定，不能给每个入口一份独立有效的任务票。
5. **撤下或断开。** `unmount(id)` 撤下所有间接依赖者，按挂载逆序释放后再释放提供者。用 `Drop` 归还插件自己的资源，另发新页或 `close()` 的删除消息。断开时直接废止旧操作，不能等浏览器确认。平台保护、仍在途的动作和退出义务继续有效。

插件是**进程内可信代码**。Rust 类型有助于限制正常的数据流，不能隔离任意代码。交互、渲染、日志和网络应在实时环外，实际接入需控制队列、回压和保留量。示例没有实现分布式仲裁、用户认证或现场授权。若需要局部技能切换或接管，走[原有控制权流程](https://github.com/genglyu/weftlark-protocol/blob/main/guides/interaction.md)。

## 与承影和 A2UI 对接到哪一步

参考 [Cordis](https://github.com/cordiverse/cordis) 的依赖与生命周期。结合本机承影平台 `chengying` 的 `b40c7c0b` 架构记录和 `chengying-framework` 的 `d7de4ca6` 工作树，主要核对了 `kernel-cordis-runtime` 的模块装配、`kernel-protocol-a2ui` 的规格锁与 `runtime-a2ui-frontend-renderer` 的消息处理入口。承影使用的 Cordis 适配在自己的宿主内。织翎只实现独立的挂载、依赖检查、撤下及消息接口，不加载承影进程或要求其运行时。

- 为对齐本机承影所锁的[规格目录](https://github.com/a2ui-project/a2ui/tree/1c45c809b655878d06e3afc6dda22100afecc0a4/specification/v0_9_1)，这里选用 [A2UI v0.9.1](https://a2ui.org/specification/v0.9.1-a2ui/)，消息 `version` 为 `v0.9`。暂只生成 Basic Catalog 的 `Column`、`Text`、`Button`。`createSurface` 后给出根数据和完整组件列表，换页先发 `deleteSurface`。应用能检查消息批次是否完整，丢失时另开入口重新同步。
- 输入只接受当前面板发出的 `action` 形状，带 `surfaceId`、`sourceComponentId`、`name`、`context` 和 UTC `timestamp`。时间戳接受整秒或三位毫秒加 `Z`，仅供记录。可见性和动作许可必须由宿主重新检查。客户端不能自报身份或授权。
- [本地轻量客户端](../crates/view/web/basic.mjs)只处理该宿主交付的可信整批消息。专用场景数据与回执不混入 A2UI。使用其他客户端时，把 `messages` 逐条送到与此版本匹配的运行时，返回其产生的 `action`。通用客户端也能完成全部领域选择。
- [互操作复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/interaction.md)使用承影已有校验器和官方组件产生点击。覆盖上述子集。生产平台装配、全目录、其他协议版本和跨机时限仍待分别验证。

## 哪些模拟思路能复用

| 资料 | 枝境采用或保留的思路 |
| --- | --- |
| [AI Warehouse Agent Simulator](https://aiwarehouse.dev/) 和 [Red Light Green Light 发布说明](https://www.youtube.com/watch?v=M8eSyh4YlbI) | 把易懂的情境交给读者亲自尝试。发布说明中有十个参与者和强化学习。枝境首个三维例专注于人工改变一个决定及其代价。此次只核对官网与这一集的公开说明，未获取正片画面或运行其程序 |
| [Gymnasium 的 play 回调](https://gymnasium.farama.org/api/utils/) | 保持前一观测、实际选择、后一观测与结束原因的联系，允许换成人来选择。在枝境中，预算耗尽与领域验收分开 |
| [PettingZoo 的 AEC](https://pettingzoo.farama.org/api/aec/) | 在需要某个主体选择时才交出可见信息和可选动作。多个主体同时决策时还要独立建模收集与仲裁次序 |
| [MiniGrid DoorKey](https://minigrid.farama.org/environments/minigrid/DoorKeyEnv/) | 用少数前置条件改变可执行方案。过桥例刻意设置“探路”和“带桥”两种准备，一种获取信息，另一种改变能力 |
| [Unity ML-Agents 的协作示例](https://unity-technologies.github.io/ml-agents/Learning-Environment-Examples/) | 可继续做分工、组级目标和共同结果的对照。当前侦察鸟只执行已知代价的观测动作，尚未模拟自主学习的队友 |

这些项目作为设计对照。示例由本项目独立定义规则、角色和模型。没有引入训练服务或外部模型调用。
