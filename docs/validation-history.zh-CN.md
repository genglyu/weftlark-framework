# 织翎历次实验与验证摘录

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

**这是截至 2027-01-01 的记录汇编。** 每段数字只覆盖当时的实现、输入及判据。历史链接可能指向仍在演进的同名文件。查当前回归、独立复核和旧版重放请先看[验证入口](validation.zh-CN.md)，查沿用的设计决定见[维护方针](decisions.zh-CN.md)。

**2027-01-01**　[框架接入](framework.zh-CN.md) · [协议与反例](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) · [12 月 29 日逐轮统计](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/2026-12-29-native.csv)

## 代码演进、扩展与最终写入

[统一技能后的选择偏好](validation/preference/README.md)用两批各 96 对相同起点的机器人分别练习放置。主批同题补测率在稳定和多变工位练习后分别为 5.79% 和 88.41%，换到对方工位练习 16 批后分别为 78.32% 和 16.41%。两批各有 96 对次序反转。继续接收完全相同的工单，同工位不同来历的配对最晚在第二段第 50 批同权。权重也能改变另一项上提任务的速度选择。仅凭放置行为无法排除对补测效果的估计改变。仅离散仿真。

[求助后的能力进步](validation/achievement/README.md)用三工位、六种选法、两批各 96 个配对世界检验练习反馈。可标定的 A、B 两工位各批合计 12,288 张无人协助新题。按进步选帮手通过 11,453 和 11,561 张，按当单交付通过 10,214 和 9,506 张，按是否收到测量通过 11,559 和 11,700 张。未验证按进步选人最优。第九轮至末版各丢失 3 和 9 张原本通过的新题。[Rust 核心](../src/achievement.rs)与[协议算例](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_achievement.py)另对读 43,826 行，覆盖回退后重得、未知和拒收。未测真实设备与自主选择求助时机。

