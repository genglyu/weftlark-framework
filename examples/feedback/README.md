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

`mm` 是评测者看到的模拟真值。只有工位量尺能绕过控制编码器读取位置。`held` 的位置达标但还不能交还，`missing` 连效果证明也没有。对照[协议里的 14 个应用场景](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/examples/decisions/feedback.md)。这里每拍结束就停，不模拟惯性或消息队列。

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

有协议子模块和 Python 3.10+ 时可以运行下面的命令。第一组是 [Completion 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/execution/completion-v1.md) 的 17 个具名反例与对照，随后是 4,399 个零至三件的组合。两组有重合。输入不包含预期答案。

```sh
python3 -B protocol/checks/test_completion.py -- cargo run --quiet --locked --offline --manifest-path examples/feedback/Cargo.toml --example completion -- --check
```

<a id="cross-review"></a>

## 动作与验收都变了，怎样比较

从 Rust 仓根运行下面的例子。只需 Rust 和 Cargo。它比较三版程序，默认只跑两个起点。

```sh
cargo run --locked --offline --release --manifest-path examples/feedback/Cargo.toml --example docking
```

两次停车的差别发生在最后一拍。第一次正常，第二次在编码器采样之后受到外力。相机晚一拍，控制程序看到的 43 帧一模一样。先看 `twins  0->2` 的四行。

| 动作 | 验收 | 实际成功 | 确认成功 | 误放 | 未知 |
| --- | --- | ---: | ---: | ---: | ---: |
| 0 | 0 | 1 | 1 | 1 | 0 |
| 0 | 2 | 1 | 0 | 0 | 2 |
| 2 | 0 | 1 | 1 | 1 | 0 |
| 2 | 2 | 1 | 0 | 0 | 2 |

第一行和第二行复用同两条轨迹。旧验收器都答通过，新验收器都答未知。`unknown_ok` 和 `unknown_bad` 分别是实际成功、失败中没有明确答复的次数。加上 `-- --demo --cases` 可以逐条看峰值误差、末态、36 拍命令和三次判断。

### 接入自己的复测

使用 [Cross Review 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/learning/cross-review-v1.md) 和可选的 [weftlark_supervision::cross_review](../../crates/supervision/src/cross_review.rs)。这是离线诊断，控制循环和默认安装都不需要它。

1. 独立固定条件层、判据、预算、版本和起点。每组一个 `Plan`，开发、挑战、留出分开。起点按本地 `Id` 严格递增。已有顺序可预先建立[固定宽度的序号映射](examples/docking/review.rs)，不要在收到结果后重排。符号表句柄的字典序可能不同于数字大小顺序。
2. 每个起点按计划顺序提交两份 `Trial`。接收端从裁判取得每次运行的真值，两位验收者各自引用原始 `Trace`。验收程序只看允许的历史。跨进程时从原件核对各自的键、可见输入与来源。不能用本机计划给未绑定的外来记录补填身份。
3. [Plan::compare](../../crates/supervision/src/cross_review.rs) 顺次读取，返回整批报告或错误。用 `actual` 看真实任务挽回与退步，用 `count` 比较四格，用 `decisions` 查旧误放变成明确拒绝还是未知，用 `transitions` 查原先确认的成功去了哪里。保存逐起点原件。详见[调用和输出](examples/docking/main.rs)以及[错绑和漏交反例](../../crates/supervision/tests/cross_review.rs)。
4. 这一步不接管 C4 或换版审批。验收程序会改变动作时，先按同一历史做只读诊断，再将两个完整闭环各自重新运行。此处同一条轨迹的两份读数不能冒充两次独立执行。

[复现两轮挑战、三版留出结果和标定假设](../../docs/validation/docking/README.md)给出全部命令与分母。公开过的题目可以回归使用，下一轮需另留未见起点。

<a id="reconsideration"></a>

## 同伴说这个视角没用，何时再看

A receiver can use a peer's advice to rank checks. Only local evidence can renew the permission to defer. Run the example from the framework root. See the [paired results and column definitions](../../docs/validation/tray/README.md).

```sh
cargo run --locked --offline --release --manifest-path examples/feedback/Cargo.toml --example tray
cargo run --locked --offline --release --manifest-path examples/feedback/Cargo.toml --example tray -- --replicate
```

