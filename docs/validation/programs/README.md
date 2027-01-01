# 程序改了 62 项，哪一拍会受影响？

[代码演进建议](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md) · [原始资料和对照研究](https://github.com/genglyu/weftlark-protocol/blob/main/research/program-sources.md) · [静态复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/program_audit.py) · [协议回放](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/schedule_check.py) · [统计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/programs/audit.json) · [逐边拒绝](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/programs/edges.json)

**2026-12-30　两份交付物、两批既有仿真、一次合成协议检查。** 粗笔适配版本的静态结构与原版相同。表中只改动了一部分目标，某一条相邻指令的最大跳变却增大了。在固定起点的仿真里，新版既恢复了一批失败，也使一些过去的成功变成失败。这三件事分别由源码、指令回放和逐场结果支持。

## 一　不运行策略也能回答的问题

读取 [Jiayi Weng 的指定提交](https://github.com/Trinkle23897/beating-neural-nets/tree/e474aa969ba603e232554e2f2ac97b1f5824fb5d/unitree)中的原程序、粗笔程序和评测器。两个策略文件的 Git 文件标识分别为 `ad49608cfc0bf5d54944f3e1f78e21492303403e`、`9c5fea208a241c903de6c3a19393871f8cc6bdf2`，评测器为 `c93b0e86ba35dc68026f61cd66339c386ce01713`。本地文件与上游相同。所有输入另按 [SHA-256](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/programs/audit.json) 锁定。不导入、不执行上游程序。

- 按 UTF-8 计数，各 365 字节。解析语法树，去掉唯一的字符串常量后结构相同。按上游约定展开成 8 行、22 列的目标表。每格以 14 mrad 为一档。62/176 格发生变化，涉及 21/22 个轴，最大差为 42 mrad。
- 从整数起拍开始，48 种起拍各查 48 拍，含周期尾到首。每版 2,304 次相邻比较。目标范围都是 −1,778 至 1,372 mrad，最大相邻差由 1,288 增到 1,302 mrad。最大从零位进入的差均为 1,778 mrad。这些量是设定值差，不能当作实际角速度、跟踪误差、力矩或接触冲击。
- 这里分析的是相位选定后的**整数表**。原程序的浮点计算会依据最初带噪的高度和朝向确定相位。未穷举所有连续输入、相位舍入或时钟抖动。48 个离散起拍不代表所有初态等概率，也不代表 48 种物理轨迹。

## 二　用织翎核对一次表格修改

为了让上述差异可以被两个独立实现识别，在看到两版最大步幅后特意选取 **1,300 mrad** 作合成上限。它只用于构造反例。没有采用任何硬件限制，也未连接设备。

每个案例重置一个模拟资源，假设最后一次命令是上一行或全零。22 轴整数位置范围 ±2,000 mrad，周期 20 ms，观测寿命 40 ms，在合成纳秒刻度 0、1、2、3 依次委托、提供空通道且条件合格的观测、提议与尝试提交。使用 [Rust 回放器](../../../crates/replay/src/main.rs) 和[独立 Python 实现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/python_peer.py)分别读取 32 个案例，每个案例 5 个事件。两边逐事件一致，均未作物理验收。

| 版本 | 上一型转到下一型，含尾首 | 从零进入各型 | 拒绝定位，轴和手型从 1 起算 |
| --- | ---: | ---: | --- |
| 原版 | 8/8 | 4/8 | 从零进入 1、3、7、8 被拒 |
| 粗笔版 | 7/8 | 4/8 | 相同四个入口被拒。另有 1 → 2 的第 22 轴跳变 1,302 mrad |

越界提议返回 `step_limit`，即使继续尝试提交也没有写入。每条边独立验证。重复保持相同手型没有额外步幅，因此这里只回放不同手型间的边及从零进入的边。不能据此推断一整段运动可连续执行，也不能把这项人为限制套回作者的通过率。

为检验结论对假设上限的敏感性，另算每条边能通过的最小统一步幅。取各轴绝对差的最大值，保留达到最大值的所有轴。每条边再分别以该值及比它小 1 mrad 的上限回放。两种实现对新增的 64 案、320 个事件一致，等于界限时通过，少一单位时拒绝。这些是对相同指令的补测，不能算作新的物理样本。

**当整数上限在 1,288 到 1,301 mrad 时，原程序的循环切换全部通过，粗笔版在第 1 型到第 2 型被拒。** 上限达到 1,302 mrad 后两版循环都能通过。要从零位直接进入任意手型，两版都至少需要 1,778 mrad。也有方向相反的差异。第 6 型到第 7 型的最大差从 1,162 降至 1,134 mrad。按全程序的最大值比较会漏掉这种局部改善。

## 三　哪些更新会使旧工况退步

用 [Astra-hand 的冻结表](https://github.com/genglyu/Astra-hand/blob/1d0b8e4fedda81af249c070945e1e7216863ecab/reports/pen/dex5s.csv)重计 1,152 个起点 × 3 条件，共 3,456 条既有仿真结果。复核起点数、种子范围、唯一性与原通过标志，不用两位小数的打印圈数重新划分。协议回放不参与这三组分母。

| 来源 | 16 mm 原版 | 17.6 mm 原版 | 17.6 mm 改版 |
| --- | ---: | ---: | ---: |
| [作者视频组，自报](https://trinkle23897.github.io/beating-neural-nets/#zh-appendix-unitree) | 913/1,024 | 869/1,024 | 923/1,024 |
| 本机归档 845230–845357 | 111/128 | 113/128 | 118/128 |
| 本机归档 900000–901023 | 886/1,024 | 851/1,024 | 880/1,024 |

固定腕、零位、35 g、长 230 mm、随机释放。初次带噪状态选择相位，之后不再读取笔。60 秒内接触过、未触地、有效净圈数至少为 10 且没有求解异常。归档使用 CPU、Python 3.12.16、NumPy 2.2.6、MuJoCo 3.15.0，物理步长 5 ms。详见[原实验记录](https://github.com/genglyu/Astra-hand/blob/720853eeba042004672a088193e2bac5139cdfb3/research/pen/DEX5S.md)。

在第二批固定粗笔时，795 场都过、85 场修复、56 场退步、88 场都失败，净增 29 场。双侧精确 McNemar 检验 p ≈ 0.0181，未作多重比较校正。默认组修复 10 场、退步 5 场。作者视频的逐场种子未与本机逐一配对。本次没有重跑训练、改写计时、仿真或设备试验。

## 四　如何把这种策略交给织翎

建议让作者交付**可读表、参数解释、转换工具和反例**。运行时可以用紧凑表或编译后的实现。用 [Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) 和 [Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md) 关联交付与局部采纳，按 [Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) 核对实际装载。评估当前姿态能否进入、周期内每一拍能否维持、外部何时必须中断。

本策略在第一次读数后看不到笔滑落。若需要在线识别失败，必须另配能提供证据的观测端和独立监视，或缩小授权范围。缺少这一通道时只能承诺按时产生候选，无法声称已知仍在转笔。运行时也不能用仿真评测器的隐藏轨迹冒充传感输入。

## 复核命令

已有的两份 JSON 足以生成[交互对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/review_limits.py)。从框架根目录运行下列命令，用浏览器打开输出路径。切换循环或零位入口，调整统一上限，查看每条边的决定和峰值轴。只重算步幅不等式，归档的物理结果保持不变。

```sh
out=$(mktemp -d)
python3 -B -m examples.review_limits "$out/limits.html"
printf '%s\n' "$out/limits.html"
```

从框架根目录运行。构建和单元测试不依赖领域项目。最后两项需要上述固定文件，缺失或散列不符会停止。可将输出与本文链接的两份 JSON 比较。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-replay
python3 -B -m unittest tests.test_program_audit
unitree=../Astra-hand/outputs/research/weng365/unitree
python3 -B -m examples.program_audit "$unitree" ../Astra-hand/reports/pen/dex5s.csv
python3 -B -m examples.schedule_check "$unitree" target/release/weftlark-replay
```
