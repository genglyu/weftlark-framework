# Robo Harness 怎样验证模型提出的动作

2027-01-01 · [作者与控制宿主](robo-harness.zh-CN.md) · [Rust 离线例子](../examples/rust/wire/plan_review.rs) · [接球对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/reaction/README.md) · [最终写入端](use2.zh-CN.md)

**建议把独立验证和持续否决放在织翎 Robo Harness 的核心。** 模型有权在隔离环境中写程序、找反例、提议改规则。现场由接收方决定用哪一版规则解释方案、允许哪一段动作、何时收回。已经内化的程序、神经策略、远程建议和人工下发的普通动作走相同的保护路径。独立保护始终可以介入。

## 公开项目分别解决什么

下表比较有公开设计、实现或评测的代表性工作。各项目对 harness 的用法不同，不能从项目名推断有安全保证。数字取自对应作者的特定任务，未在织翎复现，不构成市场份额或性能排名。

| 方向 | 代表工作及证据 | 织翎需要回答的问题 |
| --- | --- | --- |
| 让编码智能体直接操作机器人 | [Qu 等的 RoboHarness](https://github.com/BinceQu/RoboHarness)把机体参数、传感记录、工具源码和技能放进可编辑工作区。作者允许智能体更换工具、自己求逆解和生成关节动作。[论文](https://arxiv.org/abs/2610.14018)还研究了跨机体训练 | 即使作者完全重写工具，平台还能检查每条会影响现场的输出吗？ |
| 接入异构设备 | [XR Harness](https://github.com/X-Square-Robot/xr-harness)用 RAP 发现能力、取得观测、查询执行状态。控制端组合 VLA、导航、直控与遥操作，另有完成检查和场景监视。[宇树 RobotSkills](https://github.com/unitreerobotics/unitree_robotskills#safety)按技能说明限制与现场责任 | 已发现的端口有什么独立证据？谁在设备更换后重新核对标定、反馈和许可？ |
| 组合与交接 | [Huang 等的同名 RoboHarness](https://arxiv.org/abs/2607.18060)用能力记忆选择异构策略，处理前一个策略结束状态与下一个起始条件的差距。[RoboHarness-Zero](https://arxiv.org/abs/2611.30550)让上层监视进展，先改指令，必要时用短程序纠偏，细动作仍交给冻结的策略 | 谁能证明当前状态还容许接手？高层答复来晚时谁负责继续维持或恢复？ |
| 学会更好的工具与技能 | [DexHarness](https://arxiv.org/abs/2612.42300)用执行轨迹提炼通用工具，再并行形成任务策略，合入技能库。[Harness²](https://arxiv.org/abs/2611.41846)让编码智能体在仿真中构建局部视觉定位器和学习型控制技能 | 经验经过哪种转换？新机体能保留哪些部分？谁锁定独立复测与回退基线？ |
| 记账与验收 | [RegenHarness](https://arxiv.org/abs/2609.27612)分开模型提议、控制器终止与已证实的进展。执行历史支撑复核，恢复有预算，改配置要经过回归和授权 | 如果只看见最后状态，能否证明走过了要求的过程？缺证时谁还占着资源？ |
| 分层保护 | [Gemini Robotics](https://deepmind.google/models/gemini-robotics/responsibly-advancing-ai-and-robotics/)分别讨论语义、物理和运行保护。[Kim 等的 ICML 立场论文](https://proceedings.mlr.press/v306/kim26cb.html)主张分开监视与干预 | 知道有危险后，还有谁能及时阻止它？ |

### 最接近安全围栏的几种做法

1. **把任务翻译成可以核查的约束。** [SafeGate](https://arxiv.org/abs/2604.05427)从自然语言提取属性，用确定性规则检查指令，再用不变量、前置条件和中止条件监视任务。[SENTINEL](https://arxiv.org/abs/2510.12985)用时序逻辑分别评价语义理解、行动计划和运行轨迹。后者是评测工作。两者都提示一个上游风险，漏译了“始终托住容器”时，验证器完全可能正确证明一份过弱的规约。已知的设备、人员和工艺限制应由受信方独立注入。
2. **给作者返回可复算的反例。** [NVIDIA OpenShell 的 Rust 与 Z3 原型](https://nvidia.github.io/OpenShell-Research/dev-notes/posts/2026-08-07-formal-methods-ai-generated-robot-actions/)检查模拟抓放路径，返回冲突位置、约束和可选修改。现场条件改变时重算。作者明确限定了原型的范围，当时尚未实现整段执行的连续监视。这与控制作者的文件、网络、进程权限是两项独立工作。
3. **干预规划过程。** [SafeHarness 第 4 节与表 3](https://arxiv.org/pdf/2609.20822#page=8)把运输路径和最后接触分开处理。在 SafeLIBERO 的 32 个仿真任务、每任务 10 个种子上，GPT-6-Astra 加技能记忆和冻结 VLA 时，任务成功且障碍未超限移动的比例为 18.8%。再加路径与接触处理后为 78.1%。后者单算任务成功为 81.2%，单算障碍未超限移动为 91.9%。该基准看障碍是否曾移动超过 1 mm，无法推出无接触、无伤害或符合现场规范。这个实验也同时改变了规划方式，不能把增益全部归于最后一次否决。
4. **在模型之外观察和介入。** [SaRA](https://github.com/Sven-Schepp/SaRA)根据人体关节状态计算可能占用区域，结合机器人可达区域与预先准备的退路。[Nav2 Collision Monitor](https://docs.nav2.org/rolling/configuration_and_development/configuration_guide/core_servers/collision_monitor/configuring_collision_monitor_node/)在规划器之外依据传感器限制运动，文档明确未给出硬实时安全认证。[NVIDIA Halos 外部感知蓝图](https://github.com/NVIDIA/halos-outside-in-safety)用工位相机增加独立视角，公开版本限定在原型和集成验证。另一台相机仍可能共用同一套错误外参或时钟。

## 在织翎里怎样划分责任

下列是现有协议的组合建议。**交付、行为选版、本次使用、事后验收分别作决定。** 本文不增加基础报文，也没有把下列各项宣称为已连通的通用安全系统。

| 时刻 | 谁检查什么 | 织翎已有入口 |
| --- | --- | --- |
| 提交前 | 任务所有者固定允许效果、禁止状态、对象、必要来源、预算和退出条件。现场规则与作者工具分权，任务本身含糊时先澄清或再观察 | [Authoring](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md)、[工业应用约束](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md) |
| 收到作品 | 接收者限定可解释的格式、坐标与单位、技能版本、每条分支、等待上限和副作用。能识别的名字也要核对是否绑定了预期实现。任意代码留在独立构建和试验环境 | [程序化技能](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md)、[Routine](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/routine.md)、[学习](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md)、[Lock](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) |
| 形成候选 | 领域检查器根据实际工具、载物、全身、当前状态集合和误差，核对全段、交接状态及失败分支。必要时求解、推演、换视角、缩小动作或重规划 | [适用性](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/adaptation.md)、[推演](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md)、[交接](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) |
| 最后可阻止写入时 | 宿主重查原件、已选成员、时钟代次、撤销、当前事实和检查到生效的覆盖。只允许唯一写入者消费本次候选。重规划、改速、换机或旧证据失效都要复核 | [能力](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md)、[成员](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/membership-v1.md)、[Use 2](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) |
| 动作期间 | 本地维持闭环并独立监视。如果等待下次复核就来不及恢复，现在就转入该相位核准的保护方案。夹着负载、支撑身体和空载滑行需要不同处置 | [采样](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md)、[在途效果](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/residual-v1.md)、[Rust 宿主](use2.zh-CN.md) |
| 结束后 | 独立核实是否写入、机构是否响应、对象和过程是否合格、资源能否释放。持续受力或通道仍有在途动作时保留责任 | [信息流](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md)、[执行与效果](routines.zh-CN.md)、[联合工位](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint.md) |

**允许探索的范围可以很宽，在线核验的对象必须具体。** 模型可以在工作区任意设计求解器。若它输出已知动作原语的组合，受信端解析参数、分支和最长持续时间。若它输出一份全新的控制器或感知模型，先作为待验版本交付，在隔离环境验证依赖和可用工况。无法解析的动态调用、未声明副作用、证据不足或求解超时均不能推进普通动作。仿真可以提供反例，有限次成功不能覆盖全部扰动。工作区、检查器、执行器共用一个错误模型时，分成三个进程也不能获得三份独立证据。

建议每次交付一份可重放的**检查记录**。把原方案及实际解释后的动作、规则和检查器版本、本机与环境证据、检查时刻、有效范围、所用假设、逐项结论、首个反例和仍须持续监督的条件绑定在一起。结论针对明确命题。`fail` 给出已知冲突，`unknown` 指出还缺什么，`pass` 只覆盖已查项目。允许模型依据反例再提案，不能让它删除检查项。检查器提出限速或改路径后，要重新验证改动后的时序、负载保持和交接条件。

### 一条路线怎样被否决

[参考程序](../examples/rust/wire/plan_review.rs)只读合成的二维直线段列表。下列示例从框架仓根目录运行。

```sh
cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example plan_review
cargo test --manifest-path examples/Cargo.toml --locked --release --features wire --example plan_review
```

模型侧数据只有 `{"skill":"slide.xy.1","to_mm":[[100,0]]}`。固定起点为 (0,0)，目标是 (100,0)。受信侧另给圆形禁区中心 (50,0)，半径 10 mm，工具半径 4 mm，跟踪偏差上界 1 mm。检查器拒绝未知键、重复键和非整数坐标，按最近点计算整段到圆心的距离，连相切也否决。局部预算为 1,024 字节、16 段，与协议可接入的轴数无关。

| 输入变化 | 可重放的结论 |
| --- | --- |
| 直达目标 | 两端距离都为 50 mm。第 0 段走到 1/2 时距离为 0，落入 15 mm 排除范围，返回 `fail / exclusion` |
| 先到 (0,20)，经 (100,20) 再到目标 | 最小距离 20 mm。假定最迟 2 ms 启动，每段 100 ms，从 0 ms 检查最晚 302 ms 结束，早于证据截止 400 ms，仅该几何和时间命题通过 |
| 同一绕行方案，禁区中心改为 (50,10) | 复查时第 1 段距离只剩 10 mm，拒绝。方案摘要相同不会保留旧结论 |
| 原禁区，等到第 98 ms 才检查 | 最晚结束恰逢排他截止，缺少全段覆盖，返回 `unknown / coverage` |

四条结果全部是 `permit=false`、`actual=null`。例子假定坐标、起点、线性插值、静态场景、时长与偏差界可靠，未建模整机动力学、人体、制动、跟踪控制或持续互锁。它没有接入设备或签发 Use 2 许可。上表的时间数字与下面接球试验无关。

## 为什么更快有时也更准

能改变结果的是**从新证据可得，到物理动作有效改变之间的时间**。把传感、排队、计算、核验、传送、下一次可改动作和机构响应按真实先后关系计入。并行阶段按关键路径核算。控制器即使每毫秒输出一次，若提前排好且不可取消的动作还有 100 ms，新观测也可能要等 100 ms 才起作用。

- [Physical Intelligence 的 RTC](https://www.pi.website/research/real_time_chunking)在本段动作执行时准备下一段，约束衔接。作者报告减少等待、提高吞吐。扣掉等待后，有些任务最终得分很接近。
- [FASTER 第 5.2 节及附录](https://arxiv.org/html/2603.19199v1)同时考虑首个动作何时可用、上段还要执行多久。真机乒乓球对照中，提前反应给调整拍面和挥拍留下时间。每种设置的乒乓球试验规模小，比较的是任务得分。
- [DexSkydive](https://gulucaptain.github.io/DexSkydive/)在 MuJoCo 转笔中报告，界面逐笔画曲线为 0/20，发送语义命令并由本地模型每 20 ms 更新曲线为 20/20。局部还有冻结的残差策略纠正接触。[论文](https://arxiv.org/abs/2612.30130)同时改变了控制表示和反馈方式，不能把差异全部归给频率。

如果策略、观测和执行机会相同，更快得到结论的一方可以等到合适时刻执行。它也可以把余量用于补拍、复核或挽回。若慢版本本就赶得上，成功率可能不变。若以跳过必要取证换速度，或把物理动作整体提前，反而可能损失成功和过程余量。见[织翎 19 组对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/reaction/README.md)。

**优先把昂贵且稳定的工作移出控制周期。** 离线形成已核准的动作、适用域、失效守卫和可用退路。本机根据当前证据选择和否决。上层并行探索下一段，只在本地仍有时间复核、转入和恢复时接续。测量时同时报告全体任务中合规且验收完成的比例、超时、缺证、误放行、误拒、干预后恢复、采样至生效的尾时延及单位时间合规完成量。若未观测到实际生效，单列就绪和写入时延。测得的高分位不能代替最坏情况保证。
