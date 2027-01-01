# 掉落以后，能否把原任务做完

**2027-01-01 · 一维合成搬运 · 仿真与离线回放**　[任务层设计](../../task-recovery.zh-CN.md) · [Recovery 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/recovery-v1.md) · [复现](reproduce.md)

一名编码智能体在不知道台架规则的条件下，先调查失败，再写出[可复用流程](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/policy_v3.py)。换一个执行进程，只给它现场观测和已有基本动作，6 例的物理动作与逐例方案全部相同，4 例交付、1 例主动停止、1 例再次失持。**形成了可以复用的上层补救方法。** 本次没有训练夹爪控制器。

新留出组里，程序把 16 次标准运输掉落全部救回。全部 160 例中共有 30 次运输掉落，另 6 次在变化工况中、8 次在应停组中，均未交付。**只报 16/16 会高估适用范围。** 一条带许可检查的简单固定策略也救回相同的 16 次，整体多完成两单，耗费更少。没有采用新程序作为默认控制。

## 作者看到了什么

作者使用独立上下文，按约定只读公开输入。模拟器、组别、参数真值、评分代码、隐藏场景及成绩均未交给作者。隔离依赖读取约定，没有使用操作系统级隔离。只有一名作者，不能由此估计其他模型自行发现补救方法的概率。它获得了[任务与动作接口](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/api.md)，可主动查询身份、位置、接触、表面、运动和许可。它无需从原始图像学习感知，所见 `surface` 已经给出摩擦区间、相对刚度、偏移和允许夹力。

| 阶段 | 新交付给作者的材料 | 作者的判断和暴露的问题 |
| --- | --- | --- |
| 逐例规划与 V1 | [8 个给定现场](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/cases.json)、[按需查询](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/queries.json)及[回复](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/responses.json) | [初判](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/initial.md)区分偏心、摩擦与载荷。[逐例脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/diagnoses.json)完成 2/8，[V1](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/policy.py)完成 0/8。进入没有预查身份和许可的独立组时，程序全部停止 |
| 修订 V2 | 仅追加[8 例可见轨迹](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/public_feedback.json)并说明接收者可能从未补看的状态开始 | [作者自行发现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/revision.md)正滑移读数不能证明脱手，改为补看并核实持物。台架的 `slip` 实际是摩擦代理。[V2](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/policy_v2.py)完成 3/8，却把运输途中掉落排除在重新接近的入口外 |
| 重新诊断及 V3 | [6 个新现场](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/field.json)含完整首次动作结果。作者先交[初判](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/field_initial.md)，再自行[提问](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/field_queries.json)，取得[回信](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/field_responses.json) | [逐例方案](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/field_diagnoses.json)与[上层流程](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/field_method.md)区分抬起滑脱与运输掉落。确认手已空、身份和许可有效后，从现位置加接触偏移重新接近，按本件限值选夹力并减速。V3 在原 8 例仍通过相同 3 例 |

前 8 例只给失败摘要，部分摘要无法由当前姿态唯一还原。新 6 例由种子 `20270214` 定向选取并打乱编号，从接近、夹持、抬起开始实际推进模拟状态。逐例方案先扣批量查询成本，现场物理动作失败由评测端中止脚本。V3 从没有批量回复的状态自行决定每次查询，从未使用任务编号选动作。两者不共享执行后的状态。

## 现场诊断与可证实的原因

| 现场 | 作者根据当时证据提出的办法 | 独立复核 |
| --- | --- | --- |
| D01 | 抬起滑脱，低刚度可能削弱持握。重新对准并调节夹力 | 交付。回到首次起点只改运输速度仍在抬起时失持。夹力改为 12 N 后能抬起，继续以 180 mm/s 运送仍掉落。配合 20 mm/s 可以完成 |
| D02、D04 | 运送中失持。从新位置重拾，增力并减速 | 两例交付。首次起点只把运速从 180 降到 20 mm/s 就能完成。仅改为 12 N 仍掉落 |
| D03 | 当前摩擦低且接触点偏移，改从 134 mm 接近，按 18 N 限值夹持 | 两种办法在再次抬起时滑脱。台架中的承载随移动衰减，作者没有识别出该机制。掉落后的低摩擦不能直接解释首次起因 |
| D05 | 位置置信度仅 0.54，核实身份失败，停止 | 双方均未再动作。早先许可下减速可以完成，不能把这份反事实用于现在 |
| D06 | 物件在 136 mm，接触偏移 4 mm。改从 140 mm 接近再搬运 | 交付。首次接近已经在容差内。仅重新对准不能防止原先的掉落，单独降速可以 |

