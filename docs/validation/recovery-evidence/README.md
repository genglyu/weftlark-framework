# 物件掉落后，哪一次观测还能改变选择

[接收端接入](../../task-recovery.zh-CN.md) · [协议中的判断方法](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/recovery-evidence.md) · [前一轮盲测](../task-recovery/README.md) · [试验设计和修正](PLAN.md)

**建议把“什么时候留下什么证据”随补救流程一起保存。** 在这个一维合成台架里，物件搬到一半掉落时，一份出发前的读数能让接收端核实一部分原本无法判断的方案。首次还没搬动就失败时，这个办法完全用不上。若把整段可证作为唯一的处理办法，两批各有 71 个原本能交付的任务会被挡在原地。

## 同一落点，为什么会有不同结果

[两对反例](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/twins.json)单独构造，未计入下文随机批次。物件从 100 mm 出发，同一次抓取和搬运后落在 136 mm，目标为 180 mm。身份、许可、运动、位置、表面和接触六种当前观测逐项相同。固定的 V3 流程重新抓取，夹力 15.3 N，速度 10 mm/s。每对中都有一个世界送达，另一个在 156 mm 再次掉落。

1. **丢失了过去的区别。** 一个世界的摩擦系数保持在 0.625。另一个从 0.90625 出发，每毫米下降 1/128，到落点也为 0.625。若搬运前留有表面与位置读数，前者可以证明覆盖，后者只能保留未知。
2. **区别尚未出现。** 两个世界连出发前读数也相同。一个世界在下一段经过 150 mm 后摩擦系数突降到 0.25。若宿主错误地承诺衰减率恒定，两个方案都会通过。这是一次错误放行的反例。撤回模型保证后，二者均为未知。

[补采复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/twins_check.json)在首次搬运前实际付费读两次，落地后读六次。固定方案需要的最低摩擦系数向上取整为 0.310523。第一对只看当前时，终点可能范围都是 [0.010000, 0.670000]。加上早期读数后分别为 [0.470000, 0.670000] 和 [0.127777, 0.425556]。即使无法确定真实原因，也可以对一个具体方案做出有依据的判断。

## 同样的两次读数，放在什么时候

使用[原台架](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/bench.py)和[冻结的第三版流程](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/policy_v3.py)。本轮没有重新训练模型或让作者看到评分后改写策略。上一轮接收端能得到逐案的稳定性提示。本轮所有组只知道同一个模型族。摩擦量随物件实际行程按 0 至 0.03/mm 之间的未知恒定速率下降，最低 0.01。位置取整毫米，表面观测给出当前值加减 0.04 后舍入两位的区间。台架中这些区间包住真值。同地重复测量没有独立噪声。

两个种子各生成 160 项，按既有首次轨迹选出 144 个失败起点，包括常规 96 项、随运动衰减 24 项和预期停止 24 项。首次运输中掉落为其中的子集。主批 30 项中各有 16、6、8 项，复测 25 项中各有 16、1、8 项。其余失败均发生在首次运输前。正常组另有 8 项已经交付、8 项还未开始，均不计入 144 项。

| 做法 | 发生额外费用的条件 | 主批额外读数 | 复测额外读数 |
| --- | --- | ---: | ---: |
| A 当前现场 | V3 按原流程请求新读数 | 0 | 0 |
| B 同地重测 | 首次经过运输，失败后 V3 已经问到表面时，再读表面和位置 | 44 | 34 |
| C 事前留存 | 首次运输开始前读表面和位置，尚不知道是否会掉落 | 60 | 50 |

每次额外触发消耗两拍和两个费用单位，首次尝试与补救共用预算。B 和 C 的触发次数不同。C 对后续已失去许可的尝试也付了采样费。另对每批 8 项正常交付复放原首次轨迹，预取前后仍都完成，合计多花 16 单位。未开始的 8 项没有运输，不据此推算未来开销。

### 接收端怎样作答

[完整分组](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/results_corrected.json)中，主批为 20270302，复测为 20270411。通过、失败、未知仅评价已提出方案的承载条件。未提出方案的保留在总分母中。总费含首次尝试、采样及后续实际动作，限于每批 144 项。

| 批次 | 做法 | 提案 | 通过 | 失败 | 未知 | 获选后验收完成 | 总费 |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 主批 | A | 116 | 0 | 7 | 109 | 0 | 1,366 |
| 主批 | B | 116 | 0 | 7 | 109 | 0 | 1,410 |
| 主批 | C | 116 | 16 | 8 | 92 | 16 | 1,714 |
| 复测 | A | 119 | 0 | 5 | 114 | 0 | 1,341 |
| 复测 | B | 119 | 0 | 5 | 114 | 0 | 1,375 |
| 复测 | C | 119 | 16 | 5 | 98 | 16 | 1,679 |

