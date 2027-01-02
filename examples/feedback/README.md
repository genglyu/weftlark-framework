# 第一台织翎滑台 · First feedback loop

**准备支持 2024 edition 和 let 链的稳定版 Rust、Cargo。** 已用 1.101.0 离线复核，未测最低版本。这是一个独立应用。它依赖本仓的核心库和可选监督库。默认命令不访问软件包注册表，不读取协议子模块，不需要 Python、ROS、物理引擎、模型或真实设备。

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

`mm` 是评测者看到的模拟真值。只有工位量尺能绕过控制编码器读取位置。`held` 的位置达标但还不能交还，`missing` 连效果证明也没有。对照[协议里的 14 个应用场景](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/examples/decisions/feedback.md)。这里每拍结束就停，不模拟惯性或消息队列。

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

## 没有下一件可抓，是否可以验收

这个[独立示例](examples/completion.rs)只演示验收方怎样检查三支试管的终点记录，不模拟抓取动力学。五个场景都已没有动作候选。使用和滑台相同的两个依赖，无需检出协议。命令从 Rust 仓根运行。

```sh
cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml --example completion
cargo test --locked --offline --manifest-path examples/feedback/Cargo.toml --test completion
```

| 场景 | 第三支试管的证据 | `target` |
| --- | --- | --- |
| `in_rack` | 三支各自确认已入架 | `pass` |
| `occluded`、`skipped` | 被遮挡而缺测、被跳过且没有结论 | `unknown` |
| `slipped` | 终点确认滑出 | `fail` |
| `stale` | 先前合格，核实时恰好到期 | `unknown` |

### 接入自己的验收方

1. 从受信工单取得对象，按同一个本地符号表的 `Id` 严格递增排列。点名清单用 `TargetScope::Named`。对“开始时桌上所有试管”用 `Survey { allow_empty: false }` 要求至少一件，另交付独立核实全集的 `Inventory`。事前允许空集才改为 `true`。保持原始清单和当前可抓清单分离。
2. 用 [Completion::new](../../crates/supervision/src/completion.rs) 冻结本次复核。这里 `Claim.subject` 标识不可变的范围与清单，`Finding.subject` 标识其中一件。验收方从原件取得对象身份、采集和派生链，核对全部依赖根，确定能共同成立的时段。按本地 ID 排序各件结论，可省略缺测项。重复、乱序或额外记录会被拒绝。未知计入原分母。
3. `review` 可离线复算。真正提交时由有权验收的一方调用 [Completion::verify](tests/completion.rs)，传入受信时钟、本次原件及独立的约束和历史评分。它核对 `Resource::latest_effect()`、委托键与寿命，在同一个资源时刻重新计算目标并提交基础 `Verify`。返回值里的 `target` 只是一项，最终看 `resource.status()`。已核实违规仍优先，交还另查。

**时间反例**　效果采样为 17 ± 2 ns，寿命 10 ns，基础证明到 25 ns 失效。逐件证据却只到 21 ns。20 ns 预览得到通过，21 ns 提交时必须重算为未知。更新证明后不能沿用上一份判定。以执行侧的受信时刻复核，计入处理、传递和等待时间。该同步例未验证硬件时延。

保管清单、核实运行身份、识别虚假来源和处理失联仍由宿主负责。不要让生成动作的程序重建较短的同名工单、给旧图重贴时间或直接向基础接口提交缓存的评分。结构错误时保留原件、继续计时，未证实的退出仍须跟踪。

### 与语言无关的预期对读

有协议子模块和 Python 3.10+ 时可以运行下面的命令。第一组是 [Completion 1](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/execution/completion-v1.md) 的 17 个具名反例与对照，随后是 4,399 个零至三件的组合。两组有重合。输入不包含预期答案。

```sh
python3 -B protocol/checks/test_completion.py -- cargo run --quiet --locked --offline --manifest-path examples/feedback/Cargo.toml --example completion -- --check
```

## 接入更大的实验