只需已有的两个本地库。先比较 `same` 里的 `solo` 和 `shared`，再比较 `silent` 里的 `shared`、`once` 和 `defer`。后两种由宿主追加一次校准机会。读 `recovered` 时要同时看 `restored`、`lost` 和 `work`。设备明示改变时，查看 `camera` 和 `fixture`。同样的改变没有通知时，查看 `swap` 和 `silent`。

### 接入自己的选择器

1. 在应用中维护待考虑的方法和本地依赖。用 [Scope 和 Plan](../../crates/supervision/src/reconsideration.rs) 绑定接收者、问题、方法、上下文和代次。同一条建议的别名共用一个 `Review`。设备换代、时钟失去连续性或原假设被推翻，立即把新身份或 `None` 交给 `apply`。重建实例从零额度开始。
2. 对已核过来源的建议传 `Event::Peer`。先保住强制检查、最后可行组合和安全退出所需预算。每次呈报 `Event::Offer`，只有另有可行办法才标 `Guard::Optional`。不确定时用 `Protected`。`Unfunded` 单列预算不足。
3. `Reply::Defer` 最多允许调低当前优先级。`Recheck` 要求重新评估。新本地尝试完成后核对原件、唯一性和采样时间下界，再交 `Event::Local`。`Flat` 必须满足预定的无进展判据。缺失或未核实的结果不能续期。`Invalid` 或 `Obsolete` 关闭实例。
4. 查看[轮换校准](examples/tray/audit.rs)和[实际调用处](examples/tray/trial.rs)。这里受限的是“在求助前附加一次可选校准”这个方法。求助通道另有预留，仍可交单。没有收到协助结果，记作未独立完成。候选程序本身是实验对照，未给每个视角接入协议。业务强制取证或只有一次机会时不能照搬这个可选标记。

[完整协议](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/planning/reconsideration-v1.md)还要求查原始尝试和采集身份。Rust 接口接收宿主核实过的事实，无法识别换号重放的同一原件。示例中校准视角每次都从本单未购项里选，时钟只用于离线演示。换成设备前须另接实际时钟、额度、授权、监视和独立验收。

<a id="active-observation"></a>

## 能否沿用原设备，主动把结果看清

从 Rust 仓根运行。第一条只改进制动和验收，第二条固定旧动作，第三条复核专门挑选的动作适用条件。

```sh
cargo build --release --locked --offline --manifest-path examples/feedback/Cargo.toml --example docking --target-dir target
target/release/examples/docking --probe holdout
target/release/examples/docking --probe holdout --conditions
target/release/examples/docking --probe focused
```

第一组各层 `regraded=0`。第二组查 `none,6` 与 `independent,0`。前者多等六拍，在旧未知中判清 188 次。后者要求原相机另能读出已有的可信零点，判清 1,394 次。两种情况都没有给旧档新增信息。第三组 `recovered=109`、`regressed=88`，说明定向测试找到了原来成功、改动作后却失败的起点。

接入自己的 [Cross Review](../../crates/supervision/src/cross_review.rs) 时，对固定接口、截止和判据的配对结果调用 `report.resolved(truth, verifier_only, action_only)`。它只数原来回答未知、两次真值相同且已知、新版判断正确的起点。例如 `resolved(Pass, Unknown, Pass)` 表示新验收单读旧轨迹仍然不知道，原验收看新轨迹已经能确认成功。对所有起点另查 `actual(Pass, Fail)`。真值缺失、错误和退步不计入上述成功。完整解释见[协议例](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/examples/learning/active-observation.md)及[对照、同读数反例和复现](../../docs/validation/docking/probe.md)。

```sh
python3 -B protocol/checks/test_active_observation.py -- target/release/examples/docking --check-observation
target/release/examples/docking --probe holdout --twins < docs/validation/docking/probe-twins.csv
```

<a id="evidence-window"></a>

## 结果未知，应当多看哪几拍

让同一辆车按相同的指令重跑。工位独立读头在运动和外力更新后锁存第 38 至 42 拍。只有验收程序能读它。先在 Rust 仓根运行原组，再换一批起点。

```sh
cargo run --locked --offline --release --manifest-path examples/feedback/Cargo.toml --example docking -- --station holdout
cargo run --locked --offline --release --manifest-path examples/feedback/Cargo.toml --example docking -- --station fresh
```

