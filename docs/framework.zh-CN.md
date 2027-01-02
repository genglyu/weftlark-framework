# 从本地技能接入织翎

**第一台单轴设备**　直接运行[独立滑台应用](../examples/feedback/README.md)。按[工程依赖](#在其他工程里使用)、[模拟设备](#接入一个设备)、[局部技能](#接入一个技能)阅读。建议先改一拍运动量，检查下一拍实际读到了什么。

## 固定接线的双轴模拟设备

已知设备、端口和技能时，应用只依赖 `weftlark` 就能运行。需要检查进展和验收来源时再加 [`weftlark-supervision`](../crates/supervision/src/lib.rs)。可以跳过下面的能力发现、热插拔、Wire、版本管理、学习和推演。

```text
委托方 ──目标、范围、期限──► Resource ◄── Observe(x, y) ── 编码器
                                │ Frame
                                ▼
                         LocalSkill::decide
                                │ Propose(dx, dy) / Ask / Finish / …
                                ▼
写入方 ────── Commit(seq) ──► Resource ──► Platform::try_write ──► 模拟设备
                                ▲                                   │
                                └──────────── Ack(seq) ─────────────┘
工位测量 ──► Effect ──► 独立验收人提交 Verify       平台另查退出依据 ──► Exit
```

图中为同一个 `Resource`。下面是可放进 `fn main()` 的配置。输入是绝对位置，输出是一个周期内的位移增量，都用 mm。两个向量分别按声明顺序编码。平台必须能按约定一起接收两轴指令。若只能分端下发，需要分别保存实际写入和未退出状态。参见[协议维度](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/base/dimensions.md)。

<!-- two-axis-profile -->
```rust
use weftlark::{Axes, Axis, Buffer, Id, Profile, Signal, Skill};

let id = |s: &str| Id::new(s).unwrap();
let input = |name| Signal { name: id(name), unit: id("mm") };
let output = |name| Axis {
    name: id(name), unit: id("mm"), min: -8, max: 8, max_step: 5, initial: 0,
};
let profile: Profile = Profile {
    resource: id("gantry"), profile: id("xy.v1"), epoch: 1, floor: 0,
    clock: id("sim"), frame: id("table"), context: id("table.v1"),
    tick_ns: 100_000_000, ttl_ns: 200_000_000,
    inputs: Axes::from_slice(&[input("x"), input("y")]).unwrap(),
    axes: Axes::from_slice(&[output("dx"), output("dy")]).unwrap(),
    skill: Skill {
        name: id("detour"), revision: id("v1"),
        mode: id("delta"), criterion: id("dock"),
    },
};
assert!(profile.valid());
```

`max_step` 比较同一轴本次指令和上次成功写入值，首次以 `initial` 为准。假定本次授权允许 ±5，上次 `dx=5`，下一次 `dx=-1` 在授权内，但变化量是 6，提案会被 `StepLimit` 拒绝。坐标范围、禁区和在途轨迹还要由应用核实。比如实际位置 `(5,8)`，移动 `(5,0)` 会穿入 `8 ≤ x ≤ 16, y ≤ 8` 的禁区。执行前要考虑位置误差和整段运动，事后复算只能发现已经发生的越界。

若独立证据已经证明违反了全程要求，验收人可用当前有效的 `Effect` 证明提交 `Violation`，让本代保留失败结论。阻止后续动作另由平台否决或委托方撤销。只撤销时，结果仍可能为 `unknown`。有无否决的差异见[控制与验收测试](../tests/execution.rs)。

### 这一拍没有写入怎么办

读 [`Resource::step` 与 `receive`](../src/runtime.rs) 的结果时，同时看 `status().phase`、`pending()` 和 `deadline()`。下表假定直接使用基础资源接口。事件通过结构和资源检查后先推进时钟，再核对角色和代次。此时资源可能已进入退出阶段。外层适配器也可能收紧条件。

| 调用与现象 | 候选状态 | 宿主怎样继续 |
| --- | --- | --- |
| `step` 返回成功，技能选 `Choice::None` | 这次没有新候选。旧候选可能仍在。已接受的新观测会清空旧候选 | 不自动提交旧动作。保持计时，按期重采、求助或撤销。`pending() == None` 本身不表示设备故障 |
| `Ask` 被接受或已有 `Advise` | 等待与复核期间没有普通候选 | 无回复也要 `tick`。收到建议后，用采样下界晚于建议的清楚新观测 `Resume` |
| `Propose` 返回 `Blocked` | 新观测已清掉旧候选，`clear=false` 使本次提案被拒绝 | 获取新观测或求助。不能继续时由授权方撤销 |
| `Propose` 返回 `OutOfScope` 或 `StepLimit` | 提案未受理，不能据此推断旧候选已取消 | 核对授权范围和上次写入值，调整方案或撤销 |
| `Commit` 返回 `Overlap` | 匹配候选尚未消费 | 前一拍结束后重查窗口和许可 |
| `Commit` 返回 `StaleSample` 或 `InvalidWindow` | 匹配候选仍在，但原时限不能靠重试延长 | 时间足够才重采并用更大序号再提。连下一拍都放不下时结束本轮或撤销，继续核实退出 |
| `Commit` 返回 `WriteFailed` | 候选已消费，资源进入 `Retiring` | 核实已发动作、屏障和退出。送达情况不明时先隔离并查明，禁止盲目重发 |

例中最早采样为 0 ms，候选到 300 ms，委托更长。100 ms 时提交的脉冲预计于 200 ms 结束，恰好碰到观测的 200 ms 截止，返回 `StaleSample`。若委托只到 3,000 ms，2,900 ms 才提出一拍 100 ms 的动作，`Propose` 就会返回 `InvalidWindow`。此时应用直接返回错误会漏掉仍然活跃的委托。

**有变化也可能没有进展。** 卡住的轴若在 0 与 1 mm 间跳动，每帧都不同。可以按剩余路线长度累计改善量，给噪声留出余量，另设总写入预算。用[滑台的监督循环](../examples/feedback/src/lib.rs)对照。每个已提交脉冲只用一次合格的拍后反馈结算，回执、等待和重复帧都不能重置预算。

### 没有候选时怎样核对多件目标

任务要求三支试管全部入架，抓取程序可能已经过滤掉多次失败的第三支。独立验收方仍从三件开始复核。可选 [Completion 1 接入例](../examples/feedback/README.md#没有下一件可抓是否可以验收)比较已入架、遮挡、跳过、滑出与读数过期。对未点名的范围任务，还需要证明已找到全部应验对象。调度失败、验收未知和资源仍占用分别记录。

### 怎样区分动作改进和验收变化

接收“这个办法没用”的经验时，用 [Reconsideration 1](../crates/supervision/src/reconsideration.rs) 限制它能推迟下次检查多久。提议可以影响排序。宿主还要独立列出候选，保护强制项和剩余可行组合，核对本机尝试和已知变化。对静默变化，若程序从此不再提出某个候选，限次器也无法提醒。参见[接收端步骤](../examples/feedback/README.md#reconsideration)和[料盘定位对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/tray/README.md)。

同时修改动作与验收时，可在运行结束后用 [Cross Review 1](../crates/supervision/src/cross_review.rs) 将每次动作的原始观测交给两版只读验收程序，另取独立真值。参见[停靠示例和接入步骤](../examples/feedback/README.md#cross-review)。验收如果会影响下一拍，还须另测两个完整闭环。

评估主动观察时，先在旧轨迹上调用 `decisions(Baseline, truth, Unknown, truth)`，分别取 `Pass` 与 `Fail`。再用 `actual(Pass, Fail)` 查所有真退步。对原来未决、两次真值相同且候选答对的部分，`resolved(truth, verifier_only, action_only)` 同时保留只换验收与只换动作的结果。两项都未知时，这对程序需要一起改变才答对。详见[主动观察示例](../examples/feedback/README.md#active-observation)。

### 怎样复用一套取证方法

把需要回答的问题、测量对象、采样相位、误差界和失败处置随方法一起版本化。接收者独立匹配本地传感器，确认它在所需时刻有能力观测。用 [Evidence Window 1](../crates/supervision/src/evidence_window.rs) 顺序核对原件，再将有效值按槽位交给领域程序。挂载、标定、时钟连续性或用途不符时，不能仅靠重放同一代码确认旧动作。参见[应用步骤](../examples/feedback/README.md#evidence-window)。

## 按需选择扩展

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

[项目入口](../README.zh-CN.md) · [协议 0.2](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md) · [Rust 接口](../src/lib.rs) · [C++ 对照](https://github.com/genglyu/weftlark-cpp/blob/main/docs/cpp.zh-CN.md) · [完整示例](../examples/rust/core/skills.rs) · [验证记录](validation.zh-CN.md)

这套官方推荐框架把**提议动作、最终写入、物理验收**交给不同的接口。它可以全程使用固定程序。模型推演、训练和外部任务板可以单独部署。第三方框架按[协议](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md)实现同一组行为即可参加回放检查。

要让模型在练习阶段写程序、局部在运行时独立执行，见[基本动作与组合规则](routines.zh-CN.md)。应用可自行实现 `Primitive`，也可以只替换经核准的程序表。`Machine` 负责组合，`Resource` 保留最终写入和独立验收。

若一次尝试已失败，使用 [Recovery 1 接入示例](task-recovery.zh-CN.md)复核能否从当前现场再尝试。[`recovery::Task`](../src/recovery.rs)独立保存任务与尝试的关系。`weftlark-recovery` 离线读入完整历史，不调用作者代码或驱动。

需要比较前后两次读数时，可参考[证据选择与覆盖范围](task-recovery.zh-CN.md#在什么时刻再看才能改变决定)。可选的 `recovery::evidence` 以恒定衰减为例，分别计算原方案的界、同地再测的作用和一项条件能覆盖的最大距离。

当不同解释会导致不同选择时，用 [`sampling::discrimination`](../src/sampling/discrimination.rs) 比较候选观测。`preview` 检查是否有区分力，`compare` 计算实收读数与哪些结论相容。[取证示例](task-recovery.zh-CN.md#一次额外观察能解决什么)说明怎样用 `Question` 复核退路、实际作用与取样时序。宿主独立核验原件、绑定和授权。

## 先选设备和能力，再锁定运行

应用只声明需求。平台为每种设备安装一次驱动，发布[端口契约和边界](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md)。原生行为、转换器、学习后保留的局部程序都可以作为具名依赖。通信层负责枚举和交付，协议不需要知道是 ROS 2、厂商 SDK 还是仿真对象。

1. 由可信宿主收集当前目录。每个端点在本地注册构造函数和活性检查，复核者给出含作用域、设备实例、适用区间、证据和有效期的记录。把停机、标定、共用总线和实际时钟等约束先落实在平台侧。样例输入可由 `python3 -B protocol/conformance.py --capability --case CAP-01 --emit` 导出。
2. 在控制循环外走 [Rust 解析器](../crates/wire/src/capability.rs)。字节入口 `capability::reply` 同时拒绝重复键。已严格解析的值用 `capability::resolve` 获取 `Plan`。`Plan::assemble` 从叶到根调用本地注册表，传入提供者 ID 和按槽名索引的子结果。接线不启动设备。`unavailable` 带失败原因，`ambiguous` 和 `budget_exhausted` 均不给候选。
3. 核对新鲜目录、实际内容和资源占用，锁定新的运行绑定。仿真侧 [Catalog、Endpoint 和 BoundArchive](https://github.com/genglyu/weftlark-python/blob/main/weftlark/sim/capability.py) 通过 [Python 绑定](../bindings/python/src/discovery.rs) 调用同一套 Rust 实现。保留应用行为版本，把现场快照、接线和适配内容编入运行环境。取得许可时再次枚举，只装配当前已核实的句柄。外部任务或学习建议无权跳过此步。
4. `Plan::watch` 生成同一运行专用的 [Guard](../src/capability.rs)。在观测、静默周期和普通写入前检查。只有平台确认设备、选择、工况和独占权全部仍有效，才传 `Some(Live)`。其余传 `None`。失败锁存，调用方负责立即否决、执行既定失联处置、区分在途与已回执动作并重新申请委托。重插不得复用旧许可。

原生 Rust 宿主可以使用 [Catalog::discover](../crates/wire/src/capability/catalog.rs)。用 `Registration<H>` 携带逻辑端口、能力声明和任意本地句柄。独立回调按当前句柄核实证据。首次 `resolve` 后保留方案 ID，激活时重新枚举并在新目录调用 `attach`。只有新方案完全相符才会把当前句柄传给构造函数。见[原生接线测试](../crates/wire/tests/capability.rs)。

仿真接入见[接球外设对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/peripherals/README.md)。平台在准备和激活时两次读取目录，`Run` 在更新本地时钟后、下发前和完结前调用 `BoundArchive.check_dependencies`。驱动在实际使用和写入时调用 `BoundArchive.use`，覆盖信箱下发与设备应用之间的失联窗口。不能缓存检查返回的端口绕开下一次核对。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-capability
python3 -B protocol/conformance.py --capability -- target/release/weftlark-capability
```

解析器按完整方案的串行最坏耗时排序。穷举代价可能随备选数和依赖分支急剧增长。尝试预算只约束搜索步数，接入方还要限制快照大小、可用内存及墙钟时间。核心的逐次检查无堆分配，传感器轮询、总线仲裁和回调耗时另计。协议通过不能说明实际端点可在时限内完成。

## 按主体管理能力版本

可以单独采用[能力清单 Capability Set 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-set-v1.md)。维护者给每项能力起一个稳定名称。要保留两种互不兼容的办法，可以分配不同名称，或按各自的适用范围维护两条历史。一次换版只更新受影响范围，源机器的历史保持独立。

**复核声明。** 使用 [Rust 入口](../crates/wire/src/capability/set.rs)前以 `weftlark_wire::parse::parse` 解析输入。`capability::set::review(&packet, policy_id)` 对照接收方预先固定的要求，返回清单摘要、本机变化和未纳入的来源名称。判断同名能力是否改变承诺要看需求和判据。即使只改动参数或生成程序，也要记录相应的安装内容和源码依据。固件没有可披露源码时 `code` 允许为空。

**选择本次入口。** 将独立取得的获准清单摘要、当前现场范围摘要与任务绑定，向 `capability::set::resolve(&request, revision_id, scope_id)` 传入清单、能力名和当前快照。成功取得普通 `Plan`。清单不替代实际安装检查。若原求解器优选了另一个实现，即使指定版本也在目录中，返回 `wrong_implementation`，由宿主重新审查可用目录。相同入口下的依赖允许按原有契约变化。要求固定整套组合时，另行核对当前 `Plan::record()` 中各步骤、所选记忆与运行绑定。

**本地记录和 Git。** [CapabilityHistory](https://github.com/genglyu/weftlark-python/blob/main/weftlark/capability_set.py) 与行为学习历史共用 `Archive`。传入 `archive, checker, subject=…, world=…, domain=…, policy_for=…`，其中 `checker` 是 `weftlark-capability`。`policy_for(previous)` 从独立来源取得此范围的目标摘要，首版传入 `None`。可用 `policy_id` 对受信清单计算目标摘要。实际部署还要独立核准完整版本。

1. 将来源清单的规范字节、当前判据、非空代码或索引、退役依据分别存入归档。实现和接口原件由安装方管理。`append(revision)` 复核上述引用，重新检查目标摘要并按前驱有条件地追加。应用须保护归档，把授权变化与发布串行处理。恢复旧内容时仍提交新前驱和最新选择。
2. `history()` 按本机顺序返回各版。`resolve(revision_id, name, snapshot, scope_id=…)` 在匹配前后都检查本机当前版本，读取对应判据。宿主核实当前选择、条件和证据的业务含义。版本检查不进入实时内环。
3. `weftlark.capability_set.export_git(history, destination)` 在新目录创建本地裸仓库。`capabilities/<范围摘要>` 上每个版本一条提交，含 `revision.json` 和 `changes.json`。默认不写源码。只有传入 `include_code={旧源码摘要, 新源码摘要}` 等明确允许的内容才会另存为 `code-能力名.txt`。这些文本不执行。摘要指向索引时只导出索引。私有构件、完整授权、证据和来源历史要在原归档另行保存。

导出时使用自己可控的父目录和未占用的目标名。整条历史在临时目录构建并检查，成功后再移到目标路径。已存在的目标不会被复用。允许导出的源码须是无 NUL 的 UTF-8 文本。遇到 `not_text` 可去掉相应摘要，保留清单后重新导出。

例如[排序程序用例](https://github.com/genglyu/weftlark-python/blob/main/tests/native/capability_set.py)将字符串键改为整数键。允许这两版源码后，在导出仓库中用 `git diff HEAD^ HEAD -- revision.json changes.json code-order.txt` 可同时看到契约、实现摘要和代码变化。是否真的排对、旧输入是否仍受支持要看独立复测。

以下命令从框架根目录执行。第一组样例的摘要只用于本地核对。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-capability
python3 -B protocol/checks/test_capability_set.py -- target/release/weftlark-capability
```

## 在运行中接入第三方扩展

从[协议扩展点](https://github.com/genglyu/weftlark-protocol/blob/main/guides/extensions.md)开始。第三方可以独立实现一种传感器、局部反馈、记忆或组合服务。已有应用只在双方理解的端口上匹配。看[可运行教程](../examples/hotplug/README.md)可在编译完成后用一份新脚本增加一种反馈行为。若需要自己写宿主，以下是推荐的调用顺序。

1. **安装与上线。** 在实时循环外创建 [`weftlark_wire::membership::Host<H>`](../crates/wire/src/membership/host.rs)。`H` 由应用选择，可以是设备索引或本地进程的客户端。先验证来源、实例和准入。`tick(now)` 后用 `join` 一次注册这个成员的全部 `Registration<H>`。程序由受信的安装方提供，能力声明没有装载代码的权限。
2. **预选与绑定。** `preview` 接收任务标识、截止、额外独占项、能力需求及复核回调。保留候选和目录快照。`bind` 在同一宿主重新解析，核对计划、组合及每个成员代次，组装无副作用的句柄，一并占用资源，返回 `Lease<T>` 与新快照。构造回调内不做设备操作。把快照另存。选择的成员余期不足时会拒绝，即使可能另有较慢组合也要重新申请。
3. **运行中变动。** `next_deadline` 给出成员与任务最早到期时刻，其他约束可能更早。即使没有输入也要及时 `tick`。用 `control` 处理续期、停止接单、离开和退出。每次都要处理 `Change.retired`，包括本条请求遭拒时发现的到期。失效的组合不再普通写入，其他组合可继续。新成员不会抢走旧任务。
4. **每次使用。** `access` 只在刚核实的宿主时刻向回调给出本组合的句柄和排他截止。不可缓存句柄跳过下一次核实。把资源的 C3 检查、平台否决、实际设备健康和撤销串行落实到唯一写入端。按端口选定的 [Use 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v1.md) 或 [Use 2](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) 核对使用条件。没有实际记录时保留未知。
5. **回收与换代。** 退出要覆盖原组合中的全部成员和独占项。收到撤销或掉线只能阻止后续普通动作。逐项核实在途动作、只读依赖停用、写入端排空及现场清场，再释放资源。新成员加入时重新绑定和委托。

**只读扩展。** 用 `Host::inspect_selection` 逐层核对选中端口、成员代次和上游，不接触设备句柄。[同伴观测示例](peer.zh-CN.md)用这个公开接口区分邻车自身的位置、与目标的相对关系和独立工位见证。`ObservationSet` 保留原始送达并按本地档案追溯共同来源。只读结论不产生执行许可。

**异步互助。** 邻车先读码，工位稍后才动作。[读端与动作端接入](assistance.zh-CN.md)用 `assistance::review_with_origins` 展开原始采集，核对独立保管和 Use 2 的当前证据。原始写入、工单验收和通道归还各自记账。

**多资源共同询问。** [两个视角的接入示例](inquiry.zh-CN.md)用 `inquiry::allocate` 按同一次序暂留发送名额。在 `weftlark-wire` 中，`review_series` 追踪每名请求者的暂留、等待和漏单，`review_station` 复核原工位的独立退出。应用可替换排序和传输方式。

**主动互助。** [帮对方重新看见](visibility.zh-CN.md)用 `Passage` 记录领单与退出，`DataUse` 限定匹配副本的用途。`review_with_origins` 依照接收方档案核对派生关系。`prepare_use_with_starts` 在安装时另查每项条件的最早依赖时刻。

[`weftlark::usage`](../src/usage.rs) 可在 `no_std` 中使用。把入口条件与需持续成立的条件列成 `Requirement` 数组，安装时用 `Requirements::prepare` 核对一次。每个新候选用 `start` 或 `Attempt::new` 开始。`first` 计入源采样下界、到达时间和检查到使用的耗时上界。`record` 单独保存实际写入、确未写入或未知。确认启动后才按 `watch` 检查后续持续条件。监督失效时执行平台已规定的处置。它们只能缩小原有许可。

持续依赖不能只比对两次 `Live`。可在绑定时创建 `Continuity`，让独立监视者提供截至当前的 `Coverage`。摘要覆盖完整许可、成员、时钟映射代次和监视失效计数。`check` 对中断、缺证、时间空窗和身份变化锁存失败或未知。恢复后要重新绑定。框架无法凭两端快照生成中间时段的事实。单一共同触发与先收齐再分别发送的区别见[联合工位接入](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint.md)。

**端口选用 Use 2 时**，按[持续依赖接入指南](use2.zh-CN.md)调用 `Host::prepare_use`，把每个已选端口标为已读取资料或持续依赖。官方写入端用 [`GuardedWriter`](../crates/wire/src/membership/host/guarded/writer.rs) 绑定原 C3 候选和实际动作，按设备写入时刻核对下一次派发与 C4 证明。自有写入端可接 `BoundUse::first` 的同步回调。两条路径分别用 `record` 和 `watch` 处理真实写入和后续监督。独立控制器可直接用 [`GuardedAttempt`](../src/usage/guard.rs)。[目录重读反例](https://github.com/genglyu/weftlark/blob/main/reports/validation/hotplug/write-gap.md)解释了为什么更频繁地查看目录仍会漏过故障。

[共享时钟示例](../examples/hotplug/src/bin/shared-dependencies.rs)在 `bind` 回调中保存工位端口、读端和上游的实际依赖。`access` 成功只说明按已登记的事件仍可访问。故障可能早于检测，检测还可能早于登记。在最后能阻止写入的位置，逐项核实已选的持续依赖。缺少本地独立互锁或覆盖空窗的证明时保留未知，拒绝继续。不要用一项读端故障推断其他工位也失效。可用[五工位样例与机群回放](https://github.com/genglyu/weftlark/blob/main/reports/validation/hotplug/dependencies.md)检查接线和时序。

宿主是单个串行的内存账本。平台负责监视证据的可信性、独立故障处理、崩溃恢复和跨主机排他性。[热插拔与联合工位复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/hotplug/README.md)列出了已验证的边界。

## 设备 SDK 可以使用不同的语言

例如 C++ 相机保留原始采样时刻、时钟代次、单位和标定，Python 机械臂驱动负责串行写入。策略可以独立选择语言。参见[适配器约定](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/guides/transport.md)。

1. 可信宿主把运行、设备实例、端口和配置固定为绑定摘要。为每份委托建立一个 [`device::Ledger`](../src/device.rs)。只在唯一写入方的 `Platform::try_write` 内调用 `begin`。在同一串行边界内复核时限和撤销，再把原票据与调用一起交给驱动。无法串行化时须另有末端互锁。
2. 原回调携带完整 `Ticket`。只在 `record` 接收匹配的 `Written` 且设备接受语义满足部署约定时传 `Ack`。排队成功不能作证。`Unwritten` 或 `Unknown` 要求宿主阻断原委托并按现场约定保护。未知调用继续占用，不自动重发。
3. 终止时 `retire`，持续保管未决记录。旧回调可结清原账，不能重新启用或归还同名新设备。进程退出仍有在途效果时需在外部持久保管。核实任务效果、通道排空和实际退出各自的证据后再归还。

## 先看一次控制权切换

一个纯函数也可以决定[把问题交回上层](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md#程序可以把问题交回上层)。在 `LocalSkill::decide` 中可以直接返回这个分支。这里的 `reason` 是程序登记的原因名，`until_ns` 是本机执行时钟上的绝对截止。

```rust
use weftlark::{Choice, Frame, Id};

fn request_review(frame: &Frame<'_>, reason: Id, until_ns: u64) -> Choice {
    frame.ask(reason, until_ns).unwrap_or(Choice::Finish)
}
```

[`Frame::ask`](../src/runtime.rs) 构造下一个请求，检查序号、阶段、原因和截止。真正的状态变化发生在 `Resource::step` 接受该返回值时。此时旧提案清除，平台收到等待通知，宿主继续计时和保护，场外的求解器可异步接单。示例在无法提出请求时选择交还本轮，仍保留验收和退出责任。若原本还有有效提案，简单返回 `Choice::None` 可能让它继续有效。

将完整问题和观测原件按当前资源、任务、代次、请求号及执行上下文绑定在宿主。用 `Registry::select` 分配注意力，不把耗时推理放进 `decide`。匹配的答复只进入 `Review`，采样必须晚于答复且重新满足入口，局部方才能 `Resume`。若上层改变目标或超出原委托，转交[任务层复核](task-recovery.zh-CN.md)。[局部组合](routines.zh-CN.md)走到 `ask` 时本轮已结束，不能用这条恢复路径跳回已停的组合。

[双资源示例](../examples/rust/core/skills.rs)里，手部和底盘各有自己的局部程序。两者在合成时刻 7 发现条件不明，暂停并各自发出求助。手部的求助到 25 过期，底盘到 42 过期。默认仲裁器优先选择手部。唯一的建议方按次处理，之后退出。时刻 22 以后两个程序都能独立提出下一拍。数字只用于验证先后关系。

| 时刻 | 手部 | 底盘 | 谁持有普通写入权 |
| --- | --- | --- | --- |
| 0–2 | 接单，第一拍 | 接单，第一拍 | 每个资源各自的执行端 |
| 7 | 等待 | 等待 | 两路暂停普通动作 |
| 9–12 | 收到建议，重新观测和确认，再提交 | 继续等待 | 手部恢复后仅手部可写 |
| 15–18 | 本地执行 | 独立复核，恢复 | 两个执行端各管自己的资源 |
| 22–23 | 第三拍 | 第三拍 | 无需额外建议 |
| 30–31 | 交还，持握未知 | 交还，合成到站验收成功 | 两个委托都已关闭 |

上层可以给出不同解法。若仍在原目标与权限内，局部技能复核后提出新候选。若要更换目标，授权方撤销旧委托，平台处理在途动作，取得退出证明后用更高代次重新委托。已经生效的动作有物理后果。禁止用旧代次补发或把一条建议解释成新授权。

## 用仿真验证控制权

[推送实验](https://github.com/genglyu/weftlark-python/blob/main/docs/simulation.zh-CN.md)让一个模型推演候选程序，局部技能持有减速规则，独立仪表检查工件。接线时可对照[通道与角色映射](https://github.com/genglyu/weftlark-python/blob/main/weftlark/sim/gate.py)和[平台推进顺序](https://github.com/genglyu/weftlark-python/blob/main/weftlark/sim/episode.py)。实验每拍只对 Rust 放行的设定值推进一次动力学，等待时由本实验平台保持上一设定值。任何一次仿真结束都不解除物理资源的交还义务。

### 向控制端提供仿真读数

按 [Sensor View 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/planning/sensor-view-v1.md) 冻结接收端角色、单位与仪器。外部世界的驱动器持有场景和隐藏参数，只能经仪器适配器向受信宿主提供测量。上层无需依赖 USD、引擎对象或物理状态接口。

1. 用 [`sensor_view::View::open`](../src/sensor_view.rs) 绑定 `Plan`。宿主在同一张名称表内解析标识，保证通道切片在整个连接期间有效。安装时成对检查重名，每帧按序扫描一次。核心不分配堆内存。
2. 从本地时钟读取 `now_ns`，将经来源核验的 `Frame` 交给 `accept`。仅转送 `Sample` 的 `seq`、`sampled_ns` 和 `values()`。错误会封闭该流，不能用同一帧中已通过的部分拼接输出。传输、解码或身份核验失败时也应关闭并走监督路径。
3. 需要 JSON Lines 时在控制回调之外运行 [`weftlark-sensor-view`](../crates/wire/src/bin/weftlark-sensor-view.rs)。每个连接一个进程，第一行安装合同，之后一帧一行。切勿从设备来报直接安装允许列表。仿真侧产生错误读数仍可能通过字段检查。

```sh
cargo build --manifest-path crates/Cargo.toml --locked --release --target-dir target --bin weftlark-sensor-view
python3 -B protocol/checks/test_sensor_view.py -- target/release/weftlark-sensor-view
```

[双引擎实验](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/sensor-view.md)给出了受信宿主向局部控制、独立验收和内部推演分别分发读数的例子。接收成功本身没有写入或验收效力。

### 给思考留多少时间

[Deliberation 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/planning/deliberation-v1.md) 在可选库 [`weftlark_supervision::deliberation`](../crates/supervision/src/deliberation.rs) 中有一个无堆分配的串行实现。先看[三行输入](../examples/feedback/README.md#思考时间与任务进展)。

1. 在可信接收端生成一次性 `Key`。冻结问题、观测前缀、委托、时钟连续性和方法名册。`Evidence` 同时检查执行器跟踪与任务对象进展，保留原件。`Candidate.feasible` 由接收端核完整约束。原方案还要两项都通过，替代方案要独立证明能应对偏离或缺证。
2. 从同一交还点计算 `Window`。将产生作用、完成验收、失败保全三条路径各自的最坏剩余时长从对应截止扣除，与答复时限取最小值。不能证明时给 `None`。按偏好安排 `Method`，把排队、通信、计算和交还都计入可强制执行的时片。`Plan::open` 接收当前 `Check` 和可选的本地候选。
3. `Offer` 只交付首个合格建议。`Ask` 只给本轮票据。宿主另行取得方法的使用许可，并用独立计时器守住 `Round::wait_before_ns()`。票面截止不随窗口收紧而改写。轮询和交还都用最新检查调用 `advance`。`Wait` 不重复派单。换代、撤销和失联仍要从宿主处置。`Required` 立即走原保护流程。`Stop` 不能解除在途占用。
4. 复盘时按同一起点、首次分叉前缀和干预方式绑定一对记录，用 `Trial::compare` 分开计算物理、确认和退出差异。一次任务可能多次求助，只计一次结果。无对照保留未知。见[推送试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/deliberation.md)。

### 按用途选模型，按工况查同一动作

选用 `weftlark-supervision` 的 [`hypothesis`](../crates/supervision/src/hypothesis.rs) 时，先核实 [Hypothesis 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/planning/hypothesis-v1.md) 的来源、时刻和适用范围。以下步骤不需要改变控制核心。

1. 把问题、可见快照、阶段及名册绑定成 `Key`。同一工件的碰撞峰值和后续停止距离是两个问题。`Plan` 的三个编号表按本地编号严格递增，分别列出可能工况、方法和可选动作。清单完整性要有独立依据。
2. 在每个 `Case` 中逐一提交 `Claim`。`scope`、`fit` 和 `prediction` 分别复核适用域、当下解释和独立预测。未算方法也要填未知和原因。整个工况的排除另附 `excluded_by`。不能靠删除一行解除疑虑。
3. 用 `Plan::review(current, now_ns, rows, action)` 核实完整表，包括未选列。读取 `findings()` 定位分歧，再用 `summarize()` 汇总。过期、换代或重新起算后重做检查。`Supported` 只能建议一个共同动作。`Open` 可考虑补测。`Conflict` 须查同一工况内的矛盾。
4. 离线用 `History::compare` 逐起点交付所有旧版及末列新版。旧版中任一个成功都纳入比较，旧胜转未知和转失败分开。见[使用示例](../examples/feedback/README.md#工况假说与版本保留)。

若要检测动作是否带来进展，可以在符合单次脉冲假设的任务里用 [`Watch`](../crates/supervision/src/progress.rs)。选用任务对象到目标的距离，另查执行器跟踪误差。连续推送要定义自己的采样、支撑和截止，不能直接套用脉冲判据。

### 允许内部模型按需查阅旧帧

可选包 `weftlark-supervision` 的 [`model_revision`](../crates/supervision/src/model_revision.rs) 实现 [Model Revision 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/learning/model-revision-v1.md)。宿主保管快照、时钟和全部访问记录，顾问只拿到一个绑定当前问题的读取回调。缓存与对照组身份都留在回调另一侧。默认控制核心没有新增依赖。

1. 在发问时冻结 `Key` 和 `Plan`。`History` 只含当时就绪、授权给这个用途的测量。用 `Window::open` 一次核对完整序列。仪表原序号与控制拍可能相差一，例如第 1 拍对应含初态的第 2 帧。
2. 每次 `Window::read` 向当前宿主重新取得绑定和时间。`Ok(Some(0))` 是测得零，`Ok(None)` 是缺测或试验屏蔽，两者都花一次查询。任何拒绝都关闭本窗口。交付建议前必须 `finish`，包括一次也没读的情况。重读相同原件不增加独立信息。宿主按问题唯一登记窗口，禁止用重建实例续期、重置预算或把已读记录转授其他程序。撤销后丢弃旧建议。
3. 用 `common_prefix` 检查两份查询记录，在首次收到非空答复前连同当次请求逐项比较。把相同历史、问题次序、通道和采样点映射到同一个 `Exchange.request`。验证有序原件后再分配短标识。只按名称或摘要相同无法证明原件相同。
4. 按计划中不重复、递增的本地起点编号，逐项交给 `Study::compare` 三个 `Trial`，依次为原版、屏蔽查询的新版、开放查询的新版。用 `None` 表示没有到达入口。复核完整轨迹与第一次进入前的可见历史，再赋予路径和前缀标识。读取 `overall.regressed`、`overall.lost_confirmation`、`not_called`、三组交集 `confirmations` 和逐组 `count`。独立验证、行为采纳和新委托仍各自进行。

[逐案复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/model-revision.md)给出调用与成本。[边界测试](../crates/supervision/tests/model_revision.rs)演示撤销、误用旧快照、未触发求助和没有获得新增信息。

### 对接推演器

**按需装配应用。** [组件宿主](components.zh-CN.md)管理运行中的服务、实例依赖、调用和清理。给组件传入受控接口，在 Membership 的注册项中保留原实例。先复核实际路径和当前许可再使用。示例见[更换腕部相机](../examples/rust/component/wrist.rs)和[成员联合复核](../examples/tests/component_membership.rs)。

**比较策略方针**时，可选用[织翎·枝境](grove.zh-CN.md)。独立包 [`weftlark-grove`](../crates/grove/src/lib.rs) 提供逻辑时钟、事件队列、版本目录和 [Abstraction 1 复核](../crates/grove/src/abstraction.rs)。应用通过 `World` 描述可见信息和行动后果，策略根据 `View` 选择 `Action`。`roost` 生成离线互动回放和 Forecast 1，`depot` 负责独立核对发运时刻。控制核心不依赖这个包。

**全量物理仿真**交给 [MuJoCo、Omniverse Kit 中的 PhysX 等现有引擎](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)。两类推演可以独立运行。若要结合，由应用挑出会改变选择的物理条件，按同一任务判据核查，再把适用构型、载荷、模型版本、结果范围和不确定性作为新一轮策略比较的依据。显式约定秒与逻辑拍的换算，保留已耗预算。缺少换算或条件不符时保留未知。当前框架未提供枝境到物理引擎的自动转换，内部推演的结论只供建议。

需要人员参与时，可在实时环外使用 [`weftlark-view`](interaction.zh-CN.md) 发布 A2UI 只读面板或有限选项。按依赖挂载和撤下插件。接收的 `Intent` 交给应用复核。[取景示例](../examples/rust/view/inspect.rs)独立于仿真器。[雾谷接力](../examples/crossing/README.md)用 `Branch` 在决定前暂停、分支和继续，可选三维画面。普通批次直接运行 `cargo run --manifest-path examples/crossing/Cargo.toml --locked --release -- --batch`。

先明确要判断什么。[选择推演方法](methods.zh-CN.md)用 `weftlark::rehearsal::Review` 在已核准的方法间按问题、误差和预算选择。能够用解析式、区间或查表回答时可以提前结束，仍通过 Forecast 1 提交整批建议。

先读[脑内推演](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md)。把引擎调用、存储、散列和离线验证放在控制线程外。使用已有模拟器时隔离初态、随机流、时钟、回调和驱动接口。

1. [Python 编排](https://github.com/genglyu/weftlark-python/blob/main/weftlark/forecast.py)的 `Rehearsal` 接收已经核对的 Lock 1 安装与执行时钟。每个实例持有一个当前问题。用 `ask` 提交不可变快照、方法和候选条件表。规划用 `request=0`，运行中用求助编号，截止不超过求助及委托。发布新问题或调用 `retire` 淘汰旧回复。
2. `predict` 只把快照字节、方法字节、候选和条件交给模型。模型返回等级和记录字节。`budget` 限制分支数，`stop` 在分支间检查中止。只要没跑完就放弃正面建议。应用另行限制单分支成本，对不可中断引擎采用独立工作进程。
3. `accept` 核对引用和分支归属，在接收端重新读时钟并串行消费问题。模型和评分函数是应用信任的程序。内容摘要可发现字节变化，不能证明推演可信或提供进程隔离。评估证据后仍由应用决定是否使用建议。
4. [Rust](../crates/wire/src/forecast.rs) 的 `forecast::check` 和 `weftlark-forecast` 处理离线案例。联机复核可在控制线程外用 `PendingReview::issue` 从已装载的 `Endpoint` 核对问题，替换时销毁旧值。`receive` 消费问题，核对当前求助，最多返回一条 `Advice`。交由原建议通道按实际时间送达，还要经过 `observe / resume / propose / commit`。撤销、重连或上下文切换不得重贴标签。

### 检查预测与实际动作是否相符

[Residual 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/residual-v1.md) 核对某一次实际动作造成的可测后果。可先装载传感器的有序通道、单位和误差约定。动作前冻结预测、模型版本和输入快照，将预测摘要与实际写入日志关联。核对真实下发值及回执，使用执行端对齐的后续观测。模型输出无法代替平台的写入记录。

- 在已核对归属和顺序的本地通道上调用 [`residual::Window::assess`](../src/residual.rs)。接口以切片接收各维上下界，不要求分配器。调用方保管一次性身份和采样履历。只有 `Pending` 可以再等。`Inconclusive` 包含缺失、超时、质量和重叠等原因。`Contradicted` 表示至少一项可比较测量与预期分离。`Consistent` 要求所有测量区间都被预测包含。
- [Rust 检查器](../crates/wire/src/residual.rs)及[独立 Python 实现](https://github.com/genglyu/weftlark-python/blob/main/weftlark/residual.py)另核对字段、摘要、源、写入和时序。仿真扩展的 `_weftlark.check_residual(packet_bytes)` 调用同一个 Rust 检查器，返回状态和原因，拒绝时抛出 `ValueError`。JSON、摘要和文件归档留在硬实时路径之外。
- 选择能判别假设的观测量。若目标会移动，可以预测末端相对于基座的变化，同时保留独立的目标距离。这里只提供比较结果。求助、局部调整、是否恢复和任务验收各有独立入口。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-residual
python3 -B protocol/conformance.py --residual -- target/release/weftlark-residual
```

### 在仿真时触发求助

[监测器](https://github.com/genglyu/weftlark-python/blob/main/weftlark/sim/residual.py)作为 `Run` 的 `audit` 回调，每个实例只绑定一个运行。局部程序在返回 `Action` 前用 `register` 冻结预测。回调核对实际提案、写入和回执。收到下一帧后，`compare` 要使用当前摘要、实际测量及执行时刻。没有图像时传 `None`。求助、否决、截止或结束会作废未完成的比较。求助期间不能另登记预测。该适配器选择每次普通写入都作预测，协议允许应用自行确定监测范围。

在[双关节臂示例](https://github.com/genglyu/weftlark/blob/main/reports/validation/attention/README.md)中，`offer` 先将建议排队。`step` 先检查时限，下一次有效观测由 `review` 判断。即使通过，仍要等后续运行回调重新观测才能写入。等待时保持上一个位置设定值只是这个模拟器的选择。平台需按任务决定如何维持状态，持续反馈场合参见下文。

若 `step` 或 `complete` 在时钟检查时抛出 `DeadlineExpired`，原委托已退出执行态。仿真宿主先停止推进，确认无未决写入，再用 `exit_expired` 提交对应步号和同一边界的独立退出证据。只能得到 `unknown`。没有同期证据时保留未关闭状态。该方法不处理设备断线、写入结果不明或一般回调故障。

### 可选的 Codex 建议方

[`weftlark.codex.Request`](https://github.com/genglyu/weftlark-python/blob/main/weftlark/codex.py)只需 Python 标准库。它是监督进程的外部调用适配器。普通 Rust 核心与部署的局部技能均可独立运行。[仿真机械臂求助](https://github.com/genglyu/weftlark-python/blob/main/examples/codex_lab/interrupt.py)和[滑台工具交付](https://github.com/genglyu/weftlark-python/blob/main/examples/codex_lab/slides.py)分别演示运行期与离线用法。

1. 由宿主为一次求助冻结上下文，至少写入运行标识、任务、代次、求助序号、当前写入序号及可见图像摘要。用单调时钟计算剩余期限。`Request(context_bytes, prompt, schema, images, budget_ns=remaining)` 把上下文摘要、问题、回复结构、有序图像和预算绑定到同一请求。要区分重复试验，宿主需提供不同的运行标识。
2. 在工作线程调用 `job.invoke()`。它会访问本机已配置的 Codex 服务。进程最长等待时间和允许采纳的期限分别设置。控制回调只检查异步工作是否完成。暂停、保持还是继续反馈由当前平台决定。
3. 回复就绪后，监督进程调用 `job.take(reply, current=read_context, validate=check_answer)`。`read_context` 重新读取上下文的规范字节，`check_answer` 只解析和核对领域输入。解析前后都检查上下文和期限。过期、换代、出错或已经消费的回复都不能再次使用。票据关联一次请求，身份认证和执行授权仍由宿主负责。
4. 只有有效的单次建议可以交给 `Run.offer`。局部复核、下一拍的新观测和 Rust 端的提交检查仍须通过。工具源码另走 [Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) 与 [Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md)。[完整示例与离线复现](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/README.md)列出了出错、超期和拒绝的实测记录。

在[滑台中断与复练示例](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/guard/README.md)中，离线交付的程序每拍返回 `(interrupt_now, practice_after)`。这是该实验的局部约定。宿主另行检查缺测、行程和停稳位置，将中断请求转为 `Attention`。退出时保存复练建议。每次复练、选表和恢复需要各自的授权与证据。参见[逐拍接入](https://github.com/genglyu/weftlark-python/blob/main/examples/codex_lab/guard/active.py)和[独立复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/guard/reproduce.zh-CN.md)。普通 Rust 核心无需加载这些程序。

### 接入可选的按需观测

[Sampling 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md)针对一次请求最多一份新采样的任务。局部请求不会使资源进入 `waiting`。高层另有复核需求时发送 `ask`，继续遵循 `advise` 之后重新观测的要求。

1. 在受信接收端核对本次绑定、观察来源、时钟和标定。按本次技能版本冻结选择、备用策略及时间预算。可在实时侧调用 [`sampling::Window::assess`](../src/sampling.rs)。它无须分配内存，输入为已经核对归属的时间和质量。无帧时传 `None`，时钟到期也要评估。只在 `Available` 时允许将这一份测量用于本次选择。先前检查合格的帧在使用时仍需复核。
2. 应用在使用、跳过、回退、撤销或换代时关闭本机会。各路传感器及并发机会分别保留身份。`Fallback` 只说明无法依赖本次补充观测。备用技能的授权、观测和提交条件另查。原控制快照若依赖该帧，必须纳入 `Stamp::cover` 和最终写入时效检查。
3. 在控制线程以外调用 [`weftlark-sampling`](../crates/wire/src/sampling.rs) 或 `python3 -B -m weftlark.sampling` 检查单行。用 [`SamplingLog`](https://github.com/genglyu/weftlark-python/blob/main/weftlark/sampling.py) 对一个已核对的装载与委托按接收顺序追加记录。检查跨帧改写、延后补记和机会复用。`counts()` 中 `help_links` 统计已关联的不同求助编号，总求助数以原执行事件为准。审核端仍需核对原始内容和事件来源。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-sampling
python3 -B protocol/conformance.py --sampling --case SAMP-01 --emit | target/release/weftlark-sampling
```

## 在等待期间维持局部闭环

[Transition 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md)适用于同一已装载技能内预先批准的 A、过渡与 B。普通 `ask` 继续暂停本技能的普通写入。若必须维持当前反馈，先核定恢复时间和最晚接手时刻，再启用咨询。可参考[无分配器示例](../tests/probe.rs)、[写入端测试](../tests/transition.rs)和[仿真用接收器](../examples/rust/wire/transition_lab.rs)。

1. 受信装载器核对运行、契约、适用条件、控制方式、咨询标识唯一性及原委托。用安装时的名称表解码 [`Intent`](../crates/wire/src/transition.rs)。摘要计算和日志放在控制路径以外。接收方在发问前调用 [`Intent::bind`](../src/transition/guard.rs)，传入独占的 `Endpoint` 和本机时钟。装入耗时计入首个复核窗口。新问题不能早于上一次执行端事件，同刻事件由调用方串行排序。
2. `Guard::forward` 交付带真实来源的观测、回执、撤销等事件。控制端核实答复来源，保留原意图摘要和到达时刻。用本拍观测编号与领域判断构造 `Findings`。只有接收方能给出这些判断。观测缺失时用 `None`，禁止给旧帧换号。
3. `preview` 只帮助准备候选，不消费答复。按预判的 `keep` 选 `Branch::Maintain`，按 `offer / advance` 选 `Branch::Transfer`。只有本地已核准的技能能生成这些候选。调用 `propose` 后把真实答复和证据交给 `commit`，此时重新读钟、核对上一拍写入、最新观测和基础 C3。没有动作时也要按时调用 `commit`。确认接手、缺测和保护时不要预留候选。
4. `offer` 之后继续使用同一个 Guard。后续每拍的 `entry` 必须改用接手实测，`maintain` 对应过渡控制器。收到 `admit` 后再交回端点，允许 B 的普通控制。只有平台的 `try_write` 接受命令才会产生写入记录。技能接口不能证明接触、占用或执行器确实按期响应。
5. 独立看门狗按 `next_review()` 和任何更早的设备时限驱动。失去反馈就按时交付缺测。提前释放仍活跃的 Guard 会尝试否决，进程终止、阻塞或时钟故障仍需独立保护。`BarrierFailed` 表示连否决时刻都无法可靠写入，原端点禁用普通写入，必须从平台侧处置并另取真实证据。保护、退出和任务验收分开记录。

只有时间和证据复核需求时，可直接用 [`Consult::inspect / follow`](../src/transition.rs)。裸检查器不会写入或启动保护。实际部署还须核对设备、原始测量、所有域内前提和后备控制器。JSON 记录供离线复核。两个命令应得到相同的接手时间线。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-transition
python3 -B protocol/conformance.py --transition --case TR-86 --emit | target/release/weftlark-transition
```

## 在其他工程里使用

将框架与应用并排检出，应用的 `Cargo.toml` 只依赖库。按本地目录名修改路径。

```toml
[dependencies]
weftlark = { path = "../weftlark-rust" }
```

默认[核心](../src/lib.rs)不调用操作系统或分配器，禁止 `unsafe`。在框架根目录或下游只使用此库都无需注册表缓存。[可选组件](../crates/Cargo.toml)包含使用标准库的 [JSON Lines 适配器](../crates/replay/src/main.rs)。[独立示例](../examples/README.md)按用途开启特性，应用不依赖示例。三个工作区的构建、安装和依赖关系见[安装说明](installation.zh-CN.md)。

```sh
cargo build --locked --release -p weftlark --lib
cargo doc --locked -p weftlark --no-deps
cargo run --manifest-path examples/Cargo.toml --locked --features core --example skills
cargo test --locked --test execution
```

已有 C++ 调用方可继续链接 [`weftlark::runtime`](https://github.com/genglyu/weftlark-cpp/blob/main/docs/cpp.zh-CN.md)。两种库各用自己的原生接口。仿真实验和逐行回放可直接替换进程路径。Rust 版没有假定 C++ ABI 或厂商驱动兼容。

## 按资源选择存储

0.2 直接采用[两张有序表](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md)，拒绝 0.1 报文。对完整能力做准入，始终按原顺序检查全部元素。0.1 历史材料使用原对应提交复核。

| 场景 | 选型和检查 |
| --- | --- |
| 无分配器 | `Profile<Inline<52, 1>>` 预留 52 个输出、一条数值输入。`Inline<1, 257>` 可做密集感知。`Inline<N>` 默认给两张表相同容量。简写的 `Inline` 只为小示例预留 32 项。使用 `Buffer` 的 `collect` 或 `from_slice`，本地放不下返回 `Error::Capacity` |
| 运行时装载 | 路径依赖加 `features = ["alloc"]`，使用 `Profile<Dynamic>`、`Grant<Dynamic>` 和 `Event<Dynamic>`。`Shared<T>` 可由 `Vec<T>` 转入。装载时检查重名，提交时按轴逐项复核。不可变缓冲可共享，分配及最后一次释放的时延须另测 |
| 长标识 | 短名可直接用 `Id::new`。使用 `weftlark_wire::Names` 保存任意长度的合法协议名和本机句柄的双向表。共享注册表的资源须共用同一名字表。嵌入式可在构建时生成映射并用 `Id::handle`。禁止把内部句柄当成协议名传出 |
| 多源观测 | 各源先换到有误差上界的同一时钟，保留原始采样标识。用 `Stamp::cover` 包住全部必需测量区间，不能只取最新一帧。转换失败、缺项或不新鲜时，拒绝依赖该快照的动作 |

[双手探针](../tests/probe.rs)在无分配器环境使用 1 路输入和 52 路输出。[变长案例](../tests/dimensions.rs)覆盖运行时装载和多资源。所有方案要独立评估栈、堆、带宽、最坏路径和设备提交能力。`alloc` 路径不保证所有内存耗尽情况都能恢复。

## 接入一个设备

1. **划分互斥资源。** 每组可能互相覆盖的执行器只有一个普通写入点。平台还要排除其他进程、设备别名和厂商旁路。保护动作和紧急退出由平台独立处理。
2. **声明能力。** [Profile](../src/types.rs) 绑定资源名、能力标识、单调时钟、坐标系、环境版本、连接代号、代次下界、技能、控制周期、证据寿命、独立的 `inputs` 信号表及 `axes` 输出表。使用 `Axes::from_slice` 和 `Values::from_slice`，越界输入会拒绝。检查设备量化、初始设定、采样误差上界及持久化的代次下界。
3. **实现 [Platform](../src/runtime.rs)。** `try_write` 成功才算模拟或实际提交。返回 `false` 必须保证完全未写入，此时进入 `write_failed` 和退出流程。设备可能在失联前已接单时，适配器需先解决在途命令的互锁和不确定状态。`barrier` 在等待或退出时触发平台特有的处置。回调结束本身不能证明停稳。
4. **注册。** 单资源调用 `Resource::bind(profile, driver)`。使用 `Resource::bind_with_audit` 可加入同步 `Audit`。多资源用 `Registry::<Driver, N>::default()`、`register` 和 `lane(index)`，同表拒绝重复资源名和时钟域混用。异构驱动可使用 `Registry::<&mut dyn Platform, N>`，见[两种驱动与独立审计](../tests/execution.rs)。注册时移交驱动或借出其独占引用，平台回调不可重入。
5. **驱动时钟。** 在接收端按顺序调用 `receive(now, role, key, &event)`。时间随执行端推进，不能照抄远端声明的接收时刻。角色由已授权通道绑定。即使无输入，也要按 `deadline()` 和平台需要驱动 `tick(now)`。运行时不创建线程和超时定时器。
6. **保留证据。** `Audit::configured` 是默认空实现的可选回调，成功绑定后收到初始配置。`Audit::record` 可取得送达的 `Input`、事件、处理后状态及包含拒绝原因或写入的结果。包括内部 tick，解析前拒绝、来源检查和技能内部推理另记。同步回调要有界、无阻塞、无 panic。可写入预分配缓冲区，报告溢出，把慢速存储移到控制循环之外。

### 在接收端绑定来源

[Scope 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/scope-v1.md) 在推进资源时钟之前隔离仿真、实机和不同运行。每次重置重新绑定 `Scope::new(World::Simulation, run)?` 或对应的物理环境。适配器从可信通道构造 `Origin`，先调用 `validate` 检查外层，再解析内层。配置使用 `check_configure`，其他事件使用 `scope.check(origin, &event)?`。操作决定允许的来源。检查成功才可进入 `Resource::receive`。基础运行时也可以不启用这个可选扩展。保存运行号、来源和证据归属，避免将仿真结论当成物理证据。

JSON 回放中的角色和来源仅为合成声明。`--scope RUN` 只启用仿真接收端。程序没有联网、鉴权或设备发现功能。

### 在执行前核对锁定的版本

[Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md)把对决策产生影响的内容和本次运行的设备、模型、适配与通信区分开。[通信边界](https://github.com/genglyu/weftlark-protocol/blob/main/guides/transport.md)允许进程内调用和外部通信共用相同的技能及验收器。可参考 [ROS 2 双向回放](https://github.com/genglyu/weftlark/blob/main/reports/validation/transport/README.md)校验新通道。完整工作区的 [weftlark-wire](../crates/wire) 使用标准库、serde、serde_json 和 sha2。`weftlark` 控制核心仍无第三方依赖。

1. 用 [Archive](https://github.com/genglyu/weftlark-python/blob/main/weftlark/lock.py) 的 `publish` 保存行为，`prepare` 指定环境、资源配置和新运行号。应用在复核后单独保留批准的绑定摘要。对已装载字节计算实际清单，调用 `inspect` 复核。单机仿真可用 `claim_simulation` 在同一目录用硬链接登记一次性运行，崩溃后也不重新使用。这里没有实现跨机器互斥、持久化物理控制权或存储容灾。
2. Rust 装载方用 `weftlark_wire::lock::verify` 核对行为清单、运行清单、受信批准值和实装摘要。返回的 `Installation` 固定初始配置。用 `open` 或 `open_with_audit` 创建 [Endpoint](../src/binding.rs)。嵌入式构建由受信启动代码提供安装结果。检查器不负责鉴权。
3. 接收端按绑定确定 `Route`。入队时保存原始路由，出队时调用 `deliver(route, key, &event, read_clock)`。异绑定和错误来源在读时钟之前拒绝。有效事件按实际处理时刻推进。连接或环境改变后旧入口只允许收尾，不能在改回旧配置后重新接单。独立调度器仍要在无消息时调用 `tick`。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-lock
python3 -B protocol/conformance.py --lock -- target/release/weftlark-lock
cargo test --manifest-path crates/Cargo.toml --locked -p weftlark-wire --test installation
```

## 接入一个技能

第一次接入请先看[求助、卡死和提交被拒时的阶段处理](../examples/feedback/README.md#遇到意外时的宿主责任)。`step` 先执行 `tick`。`pending()` 中的候选可能已经过期，提交前仍要由唯一写入方重读时钟。即使拒绝发生在写入之前，新提议也必须超过此前已受理的最高序号。

实现 `LocalSkill::identity` 和 `decide`。`Frame` 提供当前委托、最近提交的值、最后提议序号、求助编号、可用观测和复核建议。缺测或过期时 `observation` 为 `None`，有观测也要检查 `clear`。技能可返回候选、求助、恢复、结束或本次无动作。`Choice::None` 保留原有待提交候选，若需要中止，应明确发出相应事件。

```rust
use weftlark::{Audit, Check, Event, Key, LocalSkill, Platform, Resource, Role, Write};

// Called by the trusted execution loop with the original key and local clock.
fn step_and_commit<P: Platform, A: Audit>(
    lane: &mut Resource<P, A>,
    key: Key,
    skill: &mut impl LocalSkill,
    mut read_clock: impl FnMut() -> u64,
) -> Check<Option<Write>> {
    lane.step(read_clock(), key, skill)?;
    let Some(seq) = lane.pending().map(|p| p.seq) else {
        return Ok(None);
    };
    lane.receive(read_clock(), Role::Writer, key, &Event::Commit(seq))
}
```

此例假设同一受信事件循环持有最终写入权限，并决定提交当前候选。若候选与提交分开调度，在提交端重新读取时间并沿用原任务键和序号。重新观测、撤销、否决或换代均可能使旧候选失效。执行端在提交前再次检查整个动作周期能否放入有效窗口。

**技能存放在提供方。** [Program](../examples/rust/core/skills.rs) 持有本地程序表。高层可以设计、演示或训练候选版本，由应用评估后部署给局部提供方。更换建议方无需重新下发每一拍。用[学习历史](https://github.com/genglyu/weftlark-python/blob/main/weftlark/learning.py)的 `History.propose` 保存候选、`review` 保存复测、`packet` 和 `append` 请求采纳或回退。`append` 调用离线 Rust 检查器，根据预期的上一条选择原子追加记录。一个目录记录一个适用范围。`export_git` 可导出新的本地裸库，`selected` 保存选择历史，`reviews/*` 保留候选与复测。原始证据和模型仍需单独保存。选择方、独立评价和可恢复性由应用保证。

装载方可以调用 `History.resolve(选择摘要, evidence=本次证据, assess=领域判定函数)`。判定函数接收历史范围及证据的原始字节，返回 `pass / fail / unknown`。只有仍是当前选择且适用时才返回待装载的版本号。证据缺失、核对期间发生回退、文件缺失等情况都不能启用默认版本。另为本次运行准备绑定并独立检查。

### 复核新行为并把反例送回作者

使用可选的 [Comparison 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/comparison-v1.md) 时，沿用 Learning 1 的单构件候选、试验和选择记录。宿主先固定本次承诺、评价契约与比较计划。把新版本必须满足的条件写作 `must`，已经能做到且明确要保留的写作 `keep`，指定从失败转为成功的写作 `gain`。需要稳定表现的条件仍用 `must`，因为 `keep` 允许两次都失败。来源端特有的任务不自动加入 `keep`。已知案例放入 `regression`，另外声明 `holdout`。每个条件独立比较，不靠总分决定。

[Rust 离线入口](../crates/wire/src/comparison.rs)使用 `weftlark_wire::parse::parse` 严格读入完整材料，再调用 `comparison::check(&input, expected_plan)`。`Review.decision` 是选择检查结果，`Review.groups` 给出各项退步和缺证。结构或引用不成立时没有组结果。`expected_plan` 来自受信配置，不能从收到的候选提取。检查在控制周期之外运行，不改变 `no_std` 内核。

本地归档可从新范围的首条选择开始用 `weftlark.learning.ComparedHistory(archive, checker, plan_for=lookup, **scope)`。`checker` 指向 `weftlark-learn`。`lookup(parent)` 根据本范围受信的父选择返回独立固定的计划摘要。把 `canonical(plan)` 交给 `propose`，把 `canonical(report)` 交给 `review`。评价契约和全部原件需另存入 `Archive`。构造 `packet` 后分两步处理。

1. `feedback(packet)` 只返回 `error` 和 `groups`。取得分组结论时会回读评价契约和双方复测证据。它不检查完整发布材料，也不会追加选择。验收方决定哪些信息可以提供给作者。看到并用于调整的留出案例须在下一轮按已知案例处理，新旧两侧都要重跑。宿主维护真实来源关系和披露历史。
2. 选择方独立决定是否调用 `append(packet)`。该入口重做比较，回读方法、练习证据、基线和候选的清单与构件，并在追加前再查计划摘要。若复测后基线原件丢失，仍能查看反馈，但不能换版。宿主负责持续保存原件、串行处理策略授权变更与发布。普通 `History` 不能绕过已标记的历史直接追加或装载。原有历史不会自动迁入。工业与机群的独立审批仍须另外完成。

原始证据对应的物理含义、时间窗和独立性仍由受信接收方核对。组摘要标识条件。宿主需按评价契约解析这些条件，检查来源是否重复以及案例是否已经披露。

可以从[本地归档用例](https://github.com/genglyu/weftlark-python/blob/main/tests/native/comparison.py)查看排序服务的旧能力保护、证据失效和回退。从框架根目录核对两种实现时运行以下命令。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-wire --bin weftlark-learn
python3 -B protocol/checks/test_comparison.py -- target/release/weftlark-learn
```

### 多个方案中，什么时候需要再看一眼

[自我模型接入例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/self-model.md)对应 [`weftlark::self_model::assess`](../src/self_model.rs)。宿主先固定本次问题及有序的情形、方案和视角，把每个方案按同一判据评为 `Grade`。按每种情形列出可能收到的报告编号，包括误差引起的重叠。接口接受数组、借用切片或向量，核心不分配内存。重复枚举报告和相容行的开销随表增长，应在规划阶段测量，不能假定适合每个伺服周期。

1. 先用 `assess(complete, &rows, &views, None)`。检查 `decision`，只有 `Common(i)` 才指向一个共同方案。`Excluded` 只对当前完整清单成立。没算完的格填 `Unknown`，未列完方案则用 `complete = false`。
2. 对 `Unknown`，先看 `unproved` 和 `unexplored`。前者统计没有已证方案、仍有格待核的情形，后者统计已列方案全被排除但清单未穷尽的情形。若两项之和等于 `remaining`，完美定位也不能单独给出答案。此时即使有缩小范围的 `suggestion`，也应考虑先补算或换方案。两个计数是便于分派求助的本地诊断，可从表和实收编号复算。
3. 真实取证前，宿主按[取证流程](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/discrimination.md)检查受保护路径和退路，绑定这次选择、装配、依赖、原件和时钟代次。按 `sampling::Window` 检查读数是否赶得上。仅对仍有效的同一道题传入 `Some(Reading { view, report })` 复判。`Conflict` 时追查原件和模型。每次只能由宿主串行消费当前问题，缺测不得填入预测值。

这个函数只比较表内条件。它无状态，不检查问题身份、认证、时间、权限、写入、执行或完成情况。宿主仍须保留所有未解释的异常和独立否决。可对照[五项核心测试](../tests/self_model.rs)和[同一画面切换任务精度](https://github.com/genglyu/weftlark/blob/main/reports/validation/self-model/REVIEW.md)。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example self_model
python3 -B protocol/checks/test_self_model.py -- target/release/examples/self_model
```

### 腕部相机如何切换夹爪参数

按[构型与分支示例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/branches.md)，先在运行周期之外取得本机已核准的选择及其实际内容。相同程序可用于多套参数。选定后才关联本次安装与采集。以下两个阶段可以分别使用。

1. [`weftlark_wire::collective::sharing::load_body`](../crates/wire/src/collective/sharing.rs) 接收本机 Collective 1 的 `origin` 形状记录、独立取得的选择摘要以及技能族、投影程序、本机参数三份原件。核对 `selection / release / unit / context` 与内容摘要，生成 `Variant`。如果传入的是索引，装载方还要核对各个文件。槽名见协议示例。只需固定控制的宿主可自行准备同等核实的表。
2. [`weftlark::visibility::body`](../src/visibility/body.rs) 不依赖分配器。用 `select(approved, family, context)` 按当前构型取得唯一分支。以 `Guard::new(selected, installed, since_ns)` 对照实际装配。宿主保证每次拆装使用新身份并连续监视变化。`tick(now, None)` 表示中途失去连续性，原实例随即失效。不能靠下一帧重用旧身份恢复。

`review` 按输入的采集、状态覆盖、计算就绪和截止时刻生成 `View`。`Footprint::span` 对单行单段做区间判断。调用方负责镜头模型、坐标转换、多指分段、深度配准、运动和遮挡的保守界。`View::classify` 只比较提供的范围，无法从摘要证明投影确实来自这次装配。`Projected` 为单目预测，`Consistent` 为深度相容。两者都不能认定像素只属于自身。保留原始采集和状态证据。缓存结果实际使用时要重新 `recheck`，不会延长截止。

见[本机分支装载](../crates/wire/tests/body_variant.rs)和[曝光、换装与近处物体](../tests/body_view.rs)。这两项检查均不需要相机驱动。

### 达标后如何停止搜索

[覆盖算例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/coverage.md)分两个接口。先用 [`weftlark::coverage::Menu`](../src/coverage.rs) 选择本次可提议的方案。宿主在调用前固定同一时刻的任务、列顺序、版本和各项检查依据。每行是一项必要条件，列是不同的方案。`None` 掩码表示考虑全部方案。没有合格列时 `choice()` 返回 `None`，宿主仍需检查缺证和否决原因，决定求助或保护。

```rust
use weftlark::{coverage::Menu, Grade::{Pass, Unknown}};

let checks = [[Pass, Pass, Pass], [Unknown, Pass, Pass]];
let candidates = Menu::new(&checks, Some(2), None).unwrap();
assert_eq!(candidates.choice(), Some(2));
let reduced = Menu::new(&checks, Some(2), Some(&[true, true, false])).unwrap();
assert_eq!(reduced.choice(), Some(1));
```

选择只读事前检查，不分配内存。`current` 指本次优先考虑的方案，重新检查通过才可沿用。这一步不承担设备组合消歧或动作交接。核对输入形状后，选择的最坏工作量与检查项数乘以方案数成正比。

另用 [`weftlark_wire::collective::coverage::review`](../crates/wire/src/collective/coverage.rs) 比较保留子集前后的逐案结果。JSON 输入先用 `weftlark_wire::parse::parse` 拒绝重复键。先传 `rows=[]` 预览，再给出同一组的配对表，选择不应受事后结果影响。若缩减改变了时延、依赖或可见信息，需要重新评测，不能沿用旧表。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example branch_selection
python3 -B protocol/checks/test_coverage.py --emit | target/release/examples/branch_selection --coverage
python3 -B protocol/checks/test_coverage.py -- target/release/examples/branch_selection --coverage
```

### 求助后如何复核进步

[练习反馈算例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/achievement.md)使用每项检查的当前结果和历史记录。宿主先固定主体、任务、构型和检查项顺序，给每一项分配一个 [`Milestone`](../src/achievement.rs)。调用 `review` 时传入候选的逐项结果、另一组独立检查的结论和实际保留决定。一次调用只遍历固定项一次，核心不分配内存。

```rust
use weftlark::{achievement::{Milestone, review}, Grade::{Fail, Pass}};

let mut state = [Fail, Pass].map(Milestone::new);
let gained = review(&mut state, &[Pass, Pass], Pass, true).unwrap();
assert_eq!(gained.credit, 1);
let rollback = review(&mut state, &[Fail, Pass], Pass, true).unwrap();
assert_eq!((rollback.lost, rollback.credit), (1, 0));
let back = review(&mut state, &[Pass, Pass], Pass, true).unwrap();
assert_eq!((back.restored, back.credit), (1, 0));
```

`None` 表示检查项为空或维度不符，状态保持原样。观察到的保留决定即便违反原要求也须如实输入。拒收的候选仍会返回逐类计数，不能把拒收次数当作已退步的次数。重启后从初始版顺序重放完整历史，只用最后一版重建会丢掉曾经达标的记录。宿主还要核实列的含义、版本和原始证据，按轮去重。请勿用反馈直接切换运行版。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example branch_selection
python3 -B protocol/checks/test_achievement.py --emit | target/release/examples/branch_selection --achievement
python3 -B protocol/checks/test_achievement.py -- target/release/examples/branch_selection --achievement
```

[试验接入](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/achievement/replay.py)把每个工位的固定题、另抽题及当轮选择投影到[离线对读入口](../crates/wire/src/collective/achievement.rs)。实际求助、参数、独立执行与协作结果由[另一个检查程序](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/achievement/audit.py)核对。

### 为下一轮练习保留候选

[`weftlark_wire::collective::branches`](../crates/wire/src/collective/branches.rs) 在控制循环外处理练习结果。按严格 JSON 入口解析后调用 `review` 复算一批，或用 `review_series` 核对从第一轮开始的整条练习记录。后者会检查任务、构型和前代资格，拒绝重用旧结果。每轮候选两两比较，时间开销按候选数平方乘以指标数增长。宿主控制批次和计算预算，另查数据来源、同等试验机会和未上报的失败。

选择结果只有继续练习、被其他分支超过、约束未满足或证据不足四种。使用外部生成器时，将保留项的制品按获准范围交给作者，另存本轮试验记录。下一轮 `parents` 引用实际采用的父候选。最终候选仍走本机学习复核。示例不会自行生成代码、训练模型或改变现场选择。

```sh
cargo test --locked --release -p weftlark --test body_view
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test body_variant
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example branch_selection
python3 -B protocol/checks/test_branches.py --emit | target/release/examples/branch_selection
python3 -B protocol/checks/test_branches.py -- target/release/examples/branch_selection
```

### 怎样区分从未共享和换装后停止共享

[练习交换例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/exchange.md)允许从某一代的共同起点分出多组，指定每轮哪些主体收到哪些成果。将计划摘要从评价方独立传给 [`collective::exchange::review`](../crates/wire/src/collective/exchange.rs)。`branch_selection --exchange PLAN_DIGEST` 按行读取同一计划下的完整记录，核对实际输入、各自继承的前驱状态、每一封来信以及计量。末轮组的开销包含前驱组已经花过的部分。`last_delivery` 保留每台机器最后一次收到消息的代次，之后断开不清零。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example branch_selection
python3 -B protocol/checks/test_exchange.py -- target/release/examples/branch_selection
```

接入时先记录实际读取，再用计划核对。不能用计划生成一份假定已经交付的清单。宿主另验输入原件、计算隔离和候选的实际使用。[腕部相机实验](https://github.com/genglyu/weftlark/blob/main/reports/validation/wrist-branches/README.md)从各步原件投影出练习记录，另用候选来源和独立留出结果核对采用及收益。该检查不要求控制核心安装学习模块。

### 机群怎样找到能复用的经验

先问本次需要什么。请求现场读数走[同伴观测](peer.zh-CN.md)，请别的成员代做走[任务组合](mission.zh-CN.md)。希望成员在下次独立完成时，可以检索[共享条目](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/sharing.md)。若目标是把生成新技能的工具交给接收方练习，还可走[工作区交付](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md)。

在控制循环之外使用 [`weftlark_wire::collective::sharing::Catalog`](../crates/wire/src/collective/sharing.rs)。它借用一份当前快照，在本地按槽名索引各来源，不依赖 ROS 2、中心服务或共享文件系统。

1. 用 `Catalog::new(&context, &base_unit, part)` 固定接收方、现有单元和一个构件。宿主独立取得当前来源清单、认可的摘要及允许读取的范围。按 [Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) 核实真实版本和记录。目录只做静态契约检查，不能核实实际安装。
2. 通过 `weftlark_wire::parse::parse` 严格解析各份 `origin`，逐份调用 `offer(&origin, expected)`。不得从收到的原件自行生成认可摘要。保留每份拒绝，处理完本次完整快照再查询。`conflicting_origin` 会搁置同一主体同一范围的所有槽，补送旧副本不能解除。来源、许可或本机选择改变时重建快照。
3. `lookup("gate")` 返回同一世界、同一任务接口下可供评估的来源。按主体和范围排序，次序不表示优劣。`same_structure()` 仅比较结构。`Route::Transfer` 表示原有共享项都能保留。`Route::Merge` 提醒直接替换会丢失或覆盖本地条目。两者都未裁决，均须另核映射、内容、依赖和复测。
4. 调用 `offer.fetch(read)`，由应用按内容摘要从缓存或获准的数据源返回原始字节。先限制读取量和等待时间。每个不同摘要只读一次，核对成功后得到整个共享表的内容，按摘要索引。再次按 `offer.origin()["unit"]["portable"]` 取各槽对应内容，如有嵌套索引还须展开核实。控制器不会自动装载或执行收来的内容。

[运行示例](../examples/rust/wire/share_catalog.rs)中甲发布相对工位偏移和遮挡复查规则。乙已缓存复查规则，两条路径交付同一原件，只需取回一件。换成乙还会泊车的起点时，甲的表缺少泊车条目，建议从直接迁移改为合并。两个起点都只做离线检索。

```sh
cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example share_catalog
cargo test --manifest-path crates/Cargo.toml --locked -p weftlark-wire --test sharing
```

### 内置 Robo Harness 怎样接收调参建议

[`weftlark_wire::harness`](../crates/wire/src/harness.rs) 是非实时的接收方接口。它与任何编码智能体、传输和仿真环境解耦。参见[后端选择和实时边界](robo-harness.zh-CN.md)。

1. 宿主用已核对的 `offer.id()`、接收方最新选择、上下文、工单代次和独立证据按[适用性接入例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/adaptation.md)建立复核记录。先按受信契约检查规则完整、量纲一致、证据有效及联合约束。使用严格解析器后调用 `Assessment::check(&record, offer.id())`。不允许由作者填写当前快照。
2. `conditions()`、`rehearsal()`、`trial()` 保留分项判断。`next()` 给出下一步工作。只有 `Fit` 和 `Review` 能通过此入口创建作者任务。前者也可以由固定算法完成。`Compare` 仍须独立复测。
3. 根据预算与授权向 `open(Task { ... })` 提供未使用过的编号、宿主时间窗口、构件与作品格式、说明和实际公开输入索引摘要。保存 `Job`，向独立工作区交付 `brief()` 的精确 UTF-8 字节、`offer()` 和授权输入。编号由宿主持久分配。同一任务不得重开。将工作区中的作品打包成 [Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) 提案与实际字节，受信侧先限流、限大小，再交给 `Job::inspect`。
4. 哈希和解析完成后才读当前时钟和有效快照。在本地同一仲裁处串行处理取消和 `Checked::finish`。失效传 `None`，即便其他条件已恢复。撤销或无答复也可丢弃句柄。返回的只有待复测的作品摘要，原件由宿主留存。跨重启需保留已撤销与已消费记录。新参数生效另走学习选择和设备侧检查。

[调参示例](../examples/rust/wire/robo_harness.rs)使用存档答复。`cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example robo_harness` 会分别列出新旧工况的通过数。示例不启动模型或设备。

### 让接收机自行确定参数

当 `Assessment::next()` 给出 `Fit`，可以使用 [Identification 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/identification-v1.md) 和 [Rust 接收端](../crates/wire/src/identification.rs)。固定算法和编码智能体提出的方法走同一条路径。此接口只处理离线复核，不调用模型、驱动、仿真器或作者代码。

1. **立项。** 宿主核对共享结构、可调项、单位和范围、原件、独立判据、现场条件及预算，给本次尝试分配一次性编号。使用 `weftlark_wire::parse::parse` 严格解析外部字节。`Study::open(plan, approved, &assessment, now)` 要求 `approved` 来自接收方的独立选择，且快照与计划吻合。请勿直接把来件自身摘要当作批准。
2. **辨识。** 领域适配器按实际输入和观测评估可辨识性、精度、联合约束和残差，保留原始证据。`study.freeze(fit)` 消费本次尝试，成功时返回只读的 `Frozen`。按 `frozen.values()` 生成预测，先将预测与 `frozen.id()` 绑定归档，再开放新见证。`Observe` 要求补足证据，`Review` 要求复核模型。两者都不能部分交付已有参数。
3. **交付。** 在接收端串行处理消费、撤销和最新证据。`frozen.finish(Some((&current_assessment, current_plan_id)), now, checks)` 消费冻结对象，再次核实快照和时刻。失去授权、时钟连续性或可靠状态时传 `None`。宿主另行处理重启、撤销后恢复和重复立项。`Decision::Compare(id)` 只给出可复测的候选索引。下一步对照旧技能和未练过的场景，持久改变另走选版。所有物理探测和正式执行沿用独立许可。

[滑台适配器](../examples/rust/wire/identify_slide.rs)演示怎样用成对探测分别限制增益、耦合与偏置，在 Rust 端重算预测和见证。对已经产生的历史用 `weftlark-identify` 按行回读，标准输出每行一份 `{next,reason,candidate}`。回读器无法证明采集时序，`Study` 也无法判断两个文件是否引用同一次底层采集。宿主仍须查验原件和保管记录。见[五份最小样例与全批复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/identification/README.md)。

### 跨机体学习与工业审核

[CollectiveHistory](https://github.com/genglyu/weftlark-python/blob/main/weftlark/collective.py) 为每个主体和适用范围保留独立选择史。设定固定的学习构件 `part`，由受信的 `snapshot()` 提供当前接口、构型、适配、标定和成员。保存相应内容后再初始化基线。每个成员由其历史的 `member(role)` 提供当前选择和上下文，需按角色排序。应用在读取前排除递归环和资源别名。

1. 以 `share()` 产生允许共享的条目，接收端用 `Contribution.stage` 检查独立取得的来源摘要并记录映射。发送和接收均拒绝把本机拟合、适配或标定摘要直接放进共享表。发布者另查条目语义与嵌套内容。接收端先核对每一槽的字节，再把不同内容各存一份。存储中断仍可能留下部分缓存，只有完整记录才能进入后续复核。
2. 单纯转移不得覆盖本地条目。分支发生分歧时，从完整的可信历史用 `common_base` 找共同基础，再用 `merge` 比较共享表。捕获 `Conflict` 后查阅 `choices`，按槽显式指定分支选择摘要。无法确认基础就停止此次合并。
3. 在目标上形成 `package`、`method` 和每次试验的 `receipt`。独立比较新旧版本，群体每次还要记录单独的共同结果。授权方提供可信 `origins` 和 `ancestor`。采纳时由 [Rust 检查器](../crates/wire/src/collective.rs)检查 [Collective 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md) 和 Learning 1。初始与回退沿用 Learning 1。
4. [IndustrialHistory](https://github.com/genglyu/weftlark-python/blob/main/weftlark/industrial.py) 固定 `skill` 的行为树和审核规则，只接受单一 `planner` 的候选。先用 `request(packet, **pins)` 归档拟议选择并取得请求摘要。独立审核方按[工业应用约束](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md)留存报告、决定和当前有效状态。`lookup(request)` 从受信来源返回决定摘要，缺批或撤回返回 `None`。经批准才可 `append(packet, **pins)`。历史记录由 `audit(selection)` 查看，不能充当现行批准。
5. 重新装载时先 `resolve` 再 `inspect(选择摘要, 绑定摘要, 实际构件)`。本实现要求 `configure.resource` 等于主体、`configure.context` 等于上下文摘要。新运行仍需新委托。选择、原始证据、参考实现的 `choices` 目录及独立审批账本均须妥善保存。单机硬链接用于有条件地追加，无法代替跨机一致性或人员身份核验。

[可运行示例](https://github.com/genglyu/weftlark/blob/main/reports/validation/collective/README.md)使用模拟审批。多主体 `collective.export_git` 只在新目录生成本地裸库，`selected/<scope>` 保留各自主线，`reviews/<review>` 保留复测。该导出不参与执行。

### 多个技能同时求助

`registry.select::<1>(now)` 推进资源时钟，返回至多一个待答复快照。`select::<2>` 可取两个，默认截止早的优先，同期限按注册顺序。可用 `DynamicRegistry` 在装载时增加任意数量的资源。两种注册表都支持 `select_into(now, &mut slots, earliest_deadline)`，每拍按提供的槽位数量进行仲裁。槽位数为零也会推进超时检查。`select_by` 支持基于风险或经验的有界严格排序。仲裁不占用执行权。异步求解器按 `(resource, task, generation, request)` 去重，自行限制在途请求。答复仍要经本地新观测和 `Resume` 复核。

[实时验证](https://github.com/genglyu/weftlark/blob/main/reports/validation/rust/README.md)区分纯控制开销、操作系统唤醒、模拟写入和设备时限。不要让高耗时模型阻塞控制循环。

## 用 clang-repl 试验

C++ 对照实现保留 [clang-repl 与 FTLC 用法](https://github.com/genglyu/weftlark-cpp/blob/main/docs/cpp.zh-CN.md#用-clang-repl-试验)。Rust 的快速反馈可用 `cargo check --locked --all-targets --message-format=json` 和 `cargo test --locked --test execution`。两者都不访问实体设备。

## 自行实现协议

[协议参考文献与设计对照](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md)按具体决策列出相关协议、研究和框架。接入现有系统时，可先查[谁能写入](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md#c3)，再查[哪些证据能支持结束任务](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md#c4)。例如，任务系统已经返回取消成功，执行端仍需要核实未生效的候选已失效，设备是否退出也要有独立证据。

[字段表](https://github.com/genglyu/weftlark-protocol/blob/main/base/wire.json)和[行为规则](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md)独立于实现语言。可先运行 `python3 -B protocol/conformance.py --case C2-01 --emit` 取得输入，用 `--expect` 取得预期结果。让自己的适配器逐行返回决定，最后运行 `python3 -B protocol/conformance.py -- ./my-adapter`。协议只规定可核实的外部行为，允许第三方保留自己的框架、状态机和模型。

正常同步使用 `git submodule update --init --recursive`。要升级协议，先在协议仓提交、验证、推送并回读，再在框架仓更新 `protocol` 的引用，重跑完整测试后提交。不要让构建时自动跟随上游分支。
