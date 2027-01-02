# 第一台织翎滑台 · First feedback loop

**只要 Rust 和 Cargo，支持 2024 edition 即可。** 这是一个独立应用。它依赖本仓的核心库和可选监督库。默认命令不访问软件包注册表，不读取协议子模块，不需要 Python、ROS、物理引擎、模型或真实设备。

```sh
git clone https://github.com/genglyu/weftlark-rust.git
cd weftlark-rust
cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml
```

Expect a header and 14 tab-separated data rows on stdout. Each row describes a new simulated job. Warnings on stderr explain why a position reading could not establish the target. Start with `slip` for feedback, `jam` for revocation, and `bias` versus `same` for sensor independence. The optional exporter has its own manifest and requires additional packages.

[从滑台到双轴设备](../../docs/framework.zh-CN.md#固定接线的双轴模拟设备) · [按调用查找候选状态与重试条件](../../docs/framework.zh-CN.md#这一拍没有写入怎么办)

## 先读四行结果

| case | 模型终点 mm | 写入及回执各几次 | 结果 | 怎样判断 |
| --- | ---: | ---: | --- | --- |
| `slip` | 47 | 6 | closed / success | 第二拍只走了 5 mm，第三拍读到 15 mm，最后加一拍补 2 mm |
| `jam` | 0 | 3 | closed / unknown | 三次都没有进展，委托方撤销，另获退出证明 |
| `bias` | 42 | 5 | closed / failure | 控制读到 47 mm，独立量尺发现偏差 |
| `same` | 42 | 5 | closed / unknown | 验收重新读到 47 mm，仍来自同一只编码器。独立停稳与清场见证支持交还 |

`mm` 是评测者看到的模拟真值。只有工位量尺能绕过控制编码器读取位置。`held` 的位置达标但还不能交还，`missing` 连效果证明也没有。对照[协议里的 14 个应用场景](https://github.com/genglyu/weftlark-protocol/blob/898ea59701850098437a194ad999782d19ea10eb/examples/decisions/feedback.md)。这里每拍结束就停，不模拟惯性或消息队列。

## 自己改一个控制器

| 阅读顺序 | 在应用中负责什么 |
| --- | --- |
| [Cargo.toml](Cargo.toml) | 独立工作区，只用两个路径依赖。复制到框架旁的新项目时保留 `src/` 与 `Cargo.lock`，把路径分别改成 `../weftlark-rust`、`../weftlark-rust/crates/supervision` |
| [plant.rs](src/plant.rs) | 在 `profile` 声明轴、输入、单位、能力和时钟。`Port::try_write` 持有唯一的模拟写入点。`Plant::advance` 只推进已经接收的脉冲 |
| [lib.rs](src/lib.rs) | `Servo::decide` 只拿到授权、局部读数和建议。`drive` 每拍推进模型、处理时钟、采样、复核阶段、提案和提交。可先把每拍最大位移从 10 改到 8 mm，观察写入数怎样变化 |
| [inspection.rs](src/inspection.rs) | 量尺和独立停稳信号在技能之外。检查原件所答的问题和与控制路径共同的误差来源，分别提交 `Effect`、`Verify` 和 `Exit` |
| [main.rs](src/main.rs) | 运行各场景并输出汇总。任务成功和资源交还分别读取 `outcome` 与 `phase` |

### 遇到意外时的宿主责任

- `step` 先驱动时钟。调用成功后检查阶段。求助进入 `Waiting`，即使没有回信也要按 `deadline()` 调用 `tick`。`recover` 在 `Advise` 之后重新采样，局部复核成功才解除模拟等待措施。`silent` 走求助超时。没有活跃授权时不能靠建议恢复写入。
- `pending()` 只返回尚未消费的候选。`stale` 首拍读取时刻 0，100 ms 才提交，预计结束时刻 200 ms 恰好等于观测截止。必须严格早于截止。先读新观测，再用更大序号提出候选。`overlap` 可等上一拍结束后重查全部条件。驱动明确拒绝写入会消费候选并触发退出。送达不明要隔离通道、核实在途状态，不可盲目重试。
- [Watch](../../crates/supervision/src/progress.rs) 只适用于一个写入对应一次拍后反馈的串行任务。先设剩余距离，再记成功提交的 `Write`。每次只用最新、清楚、未过期且采样下界不早于脉冲结束的观测结算。改善量相对上次达到门槛时的距离累计。三次没有改善或继续运动会超过应用预算时，本例撤销委托。等待不清零预算。最后一拍刚好到位时允许正常完工。阈值、保护与求助策略由应用决定。
- [Claim](../../crates/supervision/src/evidence.rs) 绑定本次任务、效果证明、被测对象和测量目的。核实原始采集和标定的责任在宿主。`other_roots: None` 表示依赖不完整。`Some(&[])` 只用于传感器与标定已覆盖所有相关根的情形。`calibration` 用不同传感器，但共用错误零点，不能验收位置。无法核实的分项保持未知，已确认的其他违规仍有效。
- 本例在内存里同步创建模拟证据，场景名只在这一次隔离运行中标识任务。实机宿主还要隔离不同运行、绑定可信来源、持久保存未退出责任、处理进程中断和在途动作。控制回调不能依赖文件写入或等待模型。屏障本身无法证明停稳。

## 对照协议预期

从框架根目录，另需 Python 3.10+ 和锁定的协议子模块。

```sh
git submodule update --init -- protocol
cargo build --offline --locked --manifest-path examples/feedback/Cargo.toml --target-dir target
python3 -B protocol/checks/test_feedback.py -- target/debug/example-feedback
```

## 逐拍导出与回放

[独立导出器](export/src/main.rs)在控制循环结束后调用 [Journal](../../crates/wire/src/audit.rs)。这个可选程序使用 Wire 和 JSON，首次构建可能下载依赖。使用一个全新的输出目录。重复使用同一目录会被拒绝。

```sh
cargo run --locked --manifest-path examples/feedback/export/Cargo.toml -- feedback-log
cargo build --locked --manifest-path crates/Cargo.toml -p weftlark-replay --target-dir target
target/debug/weftlark-replay < feedback-log/slip.events.jsonl
```

每个场景有 `*.events.jsonl` 输入、`*.replies.jsonl` 实际记录和 `*.domain.json` 领域原件。后者保留模型位移、位置采集来源和共同依赖。读取前确认目录有 `complete` 标记。控制端提前分配 128 条记录的空间，包含内部 tick 和拒绝。超出预算累计丢失数，导出拒绝交付残缺记录。JSON 导出只覆盖单资源基础事件及成功配置。解析失败、上游丢失、设备特有拒绝和额外的授权检查需要另行保存。在绑定前冻结创建长标识的原符号表，并用 `Journal::new(&names, 128)` 记录这一个资源。`Audit::configured` 在成功绑定后记录配置。未绑定、重复绑定、无法解析的标识和记录丢失都会阻止导出。应用须保证传入的句柄确实来自该符号表。跨表同号无法自行消歧。

要自动复核 14 条轨迹和领域数据，在完成协议初始化后执行以下命令。下游可用另一个基础回放器替换最后的命令。

```sh
cargo build --locked --manifest-path examples/feedback/export/Cargo.toml --target-dir target
python3 -B tools/checks/feedback.py target/debug/export-feedback target/debug/weftlark-replay
```

[独立工程](../../docs/framework.zh-CN.md#在其他工程里使用) · [设备](../../docs/framework.zh-CN.md#接入一个设备) · [技能](../../docs/framework.zh-CN.md#接入一个技能) · [可选安装](../../docs/installation.zh-CN.md)