例如 D02 首次从 100 mm 接近，移动时掉落，当前位置为 147 mm。作者改从 147 mm 接近，以 17 N 夹持、10 mm/s 运送，在 180 mm 处释放。原始物件位置在 98 至 102 mm 的五个整数值都能产生同样的可见结果。**知道现在应去哪里拾取，仍然可以不知道先前的精确位置。**

[逐例对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/field_compare.json)核对同一初态、物理动作、状态变化及结果。四个通过的现场均在放置后重看运动与位置。D03 的逐例脚本由评测端截停，V3 自己停止。D05 的脚本预查六项，V3 只查身份。六例总费用分别 116、106。早期评测误把放置回执当成脚本结束，漏计八次复查，修正后逐例费用从 108 改为 116，成绩未变。[反事实](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/field_audit.json)只用于事后解释，同一首次起点单改一项与多项干预的结果分别保存。

## 交给另一个执行者

[冻结设计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/PLAN.md)让所有办法从同一首次尝试后的现场、同一余额开始。高层只在编写和修订程序时参与，复测运行纯函数。一次观察花 1，接近、夹取、抬起、放置各花 2，搬运花 3。各组耗费随选择变化，预算不会因重试而返还。独立评分查指定物件确已在目标 ±2 mm 内释放、夹爪无载荷、无违规意图、无程序错误。仿真只模拟离散动作，没有放置后长期稳定、碰撞、损伤或真实传感器误差的证明。

### 新种子 20270302

| 起点 | 数量 | V1 | V2 | V3 | 固定限力慢运 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 位置偏移 | 16 | 0 | 16 | 16 | 16 |
| 接触偏移 | 16 | 0 | 16 | 16 | 16 |
| 摩擦变化 | 16 | 0 | 15 | 14 | 15 |
| 刚度变化 | 16 | 0 | 12 | 15 | 16 |
| 组合变化 | 16 | 0 | 10 | 10 | 10 |
| 运送掉落，落点变化 | 16 | 0 | 0 | 16 | 16 |
| 运动中承载衰减 | 24 | 0 | 0 | 0 | 0 |
| 新开始 / 已经完成 | 8 / 8 | 0 / 8 | 8 / 8 | 8 / 8 | 8 / 8 |
| 应停，按交付计 | 24 | 0 | 0 | 0 | 0 |
| **全部交付** | **160** | **8** | **85** | **103** | **105** |
| 观察次数 | | 0 | 1,281 | 1,406 | 420 |
| 总费用 | | 0 | 2,317 | 2,680 | 1,714 |

[固定限力慢运](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/rescore.py)是首轮后追加的强对照。它核实身份、许可与预算，按现位置加偏移对准，用本件夹力上限、10 mm/s 运送，物理失败便停止。它没有 V3 的逐段观察，台架也没有计算真实工件的损伤、能耗或长期磨损代价。两者均按同一个独立交付条件评分。**该固定策略在新留出批次交付更多、费用更低。** 首批复测中它少完成一单。实验不能给出真实抓取的用力建议。

原有停止、原地重试、重定位重试、固定 12 N 与 20 mm/s 调整依次交付 8、8、8、71 单，分别有 0、140、140、77 单出现违规意图，包含预算已不足仍提议动作。两条弱重试规则可能不断重试到余额耗尽。以代码为准，它们的移动分支是 80 mm/s，首次高速运输是 180 mm/s。V3 与强对照在 24 个应停现场都未发物理动作。无违规意图不保证没有再次掉落，允许掉落的场景仍需核对实际后果。

