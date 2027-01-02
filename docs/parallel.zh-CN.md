# 多路推演、嵌套调用与本地协作

[并行接入约定](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/guides/parallel.md) · [Composition 1](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/runtime/composition-v1.md) · [组件管理](components.zh-CN.md) · [机群任务](mission.zh-CN.md)

以两台车的交接为例。单车可以在接收相机的同时继续当前动作，并推演几种下一步。车队只向它提出交接目标。车内怎样调用手臂由它自己决定。两台车没有消息连接时仍可观察对方。**线程怎样排、谁承担什么任务、谁能作决定，是三个独立的设计问题。**

## 运行两个离线例子

从仓库根目录运行。示例工作区的准备见[可选安装](installation.zh-CN.md)。`weftlark-component` 只用标准库和核心，`weftlark-grove` 可另选。两个扩展都不改变默认 `no_std` 核心。

```sh
cargo run --locked --manifest-path examples/Cargo.toml --features core,component --example parallel_cell
cargo run --locked --manifest-path examples/Cargo.toml --features grove --example partner_scope
```

[工位例](../examples/rust/component/parallel_cell.rs)用逻辑时钟和线程演示。编码器返回第 4 拍的读数，宿主在第 5 拍更新问题，两条第 6 拍回收的预测都已失效。工件验收先得到 `Pass, released: false`。手臂补交退出证据后，工位才得到 `Pass, released: true`。例中简写的编号和场地见证由夹具给定，未接设备。

## 把工作放在哪一侧

| 位置 | 做什么 | 阻塞或失效时 |
| --- | --- | --- |
| [非实时宿主](../crates/component/src/parallel.rs) | 在控制回调外建立 `Pool<T>`。传感与推演各自设容量，工作仅取得输入副本和 `Cancel` | `submit` 满额立即返回 `Full`。结果未收仍占一个工作位。超期、请求取消或关闭都不能证明退出 |
| 读端 | 保存 `Ticket`、原件、采集时刻和标定。按实际接收时钟用 `try_take` 收取单份结果，检查票、用途和来源 | `None` 时继续其他工作。已取消、异常、时钟失效、过期、过时的结果只作记录。不可借重投刷新采样时间 |
| 规划方 | 为同一问题开多个 `Forecast`，各用独立仿真状态。按任务判据评估可行性、分歧与未返回项 | 尽快满足当前要求即可。必须覆盖某组假设时，不得因慢分支尚未到达而缩小分母 |
| [控制与执行端](../src/runtime.rs) | 保留独立控制时钟、保护、最终核验和实际反馈。互不冲突的设备可以各自推进 | 不在控制回调等线程。把同一资源的多个名字映射到同一写入端。未证明独立的资源仍需协调 |

每个池对应一个有效性范围。`Basis` 指**接收方**的世界、运行、问题及依赖绑定和代次。生产方保留单独的世界及运行标识。换相机、撤销或换题后，受影响的代次永不复用，恢复旧配置也换代。`try_take` 比较调用方提供的当前绑定。时钟回退会使本池未收取的结果全部失效。宿主还须监视轮询之间的变化，无法证明连续时换代。不要为无关读数作废全部预测。

`Ok` 只表示可以按约定用途继续核实。用 [Scope](../src/scope.rs) 验证来源，确认采集、有效期和真实用途后才允许观测进入闭环。预测不能替代实测。`close` 后继续回收在途工作。任意闭包都可能捕获外部句柄，线程池仅用于受信工作。隔离不受信的程序时用独立进程和受限接口。这里没有线程抢占、设备排空、硬实时或算力隔离保证。

## 把机器人作为一个能力调用

1. 先通过[能力](../src/capability.rs)和[成员](../crates/wire/src/membership.rs)确定契约、实例与冲突范围。宿主核实绑定、角色、时钟和别名。[`Node::new`](../crates/component/src/composition.rs) 冻结必需的直接子调用。`Entry::root` 由入口端每次新建，调用身份跨重启保持唯一。
2. `issue` 先记本层责任，再交付一次性 `Entry`。下层可在自己持有的节点上继续分解。子期限沿途收窄，回到祖先主体的路径被拒绝。请求与接单、设备委托、写入各自独立。发出后失联，原责任仍在。
3. `stop` 关闭本地树上相应子树的新调用。对已启动部分另外执行撤销、保护和排空。每层明确停止后才用 `local` 提交自己的独立结果或退出见证。未发起的项取得独立无在途证明后才能 `unused`。
4. 上级只需 `receive` 直接子节点的 `report`。核实原件后才交入聚合器。每层都要对自己的共同目标作判断。`proofs` 保留当前结论和退出的证据索引。迟到的反证仍须向上传递。完整历史由宿主另存。

进程内仅登记、发起和停止等短操作共享树的锁。树本身不跨网络。远端部署由适配器传递绑定与可核实的祖先约束，保存责任，处理失联和重发。接收端另行同意并持续核实撤销。把请求复制成独立的根会丢失祖先约束。节点内存没有持久化、分布式互斥或原子广播保证。

## 没有共享控制器时

有消息时可以按[同伴观测](../crates/wire/src/peer.rs)合并来源。只有视觉时，乙看到甲举手是乙的一次观测。乙对甲下一步的预期是本地推断。保留不确定性，不代替通行权或退出见证。

[搭档例](../examples/rust/grove/partner_scope.rs)用枝境的 `empirical::Model` 复核某个解释，四次中有两次匹配、一次不符、一次后果未知。换搭档、角色、标定、模型版本或可见动作都会拒用旧统计。观察不到姿态时保留缺失。未声明的变化还需要靠后续结果发现。学习程序和练习记录由总入口维护，接口例只检查使用范围。

[并行回归](../crates/component/tests/parallel.rs)包含受阻推演、传感接收、模拟写入、共享资源和撤销。[嵌套回归](../crates/component/tests/composition.rs)包含逐层与展开汇总的比较。初始化协议子模块后运行 `cargo test --locked --manifest-path crates/Cargo.toml -p weftlark-component`。
