# 用简单规则组合基本动作

[协议与样例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/routine.md) · [核心](../src/routine.rs) · [装载器](../crates/wire/src/routine/table.rs) · [运行示例](../examples/rust/wire/routine_pick.rs) · [复核记录](https://github.com/genglyu/weftlark/blob/main/reports/validation/routines/README.md)

局部动作可以自己处理已获准的短时纠偏。若物体已经滑落、要改从落点拾取，交由[任务层重新选择方案](task-recovery.zh-CN.md)。它可以再次调用本页的夹持程序。原动作的失败、在途责任和已花时间继续保留。

**智能体写程序，局部按已核准的版本行动，独立观察者检查实际发生的事情。** 这是织翎推荐的一种技能习得方式。程序和所用的参数可以一起演进。没有练习过程的固定程序也能使用同一接口。

## 跑一次

从框架仓库根目录运行。需要已经获取 `protocol` 子模块。示例只写内存，不连接模型、外设或仿真器。

```sh
cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example routine_pick
```

八个案例都经过 `Resource` 的同三笔写入。前两笔闭合，第三笔抬升。输出的 `checks` 每项依次表示**执行器运动和局部效果**，`local` 是组合器状态，`task` 是独立任务判定，`phase` 是资源当前阶段。

| 案例 | 第三笔之后发生了什么 | 处理 |
| --- | --- | --- |
| `stalled` | 写入和回执都在，升降轴没动 | 请求检查执行器 |
| `empty` | 升降轴到位，夹力和物体高度均未达到 | 转到预置失败边求助 |
| `missing`、`conflict` | 图像缺失，或夹力与高度相反 | 分别报未知、冲突 |
| `unverified` | 局部通过，没有工位复核 | 任务未知 |
| `wrong_part`、`slip` | 工位在 13 ms 看到另一件，或目标已经掉落 | 任务失败 |
| `held` | 工位看到指定件仍在要求高度 | 本例任务通过 |

前三次写入分别在 2、6、10 ms，独立局部复核分别在 3、7、11 ms。工位只验 13 ms 这一时刻，示例中其余历史和约束检查固定通过。没有提供退出证据，所有案例仍保留占用。若要保证整段持续受控，应另外检查[连续条件与保护](use2.zh-CN.md)。

## 让智能体从一条失败记录改程序

翁家翌在 [Heuristic Learning](https://trinkle23897.github.io/beating-neural-nets/) 中提出以反馈迭代策略代码。对织翎有用的分工是把分析、搜索和重写放在练习阶段，让接收者决定哪一份程序值得保留。[转笔附录](https://trinkle23897.github.io/beating-neural-nets/#zh-appendix-unitree)中的小程序只在起手观察笔，评分器能看见后续轨迹。织翎另给运行端一条独立监督路径，异常时能中断。两者的任务与观测条件见[资料对照](https://github.com/genglyu/weftlark-protocol/blob/main/research/program-sources.md)。

本轮给编码智能体一条合成反例。第一次闭合后间距只缩短 100 µm，力读数因单帧干扰到达 45 mN。[原规则](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/routine-example.json)看到力达到 40 mN 就抬升，执行器动了，物体却留在原处。事先冻结的留出条件没有交给作者调参。

[修订程序](../examples/routines/confirmed.json)把相机给出的累计间距变化 `gap_um` 加到决策输入。保留原有在场、对准和过力否决，随后执行下列判断。

```text
力 < 40 mN                → 闭合一拍
间距已缩短至少 160 µm    → 抬升一拍
力 ≥ 60 mN                → 求助
其余                      → 闭合一拍
```

最后一条只在本合成夹具预先允许继续闭合时成立。这些值没有现场效力。两版共用同一对基本动作、相同验收项及效果阈值。新增信号意味着新的接线需求，只有三路输入的旧端口不能直接装载四路程序。不能用指令推算出的间距冒充相机。

[56 组配对复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/routines/feedback/README.md)中，修订版比原双确认版多挽回 3 组，未发现同一指标退步，多用 4 笔模拟写入。第三帧脉冲仍可能让它提前抬升。错误物件和末次观察后滑落需要不同的证据。此例保留这份候选供复核，不自动选为默认行为。

## 两种接入方式

**直接用规则表。** `weftlark_wire::routine::Library::load` 在控制周期外解析一个纯 `program` 对象，核对由受信安装提供的规范化摘要。`table()` 建立借用视图。`Table::start` 核对输入表、轴表、名称顺序、单位、节拍、时钟、上下文、代次下界和指令初值范围，再检查所有引用与传感器要求。长名称要与设备和证据适配器共用同一个 `Names`。原始文件的制品摘要与规范化程序摘要用途不同。宿主仍须按 [Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) 确认实现、标定、技能身份和委托。

**提供自己的基本动作。** 使用 `weftlark::routine::Primitive<S>`，只实现参数校验和基于已观测输入、前次指令生成本次候选。将本地实现与内置的 `Approach` 放进应用自有的枚举，建立 `Action`、`Node` 和 `Program` 表，交给 `Machine::start`。动作表固定各自的执行、结果传感条件，规则表按索引调用。自定义动作须单独绑定实现及参数，需另约跨语言等价口径。不能把任意程序当作上述数据表互读，也不要让未经审核的生成代码直接访问设备。

两个入口都沿用以下流程。

1. 一次委托绑定一个 `Run` 和不可替换的程序。前次设定值来自最后确认的指令。用调用方的原件标识存储拒绝重复采集，空间不足求助。只有确认独占、现场否决、适用范围和写入期限后才能执行。
2. 用同一份 `Observe` 驱动资源与局部程序。`advance_with` 可记录访问过的节点。`Call` 的 `Proposal` 依次交给 `Propose`、`Commit`。平台仍检查限幅、步长、观测有效期和撤销。若实际写入方拒绝、失联或结果不明，应阻断待写、停止该局部流程并保持独立监督。
3. 对有明确写入的调用，传入原 `Write` 和本轮标识。`Wait` 期间独立收集执行与结果通道的原件。数据要来自所选设备、当前对象、本笔动作和允许时间窗。主循环继续检查时钟、失效与保护。读数齐备或明确缺失后一次提交 `Effect`。`Next` 只给下一节点，仍需获得新观测。
4. `Ask` 使本轮局部程序停止。宿主按当前权限请求注意或执行保护。`Finish` 只向资源申请结束，之后仍需由独立角色核实目标与约束。两种状态都不会自动释放占用。不得因服务重连重放旧票或恢复已停的本轮。
5. 回放时 `review` 假设输入已由可信适配器对齐。接入外部档案时用 `review_with_originals`，回调必须打开原件，逐项核实来源、用途、对象和实写关联。默认命令行只检查合成投影，不能证明传感器的独立性。运行时的身份认证与保护仍归宿主。

## 可以估算哪些成本

修订版每帧至多比较六次，调用一次基本动作，生成两轴指令。每个动作最多核查三个读数，五次调用最多保存十五个原件标识。`Inline` 可按部署容量使用无堆内存的核心。`Dynamic` 允许动态维数，构造新向量时可能分配内存。离线读取、JSON、摘要和日志开销要另外计算。核心在已用原件中线性查重，单次最坏扫描与当前历史长度成正比，长任务需单独核算。时限、保护响应和硬实时性仍要在目标平台验证。

想复用旧结果时，先区分[保留判断、预测难度和择时收益](https://github.com/genglyu/weftlark/blob/main/reports/validation/routines/hand/README.md)。能把一项判断精确改写成整数程序，不足以证明可以少装一个传感器、减少监督或多给一项控制权。
