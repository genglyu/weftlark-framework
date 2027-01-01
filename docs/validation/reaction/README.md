# 快速反应、准时出手与接稳是三件事

**2027-01-01 · 织翎独立仿真台架**　[安全围栏设计与资料](../../harness-safety.zh-CN.md) · [原光学接球](../catch/README.md) · [时延对照代码](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/reaction.py) · [汇总](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/reaction/summary.json) · [独立复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/reaction/audit.py)

同一套接球动作，计算时延从 100 ms 缩至 98 ms，按原判据通过数从 0/12 变为 12/12。继续缩至 0 ms，仍为 12/12。**转折点来自程序对出手时刻的约定。** 另建一版允许稍晚出手的程序，确认物体仍可能接住。把合拢一味提前，末端验收又会漏掉过程余量不足。

## 固定什么，改变什么

- 沿用 MuJoCo 3.10.0，40 g 自由落球、理想运动学夹具、2 ms 步长。沿用[原计划](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/plan.py)的六对高度与横向偏移，每对各有正常光线、10 ms 时单帧闪光。确定性场景，没有随机种子。各组都在这 12 场比较，19 组共 228 条记录。两次复跑没有增加独立样本。
- [原程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/catch/program.json)在 205 mm 处检测光变，连续两拍亮才触发。以第一帧采样时刻加 100 ms 为首次提交时刻，再每 2 ms 一拍，共五拍。延迟整个触发观测流保留原时间戳，计算从收到必要的最后一帧开始。时延来自逻辑时钟注入，执行时不调用大模型，也未改变夹板移动速度。
- [原控制逻辑](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/policy.py)决定是否发令。超过约定时刻求助，该次不补发。[台架](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/bench.py)仍经 Rust 核心提交并取得模拟回执。每种设置绑定独立实验版本。触发通道的延迟不影响下方验收通道。为了复用归档版本，实验进程临时替换两项版本登记函数，退出时恢复，按单进程运行。
- **接稳**由事后仿真球心与速度评分。**确认**由[另一套检测](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/judge.py)在 280–322 ms 根据光线、测距、速度和夹板状态等证据判定。**原标准通过**还要求两者都过、五拍完整、没有求助、闭合过程最小几何余量至少 3 mm。余量按闭合各步记录的球心高度 `z` 以毫米算 `min(z − 69, 126 − z)`，取最小值。负值表示超出这项几何范围，不能直接解释成碰撞或损伤。球心真值仅用于离线判分。
- 本例没有实机、时钟误差、检测器处理开销、真实执行延迟或学习换版。运行时没有使用离线余量预先拦截动作。两种计分都来自同一仿真环境，不能排除共同建模误差。

## 1　固定动作时刻，改变多久能作出决定

例如高度 241 mm、偏移 −2 mm、无闪光。第一帧在 58 ms 采样，第二帧在 60 ms 采样，首拍应在 158 ms 提交。本次台架允许就绪和提交在同一拍，因此观测传递与计算一共最多 98 ms。给计算 100 ms，方案到 160 ms 才能用。原程序留在求助状态，未发出动作。真实平台还需给末端核验、时钟误差与执行响应留时间。

每行中用顿号列出的每种设置都各自跑了 12 场，分母不相加。

| 触发观测传递 ms | 计算 ms | 五拍齐全 | 接稳 | 确认 | 原标准通过 | 运行结果未知 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 0 | 0、60、96、98 | 12 | 12 | 12 | 12 | 0 |
| 0 | 100、120 | 0 | 0 | 0 | 0 | 12 |
| 60、98 | 0 | 12 | 12 | 12 | 12 | 0 |
| 120 | 0 | 0 | 0 | 0 | 0 | 12 |
| 60 | 38 | 12 | 12 | 12 | 12 | 0 |
| 60 | 40 | 0 | 0 | 0 | 0 | 12 |
| 98 | 2 | 0 | 0 | 0 | 0 | 12 |