停靠和同伴观察的实验应用、配置及复测说明已迁至总入口。

<a id="cross-review"></a>

- [动作与验收的交叉复测](https://github.com/genglyu/weftlark/blob/main/participants/studies/README.md#cross-review)

<a id="reconsideration"></a>

- [同伴视角与再次检查](https://github.com/genglyu/weftlark/blob/main/participants/studies/README.md#reconsideration)

<a id="active-observation"></a>

- [主动观测](https://github.com/genglyu/weftlark/blob/main/participants/studies/README.md#active-observation)

<a id="evidence-window"></a>

- [组合多拍测量](https://github.com/genglyu/weftlark/blob/main/participants/studies/README.md#evidence-window)

## 思考时间与任务进展

在仓库根目录运行。投影只演示[时间规则与配对](../../crates/supervision/src/deliberation.rs)，不连接设备。

```sh
cargo build --offline --locked --release --manifest-path examples/feedback/Cargo.toml --target-dir target --example deliberation
printf '%s\n' 'D pp 50,5 10/100,80,20,200,130,95,25/- 59/=/ap' 'D pf 4 0/5,5,0,5,0,5,0/ip 1/=/ip' 'A 1 ppp ffp' | target/release/examples/deliberation
```

预期输出如下。

```text
nominal ask/1/60 offer/a
deviation ask/1/4 exhausted
gain gain both
```

第一行从 10 算起，最迟要在 60 之前交还。即使另有时片为 5 的办法，偏好在前的 50 也放得下，59 交还时已有可行方案。第二行执行器跟上了，工件进展却不合要求。再次提交同一程序仍不能通过。第三行对同一起点开启和关闭可选求助，得到物理、确认有收益、两边均退出。输入数字均按纳秒解释。见[接入步骤](../../docs/framework.zh-CN.md#给思考留多少时间)和[逐场记录](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/deliberation.md)。

## 工况假说与版本保留

本节和下一节最后的 Python 命令可选。它们需要在相邻位置检出总入口 `weftlark` 的历史表和脚本。

[`hypothesis`](examples/hypothesis.rs) 对照 [Hypothesis 1](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/planning/hypothesis-v1.md) 的测试投影。第一行的两个工况分别有一种合格方法支持同一动作。第二行的同一工况内存在相反结论。第三行中第一版确认成功、第二版明确失败、第三版只恢复物理效果，仍失去一次确认。

```sh
cargo build --offline --locked --release --manifest-path examples/feedback/Cargo.toml --target-dir target --example hypothesis
printf '%s\n' 'H 1 k:pppp:uuuu k:pppu:pppp' 'H 1 k:pppp:pppf' 'L ppffpu' | target/release/examples/hypothesis
python3 -B ../weftlark/tools/history/hypothesis.py target/release/examples/hypothesis
```

前两条返回 `supported 2 0 0 0 0` 和 `conflict 0 0 1 0 0`，第三条返回 `1 1 0 0 0 1 0 0 1 0`。最后的脚本复核[三版推送记录](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/hypothesis.md)。投影省略来源、名册、时刻和排除原件。实际接入先读[受信宿主的职责](../../docs/framework.zh-CN.md#按用途选模型按工况查同一动作)。

## 内部模型修订

[`model_revision`](examples/model_revision.rs) 可在没有模拟器时复核[同一起点的三次闭环](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/model-revision.md)。`W` 和 `T` 是[协议测试投影](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/learning/model-revision-v1.md)。本例的 `R` 另从[逐场表](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/model-revision.csv)读出每个起点的调用次数、查询次数、非空答复次数和路径等价类，顺序为原版、屏蔽版、完整新版。各字段用冒号接在六个判定字符之后。输出在 50 项统计后追加未触发求助的起点数。输入必须由宿主预先核对版本、起点、前缀和路径。

```sh
cargo build --offline --locked --release --manifest-path examples/feedback/Cargo.toml --target-dir target --example model_revision
python3 -B ../weftlark/tools/history/model_revision.py target/release/examples/model_revision
```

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
