# 用成品引擎做脑内推演

2026-12-29 · [Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) · [控制与验收](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/simulation.zh-CN.md) · [推演器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/sim/rehearsal.py) · [逐场](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rehearsal/runs.csv) · [逐批](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rehearsal/predictions.csv) · [学习试验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rehearsal/learning.csv) · [版本记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/rehearsal/history.json)

**任务前可以先试几种解法。执行途中可以因误差过大再想一次。熟练后允许直接执行。** 织翎负责限制谁能发问、可见哪些输入、谁能恢复动作、如何保留经验。物理推进使用现有的 MuJoCo 或 Omniverse Kit 中的 PhysX。接入其他引擎只需实现相应任务的初始化、推进、读数和版本描述，保持可观测量与单位的对应关系。该导轨例子使用 `reset(fixture)`、`advance(target_um)` 和可选的 `advance_many(targets_um)`，其他任务可以有自己的接口。

**后续对照**　这里早期试验的宿主能读到场景参数，运行名也含条件。要检验仅凭传感器能否做决定，请用[独立接收进程和纯读数回放](sensor-view.md)。两批记录分开计数。

## 两个世界

| 角色 | 输入与产物 | 如何隔离 |
| --- | --- | --- |
| 执行环境 | 试验方设置工件和阻力，平台按已放行的设定值推进，独立仪表验收 | 每个实验有新的运行绑定。控制路径只使用实际采样，仿真真值在运行结束后评分 |
| 内部推演 | 已经施加的目标、已测编码器读数、采样周期和校准误差。返回候选、预测轨迹、评分、假设和拟合偏差 | 每条分支重置模型。MuJoCo 另建 `MjData`，只共享只读模型。PhysX 在独立 Kit 进程为每条分支重建 USD 场景。预测没有执行端引用 |
| 验收与回放 | 发问时刻、快照、模型、分支、许可、动作、反馈和最终判据 | Rust 与 Python 分别复核 Lock 1、Forecast 1 和执行事件。回放只比较目标与时间都吻合的已执行前缀，首个不同指令处截断 |

任务设置见[原推送试验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/simulation.zh-CN.md)。物理步长 1 ms，控制周期 10 ms，工件质量 0.35 kg，初始间隙 10 mm，无初速，执行侧两项偏置为零。内部模型总以阻力系数 8 N·s/m 起步，无法读取执行环境的实际系数。发问后以输入历史逐个试算 8、28、44、56，按编码器均方根误差选解。拟合误差超过 1,000 µm 时，基础版放弃，另行装载的扩展版允许试 68、80、92、96、100。这个误差限是实验经验值。估计量为有限假设中的一个点，没有后验概率保证。

局部程序每拍最大步幅为 2,400、1,600、700 µm。扩展版另有 500 µm。推演各个程序走完余程并再静置 40 拍，根据误差、速度和预警限剔除不合格候选，再选择所需拍数最少的一项。运行中要额外预测一拍复核等待。模型、步幅、触发预警与验收规则均预设。实体设备、真实负载和跨任务泛化尚未验证。

## 12 场双引擎试验

三种组合各用完全相同的四个条件，没有随机抽样。运行名按执行引擎、推演引擎、条件排列。这是可复查的机制试验，不能据此估计实际成功率。

| 条件 | 实际系数 | 每种组合的行为 | 三种组合 |
| --- | ---: | --- | --- |
| nominal | 8 | 任务前选 normal，执行中无求助 | 3 次成功 |
| heavy | 45 | 第 16 拍触发，在第 19 拍回答，第 20 拍复核后改 gentle | 3 次成功 |
| shift | 96 | 第一次误以为 56 可以解释，改 gentle。第二次拟合超限，放弃建议，求助到期 | 3 次未知，无放行 |
| replan | 96 | 扩展版第二次求助时增补假设，估为 96，复核后改 fine | 3 次成功 |

**高阻力时的预测偏差**以 µm 表示。前两列对比发问时同一段 19 拍历史的拟合。第三列是下一段首次得到的新观测，覆盖一拍等待和 150 拍动作。两类指标分开计算。

| 执行 / 推演 | 先验 8 的历史误差 | 估计 44 的历史误差 | 后续 151 拍预测误差 |
| --- | ---: | ---: | ---: |
| MuJoCo / MuJoCo | 1,665 | 35 | 78 |
| MuJoCo / PhysX | 1,677 | 41 | 78 |
| PhysX / MuJoCo | 1,666 | 46 | 78 |

