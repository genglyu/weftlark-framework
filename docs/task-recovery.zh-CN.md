# 失手后，从现在的现场继续

[Recovery 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/recovery-v1.md) · [Rust 核心](../src/recovery.rs) · [跨实现回放](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_recovery.py) · [搬运盲测](https://github.com/genglyu/weftlark/blob/main/reports/validation/task-recovery/README.md)

**一次动作失败后，先问原目标是否仍能实现。** 假设工单要求把指定零件完好交付。夹爪在途中失去接触，已经走过的路和物体的新位置都属于当前现场。原先“正在持有零件”的判断失效。此前已核实的工单身份仍可用来找目标，却不能证明地上的零件就是它。若工单还要求全程不落地，确认掉落时原工单已失败。之后捡回有价值，可以另立善后任务。

## 哪些决定可以复用

| 职责 | 可长期留下的内容 | 每次仍要核实 |
| --- | --- | --- |
| 局部动作 | 对准、限力夹持、试抬、稳定搬运、放置的控制器和观察方法 | 本机标定、负载、触觉、许可、反馈与退出 |
| 补救流程 | 判断何时换视角、如何排除几种解释、如何从新位置组合动作、何时停止 | 这一件物体、落点、路径、状态、时限和可接受的后果 |
| 新规划 | 如何提出替代抓法、申请支撑、借用观察者和评估风险 | 能否在原目标和预算内完成，接收端是否认可新方案 |
| 独立验收 | 对象、全程条件、交付和清场的测量方法 | 实际执行、持续证据、原件归属与每一处未退出的责任 |

一段流程可能经常成功，因而可以免去每次向大模型求解的代价。它仍负责**选择做什么、先看什么、接下来调用谁**。只有在给定动作契约内反复练成的局部反馈，才按该执行者的肌肉记忆管理。允许一台机器只共享询问办法，另一台复用整个流程，同时各自保留自己的夹持控制器和参数。记录 `origin=procedure` 说明这次采用了已有流程，不能推断它已经通过任意机体的审核。

## 把一次跌落交给任务层

1. **先止住依赖错误前提的动作。** 丢失持物证据后，不再沿原路继续搬运。原局部监督负责按已批准的保护方式处置。物体是否仍在指间、还有哪些在途效果，要靠独立证据确认。保护无需等待规划者。
2. **核对尝试。** `assess` 分别记录实际执行、局部效果、当前原目标、全程条件和退出。若只看到指令回执，实际执行未知。若看不到物体，也不能直接认定掉在某处。没有可复用资源的退出证据时保留占用，允许继续只读调查。
3. **根据当前现场区分几种可能。** 未夹起时先核接触中心、有无受力。已抬起而后失持，检查力、载荷、相对运动和工件状态。单次掉落通常无法区分摩擦、接触刚度与运动负荷。可以要求换视角、补测或提出对多个解释都适用的方案。不能证明适用时交回上层，也可以结束本次任务。
4. **选择一次新尝试。** `select` 绑定最新复核、补救方法版本、具体方案、可选的原因证据和新采样。接收端独立重查身份、入口、覆盖和审批。全程时限内须留够失败处置与退出时间。一次拒绝后要重新采样。只有 `prepare / selected` 消耗下一次尝试名额，不能跨任务沿用。
5. **重新委托并验收。** 新尝试仍走 [能力匹配](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md)、[使用前检查和持续监督](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md)。逐项检查执行、夹持、抬起、搬运和释放。独立确认原对象已在目标位、状态合格，且全程约束未被破坏。末端已达标仍可有未退出占用。旧尝试迟到的全程违规可以推翻验收。

这个分工也适用于其他任务。例如检验工位读取失败，可保留独立确认且未改变的批次绑定，重新选择观察角度。若工件已离开保管范围，必须重新核对身份。若错过了工单指定的唯一观察时段，事后补拍无法补回该项证据。

## 接入 Rust 框架

`weftlark::recovery::Task` 在 `no_std` 下只保存当前绑定、最近复核和累计结论。每份任务原件只建一个串行仲裁点。按 [Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) 生成契约摘要与整份提案摘要，`Selection::current` 来自接收端独立复核。作者给出的摘要不能代替复核。`Task::apply` 的第三个参数由宿主实现，原子登记本任务全部尝试使用过的证明和现场原件，重复、同源改包、容量不足均返回 `false`。数据结构和存储介质由宿主选择。

- 将证据登记、状态推进、资源账本、撤销和唯一消费统一串行并持久化。`Invalid` 表示停止该历史的处理，隔离异常记录，保留既有责任。恢复时核对可信完整前缀，重放不重复派发。
- 只有本次新事件返回的 `Decision::Selected` 可以请求新委托。`Task::status(now_ns)` 只复核状态，不重复发起。宿主以可信的单调时钟独立监督到期、失联和时钟换代。`Task` 不运行计时器，不保存外部原件，不接管执行器。
- 改变目标、许可或资源后，原先选出的方案可能失效。执行端重新核对 [Transition](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) 和 [Use](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) 条件。已有局部委托内的保护动作照原约定执行。任务层下一次选择不能撤销在途效果。
- 更换补救流程的版本走[学习及采纳](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md)。分别复测旧场景、变化场景、应停止的场景，逐项比较挽回和退步。既往的成功不得冲销违规。工业场景仍需[独立审批](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md)。

从框架根目录读取共同案例。第一条命令编译离线 JSON Lines 读端，最后一条让 Rust 与独立 Python 实现对读全部样例。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-recovery
python3 -IB -c 'import json
for c in json.load(open("protocol/profiles/execution/recovery-v1-cases.json"))["cases"]:
    if c["name"] in ("selection_procedure_unknown_cause", "new_attempt_assessed", "old_violation_still_latches"):
        print(json.dumps(c["packet"]))' | target/release/weftlark-recovery
python3 -B protocol/checks/test_recovery.py -- target/release/weftlark-recovery
```

三个独立样例依次给出 `prepare / selected`、`done / verified`、`stop / violation`。第一个样例保留未知原因，同时给出对所有剩余解释均适用的接收端结论。第二个样例另有新尝试的独立验收。第三个样例收到旧尝试的违规证据。实际宿主须打开原件逐项核对，回放器只检验所交记录的结构和时序。

## 接收端怎样检查作者的提案

在[可运行的搬运示例](../examples/rust/wire/recover_pick.rs)中，[宿主](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/task-recovery/gated.py)把五次新观察、原委托约束和本机模拟许可送给 Rust。Rust 端只接受核对过的流程版本，按观测独立算出应有的接触点、夹力与速度。模拟器在首次重新接近前询问接收端，此后每个动作仍要对照选定的参数。流程继续负责选择何时观察与停止。接收端另查覆盖范围和剩余预算，不能让流程自己填写许可。参见[复现方法](https://github.com/genglyu/weftlark/blob/main/reports/validation/task-recovery/reproduce.md)。

示例中的对象只有一个，接触和位置观测有事前约定的精度，移动前能逐步串行核实。仅这个台架使用固定的五项检查、计时和载荷公式。其他实现可用自己的领域验证器和成本上界。

## 在什么时刻再看，才能改变决定

先问接收端，当前方案究竟缺哪一项事实。要定位地上的零件，补一张清晰的照片可能就够了。要判断运输中承载能力随行程怎样变化，留在同一位置反复读数很难补齐历史。可以在首次搬运前保留一份表面和位置记录。掉落后重新核实身份，再把两组读数与物件实际走过的路配对。换了表面、工具、物件或过程规律时先重审可比性。

[证据选择示例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/recovery-evidence.md)给出一个可替换的模型。某个量随累计行程按未知的恒定速率下降，直至到达下限。宿主负责证明这个模型可用。Rust [`recovery::evidence`](../src/recovery/evidence.rs) 只计算这个条件的范围，使用整数区间和向外舍入，无需分配内存。

| 要问的问题 | 接口与读法 |
| --- | --- |
| 当前方案能否走完 | `forecast` 求全程最低值的上下界，`Band::grade` 按必要门槛返回通过、失败或未知。输入矛盾时先查证原件和假设 |
| 同地提高精度是否值得 | `best_local_lower` 假设精确测到了最有利的当前值。若仍达不到门槛，同地测同一个量不能证明原方案可用。若能达到，仍要真正测量 |
| 现有证据覆盖多长 | `covered_prefix` 求满足这一项约束的最长整数距离。`None` 连起点也不能保证，`Some(0)` 只覆盖起点。分段提案须另查观测、制动、支撑、退出和费用 |

例如物件距目标还剩 44 mm。用百万分之一为单位，当前读数 `[580000,670000]`，承载门槛为 310523，衰减上限为每毫米 30000，下限为 10000。单看当前，这个条件只覆盖 8 mm。若在 36 mm 前也记录了相同区间，并且整段过程可比，最坏终点升至 470000，能覆盖 44 mm。8 mm 不能作为移动指令，470000 也不能证明物件已交付。

[接收端程序](../examples/rust/wire/recover_evidence.rs)固定一版流程，从宿主提取的观测独立计算方案和要求。`model=false` 或证据冲突时返回未知，输入格式不合法时返回 `null`。模型及原件要由宿主核实，不能接受提案者自己声称的 `model=true`。[配对复测](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-evidence/README.md)保留了未来突变、缺少历史和错失的旧成功。框架不自动采用这个模型。

在后续的[自主设计试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-discovery/README.md)中，作者把部分未解决的问题编成上报分支。比较流程时要另问，报告是在失手前还是事后，报告时是否还持有物件，有没有得到可用答复。只给上报总数会把提前避免危险和已经掉落后的求助混在一起。

## 一次额外观察能解决什么

在[配对试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-pairs/README.md)里，两个物件在搬运前给出了完全相同的公开记录。如果一个程序在两边都决定停止，它可以减少掉落，却仍不知道哪个物件可以交付。若程序得到了不同读数，在一边继续而在另一边停止，仍要看第二件物品停在哪里、谁继续承重，以及还有没有可用的交接方案。

接收端可在[同一个问题](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/discrimination.md)下区分三个步骤。

1. 在推演中，给每种尚有依据的情形列出预期测量范围和对同一项必要条件的判断。用 `sampling::discrimination::preview` 比较哪些观测可能区分相反判断。即使某一维不能区分，也可以提出更多通道或换问题。模型不完整时仅用于调查。
2. 在真实取证之前，用 `Question::open` 固定问题。若没有到读数可用时的保护或失败处置，不能安排需要该动作的取证。可尝试改用较早的原件、独立支撑或他处的观察。审查本身没有签发动作。
3. 获得新证据后，用 `Question::finish` 复核仍有效的绑定、先后关系和测量条件。先用 `Window::assess` 等待采样就绪，最后一次复核会消费该对象。只有相容解释都认可的条件才可送给后续审查。无相容解释时优先核查预测和原件。持物责任、实际退出、整条路径和目标验收由其他独立证据决定。

例如程序移出 1 mm 后发现滑移，想退回原处松夹。`Checks::fallback` 需要原处仍能接住物件、允许松夹、退回路上也能持续承重的证据。来回各 1 mm 应按 2 mm 计算损耗。若读数没有变化，仍需检查会让余程失手的变化能否藏在仪器的舍入误差内。这两项都应在移出之前评估。实际松夹、独立接收与释放资源另行验收。

在[重新设计试移的仿真](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-revision/README.md)中，同一工单试移 2 mm 后仍有两种相容情形。新程序根据承载余量选择约 7.36 mm，读回位移，再读表面，才区分了续行和求助。这里有三件值得在流程换版时逐项复核的事。

1. **保存取证方法。** 记录选择距离的依据、允许的最大暴露、先后读取的通道和仍相容的解释。只共享一个“移 7.36 mm”的常数，会丢失它在这个工单上成立的条件。
2. **保留旧分支的适用范围。** 允许作者参考旧程序。计划在接手时按可见历史选择版本，重新核对该版本依赖的原件与许可。把局部改动、旧成功的逐件退步、选择改变带来的收益分开报告。
3. **上报时交代还在承担的责任。** 表面变化后停止可能仍在举物，退回起点放下也可能违反目标。单独核对支撑可维持多久、交接是否已发生、松夹和工位位置是否有独立见证。取证和交付要给这些检查留出预算。

可从框架根目录复核[纯计算](../examples/rust/wire/discriminate.rs)与[接收时序](../tests/discrimination.rs)。预测比较在规划阶段的最坏计算量与行数的平方乘通道数成正比。面对已取得的一份读数，运行端计算量与行数乘通道数成正比。两步均不在核心分配内存。宿主另行限制容量和耗时。

## 怎样按现场选择补救分支

[持物求助和终检的同预算复测](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-exit/README.md)里，三个新流程都为最终验收留了两次读取的费用，旧成功却有退步。按前次失败发生在哪一步选择已复核的旧流程，能保留两批各 16 个旧成功。分流只看当时可得的历史，接收端仍要打开该次原件。以下做法可用于接入评审。

| 当前现场 | 选择方案前需要的事实 | 仍需独立核实 |
| --- | --- | --- |
| 物体仍在可靠支撑上 | 能否在拿起前收集所缺证据。若须带物移动，逐种检查新读数到来时还能否保持、折返或交接 | 退路耗费的时间、能量和承载余量。不能靠尚未答复的上层承担重量 |
| 已经持物，余程不可证 | 当前允许的保护、最后可干预时刻、各个接收点的支撑与许可。求助时传递物件和当前承担的责任 | 对方实际接住、本机实际松夹、现场可退出。未收到接手证据时保留占用 |
| 已经放下 | 确认新位置、松夹和物件身份。若由临时工位接收，另立后续重取条件 | 暂存、原工单交付和资源释放分别验收。目标公差不能推给起点 |

给每个分支单独核算取证和退出预算。抬起前的接触读数可以否决抬起，挪到抬起以后只来得及影响后续选择。用低速换取承载余量时，还要在实际时钟下复核预计耗时。公共验收器要打开终检原件，保留证据冲突与缺失。程序正常返回、发送求助或耗尽费用都不能代替验收。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example discriminate
python3 -IB protocol/checks/test_discrimination.py -- target/release/examples/discriminate
cargo test --locked --release -p weftlark --test discrimination
```