C 的完成全来自常规运输掉落组。按全部首次运输中掉落计，分别为 16/30 和 16/25。A、B 没有进入物理重试。把 A 中未知的 109、114 份提案保持原夹力、速度、路线和阈值，假设精确测到了当前区间的最有利端点，仍各有 0 份可证明覆盖。这项[事后估算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/audit.py)只检验同地精测当前量能否支持原方案。

### 代价有多大

[同起点配对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/baseline.json)给 V3 同样的 C 起点和扣费后的预算，去掉新增整段复核，保留原模拟器的逐步检查与独立物理评分。每批 V3 都有 87/144 项完成，加复核后保留其中 16 项、损失 71 项、额外挽回 0 项。两种做法中，台架既有违规和最终持物余留均为零。这个工单允许在许可范围内掉落。若工单禁止落地，首次落地即违约。

| 首次状态 | 主批无新增复核 → C | 复测无新增复核 → C | 补救中掉落次数，主批 / 复测 |
| --- | ---: | ---: | --- |
| 运输中掉落 | 16 → 16 / 30 | 16 → 16 / 25 | 1 → 0 / 0 → 0 |
| 运输前失败 | 71 → 0 / 114 | 71 → 0 / 119 | 20 → 0 / 25 → 0 |

主批无新增复核总费 3,292，复测 3,301。C 总费较低也伴随大量停止。零次再次掉落不能单独作为提升的证据。

## 哪些值得换一种方法再做

[覆盖距离复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/prefix.json)固定力、速度和终点，逐一计算承载条件还能保证到哪个整数毫米。只看首次运输前失败的起点。下表按事后结果分组，不能在选择当时使用组名。中位数只计算有数值的记录，含 0。每行均有提案。

| 批次与对照结果 | 总数 | 起点未证 | 仅起点 | 1 至 4 mm | 5 至 9 mm | 至少 10 mm | 中位数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 主批错失完成 | 71 | 4 | 5 | 20 | 18 | 24 | 7 mm |
| 主批无新增复核时掉落 | 20 | 2 | 0 | 4 | 13 | 1 | 5.5 mm |
| 复测错失完成 | 71 | 7 | 4 | 20 | 14 | 26 | 8 mm |
| 复测无新增复核时掉落 | 25 | 2 | 0 | 8 | 7 | 8 | 6 mm |

两类都有较长的可证距离，单靠距离阈值无法把它们分开。下一项值得对照的是在支撑范围内试移、再次测量、继续或就地放回。要先证明在给定预算和权限下能停止与退出。此处没有执行这条替代路径。距离只描述单项承载条件，没有计入制动距离或授权。

## 复现和证据边界

从框架根目录运行，需初始化固定的协议子模块，并准备 Rust 工具链和 Python 3。只在 `build/` 下产生新记录，Cargo 使用正常的构建目录。

```sh
sh docs/validation/recovery-evidence/reproduce.sh
```

- [脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/reproduce.sh)构建[数值接收端](../../../examples/rust/wire/recover_evidence.rs)与 Recovery 1 读端，重放两对反例、三种采样做法、同起点对照和覆盖距离。比对五份归档。不同构建的可执行文件摘要、临时路径以及含墙钟耗时的对照原始文件摘要不参与跨机比对。
- [实验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/study.py)给 V3 一个固定的公开任务名。数值接收端只读取方法版本、共同模型假设、位置、表面读数与目标。分组、真实速率、种子和评分留在外部。新旧采样按原时间分别记录。模拟时钟每拍 1 ms，现场证据窗口 10 拍，获选后最多 20 拍。这些是离散模型的预算。
- [审计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/audit.py)核实完整初始公开输入 `initial.jsonl` 和逐步记录 `runs.jsonl` 的摘要、时序、费用与配对。864 条均重放策略，705 份数值请求从记录重新构造，另用[有理数参考实现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/test_evidence.py)求可行域顶点。另有 162 条命令行输入对照和 [Rust 边界测试](../../../tests/recovery_evidence.rs)。
- 接收端判断通过后仍须逐个核对 V3 选出的实际动作。[独立物理复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/physics.py)逐步核对动作与结果，最终依物件位置、释放和工单约束评分。协议结果由 Rust 和 [Python](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_recovery.py) 对读。这里的独立性限于不同软件实现，二者共享同一组简化物理假设。没有验证真机、独立物理传感器、未知工况识别或自动采纳。
