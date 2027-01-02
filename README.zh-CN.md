# 织翎 · Weftlark Rust

[织翎总入口](https://github.com/genglyu/weftlark) · [分仓与迁移说明](docs/repositories.md) · [C++ 对照库](https://github.com/genglyu/weftlark-cpp) · [Python 研究包与仿真](https://github.com/genglyu/weftlark-python)

[快速接入](docs/framework.zh-CN.md) · [命令行演练](docs/quickstart.md) · [开发路线图](ROADMAP.md) · [参与开发](CONTRIBUTING.md) · [MIT 许可](LICENSE) · [第三方材料](THIRD_PARTY.md)

[文档索引](docs/README.md) · [扩展命名](docs/naming.md) · [目录与开发规范](CONTRIBUTING.md#文件结构与依赖方向) · [语言路线](ROADMAP.md#语言支持路线) · [English](README.md) · [织翎协议](https://github.com/genglyu/weftlark-protocol) · [参考文献](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md) · [体系设计](docs/architecture.zh-CN.md) · [验证记录](docs/validation.zh-CN.md)

**当前开发 Rust，冻结 C++ 和 Python 实现。** 跨语言等效按共同支持的协议与同条件回放核对。[总入口](https://github.com/genglyu/weftlark/blob/main/benchmarks/README.md)维护任务、环境、起始配置、参试策略、技能包和[实验记录](https://github.com/genglyu/weftlark/blob/main/reports/README.md)。本仓保留通用框架、接口示例及实现测试。

**织翎首先是语言无关的协议。本仓提供官方推荐的 Rust 实现。** 机器人把有范围和期限的任务交给局部技能，遇到异常时请求帮助。只有最终写入方可以提交普通动作。设备回执、物理效果和独立验收分别记录。

| 目的 | 推荐入口 |
| --- | --- |
| 机器人能否边行动边推演，整体接受上级调用 | [并行与嵌套调用](docs/parallel.zh-CN.md) · [工位例](examples/rust/component/parallel_cell.rs) · [搭档变化](examples/rust/grove/partner_scope.rs) |
| 没有候选时，怎样验收整批对象 | [逐件复核与时效](examples/feedback/README.md#没有下一件可抓是否可以验收) · [五个离线场景](examples/feedback/examples/completion.rs) |
| 同伴说这个办法没用，何时再试 | [接收端示例](examples/feedback/README.md#reconsideration) · [换设备与工装的配对复测](https://github.com/genglyu/weftlark/blob/main/reports/validation/tray/README.md) |
| 结果未知，补哪几拍有用 | [多拍补证](examples/feedback/README.md#evidence-window) · [取证成本和剩余反例](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/station.md) |
| 误放少了，车停得更准还是验收变严了 | [运行停靠挑战](examples/feedback/README.md#cross-review) · [三版对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/README.md) · [交叉复核接口](crates/supervision/src/cross_review.rs) |
| 跑通第一个闭环 | [独立滑台应用](examples/feedback/README.md) · `cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml`。14 场，无须拉取协议或其他包 |
| 理解一次动作 | [信息流与控制权](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md) · [有回执为什么还不能验收](docs/reference.md) |
| 开发自己的控制系统 | [最小构建](#运行推荐框架) · [运行中更换设备](examples/hotplug/README.md) · [输入与执行维度](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md) |
| 让智能体查协议 | [AGENTS.md](AGENTS.md) · [llms.txt](llms.txt) · [离线查询和导出](docs/reference.md) · [只读 OpenAPI](docs/openapi.json) |
| 核对具体保证 | [协议数学表达与证明](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/FORMAL.md) · [Rust 验证与适用范围](docs/verification.md#怎样复核一次控制权交接) |

取回协议后，试运行 `python3 -B protocol/reference.py --case C4-01`。最后一条答复的 `code` 指出了验收还缺哪份证据。查询只读案例，无需设备。

复现时请使用[框架锁定的协议提交](https://github.com/genglyu/weftlark-protocol/tree/3952ac5617453327c721b8f9e3850f5140efd67e)。克隆后用 `git submodule update --init --recursive` 取回，在 `protocol/` 中查阅对应文件。网页中指向协议主分支的通用链接可能展示更新版本。

维护时先看[现行方针与待验设想](docs/decisions.zh-CN.md)。日常回归用 `tools/check.sh current`，见[验证分组与记录索引](docs/validation.zh-CN.md)。[历次实验](https://github.com/genglyu/weftlark/blob/main/reports/validation-history.zh-CN.md)按各自版本和条件解释。

[可选组件宿主](docs/components.zh-CN.md)按 [Component 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/component-v1.md) 管理依赖和清理。可运行[腕部相机替换](examples/rust/component/wrist.rs)，观察原调用怎样失效、清理失败时谁在等待、同名新相机如何接入。

[织翎·枝境](docs/grove.zh-CN.md)用离散事件推演策略方针。全量物理仿真交给 [MuJoCo、Omniverse Kit 中的 PhysX 等引擎](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)。可用八只织鸟比较不同归巢安排，或复核[智能体自行简化分道模型的盲测](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/README.md)。见协议 [Abstraction 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md)。

[雾谷接力](examples/crossing/README.md)可以无界面批量运行，也可以打开低多边形三维场景，亲自决定先探路还是携桥出发。[可选操作界面](docs/interaction.zh-CN.md)独立于推演器，可为其他程序装配只读面板和操作建议。

<details>
<summary>展开研究示例、接入方法和原始结果</summary>

- 从[信息流与控制权](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md)看谁能提议、撤销、写入和验收。第三方可以单独实现[协议](https://github.com/genglyu/weftlark-protocol/blob/main/README.md)，选用自己的语言、通信和调度框架。
- 按[第三方扩展指南](https://github.com/genglyu/weftlark-protocol/blob/main/guides/extensions.md)发布端口。用[独立应用](examples/hotplug/README.md)在运行时增加、移除或更换成员，无须修改框架。参见[交接回放与车队反例](https://github.com/genglyu/weftlark/blob/main/reports/validation/hotplug/README.md)。
- [用代码演进技能](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md)让人或编程智能体交付可复测程序。见[研究资料](https://github.com/genglyu/weftlark-protocol/blob/main/research/program-sources.md)及[两版 365 字节转笔策略的离线复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/programs/README.md)。
- [用简单规则组合基本动作](docs/routines.zh-CN.md)演示智能体如何从失败记录修改策略，局部如何核对执行和结果。可直接运行 [Rust 夹持与抬升样例](examples/rust/wire/routine_pick.rs)，对照[56 组扰动](https://github.com/genglyu/weftlark/blob/main/reports/validation/routines/feedback/README.md)。
- [推演方法也可以演进](docs/methods.zh-CN.md)。同一个选择器能按误差与预算判断滑台几何余量和计算任务时限。见[推演方法对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/methods/README.md)。

[外设发现与能力组合](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md)把驱动契约、实证范围、基础操作和已选记忆匹配到应用需要的端口。[框架接入](docs/framework.zh-CN.md#先选设备和能力再锁定运行)说明怎样装配、重新核验和在失联时阻断旧路径。

[加装外设的接球试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/peripherals/README.md)让同一份应用分别使用原生开关、经两次转换的三路测距和独立验收仪。两批 MuJoCo 对照中，每批 336 次换装与原应用的动作、求助、轨迹和验收一致。拔除已选设备后旧路径失效。可用[目录](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/peripherals/catalog.json)和[期望回复](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/peripherals/answer.json)独立复核接线。

**协议 0.2 的[感知与执行维度](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md)分别声明。** 一条信号可以触发双手，许多传感器也可以控制一个关节。轴数、通道数和名称长度由能力表给出。部署前核对本机资源和时限。见[跨规模试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/dimensions/README.md)。

[思考可以花多久](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/deliberation.md)从推头跟上指令、工件仍然失控的情形出发。按任务进度和行动余量安排思考，先找能完成任务的方案，另做节约成本的对照。

[同一个模型应该从哪一拍开始用](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/hypothesis.md)对照三个版本、133 个配对起点。修订版挽回两条旧档物理结果，其中一条仍缺验收证据。还可用同一份逐场表检查相对多个旧版有没有退步。

[让智能体改写内部模型](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/model-revision.md)以相同的动作集合比较三组程序。30 条留出中新增 14 条确认，失去 1 条。逐案核查哪次查询改变了选择，哪些动作仍缺验收证据。

[只凭传感器推演的七场对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/sensor-view.md)把外部世界交给 Omniverse Kit，把内部推演交给 MuJoCo。撤去工位读数后，工件仍然到位，织翎保留未知。

[脑内推演实验](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/README.md)直接复用 MuJoCo 和 Omniverse Kit 中的 PhysX。任务前选解法，执行中按偏差重估和求助，练习后由局部技能保留经验。

[按需观测](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md)区分局部采样和高层求助，见[灵巧手历史复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/sampling/README.md)。观测及时到达时，还要检查有没有时间让动作生效。[接球实例](https://github.com/genglyu/weftlark/blob/main/reports/validation/catch/README.md)把看哪里、看几次、何时闭合存成同一份局部记忆。另用独立传感器判定结果。

[取证与判别](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/discrimination.md)讨论哪一项额外读数能改变当前判断。[配对盲测](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-pairs/README.md)让编码智能体在初始观测相同、执行结果不同的场景中自行设计补救方法。

[机器人工作区](docs/harness.zh-CN.md)推荐以 Codex 等成熟 coding harness 承担工具制作和技能发现。用同一份分析工具为不同机体生成解法，局部练习、独立复测和重新装载各有记录。见 [591 场仿真及复现入口](https://github.com/genglyu/weftlark/blob/main/reports/validation/authoring/README.md)。

[Codex 实际接入](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/README.md)让模型在物理仿真继续运行时看图给建议，也让它根据三次阶跃响应生成可反复使用的工具。局部技能根据异常[重新练习和选择版本](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/local.zh-CN.md)，Rust 核心保留提交检查。可用[离线脚本](https://github.com/genglyu/weftlark-python/blob/main/tools/check_codex.sh)复核原结果，无需账号。

[Codex 设计的中断与复练判断](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/guard/README.md)与手写规则在相同的旧技能上比较。分别统计提前报警、误中断、实际恢复、后续任务和练习开销。[复核程序](https://github.com/genglyu/weftlark-python/blob/main/tools/check_guard.sh)可离线执行。

[双关节臂的视觉反馈](https://github.com/genglyu/weftlark/blob/main/reports/validation/visual/README.md)比较模型直接给控制量、运行中编写工具和局部程序独立执行。先用一次试动分辨关节方向，再看目标是否到达。交互时仿真停表，控制时限需另测。

[动作预测与注意力中断](https://github.com/genglyu/weftlark/blob/main/reports/validation/attention/README.md)让物理仿真在求助时继续推进。反装关节与短时外力能产生完全相同的首步图像。局部技能从复核过的经验估计纠正办法的适用范围，并在获准时用小幅试动检验解释。

[Robo Harness 的安全围栏](docs/harness-safety.zh-CN.md)对照公开项目与织翎的验证职责。[Rust 路径审查](examples/rust/wire/plan_review.rs)解释一条路径为何被否决。[接球试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/reaction/README.md)比较更快得到决策、提前出手与减少观测。

[组件选择](docs/architecture.zh-CN.md#优先复用已有组件) · [ROS 2 通信替换验证](https://github.com/genglyu/weftlark/blob/main/reports/validation/transport/README.md) · [RoboHarness 接入实测](https://github.com/genglyu/weftlark/blob/main/reports/validation/roboharness/README.md)

</details>

## 协议和各语言实现独立发版

[协议仓](https://github.com/genglyu/weftlark-protocol)规定对外行为，提供案例和[检查器](https://github.com/genglyu/weftlark-protocol/blob/main/conformance.py)。第三方可以独立实现。当前 0.2 是离线互操作草案，部署还需匹配技能、控制模式、轴序、单位、时钟和证据条件。[框架仓](https://github.com/genglyu/weftlark-rust)通过 `protocol/` 子模块锁定协议提交。各实现独立选择协议版本，复核时比较实际提交和支持范围。

<details>
<summary>按职责查找包、接口和案例</summary>

| 入口 | 职责 |
| --- | --- |
| [Rust 控制核心](src/lib.rs) | `weftlark` 是 `no_std` 库，可按设备预分配或启用 `alloc` 动态装载，无第三方依赖，禁止不安全代码。包含授权、技能、注意力、最终写入、审计、证据和可选[来源检查](src/scope.rs) |
| [Rust 回放程序](crates/replay/src/main.rs) | `weftlark-replay` 使用标准库和 serde 处理 JSON Lines，仅写入模拟设备。`--scope RUN` 绑定指定仿真运行 |
| [能力接入 Capability 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md) | [枚举和激活](crates/wire/src/capability/catalog.rs)、[组合求解](crates/wire/src/capability.rs)与[运行保护](src/capability.rs)分开。提供[七份接口示例](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1-optical-ports.json)及[独立 Python 复核](https://github.com/genglyu/weftlark-python/blob/main/weftlark/capability.py) |
| [能力版本 Capability Set 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-set-v1.md) | [Rust 清单复核和匹配](crates/wire/src/capability/set.rs)区分本机各版承诺和异构来源。可将[本机历史](https://github.com/genglyu/weftlark-python/blob/main/weftlark/capability_set.py)和允许披露的代码导出到 Git |
| [构型切换与分支演进](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/branches.md) | 用[腕部相机示例](src/visibility/body.rs)区分可共享的投影方法、本机参数和动态遮挡。用[练习分支筛选](crates/wire/src/collective/branches.rs)按任务保留多种取舍 |
| [按任务达标与保留互补方案](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/coverage.md) | [Rust 选择器](src/coverage.rs)只读事前条件。用[配对复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/self-model/README.md#只保留总分更高的程序会怎样)区分统一选法与事后逐案择优 |
| [求助后的能力进步](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/achievement.md) | [Rust 复核器](src/achievement.rs)分开首次通过、恢复与退步。[三个工位的对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/achievement/README.md)检验代做、讲解和选择帮手的效果 |
| [成员变化 Membership 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/membership-v1.md) | [扩展宿主](crates/wire/src/membership/host.rs)接受自定义句柄。原任务只依赖已绑定的成员，离开后保留未清占用 |
| [启动与监督 Use 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v1.md) | [本地检查](src/usage.rs)区分允许启动、实际写入及后续监督。另有[联合触发与退出](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint.md)的[工位示例](https://github.com/genglyu/weftlark-python/blob/main/examples/station.py) |
| [连续证据与保护 Use 2](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) | [Rust 宿主接入](docs/use2.zh-CN.md)逐项核对已选端口、监视证据和检查到写入之间的保护。[离线复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/usage/README.md)记录拒绝、未知和实际写入的关系 |
| [帮对方重新看见](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility.md) | [主动互助接入](docs/visibility.zh-CN.md)区分建议、领单、停稳、退出和原机复采。[合成归档](https://github.com/genglyu/weftlark/blob/main/reports/validation/visibility/README.md)复核删点副本的用途与连续条件起点 |
| [版本锁 Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) | [离线装载检查](crates/wire/src/lock.rs)和[运行入口](src/binding.rs)分开。可用 [Python 归档](https://github.com/genglyu/weftlark-python/blob/main/weftlark/lock.py)保留旧行为、独立核对安装内容和准备回滚 |
| [连续控制与技能切换 Transition 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) | [Rust 写入端](src/transition/guard.rs)在同一委托内维持局部反馈，等待建议、预留恢复时间并确认接手。见[双引擎对照和三个项目的反例](https://github.com/genglyu/weftlark/blob/main/reports/validation/transition/README.md) |
| [思考时间与任务进展 Deliberation 1](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/planning/deliberation-v1.md) | [限时求解和求助对照](crates/supervision/src/deliberation.rs)分别检查跟踪和进展，为后续行动、验收和保全预留时间 |
| [工况假说 Hypothesis 1](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/planning/hypothesis-v1.md) | [条件判断与多版复核](crates/supervision/src/hypothesis.rs)按工况核对同一程序是否有支持，保留矛盾、未知和旧版成功并集 |
| [内部模型修订 Model Revision 1](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/learning/model-revision-v1.md) | [只读窗口与三组对照](crates/supervision/src/model_revision.rs)限定模型能查阅的历史，按起点保留挽回、退步和未触发求助 |
| [仿真传感器视图 Sensor View 1](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/planning/sensor-view-v1.md) | [无分配接收器](src/sensor_view.rs)和[逐行适配器](crates/wire/src/bin/weftlark-sensor-view.rs)核对来源、代次、时间和通道，只放出已声明的读数 |
| [脑内推演 Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) | [Rust 接收器](crates/wire/src/forecast.rs)与[Python 编排](https://github.com/genglyu/weftlark-python/blob/main/weftlark/forecast.py)核对分支、当前请求与时限。预测只能供选择和复核 |
| [工作区交付 Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) | [工作区与归档](https://github.com/genglyu/weftlark-python/blob/main/weftlark/authoring.py)按需共享工具、知识和方案。[Rust 检查器](crates/wire/src/authoring.rs)只确认交付，不改变默认行为 |
| [学习记录 Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md) | [版本选择和回退](https://github.com/genglyu/weftlark-python/blob/main/weftlark/learning.py)将练习、独立复测和装载分开，可把选择历史导出到 Git |
| [集合学习 Collective 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md) | [跨机体试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/collective/README.md)展示独立分支、镜像、目标标定、冲突裁决与群体复测 |
| [本机辨识 Identification 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/identification-v1.md) | [接收端](crates/wire/src/identification.rs)先冻结整组参数，再复核独立观测。[滑台盲测](https://github.com/genglyu/weftlark/blob/main/reports/validation/identification/README.md)检验智能体自己提出的辨识程序与覆盖盲区 |
| [原任务补救 Recovery 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/recovery-v1.md) | [保持原目标与剩余预算](docs/task-recovery.zh-CN.md)，从当前现场决定能否再尝试。[搬运盲测](https://github.com/genglyu/weftlark/blob/main/reports/validation/task-recovery/README.md)检验高层编写的补救流程。[证据对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-evidence/README.md)比较采样时机。[后续盲测](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-discovery/README.md)复核分段、求助和旧任务退步 |
| [集群共享](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/sharing.md) | [Rust 目录](docs/framework.zh-CN.md#机群怎样找到能复用的经验)按需查找可迁移的技能和知识，识别转发、版本分歧和合并需要 |
| [个体、作业组与机群](docs/mission.zh-CN.md) | [任务组合与邻域互助](https://github.com/genglyu/weftlark/blob/main/reports/validation/swarm/README.md)分别检验成员效果、共同任务、交接位占用和求助范围 |
| [工业 AGV](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md) | [固定行为树与审批检查](https://github.com/genglyu/weftlark-python/blob/main/weftlark/industrial.py)保留核准的执行顺序，任何迭代能力使用前需独立人工审核 |
| [C++ 对照](https://github.com/genglyu/weftlark-cpp/blob/main/docs/cpp.zh-CN.md) | 原有 CMake、头文件、示例、FTLC 和 clang-repl 接入保留 |
| [独立 Python 实现](https://github.com/genglyu/weftlark-python/blob/main/examples/python_peer.py) | 用协议字段和标准库复核结果。研究原型、推演和仿真编排仍可用 Python |

</details>

## 运行推荐框架

最小安装只需要稳定版 Rust 和 Cargo。根目录只构建 `no_std` 控制库。无需预热注册表、初始化协议子模块或安装 Python。已有工作树直接从构建命令开始。

```sh
git clone https://github.com/genglyu/weftlark-rust.git
cd weftlark-rust
cargo build --offline --locked --release
```

应用可用[路径依赖](docs/framework.zh-CN.md#在其他工程里使用)直接选库。[可选组件与安装说明](docs/installation.zh-CN.md)列出枝境、界面、协议工具和[独立示例](examples/README.md)。例如，只想安装一个双资源示例时，运行下面两行。

```sh
cargo install --locked --path examples --features core --example skills --root "$PWD/build/demo"
build/demo/bin/skills
```

[双资源示例](examples/rust/core/skills.rs)中手部和底盘同时求助，只有一个注意力名额。手部截止更早，先得到建议。两个技能各自用新观测复核后恢复。资源都已交还，底盘合成验收成功，手部仍为未知。

## 快速修改和完整验证

完整回归需要检出锁定的协议子模块、Python 3.10+ 和组件依赖。组件锁定的依赖要求 Rust 至少 1.88。开发机可先按[验证入口](docs/validation.zh-CN.md)预取依赖。只检查核心用 `tools/check.sh core`。

```sh
git submodule update --init --recursive
cargo check --locked --workspace --all-targets --message-format=json
cargo doc --locked --no-deps
tools/check.sh current
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example benchmark
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example periodic
```

[检查脚本](tools/check.sh)默认运行 `current`，覆盖 Rust 工作区和协议回归。`benchmark` 测量内存控制循环，`periodic` 额外统计唤醒、超期和被扣留的模拟写入。[实时内核与跨目标验证](https://github.com/genglyu/weftlark/blob/main/reports/validation/rust/README.md)记录迁移时的条件。

## 其他语言和物理仿真

- [C++ 对照构建](https://github.com/genglyu/weftlark-cpp)支持单独安装、回放、FTLC 和 clang-repl。
- [Python 研究包](https://github.com/genglyu/weftlark-python)提供独立读端和联合回放。按[版本选择说明](docs/repositories.md)初始化子模块后，从 Python 仓运行 `tools/check.sh integration` 或 `tools/check.sh records`。
- [MuJoCo 和 Omniverse Kit](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)可选用 Rust 原生绑定。运行[直线推送实验](https://github.com/genglyu/weftlark-python/blob/main/docs/simulation.zh-CN.md)需另备仿真环境。

## 研究边界

织翎的名字取自鸟衔枝筑巢和人用熟悉针法织出新花纹这两个画面。长期目标是从少量示范理解意图，通过练习减少指导，在条件变化时重新观察或求助。当前包括合成轨迹、接触仿真和有限的局部规则提取，尚无通用训练、真机验收、分布式互锁或端到端实时保证。平台须自行验证最终写入、物理退出和测量可信度。
