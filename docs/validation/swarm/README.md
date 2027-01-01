# 当一个作业组再成为机群的成员

**2026-12-30，隔离仿真。** 机群可以只靠有限邻域内的请求完成一部分替补。组对共同效果另行验收，独占资源始终有明确的确认方。最有启发的失败是，设备没有冲突，邻组却因为持续回应一个封锁的交接位而无法完成自己的工作。

[体系设计](../../mission.zh-CN.md) · [首轮条件](design.md) · [按需扩展条件](extension.md) · [封锁反馈条件](feedback.md) · [运行样例](https://github.com/genglyu/weftlark-rust/tree/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/swarm) · [专项测试](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/test_mission.py)

## 先看一组能手算的结果

A、B、D、E 各有一个底盘，C 有底盘和检测臂。六个执行端分别复用[集合学习量规](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/collective_bench.py)。固定树查询模拟审批后，Rust 0.2 Scope 1 逐事件接受或拒绝本地请求，独立 Python 对端比较同一输入。写入仅作用于合成标尺。每个组有两个标尺和一条共同判据。整线另核验批号，资源另查清场。

| 注入条件 | 通过的量规 / 实际调用 | 组合结果 | 批末保留资源 |
| --- | ---: | --- | ---: |
| 正常 | 6/6 | 通过 | 0 |
| A、B 各偏 2 mm，方向相反 | 6/6 | 两者相差 4 mm，交接失败 | 9 |
| 缺臂收拢信号 | 6/6 | 未知 | 9 |
| E 的模拟零点偏差 8 mm | 5/6 | 失败 | 9 |
| 三次行动后撤回批准 | 3/3 | 其余未调用，结果未知 | 9 |
| 缺整线批次记录 | 6/6 | 三组通过，整单未知 | 9 |
| 三处批次为 7、7、8 | 6/6 | 整单失败，另有清场证明 | 0 |
| 现场未提供退出调查 | 6/6 | 整单通过，资源仍占用 | 9 |

[逐案表](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/swarm/cell.csv)共 45 次量规调用、449 个原生协议事件。每次用独立的运行标识和单资源时钟，将校验结果带回单元时钟。9 个资源含 6 个执行端和 3 个工位。本试验预留一整单的资源，不能据此要求生产线一律同时预约所有设备。

## 从固定编组到局部互助

[600 场结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/swarm/summary.csv)由 5 档规模、5 个工况、3 种范围和 8 个配对种子组成。每个单元有 4 台固定 AGV 和 1 台能帮助邻区的 MCR。每批有 3 单，最多 12 拍。每两相邻单元共用一个交接位。MCR 优先回应等待更久、距离更短的请求，再按固定编号破同分。两个单元同时请求时由该交接位独立判断。只有经过本轮模拟组合检查的胜者可以进入验收。消息在拍内按给定次序到达，实际交通、机械接触和网络时延均未仿真。

下表只列最大组，每行每种方法 **8 批、6,144 单、1,280 个逻辑机体**。数字为通过的工单。按需组来自[后加的 200 场](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/swarm/demand.csv)，每张新单先问本地，没有任何提议才在下一拍多问一跳，最多两跳。

| 工况 | 固定 | 一跳 | 两跳 | 按需 | 两跳仍未通过的原因 |
| --- | ---: | ---: | ---: | ---: | --- |
| 全部在线 | 6,144 | 6,144 | 6,144 | 6,144 | 无 |
| 随机分散停用 64 台 MCR | 4,608 | 6,093 | 6,138 | 6,138 | 6 单在范围内找不到可用 MCR |
| 连续停用 64 台 MCR | 4,608 | 4,656 | 4,704 | 4,704 | 1,440 单无法触达可用 MCR |
| 同样的分散故障，协作网络每两单元断开 | 4,608 | 5,772 | 5,772 | 5,772 | 372 单无法触达可用 MCR |
| 每批一单失去共同证明 | 6,097 | 6,097 | 6,097 | 6,097 | 8 单保持，39 单未启动 |

以分散故障为例，按需求助的跨单元传跳从 58,321 降到 17,193，本站向工位申请与获准回执从 12,855 增到 13,987。这里只计请求、提议与入选通知在单元间经过的边数，工位申请与获准另计。未计观测、协议字节数、确认重传和设备能耗。按需寻找候选会耗费时隙。

[另用 16 个种子](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/swarm/paired.csv)在 16、64、256 单元做 240 对比较。两种策略各有 80,640 张工单，均通过 75,901 单、保持 48 单、未启动 4,691 单。每对通过数和保持数相同。两跳到按需的传跳总数从 633,545 降至 118,260，本站和工位之间计入的消息从 162,853 增至 200,800。按需最后一笔启动的时隙在 74 对更早、143 对相同、23 对更晚，最晚多两拍。不能承诺按需总能节省时间。详见[首轮差值](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/swarm/demand-difference.csv)与[新种子差值](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/swarm/paired-difference.csv)，正值表示按需组更大。正常组的输入不随种子变化。同一故障位置也可能多次出现，这些重复运行不能充当独立样本。

## 只传否决也能帮助其他组

在四单元、每拍两跳的原测量中，一个交接位失去证据，伙伴单元的请求一直得不到执行。它的等待时间不断增加，邻组 MCR 优先回应它。工位保持否决，另一对单元失去可用提议。**没有发生占用重叠，仍有可执行任务被饿死。**

[84 场复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/swarm/feedback.csv)分别不通知、下一拍通知和第三拍通知。四单元穷举四个失证点。未共用故障交接位的任务分别完成 10/24、24/24、24/24。16、64、256 单元各 8 个新种子，三种条件下独立单元均做完。不论哪种条件，原失证工单保留，通知没有释放任何资源。结果依赖当前优先级和相邻图，不证明任意网络都能取得进展。

## 验证边界与复现

- [任务账本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/mission.py)是单时钟、串行、内存内的离线参考。每个单元有自己的账本。跨单元独占由每台 MCR 每拍最多提出一次、每个交接位每拍最多接纳一次以及未清场即保留共同实现。没有把两份断线的本地账本当作同一资源的两个合法所有者。真实分布式互斥与故障接管仍需另外实现。
- 规模组采用直接提供的合成量规和共同结果，调用相同的组合账本。只有前面八案跑原生量规。单元数不能换算成同时运行的真实控制端数量。故障、缺少证明和批准都由隔离夹具给出，现场许可与实车试验均为零。
- 每场反向遍历重演。[事件检查器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/swarm/audit.py)重建整段占用，包括未交还的剩余时隙，核对路径和时限。另用[独立回读](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/swarm/readback.py)按环形距离重新取邻域和胜者，不调用消息转发器。主组、按需和新种子共 1,280 场、301,609 次启动，逐场结果一致。另核对 84 场退出反馈。该分母不含反向复算，也没有把历史五车轨迹当作额外独立试验。

在框架根目录使用 Python 3.10+、Rust 工具链和当前固定协议。下列命令需要完整的带子模块工作树和可用的 Cargo 依赖缓存。快速检查可给 `study` 添加 `--smoke`，它不会生成完整回读所需的批次。

```sh
python3 -B -m unittest tests.test_mission
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --release --locked --offline --bin weftlark-replay
mkdir -p build
work=$(mktemp -d build/mission.XXXXXX)
python3 -B -m examples.swarm.study "${CARGO_TARGET_DIR:-target}/release/weftlark-replay" "$work/full" --extension
python3 -B -m examples.swarm.readback "$work/full"
cmp "$work/full/summary.csv" docs/validation/swarm/summary.csv
cmp "$work/full/paired/summary.csv" docs/validation/swarm/paired.csv
cmp "$work/full/feedback.csv" docs/validation/swarm/feedback.csv
```

原始试验使用协议 `a01d966`，量规与运行时取自框架 `a16108f`，在 `2a6893a` 上合并专项文件复核。全部逐场记录和构建日志仅保存在实验机的 `build/mission.fVUijO/`。