[达标与互补方案覆盖](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/coverage.md)的 [Rust 选择器](../src/coverage.rs)与[独立 Python 算例](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_coverage.py)对读 18,657 条输入，含 12 条特例、69 条非法输入和 18,576 条双列穷举。另有[三项核心测试](../tests/coverage.rs)。[旧记录复算](validation/self-model/README.md#只保留总分更高的程序会怎样)中，324 组初始条件下固定使用按任务程序答对 1,200 次，各组统一选择一种程序的上界共 1,201 次，逐案并集有 1,211 个起点。以上均含正确排除，未测实际动作。

[自我模型与按任务选视角](validation/self-model/README.md)在 1,404 个离散几何样本上各允许补看一次。按任务选择答对 1,200 次，其中 951 次提对动作，249 次正确排除所列动作。按剩余位置数选择答对 1,185 次。深度偏高 30 mm 且未声明时，按任务组错提 43 次、错排 1 次。追加误差界后原误判改对 11 次、转为未知 33 次。[独立复核](validation/self-model/REVIEW.md)覆盖 16,848 行评分，另有 [16,128 条协议对读](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_self_model.py)和 [5 项 Rust 检查](../tests/self_model.rs)。只评估一次静态判断，未发动作。

[腕部相机换夹爪](validation/wrist-branches/README.md)由独立作者设计程序，四台逻辑机各练习 12 代，每代实评 8 个候选。主批新夹爪练 8 帧后，全程交流与独立学习分别正确 2,555、2,554 / 2,560。另设四指垫的补测，两组练 1 帧后分别为 2,210、2,176，练 8 帧后为 2,551、2,554。原夹爪末轮复测主批无新增错误，补测各组均丢一帧。两批各 5 个种子，条件不同，未证明共享能稳定加快适应。仿真只检查定位与拒答。

[练习交换](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/exchange.md)的 [Rust 检查器](../crates/wire/src/collective/exchange.rs)通过 [132 项预设输入](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_exchange.py)，两批实验各 5 份计划的投影均与独立计账一致。主批后半段停止收信的一组，按前驱核算后共收到 300 份成果，另有 102/120 次选择沿用了先前同伴的分支。收到、采用、改善及换版资格分别核实。

[构型切换与分支演进](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/branches.md)的[两项装载检查](../crates/wire/tests/body_variant.rs)使用同一份合成投影程序标识和两份本地参数，调换原件后拒绝。[8 项运行检查](../tests/body_view.rs)覆盖快拆再装、曝光、运动边界和近处物体。横坐标 9 在窄指边缘得到不确定，在宽指内部配合较近深度得到前景，无深度则只有投影提示。另以独立程序枚举 390,625 组时刻和 630 组投影区间。无默认特性的核心通过本机和 `thumbv7em-none-eabihf` 编译。没有接入相机或测量识别速度、准确率和设备时限。

[练习选择示例](../crates/wire/src/collective/branches.rs)与[独立预期](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_branches.py)的 133 个单批和 26 个多轮输入一致。软垫和硬垫夹爪共用四个候选，预设的快速分支在前者保留、后者违反约束。三轮例核对了双亲组合、单亲修改和独立提出。另用种子 2701 合成 128 批各 22 个候选，独立复算保留 742、被超过 1,562、违反约束 128、未知 384。这里验证给定记录下的筛选与谱系，不衡量进化算法是否提高真实任务表现。

[能力版本](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-set-v1.md)用[光学工作台的合成样例](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_capability_set.py)核对 51 份版本变更和 99 份当前匹配，Rust 与预期逐字段一致，其中分别有 9 和 12 份通过。拒绝例覆盖无依据的删除、来源冒充本机前驱、跨主体选择、验收变动和安装物不符。未启用版本检查的原 Capability 1 入口也保留了 85 份原判定。

[本机归档的 9 项检查](https://github.com/genglyu/weftlark-python/blob/main/tests/native/capability_set.py)使用合成排序服务，覆盖并发追加、恢复旧内容、当前版本匹配和三种源码披露范围。第二版含非文本源码时，导出失败后目标路径仍未创建，改为只导出清单和差异可以成功。独立复核另设来源两版、本机四版，导出的本机 Git 首版无父提交，后三版各有一个本机前驱。用新证据换掉根入口下的一项记忆依赖后仍可匹配，方案摘要改变。直接换掉清单指定的根记忆选择则拒绝。这里只验证离线声明和组合检查，未验证现场部署或任务质量。

[行为迭代的配对复核](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/comparison-v1.md)用控制和数据服务的合成记录核对协议。[Python 与 Rust](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_comparison.py)在 27 份计划摘要下逐字段核对 176 例，20 例通过，20 例未满足要求，43 例证据不足，6 例所报结论与复算不符，87 例因结构、引用等问题拒绝。[本地归档的 12 项检查](https://github.com/genglyu/weftlark-python/blob/main/tests/native/comparison.py)包含两轮排序规则修改。首次披露的反例可供下一轮练习，已知条件须重新取证并另设留出。反馈通过后撤销计划、遗失基线清单或独有构件均会阻止换版。这里只核对离线语义和选择历史，没有新增机器人试验或部署。

[持物求助与最终验收](validation/recovery-exit/README.md)在原预算和逐段承载检查下放开旧代码及失败记录。U 在两批各 71 项中都交付并复核了 30 项，但另两组旧成功只保留 6/16、4/16。接手时复用已核实的旧分支，两批都恢复到 16/16。原 6 次持物求助改为拿起前上报。给 60 个已交付起点加入快速变化，58 次退回松夹仍属错放，2 次仍举物求助。仅仿真，无承重交接或部署证据。

[试移后读数仍相同的补救复测](validation/recovery-revision/README.md)允许作者参考旧程序。P 按承载余量选取距离，每段后先读位置再判断余程，两批各 71 项中有据交付 35、33 件，旧 16 件均保留。若要求在首次接近前一次证明直送全程，仍为零。32 对留出只在一对中提前区分并改选，另一侧停下后仍举着物件。复用旧版已验证的分支可补回另两名作者丢失的 2、32 件。未模拟接管，未切换默认策略。

[初始观测相同、结果相反的配对盲测](validation/recovery-pairs/README.md)中，补测作者在第五轮提出带物短移后复测，第六轮据此决定续行或折返。终版在两批各 71 项中交付 71、66 件，旧 16 项两批都送达。四批 640 项中，作者第一版与终版交付同样的 400 件，83 次掉落变成原位释放。没有取得第二段的承载证明。更慢的变化会被舍入掩盖，折返本身也可能掉落。已将反例加入[取证与判别](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/discrimination.md)和 [Rust 检查](../tests/discrimination.rs)，未替换默认行为。

[不给解法提示的搬运复测](validation/recovery-discovery/README.md)中，两名作者都选择依据力限与偏心提前请求上层复核。原 71 项中，north 两批分别交付 60、62 项，全批各新增掉落 2 次。west 分别交付 51、57 项，全批新增掉落 0、1 次。另一个独立作者自行尝试分段，在最终版改用事前筛查。各版在这两批 71 项中同时送达并有事前承载证据的数量都为零。仅为合成控制试验，未部署。

[何时取样能改变补救选择](validation/recovery-evidence/README.md)沿用同一搬运流程，去掉逐案稳定性提示。两批各 144 个首次失败中，单看落点与同地重测都没有一项获选。搬运前留存表面与位置读数后，每批完成 16 项。与不加这项复核的同起点对照相比，每批少完成 71 项，全在首次搬运前就失手。恒定衰减假设仍由合成台架提供，未换版。

[掉落后重新完成原任务](validation/task-recovery/README.md)中，作者自行询问并写出调用已有动作的补救流程。新种子的 96 个标准失败起点中，第三版完成 87 个，固定限力慢运完成 89 个。第三版比第二版挽回 20 个、退步 2 个。另用 Rust 接收端在第一次重新接近前独立核实，选中 83 份并全部完成。受控台架额外保证了适用范围，未验证真机。

[辨识过拟合与局部继续执行](validation/recovery-slide/README.md)沿用上一轮平移后全部停用的 1,152 项。作者在未知变化机制时发现固定探测范围的局限。重新辨识后完成 1,067 项，另用未发任务的局部检查补回 57 项。只用旧失败记录也能保留 1,031/1,076 项未受影响的旧能力。局部判断依赖单个矩形与稳定误差约定。新版在原异常条件下丢失上一版的 32 项成功，未换版。

[从 22 次失败重新辨识](validation/revision/README.md)中，智能体自选补测并改写模型，挽回 19 项，原来成功的 410 项都保留。36 台新机在同类变化下从 1,074 提高到 1,150/1,152。将异常区域平移后，所有机器都无法辨识，原来能完成的 1,076 项均未发出。保留这项退步，未替换默认版本。

[技能参数化与本机辨识](validation/identification/README.md)用 32 条来源观测让轻量编码智能体自行设计方法。36 台常规合成滑台各做六次探测与两次见证，完成 432/432 个目标。20 台异常机均未发目标命令。另改动一个所有探测都未触及的区域，原本成功的 22 个目标失败。两种读端对 56 份历史的判断一致。

[Robo Harness 的安全围栏](harness-safety.zh-CN.md)用二维路径示例区分中途冲突、局部通过和过期缺证。[光学接球的反应时限](validation/reaction/README.md)在同一组 12 个起点上比较 19 种设置。注入计算时延从 100 ms 缩至 98 ms，原判据通过数从 0 变成 12。把合拢提前 20 ms，仍有 12 场确认接稳，通过过程余量要求的为 0 场。未测设备时限。

[接收方 Robo Harness](validation/harness/README.md)用独立 Python 与 Rust 核对 18 个适用性案例。Pi、dsh 各完成三次无模型握手。命名空间隔离后，合成小车仍能使用外部建议。另用一份轻量模型参数建议，把新工况从 0/8 改到 8/8，同时让旧工况从 8/8 降至 0/8。没有全局替换，未完成真实编码后端到设备的联合试验。

[推演方法的选择](methods.zh-CN.md)同时处理滑台间隙和串行作业时限。[离线枚举](validation/methods/README.md)在偏差声明成立的 459 组几何条件中给出 413 个正确判断、46 个未知。低报名义误差仍可能误判。63 组作业里直接求和与分级判断结果一致，前者的假定成本更低。未测物理引擎的实际速度。

[基本动作与组合规则](routines.zh-CN.md)分开核对已写、实际执行、局部结果和整单。[56 组夹取扰动](validation/routines/feedback/README.md)中，局部结束时未抬起指定目标的次数从仅看写入的 22 次降到双重确认的 4 次。剩下的错件仍需独立核实。[灵巧手归档](validation/routines/hand/README.md)另核对 30,822 拍布尔答复，并检验能估计难度的另一模型是否选得更好。见[验证入口](validation/routines/README.md)。

[帮对方重新看见](visibility.zh-CN.md)复核领单、退出和本机复采。[SLAM 隔离合成归档](validation/visibility/README.md)的原停位组用静态匹配副本后，理想到站条件下 C 复归从 1/128 增至 127/128。另加薄板时，E 的副本在 49/128 场删光薄板回波。缺少独立退出证明的 2,233 条模拟领单均留置。另查 8,625 份 Use 2，按任务起点额外否决 575 份保管条件声明过晚的记录，实际写入均未知。

[多资源共同询问](inquiry.zh-CN.md)分开核对名额成组、看到目标、唯一性和清退。[SLAM 合成归档](validation/inquiry/README.md)中，本地优先在两槽内配齐 0/1,024 问，共同次序在理想条件下配齐 1,024/1,024。另两组主机计时的读端通过 116/128 和 111/128。127 端两槽的固定与轮换次序都配齐 16,002/16,129 问，单个成员最多漏 127 次和 1 次。64 对视图无法排除遮挡后的同码料盒。归档没有下游工位清退记录。

[两车异步互助](assistance.zh-CN.md)分别复核实际读取、跨段保管、动作与退出。[SLAM 离线归档](validation/assistance/README.md)中两轮同为 113/128 次读端合格，命中场景仅 102 轮重合，仿真工单完成数为 237/256 和 231/256。归档缺实际采用证明，343 次假定采用一旦去掉证明均为未知。另加保管空档后 343 次连续性均为未知。没有用这些投影补写设备回执或通道退出。

[只读同伴观测](peer.zh-CN.md)将同一帧中的固定标记与车身标记分开解释。两种实现逐项对照 1,070 条输入。[96 对相似工位](validation/peer/README.md)来自停车合成记录。同一批 192 份输入选出 180 份，正常条件下全对，共同错误未声明时全错。申报共同安装依据或工位见证反对时均未选解。电路、时钟映射和独立性为离线假设。

[两份 365 字节转笔程序](validation/programs/README.md)有 62/176 个关节目标不同。两版分别枚举 2,304 个离散时序位置，用 Rust 与独立 Python 核对 32 条合成入口和跳变，再核对 64 个临界案例。重计已有仿真，在 1,024 对粗笔起点中新版修复 85 场，同时损失 56 场。没有恢复灵巧手试验。

[热插拔与联合工位](validation/hotplug/README.md)覆盖独立编译应用、外部进程、1,024 成员变化、首次使用和退出。两种实现通过 51 个成员案例与 74 个使用案例，复核 SLAM 归档的 6,196 条输入。76 场联合任务中有 16 场信号排空，仍没有完整退出。没有车端写入证据。

[三层共享依赖](validation/hotplug/dependencies.md)在独立五工位样例和 SLAM 的 64 工位合成归档中核对了目录状态和独立监视。公共时钟失效后，登记晚 1.5 ms 时，37 个应否决的检查中有 22 个仍能访问目录。只坏一个读端时，全场停用会多拦 36 个。均无实际写入记录。

[Use 2 一致性与宿主接入](validation/usage/README.md)分别检验观测截止、检查后的保护及写入证据。Rust 和独立 Python 均符合 116 项预期。另有 2,048 组多项故障与 8 项宿主测试。[写前重读目录](validation/hotplug/write-gap.md)在初查到假定写入间隔 1 ms、通知延迟 1.5 ms 的 64 工位对照中最多仍漏过 26 个工位。该对照使用合成时序，不含真实写入。

[C3 写入端与 C4 退出](use2.zh-CN.md)在双轴内存设备上按实际动作的起算时刻检查下一次提交、验收和交还。100 ns 派发、110 ns 写入、周期 3 ns 时，112 ns 的证明过早。另有[跨代回执](../crates/wire/tests/guarded_host/writer/late.rs)与[异常回调](../crates/wire/tests/guarded_host/writer/unwind.rs)复核。所有物理效果与回执均为合成输入。

## 外设发现、匹配与能力组合

2026-12-30 [MuJoCo 接球试验](validation/peripherals/README.md)在不改原应用的条件下更换传感器。每批 42 个场景、336 次配对，逐拍输入、写入、回执、求助、验收和离线真值与原版一致。32 场成功、2 场失败、8 场未知。27 个装机对照、16 个中断和 4 个信号干预单列。两批非计时记录一致。适用于已安装驱动和已复核工况，现场时限与通用硬件接入仍待验证。

## Codex 接入与局部技能形成

[真实调用与离线复核](validation/codex/README.md)用两个仿真台架分开检验诊断与技能制作。机械臂求助时物理时钟继续推进。1 秒期限到达后退出，60 秒期限下取得新观测后完成。Codex 根据三条阶跃轨迹写出工具，两个滑台分别选表通过 36/36 个正常条件，直接交换表通过 3/36。另一批 480 个新条件检验了少练习的代价。负载偏差达到 ±24% 时，预留余量后提前停练通过 88/160，完整练习通过 139/160。两者分别有 13 次和 1 次失败未求助。没有改动任何领域项目或接入设备。

[异常复练与选版](validation/codex/local.zh-CN.md)比较了立刻打断动作与为下一轮安排练习。负载在组内固定时，按预警复练 44 组，后续任务通过 420/420。沿用原表通过 317/420。首轮共同成绩为 100/140。另有 1,280 场由 Rust 直接逐拍决定动作，补获的 9 次求助均已来不及阻止违规。

[让 Codex 自行设计监测程序](validation/codex/guard/README.md)用了三次生成和一次接口修正。新负载组 660 场中，原表通过 570。手写主对照对 90 次失败均未在首次违规前报警。三份可执行程序都提前报出了这 90 次，另有 2、2、4 次误中断。同一备用控制器等待 50 ms 后接管，三者最终通过 644、641、651 场。旧复练组仍是手写规则的后续通过数较高。[补充试验](validation/codex/guard/stress.zh-CN.md)核对了交接延迟、单帧错误和复练前的再观察。

[先唤起注意力再复核](validation/codex/guard/evidence.zh-CN.md)比较了 360 对单帧和 240 对双帧模拟异常。复核路正确且即时可用时，两拍历史把 A1 的 232 和 139 次误中断都降到零。复核路漏看两帧真实冲击时，B 从挽回 115 次降至 63 次。两路读数由配对仿真构造，尚无两路真实传感器的证据。

[原始回放](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/codex/native.json)和[追加回放](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/codex/additional.json)共核对 11,130 场滑台记录中的 216,084 次写入与 2,312 次求助。[独立模块](../tools/check_freestanding.sh)在 WebAssembly 和模拟 Cortex-M4 上各通过 11 项检查，其中 3 项使用本次选出的动作表。

## 动作前登记与执行后复核

[注意力中断与局部记忆](validation/attention/README.md)在双关节臂仿真中让物理时钟在求助期间继续推进。使用 16 场成功纠正的经历形成局部候选。在 32 个留出的反装起点上，求助从 32 次降到 2 次，任务全部通过。手写方向判断在该组也能通过且无需高层介入。改变外力后，两类程序都可能误判。另换 32 个起点比较保持与主动试动，两拍外力下前者 0 场完成，后者 27 场完成，均不代表设备时限或实机诊断能力。

[Residual 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/residual-v1.md) 的 85 个协议案例及 [5,094 组组合输入](https://github.com/genglyu/weftlark-python/blob/main/tests/native/residual.py)在 Rust 和 Python 中一致。[核心测试](../tests/residual.rs)覆盖 4,356 对小整数区间、极值时钟、缺回执与第 513 个通道。上述独立模块也包含 32 通道的预测反例。合成记录、链接与指令仿真检查不能证明设备时限或真实模型可靠性。

## 视觉反馈与动作预测

[双关节臂试验](validation/visual/README.md)包括本次 Codex 会话参与的 2 场交互和 233 场离线验证。正常和反向关节可以有相同的初始图像。改变初态和相机后，未辨识方向的程序在反向臂上通过 3/32，但三场首步预测均偏差超过 99 像素。增加一次有界试动后通过 32/32。仿真可停表，未测真机时限。

## 工作区、知识与局部技能

[Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) 在 Rust 和 Python 中各通过 30 个交付案例。[RoboHarness 双滑台](validation/authoring/README.md)用 591 场 MuJoCo 仿真检查工具制作、局部练习、独立验收和再设计。固定选择三张表中成绩最好的一张通过 37/64。每个负载组先做三次标定再选表，通过 60/64。剩余四组条件中三张表都失效，局部没有求助。复测方据此重新发起工作，新表在另一批重载条件下通过 24/24。记录区分当前 Codex 会话制作工具和保存后的离线重跑。

## 等待、过渡和恢复

[Transition 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) 的 114 条案例及 3,403 条组合输入在 Rust 和独立 Python 中一致。[双引擎逐项复核](validation/transition/README.md)含 256 对滑台试验。任务结果和退出阶段逐对相同，过渡开始时刻有 2 对不同，确认接手时刻有 3 对不同。PhysX 的两场制动失效反例越过原定位置残差界限，文中另列 192 场无驱动检查。三个领域项目只读复核各自已有记录。

## 集合学习与工业 AGV

[四车在八种路面上练习停车](validation/team-braking/README.md)。在 64 个配对场景中，标定后规律相同的车共享估计，达到连续三轮成功率不低于 85% 的平均练习量从全队 188.2 次降到 52.2 次。把本机合并计入后，达标的单核 CPU 时间比为 2.53。若同名路面在各车上另有未声明的偏差，直接共享的 64 组都没达标。内化程序与在线搜索在 131,072 次判断中动作一致。这是一维解析仿真，未测真实通信或车辆。

**机群资料目录。** [Rust 示例](../examples/rust/wire/share_catalog.rs)用两份合成的接收方历史查找同一来源。两次均核对两项内容，缓存命中一项，另一项由内存中的来源提供。已有泊车条目的接收方需要合并。9 组[接收测试](../crates/wire/tests/sharing.rs)覆盖五类学习构件、成员角色、同源重复、冲突隔离、私有摘要别名和取件缺损。其中 16 种无效契约按两种次序抵达，均不会挤掉有效来源。可按[接入命令](framework.zh-CN.md#机群怎样找到能复用的经验)复核。未测试网络分发、实际带宽、现场适配或学习时间。

[Python 发送与接收](https://github.com/genglyu/weftlark-python/blob/main/tests/test_collective.py)用 `python3 -B -m unittest tests.test_collective.Sharing` 复核。共享表中直接引用本机拟合、适配或标定的三种情况，两端均拒绝。末项损坏时不写入任何新对象。两个公开槽可以使用同一份内容。这里用临时归档和预置条目，只检验资料交付。真实选择史仍需另行核查。

[作业组与机群](validation/swarm/README.md)在 8 个嵌套任务中核对 45 次量规调用及 449 个原生事件。另有 1,280 场局部任务分配与 84 场封锁反馈仿真。最大组包含 1,280 个逻辑机体。四单元的失证反例中，通知共用交接位的另一侧停止求助，让不共用该交接位的任务从 10/24 恢复到 24/24。保留原占用。规模组没有运行各车的物理运动或真实网络。

[跨机体试验与逐对结果](validation/collective/README.md)包含 15 条复测分支、60 对合成比较和 15 次练习。直接复制两种本体参数的分支均被拒绝。目标标定、镜像映射、双向学习及协作组合另行比较。Rust 通过 [Collective 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md) 的 62 项检查。[工业审核与历史复核测试](https://github.com/genglyu/weftlark-python/blob/main/tests/native/collective.py)覆盖拒批、撤回、回退和成员变化。全部为隔离试验，未产生人员批准或设备权限。

## 局部采样与干预时限

[Sampling 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md) 的 62 份记录在 Rust 和独立 Python 分别通过。另有 [3 项 Rust 时间检查](../tests/sampling.rs)与 [5 项跨记录审计](https://github.com/genglyu/weftlark-python/blob/main/tests/test_sampling.py)。同一帧反复轮询只计一次，超时后不能再记为已使用。上述检查采用合成输入。

[灵巧手实践复核](validation/sampling/README.md)读取 Astra-hand `6a95ac8` 的 13 张仿真表。按需择时组 1,152 场里，至少 203 场已在决定接法前违规，均未拍摄。原有接法库在 10、15、25 ms 的离线延迟对照下分别通过 545、529、521 场。另核对 224 场历史交接，未追认协议成功。

## 感知和动作的共同记忆

[接球程序](validation/catch/README.md)的 628 场 MuJoCo 和 52 场 Kit / PhysX 验证了局部光学触发、独立证据、求助、范围检查和回退。包含 30 对未用于选择的范围外挑战。结合测距后两组都出现过物理接稳而未确认的情况。

## 推演接收与适用范围

[内部推演与技能记忆](validation/rehearsal/README.md)比较了 3 种执行与预测引擎组合，另做了 38 场学习及回退试验。保留分支明细、留出条件、实际执行前缀误差和按本机耗时复核的过期结果。

[Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) 的 38 项检查在 Rust 和独立 Python 各通过一次。[联机接口测试](../crates/wire/tests/installation.rs)复核了运行、窗口、撤销和无写入。[编排测试](https://github.com/genglyu/weftlark-python/blob/main/tests/test_forecast.py)覆盖 1,025 条稀疏分支、并发消费、替换问题、证据缺失、取消及跨重启答复。[学习历史](https://github.com/genglyu/weftlark-python/blob/main/tests/native/learning.py)补测适用范围缺失、范围外和评估期间改选。上述测试是合成输入。

## 原生仿真与接入

[RoboHarness 接口复核](validation/roboharness/README.md)直接使用两个客户端与 Dex 评估器，测试台动作轴数和反馈维度独立配置。完成一次接口交付不产生任务成功证据。

[进程内接口](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)的 12 项测试和 Kit 的 5 项生命周期试验通过。另取 AMBAC [20fa5f9](https://github.com/genglyu/AMBAC/tree/20fa5f9) 的独立代码快照，依次把 `WEFTLARK_REPLAY` 指向 Rust、C++ 和独立 Python 接收器，运行 `python -B -m pytest -q tests/test_weftlark*.py`，三组各 54/54 通过。铁球复合转姿样例为 56 路输入、34 路输出和 30 次提交，原滑行判据通过。灵巧手 [7b683d9](https://github.com/genglyu/Astra-hand/tree/7b683d9) 的 22 路编码器与关节动作接入通过 3 项纯接口测试。未重跑手部研究批次。

在 AMBAC [585a400](https://github.com/genglyu/AMBAC/tree/585a400d59cd51c8d3e60618c07e84df7a041ed2) 快照复测同组命令，新增关节程序交接等检查后，三种接收器各通过 64/64。球形机体样例的输入、输出、写入次数与验收结果保持一致。快照与结果保存在 `build/v02-verification/consumer-585a400/`，测试只读取领域项目的已有数据。

在 AMBAC [db8e0f3](https://github.com/genglyu/AMBAC/tree/db8e0f343fb43593b8665cd987b0feb0f2086eca) 快照复测，三种执行接收器各通过 85/85。新增 [21 项辨识与推演测试](https://github.com/genglyu/AMBAC/blob/db8e0f343fb43593b8665cd987b0feb0f2086eca/tests/test_weftlark_adaptive.py)，包含隐藏条件、候选筛选、请求到期及重新观测。三次都使用相同的 Rust 装载、推演与学习检查器，动力学计算由 AMBAC 负责。记录保存在 `build/v02-verification/consumer-db8e0f3/`。这是独立项目的仿真集成验证，未连接设备。

## 协议 0.2 与资源规模

[维度、时间和注意力](validation/dimensions/README.md)记录三种实现的基础 73 案例、独立输入与输出、两个 65,537 项反例组、513 个资源和无分配器探针。0.2 的装载与学习检查一并复跑。下文保留历史提交和当时版本的测量。

## 学习历史

[学习记录](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md)有 28 个选择案例。Rust 的 [weftlark-learn](../crates/wire/src/learning.rs) 逐一通过。另用[本地分支与回退试验](https://github.com/genglyu/weftlark-python/blob/main/tests/native/learning.py)验证了进程重启、旧候选拒绝、缺失构件、保留失败分支及导出的 Git 历史。这里用的是合成记录。`tools/check.sh` 中的检查器审查材料和选择关系，不能独立核实测量真实性。

## 版本锁和通信边界

[ROS 2 替换验证](validation/transport/README.md)用 Jazzy 与 Lyrical 分别回放 1,054 对请求和回复。保留无效原文、长数组和时间差异，检查实际收到的字节与重新执行的回复。

[协议 f99f9b5](https://github.com/genglyu/weftlark-protocol/tree/f99f9b5c50c2e0e47ebd9b457a9e0834f9284af1) 的 30 个 Lock 1 离线案例，Rust 和独立 Python 各通过 30 个。另有 [4 个入口测试](../crates/wire/tests/installation.rs)和 [5 个本地历史测试](https://github.com/genglyu/weftlark-python/blob/main/tests/test_locking.py)。迟到的提交按执行端时间拒绝。改变绑定、来源或运行的输入没有读取设备时钟或消费候选。改回原环境不能重新激活旧入口。更换传输、版本切换、回滚和进程重启使用合成输入与模拟写入。复现见[装载检查](framework.zh-CN.md#在执行前核对锁定的版本)。

`tools/check.sh`、MuJoCo 集成、C++ 对照 14 项、无标准库探针和 ARM64 Linux 核心编译均通过。没有测量这次改动在真实内核上的最坏延迟。

## 官方 Rust 实现

[迁移与实时验证](validation/rust/README.md)记录了 Cargo 工作区、独立接入、协议与两种对照、仿真复核、PREEMPT_RT 虚拟机和无分配器跨目标测试。主入口是 `tools/check.sh`。以下各节保留当时的实现和实测工具链，原 C++ 测量不能代替 Rust 或目标机数据。

## 实现语言和开发工具

[语言与平台试验](validation/languages/README.md)覆盖四种实现的 32,888 拍局部决策回放、Blood 的观测服务与反例测试、WebAssembly 和 Cortex-M3 指令模拟。另见 [FTLC 快速迭代](validation/iteration/README.md)。两组试验都独立于设备接入，不提供真机时限保证。

## 补充验证 · 仿真闭环与来源约束

[推送实验及复现](https://github.com/genglyu/weftlark-python/blob/main/docs/simulation.zh-CN.md) · [逐场结果](validation/rail/README.md) · [来源规范](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/scope-v1.md)

在框架 `f6fc3ce` 与协议 `f7673b9` 上，基础 67 个案例、560 条事件继续通过。新增 12 个来源案例、168 条事件在 C++ 和独立 Python 端均通过。协议检查器 8 项测试通过。启用回放、`clang-repl` 和 MuJoCo 后，GCC Release、Clang Debug 及 GCC ASan/UBSan 构建分别通过 13 组 CTest。新增的 [MuJoCo 集成测试](https://github.com/genglyu/weftlark-python/blob/main/tests/native/simulation.py)含 12 项检查。双引擎批次独立运行，不要求常规构建安装 Isaac Sim。

[超范围恢复试验](validation/recovery/README.md)独立使用框架 `1687aab` 和同一个协议提交。用 8 个新种子、3 档步长、2 个引擎做了 336 场定向复测。新增技能版本隔离和恢复对照两项测试，MuJoCo 集成测试现为 14 项。GCC Release、Clang Debug 和 ASan/UBSan 仍各通过 13 组 CTest。另从改名后的 GitHub 地址重新递归克隆，验证了 C++ 安装导出、Python 包及默认仿真入口。

## 早期基线 · 原生框架

以下记录对应框架 `dd49876` 的协议 0.1 离线配置，协议固定为 [9f8bfa3](https://github.com/genglyu/weftlark-protocol/commit/9f8bfa3b453586acf249c99203efce72dab65d56)。输入为合成事件，最终写入由内存对象记录。未启动设备、训练、SLAM、灵巧手或全身系统实验。

## 行为与互操作

| 检查 | 本次结果 | 复核重点 |
| --- | --- | --- |
| [协议检查器](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_conformance.py) | 7 项通过 | 拒绝全部请求、漏报和多报写入、输出类型错误、行数不足，都会被发现 |
| [C++ 适配器](https://github.com/genglyu/weftlark-cpp/blob/main/tools/replay.cpp) | 67/67 案例，560 个事件 | 逐行比较代码、当前代次、阶段、退出原因、目标结果和模拟设备收到的写入 |
| [独立 Python 实现](https://github.com/genglyu/weftlark-python/blob/main/examples/python_peer.py) | 同一组 67/67 案例 | 读取字段表，没有调用 C++ 或原有 Python 控制器 |
| [额外扰动](https://github.com/genglyu/weftlark-python/blob/main/tests/native/differential.py) | 21,514 条逐行一致，11,789 次拒绝，632 次写入 | Python 3.14.4，种子 20261229 至 20261252。每个种子构造 40 代输入，扰动字段、重复、角色、截止、撤销和重连。两套实现一致仍可能共同出错 |
| [原生检查](https://github.com/genglyu/weftlark-cpp/blob/main/tests/runtime.cpp) | 通过 | 拒绝重复注册、时钟域混用、过时代次和回调重入。验证设备拒写、单次提交、记录器、技能替换边界和有限注意力 |
| [两个交互脚本](https://github.com/genglyu/weftlark-cpp/blob/main/tests/repl.py) | 通过 | 直接解释运行时源码，比较完整输出和错误流，设置超时 |
| [Python 原型](../tests/)与[桥接](https://github.com/genglyu/weftlark-python/blob/main/examples/bridge.py) | 原有 19 项通过，两个示例分别保留 6 份观测、7 次模拟写入、2 次局部拒绝 | 手和底盘的浮点设定按 10⁶ 比例舍入为整数。候选按决策编号重新编号。没有独立物理证据，两者保持未知 |

**重要反例。** `C2-01` 正常求助，`C3-01` 在同一答复到达前撤销，`C3-02` 在提议与提交之间撤销。`T-31` 验证与撤销同一时刻但先到的证明不能释放资源。`T-32` 和 `T-33` 分开检查正式环境版本变化和重连。`W-06` 固定字节顺序标记、原始空字节和整数负零的解析行为。

默认构建检查 6 组。启用 JSON 回放后增加 C++ 符合性、桥接和扰动对照。再启用 `WEFTLARK_TEST_REPL` 共 10 组。GCC 15.2.0 Release、Clang 21.1.8 Debug、GCC 15.2.0 AddressSanitizer 与 UndefinedBehaviorSanitizer 各通过 10/10 组。另用独立 CMake 项目加载安装后的 `weftlark::runtime` 并编译执行双资源示例。只构建核心及原生检查时也验证过关闭异常和 RTTI 的配置。

## 本机原生开销

Linux 7.0.0-48-generic，x86_64，Intel Core Ultra 9 285K，CPU 2，系统调频策略 `powersave`，未隔离系统任务。GCC 15.2.0，C++20，`-O3 -DNDEBUG`。使用 [benchmark.cpp](https://github.com/genglyu/weftlark-cpp/blob/main/tools/benchmark.cpp) 和 `std::chrono::steady_clock`。每轮每种轴数先预热 10,000 次，再测 100,000 次，独立运行五轮。表内分位数取五个逐轮分位数的中位数，最大值取五轮全部观测的最大值。单位均为纳秒。

| 轴数及路径 | p50 | p95 | p99 | p99.9 | 最大观测 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 轴完整循环 | 192 | 198 | 200 | 213 | 16,162 |
| 22 轴观测 | 34 | 36 | 38 | 43 | 1,661 |
| 22 轴局部决策和提议 | 106 | 107 | 108 | 112 | 12,908 |
| 22 轴提交 | 68 | 71 | 74 | 76 | 4,063 |
| 22 轴完整循环 | 211 | 215 | 224 | 229 | 13,027 |
| 32 轴完整循环 | 225 | 234 | 241 | 251 | 58,212 |

完整循环包括观测接纳、简单回显策略、候选范围和时效检查、最终提交及内存回调，也包含阶段间读时钟的开销。控制逻辑使用合成时间，测量使用主机单调时钟。未包含采集、时钟同步、网络、日志落盘、JSON、模型推理、驱动或执行器延迟。分位数不能逐项相加。最大观测只能描述本次样本，无法给出未来的时限上界。

在独立原生测试中，32 轴连续 10,000 轮 `observe / propose / commit` 未触发测试程序监视的普通 C++ `operator new` 和 `new[]`。该检查不覆盖任意插件、其他分配接口和外部设备。

## 构建模式复核

[快速编译的测量与复现](validation/iteration/README.md)单独报告 FTLC、GCC、Clang 的编译反馈时间。可选的 `-DWEFTLARK_TEST_FTLC=ON` 增加一项修改、诊断与修复检查。协议的[参考文献与设计对照](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md)随 `7938efe` 纳入子模块，字段、预期轨迹和协议版本保持不变。

本机 CMake 4.2.3 在 GCC 15.2 和 Clang 21.1.8 上默认选择 `-std=c++26`。两个构建、GCC 的 ASan/UBSan 构建，以及显式指定 C++23、C++20 的 GCC 构建，各通过 13 项 CTest 检查，包含交互示例和 MuJoCo 离线测试。此处只验证用到的特性。[GCC](https://gcc.gnu.org/projects/cxx-status.html) 和 [Clang](https://clang.llvm.org/cxx_status.html) 各自列出 C++26 支持范围。复测上表历史开销时请显式选择 `-DCMAKE_CXX_STANDARD=20`。

## 复核当时的 C++ 构建

本节沿用前文的旧版工作树与工具链。复核现行版本请改用[当前 C++ 对照构建](https://github.com/genglyu/weftlark-cpp)。

以下完整构建需要 Python 3.10+、CMake 3.21+、支持 C++20 或更高版本的编译器、`nlohmann_json` 3.11+ 和 `clang-repl`。JSON 依赖在 Ubuntu 可由 `nlohmann-json3-dev` 提供。本机使用解包到工作树忽略目录的工具，无需全局安装。其他平台可设 `CMAKE_PREFIX_PATH` 和 `CLANG_REPL`，或关闭相应选项。

本工作树的可选依赖位于 `build/deps/usr` 和 `build/toolchain/usr`，没有提交到仓库。若在此处换构建目录，可向 CMake 传入 `-DCMAKE_PREFIX_PATH="$PWD/build/deps/usr"`。`tools/repl.sh` 会在找不到系统命令时尝试本地的 `build/toolchain/usr/bin/clang-repl-21`。

```sh
git submodule update --init --recursive
git submodule status
cmake -S . -B build/release -DCMAKE_BUILD_TYPE=Release \
  -DWEFTLARK_BUILD_REPLAY=ON -DWEFTLARK_BUILD_BENCHMARK=ON \
  -DWEFTLARK_TEST_REPL=ON
cmake --build build/release --parallel
ctest --test-dir build/release --output-on-failure
python3 -B protocol/conformance.py --case C3-02 --emit | build/release/weftlark-replay
for n in 1 2 3 4 5
do
  taskset --cpu-list 2 build/release/weftlark-bench > "build/bench-$n.csv"
done
```

内存及未定义行为检查另建 Debug 构建目录，在 GCC 配置上添加 `-DCMAKE_CXX_FLAGS="-fsanitize=address,undefined -fno-omit-frame-pointer -fno-pie -fno-sanitize-recover=all"` 与 `-DCMAKE_EXE_LINKER_FLAGS=-no-pie`。Clang 对照使用另一构建目录和 `-DCMAKE_CXX_COMPILER=clang++-21`。

**仍需验证的部分**包括故障后的代次持久化、平台最终写入位置、并发通道隔离、不可中断段、传感器时效与误差、独立验收来源、硬件退出和端到端延迟。现有成绩不能外推为工控安全认证、真机技能成功率或学习效果。