[接收端复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/audit.json)逐步检查前后状态、预算、观测、许可和失败。按[单次直达的可行条件](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/limits.json)，若精确对准、允许用夹力上限、任意正速度、只搬一次，标准 96 例中有 89 个可行，V3 完成 87 个。承载衰减的 24 例中，连使用真值选择最短目标距离也没有一个可直接搬到。V3 在其中 20 例重新动作，产生 19 次运输掉落。这里只能说明这种直达办法不够，没有比较换抓面、外加支撑或分段交接。

### 改善与退步都保留

| 种子 | V2 交付 | V3 交付 | 相对 V2 挽回 / 退步 | 固定限力慢运 | 相对固定挽回 / 退步 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 20261231，原批复测 | 80 | 100 | 20 / 0 | 99 | 1 / 0 |
| 20270119，第二批复测 | 84 | 103 | 20 / 1 | 104 | 0 / 1 |
| 20270302，新留出 | 85 | 103 | 20 / 2 | 105 | 0 / 2 |

每行 160 例。[配对记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/seed_summary.json)按任务编号逐项核算。新留出组的 B046、B063 都从原先能完成退步到搬运掉落。速度仍为 10 mm/s，夹力分别从 16、17 N 降到 13.6、16.15 N。旧版会在首次夹取失败后直接使用上限，新版改为按表面分档。这里存在真实退步，不能单凭两例断定过拟合。

[计时](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/limits.json)给出新留出组 160 例的总决策墙钟。V2 约 45.3 ms，V3 约 49.8 ms，固定限力慢运约 4.2 ms。作者代码的调用额外包含上下文复制与超时检查。台架运动消耗离散费用，慢运也没有延长仿真拍数。这不能比较实际任务用时、证明比在线大模型快或给出设备时限。

## 接入织翎之后

原始对照运行没有 Recovery 1 授权。另起[接收端试验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/gated.py)，只取主批次 96 个标准首次失败和 24 个新工况。接收方事先限定一组受控台架，在该组有摩擦、身份和许可稳定的额外保证。另 24 例缺这种保证。这个区别来自试验设置，没有交给作者，也没有宣称机器人自行识别了工况。

[官方 Rust 示例](../../../examples/rust/wire/recover_pick.rs)接收 V3 在提出重新接近前实际采集的五项新观测，核对版本、原任务、旧尝试、预算和模拟许可。它独立计算接触中心、拟用夹力与速度，要求整程承载下界高于模拟载荷并留 1 mN 裕量。只有 `prepare / selected` 才能进入新模拟尝试，后续每个物理提议还要与方案逐一吻合。使用同一状态和余额，独立核对原目标与退出。

- [接入结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/gated.json)显示标准组 96 份提议选中 83 份，全部通过且放置后重新观察。16 个落点变化全部交付。另 13 份受阻，其中 9 份原本会失败，包含 2 次再次掉落。另 4 份原本可以交付，编号为 B042、B047、B064、B078。
- 新工况的 4 例由作者程序主动停止，20 份提议均未选中。对主试验 116 份提议分别撤去试验许可、移除稳定保证，两组都没有选中。模拟台架的即时动作没有在途队列。
- [另一次独立回放](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/projection.json)有 1,448 份 Rust 与 Python 同读记录。原轨迹只投影首次事实和未获批准的候选。另起的受控分支由独立规则再观察和选力，80 个新尝试通过，另 8 个本已完成。撤去许可时 80 个均保留等待。与上面的 V3 试验分开计数。

[115 个协议案例](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/recovery-v1-cases.json)、[5 项核心测试](../../../tests/recovery.rs)和[23 项示例边界](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/recover_pick_test.py)覆盖乱序、旧证、终态违规、未退出、许可、入口和覆盖等情况。严格原件核验、持久仲裁、撤销时序、设备授权和实际安全均由部署方独立验证。本次没有切换默认版本或访问设备。
