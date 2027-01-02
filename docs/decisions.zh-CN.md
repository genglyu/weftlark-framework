# 织翎的设计方针与维护约定

[回到项目](../README.zh-CN.md) · [体系设计](architecture.zh-CN.md) · [协议原文](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) · [当前验证入口](validation.zh-CN.md)

这里记录会影响后续实现的决定。具体行为以本次检出锁定的协议为准。研究设想、实现偏好、某个案例的阈值分别注明适用范围。

## 现行决定

| 决定 | 对开发的影响 | 依据 |
| --- | --- | --- |
| 按实现语言分仓 | 共享协议和轨迹，各自锁定提交和工具链。Rust 为主实现，C++ 与 Python 冻结。总入口维护共同测试和实验记录 | [分仓与版本](repositories.md) · [路线图](../ROADMAP.md#语言支持路线) |
| 名称与身份分开 | 用稳定的逻辑名发现服务，调用绑定实例、依赖和代次。跨语言保持原始 token，包名与代码符号按语言映射 | [命名](naming.md) · [开发规范](../CONTRIBUTING.md) · [语言路线](../ROADMAP.md#语言支持路线) |
| 协议独立发布，Rust 提供推荐实现 | 对外约定可观察的行为和证据。固定状态机也能接入。传输、语言、内部层数和模型可替换 | [信息流](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md) · [传输](https://github.com/genglyu/weftlark-protocol/blob/main/guides/transport.md) |
| 核心、组件与示例分别构建 | 根包可单独离线使用。组件只依赖所需库，示例在外部组合。官方非实时宿主采用精简 Rust 实现，第三方运行时可按 [Component 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/component-v1.md) 接入。运行许可和退出证据仍由各自的执行端负责 | [安装](installation.zh-CN.md) · [热插拔对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/components/README.md) · [接入检查](../tools/checks/components.py) |
| 外部任务板给出目标，运行方负责控制权 | 技能可以提议或求助。高级智能改变计划也要核对当前委托。平台保留否决权，每个资源只有一个普通写入方 | [基础协议](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md) · [交接](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) |
| 能力、当前许可、实际执行、结果和退出分别取证 | 对有持续依赖的任务复核从检查到写入的保护。回执不能替代物理效果。覆盖不足留未知，换设备不能清掉旧占用 | [接入](https://github.com/genglyu/weftlark-protocol/blob/main/guides/extensions.md) · [Use 2](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) · [联合退出](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint.md) |
| 0.2 分开声明观测与执行维度 | 无全局轴数假设，部署时检查容量。0.1 旧记录按原版回读，仍要测试现行读端拒绝旧格式 | [维度](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md) · [跨规模回归](https://github.com/genglyu/weftlark-python/blob/main/tests/native/dimensions.py) |
| 程序、模型与混合策略都可贡献候选 | 推荐可审查的代码演进。高层可制工具、构造试验和建议方案。局部负责装载与执行，独立验收保留否决。固定实施可以完全关闭学习 | [程序交付](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md) · [工作区](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) · [工业约束](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md) |
| 能力按任务和构型分支 | 可迁移程序、本机标定、适用条件、成员选择和采纳史分开。允许互补实现和有依据的退役。回退后仍需新运行证据 | [能力版本](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-set-v1.md) · [分支](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/branches.md) · [复测](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/comparison-v1.md) |
| 表征按问题与阶段选择 | 分开核实观测、压缩、推演和决定。旧摘要下无共同方案时区分压缩损失、原始不可辨和缺证。履约与相对排序另验。概念世界通过可选包接入 | [表征复核](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md) · [枝境](grove.zh-CN.md) · [留出与隐蔽变化](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/README.md) |
| 枝境专注策略方针 | 用事件和显式假设比较分工、取证与恢复等策略。全量物理仿真复用 MuJoCo、Omniverse Kit 中的 PhysX 等引擎。物理条件改变时复核受影响的策略结论 | [职责分工](grove.zh-CN.md#哪些问题交给物理仿真) · [引擎接入](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md) |
| 首次任务优先兑现，优化可以另做 | 执行器跟踪与对象进展分开复核。给行动、验收和失败保全留时间，在允许的时片中按偏好找首个合格方案。新增求助单独核对禁用时的结果 | [Deliberation 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/planning/deliberation-v1.md)、[局部程序与求助](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/deliberation.md) |
| 工况、模型和程序分别选择 | 一种方法未能解释某段历史，不能据此排除整个工况。允许多种近似并存，按相位、用途和独立预测依据核实同一程序。以历次成功并集查漏 | [Hypothesis 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/planning/hypothesis-v1.md)、[三版推送](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/hypothesis.md) |
| 内部模型允许改写并独立版本化 | 分开记录假设、读数选择、参数辨识、动作选择与拒答。先冻结程序，再从原起点比较原版、屏蔽新增输入的新版和完整新版。把未求助和退步留在分母 | [Model Revision 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/learning/model-revision-v1.md)、[单轴复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/model-revision.md) |
| 理论试验隔开外部世界、内部推演与评分 | 推荐用 Omniverse Kit / PhysX 模拟外部世界，用 MuJoCo 从标称先验和获准仪器历史推演。试题参数和真值由试验方保管。其他引擎可以按相同边界替换 | [Sensor View 1](https://github.com/genglyu/weftlark-protocol/blob/554076a8ddf0fd4f42623dcfdc43a0a80baaa114/profiles/planning/sensor-view-v1.md) · [同观测对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/sensor-view.md) |
| 模型设计和估参分别复用 | 人或高级智能定义事件、条件、保留量和失效判据。程序可以按冻结规则从物理仿真估参。缺变量时请求改模，行为改变时重核轨迹 | [模型与参数](grove.zh-CN.md#从物理仿真到策略模型) · [推送与求助](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/rail.md) |
| 可选的人机交互 | 操作人与策略指向同一决定，各自按权限提议，统一受理。控制环外生成界面。枝境新场景优先复用低多边形三维部件，保留文字与无界面路径 | [协议接入](https://github.com/genglyu/weftlark-protocol/blob/main/guides/interaction.md) · [可选界面](interaction.zh-CN.md) · [雾谷接力](../examples/crossing/README.md) |

## 哪些结论仍待验证

- **复用偏好。** [同题试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/preference/README.md)中，改变成功奖励或改变补测成功率估计，能复现相同的选择。共享动作程序时应允许接收者单独决定是否沿用估计和取舍。尚无依据把“谨慎”设为固定机体属性，或要求所有实现加入奖励字段。
- **分配求助。** [练习反馈](https://github.com/genglyu/weftlark/blob/main/reports/validation/achievement/README.md)区分首次通过、恢复和退步。对一项任务更会挑帮手，可能来自改变分工。认定接收者学会前，应固定候选集合、执行者与条件，再撤掉协助复测。
- **更快的控制。** 成功率、单次耗时、共同交付与剩余保护时间分别验收。模型、仿真、历史回放和目标设备上的计时结论不能互换。

## 改动应落在哪里

1. **跨实现的承诺发生变化**，先在协议仓写清适用范围和可推翻错误实现的例子。既有输入含义、必填字段、写入条件或结果语义改变时按[版本规则](https://github.com/genglyu/weftlark-protocol/blob/main/README.md#维护约定)发版。补充同义反例和修正检查器可以保持行为版本。
2. **推荐实现或适配器变化**，在对应代码旁补检查，使用锁定协议逐行对读。先推送并核对协议提交，再更新框架子模块。行为学习使用[独立的选择历史](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md)。Git 提交、练习得分和装载许可各自记录。
3. **获得一项实验结果**，在总入口的 `reports/<主题>/` 留下原问题、版本、输入与分母、可见证据、判据、反例和复核入口。在[总入口索引](https://github.com/genglyu/weftlark/blob/main/reports/README.md)标明使用者和运行条件。实验不能自行改变协议。完整轨迹、构建缓存和本地工具链留在既有存储边界。

## 什么时候保留或退出一个测试

判断单位是**这条检查今天还能推翻哪种错误**。按下面的顺序复核。

- 当前仍承诺该行为，保留可重复的小型正例和反例。实现变化后，用独立依据重新计算预期。只因新代码输出不同就覆盖对照值，会掩盖退步。
- 测试仍有价值，但依赖一批已知输入、模拟器或特殊平台，把它放在对应的记录复核或可选检查中，注明依赖。缺原件时写明未复现。
- 旧接口已退出，保留历史版本、原始结果和恢复路径。撤下旧入口前查明调用者、引用、摘要锁和替代检查。若新接口必须拒绝它，就保留拒绝反例。
- 同一错误由两条检查发现时，先确认两者是否有独立来源、平台、时序或输入边界。只有这些差别都消失才适合合并。避免把重复运行计作更多独立证据。

例如换了夹爪，原来的[腕部相机遮挡实验](https://github.com/genglyu/weftlark/blob/main/reports/validation/wrist-branches/README.md)能提供新测试的起点。旧夹爪下测到的可见率需要重新测量，旧授权不能跨换装使用的反例仍能检查现行实现。若只改了观测程序，同一份原图可以对照两种算法，原图覆盖不到的新视角依然未知。一次实验支持的几条结论，可以有不同的复测条件。

## 决定沿革

| 阶段 | 继续沿用 | 已退出当前默认路径 |
| --- | --- | --- |
| `e87f957` 迁移到 Rust | C++ 对照、Python 独立读端及原型桥接 | 以 C++ 工具链作为官方框架的构建前提 |
| `71cff9e` 引入 0.2 | 分开验证输入与执行维度，保留旧版拒绝案 | 在现行读端回放 0.1 轨迹 |
| 2027-01-01 整理 | 当前实现独立回归、少量记录回读、可选仿真和历史复现分别报告 | 把历次实验汇总当作本版成绩，或用 0.1 的 C++ 裸机探针验证现在的框架 |