本机不延迟传送时，每组 450 次触发采样。传送延迟 98 ms 时仍能赶上，但等待期间继续采样，共 1,038 次。即便终点相同，信息成本也会变化。没有写入的场次，在离线仿真中可以看到球落下，运行记录仍保留未知。

## 2　固定 100 ms 计算，另设较晚的出手时刻

对 `compute_100` 错过的全部起点，从初态重新开始，分别把程序的 `delay_ms` 设为 102、106、110、120。采用新实验版本，禁止沿用旧许可追发。

| 相对原定时刻 | 接稳 / 12 | 确认 / 12 | 原标准通过 / 12 | 全组最低余量 mm |
| ---: | ---: | ---: | ---: | ---: |
| 晚 2 ms | 12 | 12 | 10 | −0.353 |
| 晚 6 ms | 12 | 10 | 8 | −4.302 |
| 晚 10 ms | 10 | 10 | 4 | −8.162 |
| 晚 20 ms | 4 | 4 | 0 | −57.973 |

这说明原程序的截止和各个起点还能成功的时刻有差异。四个离散点不能推出一个连续的可用区间，复用这批起点也没有提供新版本的独立留出验收。

## 3　有了余量，是否应该提前出手

这次传递与计算的注入时延都为零，五拍的形状与间隔不变。

| 做法 | 接稳 / 12 | 确认 / 12 | 原标准通过 / 12 | 全组最低余量 mm |
| --- | ---: | ---: | ---: | ---: |
| 两帧，按原定时刻 | 12 | 12 | 12 | 3.492 |
| 两帧，提前 20 ms | 12 | 12 | 0 | −20.235 |
| 两帧，提前 30 ms | 8 | 4 | 0 | −33.381 |
| 第一帧亮就定时 | 6 | 6 | 6 | −72.570 |

单帧程序的正常条件 6/6，闪光条件 0/6。全部 228 条记录中，未接稳却确认接稳的有 0 条。这不等于过程合规。提前 20 ms 的那组即使五拍和回执齐全、传感器确认接稳，离线过程判据仍全数拒绝。若把这个判据作为部署前提，须另行提供事前可用的保守上界与下界、监视和有效退路。无法获得这些证据时不能依赖事后球心放行。

## 复核与复现

从框架仓根目录执行，需要 Cargo 和安装了 MuJoCo、NumPy 的 Python。`tools/build_sim.sh` 构建 Python 绑定。选择未占用的结果目录。

```sh
sim_path=$(tools/build_sim.sh)
out=$(mktemp -d "$PWD/build/reaction.XXXXXX")
PYTHONPATH="$sim_path" python3 -B -m examples.catch.reaction --out "$out/run"
python3 -IB docs/validation/reaction/audit.py "$out/run"
cmp docs/validation/reaction/summary.json "$out/run/summary.json"
```

本机解释器为 `../Astra-hand/.venv/bin/python`，没有运行灵巧手项目。原件仅在本机 `build/reaction-review-one/` 和 `build/reaction-review-two/`。两次的 `summary.json` 与 `episodes.jsonl` 分别逐字节一致。基线与[原表](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/catch/paired.csv)中 12 个常规起点的触发、开始、采样数、指令数、回执数、求助、判分及余量一致。每个逐场条目指向 `objects/` 下的原件，包括采样、事件、下方检测、夹板状态和仿真轨迹。

独立复算脚本只读原件，按固定矩阵逐场核对原件摘要、时刻、提交、轨迹评分、下方检测器、夹板状态、原标准与分组统计。删掉末场会因场景不全被拒绝。另一份负例仅修改一处夹板读数并重算摘要，仍因未能证明停稳被拒绝。该检查不重演物理过程，不认证传感器和时间来源，不验证运行环境身份，也不替代 Rust 的完整状态机测试。

另存[路径审查的四份结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/reaction/plan-review.json)，按 `cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example plan_review` 的逐行输出顺序收在一个数组中。专项测试另查重复键、数字类型、巨值、相切、退化线段、缺证与时间边界。该二维离线例与接球不共用检查器或时钟，未给接球过程提供在线保护。