先比较 `archive`、`last2`、`random` 三行。原组的 `unknown` 依次为 1,907、12、3。`random` 使用全部五个槽位和有界误差。`outage` 和 `archive` 的判定一致，前者支付了 15,360 次采集成本。`plus10` 和 `minus10` 故意违反误差约定，展示错误判断。完整对照见[取证研究](../../docs/validation/docking/station.md)。

### 在自己的验收器中使用

1. 通过可选监督库的 [`evidence_window`](../../crates/supervision/src/evidence_window.rs) 定义 `Binding` 和 `Window`。每个槽位约定采样区间和相位。先确认能力、来源根、作用对象与标定。接收方在使用时独立取得 `current`。同一模拟器可直接核对事件顺序，外部读数要打开原件，不可用计划反填实测身份。
2. [工位示例](examples/docking/station.rs)为每个槽位提供 `Report::Skip`、`Miss` 或 `Sample`。调用 `Window::review` 一次核对整组。出错时保留记录用于调查。`Checked::values()` 保留空位，`attempts` 和 `valid` 分开计数。实现无堆分配，检查成本与槽位数成正比，原件由调用方持有。
3. 将有效读数同时作用于同一个候选解释。按[领域模型](examples/docking/policies/station.rs)逐项调用 `Consensus::include`，覆盖不足保留 `Unknown`。`result()` 返回 `Err(Conflict)` 时检查原件或模型。只有独立验收方能把有依据的结果用于原命题。既往违规和未解占用仍然保留。

本例用仿真时钟，程序在运行结束后评分。动作和判据不变，原档不会凭空多出读数。接入规则见 [Evidence Window 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/execution/evidence-window-v1.md)。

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

第一行从 10 算起，最迟要在 60 之前交还。即使另有时片为 5 的办法，偏好在前的 50 也放得下，59 交还时已有可行方案。第二行执行器跟上了，工件进展却不合要求。再次提交同一程序仍不能通过。第三行对同一起点开启和关闭可选求助，得到物理、确认有收益、两边均退出。输入数字均按纳秒解释。见[接入步骤](../../docs/framework.zh-CN.md#给思考留多少时间)和[逐场记录](../../docs/validation/rehearsal/deliberation.md)。

## 工况假说与版本保留

[`hypothesis`](examples/hypothesis.rs) 对照 [Hypothesis 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/planning/hypothesis-v1.md) 的测试投影。第一行的两个工况分别有一种合格方法支持同一动作。第二行的同一工况内存在相反结论。第三行中第一版确认成功、第二版明确失败、第三版只恢复物理效果，仍失去一次确认。

```sh
cargo build --offline --locked --release --manifest-path examples/feedback/Cargo.toml --target-dir target --example hypothesis
printf '%s\n' 'H 1 k:pppp:uuuu k:pppu:pppp' 'H 1 k:pppp:pppf' 'L ppffpu' | target/release/examples/hypothesis
python3 -B tools/checks/hypothesis.py target/release/examples/hypothesis
```

前两条返回 `supported 2 0 0 0 0` 和 `conflict 0 0 1 0 0`，第三条返回 `1 1 0 0 0 1 0 0 1 0`。最后的脚本复核[三版推送记录](../../docs/validation/rehearsal/hypothesis.md)。投影省略来源、名册、时刻和排除原件。实际接入先读[受信宿主的职责](../../docs/framework.zh-CN.md#按用途选模型按工况查同一动作)。

## 内部模型修订

[`model_revision`](examples/model_revision.rs) 可在没有模拟器时复核[同一起点的三次闭环](../../docs/validation/rehearsal/model-revision.md)。`W` 和 `T` 是[协议测试投影](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/learning/model-revision-v1.md)。本例的 `R` 另从[逐场表](../../docs/validation/rehearsal/model-revision.csv)读出每个起点的调用次数、查询次数、非空答复次数和路径等价类，顺序为原版、屏蔽版、完整新版。各字段用冒号接在六个判定字符之后。输出在 50 项统计后追加未触发求助的起点数。输入必须由宿主预先核对版本、起点、前缀和路径。

```sh
cargo build --offline --locked --release --manifest-path examples/feedback/Cargo.toml --target-dir target --example model_revision
python3 -B tools/checks/model_revision.py target/release/examples/model_revision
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
