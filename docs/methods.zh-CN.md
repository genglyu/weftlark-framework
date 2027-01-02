# 推演方法也可以演进

[选择原则](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/methods.md) · [Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) · [Rust 选择器](../src/rehearsal.rs) · [滑台与队列](../examples/rust/wire/method_choice.rs) · [独立复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/methods/README.md)

**织翎可以把反复出现的推演问题交给一段更便宜的程序。** 例如，规划器多次询问同一滑台伸出后还剩多少间隙。智能体可以分析任务，提出直线运动的几何公式，给出适用条件和反例。接收者负责核实这些条件和误差界。预测一旦超出程序的能力，可以另选方法、补观测，或放弃本次建议。同一个选择器也可以判断计算作业能否如期完成。

现有的 [MuJoCo 与 PhysX 推演](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/README.md)仍可用于动力学问题。这里不启动物理引擎。对照的是两种计算安排，也没有让智能体重新编写通用模拟器。

## 从 Heuristic Learning 借鉴什么

翁家翌在[原文的围棋与机器人章节](https://trinkle23897.github.io/beating-neural-nets/)讨论如何把反复搜索得到的经验保留到下一次。可以让智能体改写执行策略，也可以让它发现某类问题只需检查一个不变量，或在哪些条件下值得继续搜索。后一种改进直接作用于推演开销。

同一篇文章中，不同任务的习得条件也有差别。[转笔任务](https://trinkle23897.github.io/beating-neural-nets/prompts/unitree/TASK.md)对示范、外部奖励和优化方式作了明确限制。[复现附录 A.4](https://trinkle23897.github.io/beating-neural-nets/)则说明，其他 MuJoCo 策略的开发中用过轨迹拟合、进化搜索和策略梯度调参，部分起点曾用于选版。织翎分别记录**谁如何改程序、程序运行需要什么、哪些测试没有参与改写**。执行时不调用大模型，不能据此推断练习阶段没有训练或搜索。

## 运行示例

```sh
cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example method_choice
cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example method_choice -- --revised
```

每行保留 `snapshot`、方法说明 `recipe`、实际尝试 `attempts`、轨迹 `trace`、标准 Forecast 1 `packet` 和接收方 `review`。两次运行都用 1 ms 的粗算、4 ms 的精算和 1 ms 的后续预留。这是**人为指定的逻辑成本**。安装绑定也只是合成引用，没有执行授权。

| 例子 | 第一版 | 修订版 |
| --- | --- | --- |
| 可用 106 mm，量具 100 mm | 名义范围足够，通过 | 同左 |
| 可用 102 mm，量具 104 mm，截止 7 ms | 先粗算再查量具，不通过 | 同左 |
| 可用 102 mm，量具 102 mm | 两种方法均跨界，未知 | 同左 |
| 可用 102 mm，量具 104 mm，截止 6 ms | 粗算后剩余时间不足，未知 | 直接复算，不通过 |
| 量具 111 mm，已知与原覆盖矛盾 | 旧问题失效，不给建议 | 同左 |
| 名义偏差无依据且无量具 | 跳过两种方法，未知 | 同左 |
| 三件作业需 2、5、8 ms，限时 16 ms | 先按件数估算，再求和，通过 | 直接求和，通过 |

程序先固定一份顺序。原版用廉价方法初筛。看到粗算常常跨界，编码智能体改写了选择条件。新版本对这类队列直接精算，几何问题在只够完成一次精算时也优先保留这次机会。其他情况下仍然允许按预算选择可用方法。新旧版本分别锁定在 `query.method` 中，计算公式、误差界、评分规则和输入快照保持一致。修订版在原网格重放属于开发回归。不同工作负载是否仍有收益要另测。

## 为什么一份 URDF 不足以证明几何余量

[滑台文件](../examples/methods/slide.urdf)只有一根沿 +X 的移动关节和一个刚性盒形碰撞体。关节范围 0 至 200 mm，工具碰撞体中心在 50 mm，沿轴半长 50 mm，名义前缘距关节 100 mm。独立脚本从 XML 重算并核对文件摘要。移动关节定义可参阅 [ROS 的 URDF 教程](https://github.com/ros2/ros2_documentation/blob/rolling/source/Capabilities/Simulation/URDF/Building-a-Movable-Robot-Model-with-URDF.rst)。

在没有转动、偏摆和形变的直线单调运动中，最小余量出现在最远伸出位置。`free_mm` 是该位置从工具安装点到挡板的轴向距离。例中允许余量为零，判断量为 `free_mm − 工具实际长度`。名义长度的 ±4 mm 和量具的 ±1 mm 都是外部假设。量具值已在快照中冻结，精算时不会偷看实际长度。这个简化只回答一维几何问题，不判断真实设备能否制动或操作是否安全。

当两种求解器共用同一份错误几何，增加计算量未必带来新信息。检查已知不一致可以发现一部分超界。如果可见记录相同而真实间隙有正有负，只有改变观察条件、缩小适用范围或改变动作，才有机会消除歧义。把这种反例交给模型作者比重复跑同一条轨迹更有用。

## 接到自己的推演器

1. **先固定语义。** 给每个候选和条件分支定义一个 `Question`。`job` 绑定原问题和分支，`domain` 绑定拟估计的量、模型与工况、单位、快照适用依据和误差来源。允许范围用闭区间。时刻属于执行时钟，迟到不延期。
2. **把可替换方法列为数据。** 每个 `Method` 记录已安装方法的内容标识和受信端确认的 `Coverage`。无法核实范围和耗时就保留 `None`。样本最大误差和模型自报置信度不足以充当保证。把应用方法注册为本地函数、进程、远程服务或引擎适配器。具体传输不进入选择逻辑。
3. **由宿主推进一次会话。** `Review::new` 只借用固定表，核心不分配堆内存。首次调用 `advance(now, current, Event::Poll)`。只有 `Step::Try(ticket)` 可以启动一次隔离计算。`Waiting` 时继续计时并接收失效通知。`advance_with` 可将未证实、域不符和时间不足分别记账。每次发起计算前仍要重读时钟并检查许可和当前问题。
4. **核实结果。** 保存计算的原始轨迹，让 `Event::Reply` 带回原票、预测区间和轨迹标识。方法明确没有结论时交回 `None`。并发撤销、换代和证据失效须在宿主串行处理，不能把旧答复换名送入新请求。`Review` 不重开轨迹原件，宿主核实内容和发布者。
5. **把结论带回完整问题。** 只用单个方法有依据的误差范围判定，矛盾保留未知。将 `Step::Done` 的判定纳入原分支，整批仍由 [`forecast::check`](../crates/wire/src/forecast.rs) 或 `PendingReview` 复核。结束后再次提交只得到 `Closed`。计算结果无权充当传感器观测、控制指令、任务验收或退出见证。
6. **留存修改依据。** 记录为何改、假设能否覆盖旧任务、每次调用成本、放弃与误判数。若控制程序也变了，做[交叉复测](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/methods.md)。经实测发现误差超界，先撤销依赖这条界的判断，再把反例交给新的练习过程。学习可以改变方法和选择顺序，不能擅自降低验收要求。
