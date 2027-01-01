# 用推送仿真估计枝境模型的参数

[枝境](../../grove.zh-CN.md#从物理仿真到策略模型) · [协议建议](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/methods.md#从物理推演取得策略模型的参数) · [Rust 示例](../../../examples/rust/grove/rail_budget.rs) · [独立复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/grove/rail_review.py)

**两项均值都合格，逐场同时达标却只有 3/8。** 原问题是一次推送怎样到位并满足过程约束。这里另外问，如果任务还希望在 1,500 ms 内完成、求助不超过 5 次，哪种现有程序更值得继续考察？要回答这个问题，至少得保留同一次推送的耗时、求助数和结果。

## 由谁设计模型

本例由编程智能体选定时间和求助次数这两项条件，设计联合频数表及选法。程序根据给定的分组自动统计参数。这里没有测试智能体能否在无人给出研究方向时自行发现模型。

- **事件**从任务开始到完成原验收，包含等待和停稳。仅在 `outcome=success`、`cause=finished`、`phase=closed` 且 `target / history / constraints` 全部通过时产生完成事件。明确失败单列，其他记录保留未知。之后按时限和求助数计分。
- **条件**固定为原实验的中阻力组、1 ms 物理步长、10 ms 控制拍、原控制与验收版本。`medium` 是实验分组。实际部署若没有辨识这种工况的依据，就不能按这个标签选表。
- **候选**为 `medium.quality` 和 `medium.retained`。前者只按任务质量筛选推演方案，可在执行中多次求助。后者带已经保留的局部减速规则。在这批记录里后者没有求助。求助数是请求次数，无法推出注意力耗时或多人排队次序。
- **选法**只用于排列下一步值得研究的候选。在相同的 8 个标定起点上优先选择同时达标次数多的程序。正数相同优先用局部规则，两项都为零则不选。没有要求它在全部起点上通过。要求全组通过时应使用[另一种判据](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md#有限样本判据)。

## 数据和复算

2027-01-01 在框架 `7139f65` 和协议 `b47eb27` 基础上复用[原推送实验](../rail/README.md)的[清单](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rail/manifest.json)和[逐场表](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rail/trials.csv)。批次 `a683ce89a2584aac80a6` 由框架 `f6fc3ce`、协议 0.1 的 `f7673b9` 产生。本例只读取离线数值。没有把旧报文改成现行报文，也没有新增设备回执。

1. 取 MuJoCo 种子 2026122901–08，每个起点对照两种程序，共 16 条。将完成耗时按 10 ms 整除得到拍数，与同次的求助次数一起计数。记录中只有完整拍。其他时间精度需另定换算和舍入规则。
2. 冻结两张表，对五组阈值分别评分。Rust 的 `fit` 按程序筛选原行，`estimate` 只按不同的联合结果调用评分函数，然后乘以频数。按案例标签同时固定了程序和工况。缺行、重复或不同范围由[模型接口](../../../crates/grove/src/empirical.rs)拒绝。
3. Python 直接按逐场表复算原始毫秒值，不使用 Rust 模型。先核对标定和选择，再查 2026122909–12。两种程序及两种引擎分别核对相同初始条件。MuJoCo 和 PhysX 是同四个起点的配对复核。原档早已公开给建模者，本次留出属于回顾性分组，未做新的盲测。

| 时限 ms | 求助上限 | 标定 quality | 标定 retained | 所选程序 | MuJoCo 留出达标 | PhysX 留出达标 |
| ---: | ---: | ---: | ---: | --- | ---: | ---: |
| 1,500 | 0 | 0/8 | 0/8 | 放弃选择 | — | — |
| 1,500 | 4 | 1/8 | 0/8 | quality | 0/4 | 0/4 |
| 1,500 | 5 | 3/8 | 0/8 | quality | 2/4 | 2/4 |
| 1,500 | 6 | 6/8 | 0/8 | quality | 4/4 | 4/4 |
| 1,900 | 6 | 8/8 | 8/8 | retained | 4/4 | 4/4 |

`quality` 的标定平均耗时为 1,478.75 ms，平均求助 4.25 次。只看时间有 6/8 赶上 1,500 ms，只看次数有 5/8 不超过 5 次。两个条件要落在同一行，交集只有 3 行。上限为 4 时，唯一一次达标没有在留出组中重现。仅凭这些样本不能宣称新的达标率下界。

## 何时数据不够用

- **完成条件选错了。** 高阻力同起点的 `.0428` 和 `.0431` 工位仪表末次读数均为 159.923 mm，仿真真值分别为 159.931 和 159.926 mm。前者只用 1,190 ms，峰值跟踪误差 12.909 mm 超过 12 mm，原判失败。后者用 1,870 ms，过程通过。只取末端读数和耗时会把失败当成更快的方案。
- **观测被截断了。** `.0437` 在 780 ms 时求助超时。`.0445` 外部评分通过，缺退出证据，状态仍为 `retiring`。两次都没有可用的成功交付时间。这四条诊断记录没有混入中阻力表。
- **换了运行规则。** 本例的上限只用于事后打分。若真在运行中拒绝第 5 次求助，可能发生等待、切换或超时。旧数据不含干预后的过程。应先补充这些分支的动力学或控制回放。若改问多个机器人抢一个席位，模型还需引入每次求助的起止和排队规则。

五次比较没有启动新物理仿真。原物理样本有采集成本，现有档案也可直接逐行打分。这里验证参数复用和决策边界，没有测端到端算力节省比例。

## 复核入口

从框架根目录运行。`tools/check.sh records` 已包含此项。两个输入文件按原字节锁定。独立复核中分别向清单或逐场表副本追加一个换行，程序均拒绝并且没有输出建议。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release \
  --features grove --example rail_budget
target/release/examples/rail_budget docs/validation/rail
python3 -IB docs/validation/grove/rail_review.py target/release/examples/rail_budget
cargo test --manifest-path crates/Cargo.toml --locked -p weftlark-grove --test empirical
```

[独立回归](../../../crates/grove/tests/empirical.rs)还覆盖了相同的各项分布却有不同的联合结果、留出重复、条件换版以及失败和未知仍占分母。