在 `shift` 条件下，第一次拟合历史的误差约 0.58 mm，后续真正执行的 31 拍误差却约 2.38 mm。新的偏差再次触发求助。对早期短历史拟合得好，仍可能预测错后续接触。

### 推演耗时

实验按仿真时钟同步推进。运行中求助总窗口 120 ms，发问前经过 30 ms，余下 90 ms。单独量取本机从拟合到双方检查完成的耗时，包含归档与接口开销，排除引擎冷启动和事后回放。用 `issued_ns + elapsed_ns` 替换到达时刻，在独立副本上再次通过两个检查器。该计算不改变原场景的时钟或动作。

| 内部引擎 | 运行中批次 | 本机耗时范围 | 中位数 | 计入这些耗时后过期 |
| --- | ---: | ---: | ---: | ---: |
| MuJoCo | 10 | 7.98–45.13 ms | 31.56 ms | 0 |
| PhysX | 5 | 208.44–1,060.36 ms | 643.88 ms | 5 |

PhysX 在本机以 CPU 刚体动力学、Kit 容器和跨进程批量调用运行。两条路径的宿主环境、进程开销和样本数不同。上述数据只用于判断这次配置是否赶得上窗口。执行时间持续流逝的系统需独立推进超时处置，实时读取本地时钟。可把高成本模型用于预研或允许停等的任务，保留便宜的局部检查。直接拿同步实验的成功当作实时结果会高估能力。

## 从推演中学到什么

[学习实验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/remember_rail.py)另用 MuJoCo 的两个实例执行 38 场。一次恢复后，局部程序用预警前两拍的实际跟踪误差、恢复后三拍的实际步幅提取规则。触发值为 **8,580 µm**。目标与编码器差值达到该值且未超过 9,500 µm 的预警线时，由 normal 换为 gentle。选取前两拍的算法与备选程序由人给定。上层不能直接写入局部记忆。

- 先在 41、45、49 三种阻力独立试用，随后固定比较计划。留出种子 `3141501–3141508`，每个种子各有普通和高阻力一对，共 32 场。两组都从已知 normal 起步，按相同的随机间隙、质量、阻力和传感器偏置配对。
- 两版都是 16/16 成功，未知 0。运行中推演与求助从 8 次降至 0 次。普通条件下的指令数不变。总下发拍数从 2,094 增至 2,112。更少的高层计算没有消除局部观测成本。
- 经 Learning 1 复测只换 `memory`。从存储中重开，按本次台架声明检查适用范围，缺失或不匹配即拒绝默认装载。另用系数 46 各跑一次，采纳后零求助，回退后一次求助，均通过。默认变化不改动已有运行。
- 台架声明是离线试验输入。部署时还需要独立可信的范围证明。不同物体、标定、引擎或不能观测的条件须另评估。

## 复现

使用当前协议子模块、Cargo 发布构建和带 MuJoCo 3.10.0 的 Python。每次指定新的输出目录。本机还使用 Isaac Sim `6.3.0-rc.22+release.62219.24a273b0.gl`，容器本地 ID 为 `sha256:7c1caf570b36406db126cf1ba1627b4cd22d43607dc66e59cdb8cda8b65aa94a`。仅在已有许可且已配置的[离线容器环境](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/simulation.zh-CN.md)中加入 `--physx`。省略它会只跑四场 MuJoCo 实验。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --workspace --release
python3 -B -m examples.rehearsal --output build/rehearsal --physx
python3 -B -m examples.remember_rail --output build/learning
python3 -B -m examples.check_rehearsal build/rehearsal
python3 -B -m examples.check_rehearsal build/learning
git --git-dir=build/learning/history.git log --graph --all --oneline
```

本轮保存在 `build/rehearsal-check/{joint2,history2}/`。模型版本显式登记本次引擎的实现文件、拟合与推演算法，另行锁定规划端、接收器和三个执行及核对程序。运行绑定区分先推演与直接启动的程序，包含目标和截止时间。收窄版本依赖后复跑，与上轮 50 场的执行轨迹和协议事件逐项相同。本机原始对象包括逐拍观测、完整控制记录、快照与各候选的预测。仓库只保存汇总。Rust 及 C++ 分别离线回放全部 50 场、核对 38 批推演关联。C++ 只复核基础与 Scope 1 事件。重建可执行文件和重新计时会改变部分内容摘要。
