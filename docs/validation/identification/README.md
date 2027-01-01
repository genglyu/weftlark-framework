# 谁来发现可调项，新机器怎样自己学会

**2027-01-01 · 离线合成滑台**　[协议](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/identification-v1.md) · [设计](../../architecture.zh-CN.md#把怎样适应新机也教给新机) · [Rust 适配器](../../../examples/rust/wire/identify_slide.rs) · [作者原程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/discovered.py) · [盲测计划](../../../examples/transfer_lab/PLAN.md)

四台来源机器给出了 32 条观测。一个轻量编码智能体自行选择六项可调参数、六个探测位置和两个验证位置，交付一份程序。36 台未见过的常规新机各自运行同一份程序，得出 36 组不同的参数，各完成 12 个目标。另有 20 台异常机没有发出目标命令。一次额外的局部扰动表明，八次观测全部相同也可能漏掉足以造成失败的模型差异。

## 发现者知道什么

评测方先固定[生成器、目标与评分](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/bench.py)。发现方使用新上下文的 `gpt-6-luna`，只获准读[题面](task.md)与[来源表](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/identification/sources.json)，一次提交源码。题面给了坐标、行程、误差、每次从原点出发、预算和函数接口，要求返回一层整数参数表，未给出运动方程、参数名称与个数、读数噪声分布、留出目标或故障类别。作者没有运行代码或读取留出数据。分工依靠独立上下文和访问约定，未建立操作系统级盲测隔离。

在评测前修正台架的调用顺序，先固定预测再采集验证读数，调用之间复制参数，按审核过的源码摘要读入。公开材料逐字节一致，未改变目标、故障、评分或探测预算。原程序只作了一次盲评，之后用原始记录复核。源码检查和摘要也不能隔离任意外来程序，默认回归只读固定数据。

## 它提出的办法

来源观测中，相同方向的正负输入让另一个轴的读数也变化，回零读数随机器变化。作者为两个轴各拟合一条平面，忽略额外列 `aux`。按同一套单位表示时，预测模型为

```text
x ≈ xu · u + xv · v + x0
y ≈ yu · u + yv · v + y0
```

- 输入为实际施加的 `u,v`。原点、两个轴各自的 ±90 和 (75,75) 用于最小二乘。以一万为刻度，舍入到最近整数，中点取偶。退化或缺测导致方程无法求解时保留未知。`bad` 是拟合残差的否决标志，单独存证。
- 冻结整组参数，预测 (55,−45) 和 (−55,45)。台架用新读数逐轴检查误差是否至多 4，另保留程序的否决。见证不能反馈给拟合器。跨阶段实际探测点无重合。
- 给定目标，先求逆，再检查附近最多 7 × 7 个整数点，选择最大分量误差最小的合法命令，再比较总误差和命令幅度。每个目标无需重新运行发现模型。目标的实际成败由台架独立计算。

## 同一批机器上的比较

种子 `731947`。每台 12 次独立抽取目标，坐标各在 [−55,55]，命令各在 [−100,100]。常规台架有不同的线性响应、交叉耦合和零点偏移，物理位置先取整，探测再加逐轴 ±1 以内的整数噪声。评分用无测量噪声的物理位置，两轴偏差均不超过 4 才通过。每台 12 项共用一次辨识，432 项并非 432 台机器。

| 常规组做法 | 每台拟合读数 + 见证 | 允许求解的机器 / 36 | 成功 / 432 | 已发出但失败 | 不检查见证的离线诊断 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 直接把目标当命令 | 0 + 0 | 36 | 28 | 404 | 未另算 |
| 只调本机零点 | 6 + 2 | 0 | 0 | 0 | 85 |
| 固定使用合并四台来源观测得到的模型 | 0 + 2 | 0 | 0 | 0 | 31 |
| 智能体提出的本机辨识程序 | 6 + 2 | 36 | 432 | 0 | 未另算 |

只调零点与候选共用同样的探测和验证数据。两条拟合基线用精确分数预测、逆解取整，候选用定点系数、取整预测和邻近搜索。这个比较评估整套方案，不能把差值都归给某个参数。固定来源模型只代表这一种合并策略。没有测量与逐拍大模型相比的推理时延、训练算力或普遍的学习加速比。

[同批参数复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/identification/coefficients.py)在评分后才使用隐藏系数。两项耦合的正负方向在 36 台上同时判对，四项线性系数的最大绝对误差为 0.0181 位置单位/命令单位，两项偏置的最大绝对误差为 0.9531 位置单位。每台新机在使用程序时都只见带噪声的观测。

| 异常条件 | 机器数 | 每台拟合读数 + 见证 | 处理 | 直接命令原可成功的目标 |
| --- | ---: | ---: | --- | ---: |
| 大输入出现额外非线性响应 | 8 | 6 + 2 | 8 台拒绝 | 5 / 96 |
| 施加的探测退化到同一直线 | 4 | 6 + 0 | 4 台未知 | 3 / 48 |
| 拟合阶段看不到第二轴位置 | 4 | 6 + 0 | 4 台未知 | 8 / 48 |
| 验证读数有额外偏差 | 4 | 6 + 2 | 4 台拒绝 | 5 / 48 |

异常组 240 个目标均未下发，代价包括错过直接命令能完成的 21 项。留出合计 56 台、672 个目标，拟合取样 336 次，另有 96 次见证。没有把拒绝或未知计为任务完成。确定异常的成因仍需新的独立测量。

### 为什么不能只依赖拟合与两个验证点

[事后配对反例](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/identification/blind_spot.py)复用常规组记录，仅在两维命令都落在 [15,45] 时给横向位置加 12。六个探测和两个验证点全部在外面，两种世界提供的输入逐项相同。沿用相同目标命令，410 个目标仍成功，**15 台机器上的 22 个目标全部从成功变为失败**。这是在盲评结束后构造的局部反例，22/432 不能解释为现场失效率。

若这种局部响应属于接收者必须考虑的条件，单靠现有记录无法区分。应增加有区分力的探测或限制适用区域，并保留执行时的独立反馈。若现有结构不能解释偏差，请上层重新设计或复核，不能通过放宽成功标准消除矛盾。

[第二轮盲测](../revision/README.md)让另一位智能体根据这 22 次失败自行决定在哪里补测，并检查改版后能否保住原来成功的任务。两个实验分别保留作者、输入、预算和成绩。

## 接入 Identification 1

[受信适配器](../../../examples/rust/wire/identify_slide.rs)是盲评后的独立回读示例。它只接收 `robot / fit / witness / params / predictions`，不接收场景标签、真值、目标、作者判定或得分。每台以模拟安装变更建立 `Assessment` 和独立尝试。原件身份由批次、机体、阶段、采集序号及读数确定，依赖已审计的原始档案。使用逻辑时钟和模拟来源，不代表真实接入批准。

适配器明确采用本例的布点与误差假设。原点给出偏置范围，相反探测相差 180，取整与测量合计每次误差至多 1.5，在仿射假设下差分斜率误差至多 3/180。将区间半宽与拟合值偏离区间中心的距离相加，斜率以 0.05、偏置以 4 为上限，另查两行严格对角占优的余量和拟合残差。这组接入条件在盲评后编写，仅供比较候选，未用于原始评分，也不保证全行程误差。

`Study::freeze` 可因拟合已经矛盾而提前结束。历史回读仍保留台架实际采集过的全部见证，按协议优先列出矛盾。对 56 台的 Rust 与 Python 回答逐字段一致。36 台 `compare/ready`，8 台 `observe/unidentifiable`，12 台 `review/contradicted`。`compare` 后仍须独立比较，不能直接启用。与[原两台 MuJoCo 对照](../codex/README.md)分开统计。本轮只验证静态合成模型和一个作者，没有接设备、在线自动选版或验证真实标定。

## 复核入口

从框架根目录运行。第一组只读取[五份摘录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/identification/readings.ndjson)和协议案例，默认 `tools/check.sh` 已包含。协议 `bdd2603` 的 47 个案例、5 份摘录、56 份历史均通过跨语言对读。另有 [Rust 宿主测试](../../../crates/wire/tests/identification.rs)覆盖 128 参数、撤销、旧拟合、换快照与时钟回拨。默认回归、格式与 Clippy 结果留在本机 `build/identify-final.NSGDxZ/`，完整对读见 `replay-final.log`。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-wire --bin weftlark-identify
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example identify_slide
python3 -B protocol/checks/test_identification.py -- target/release/weftlark-identify
python3 -IB docs/validation/identification/replay.py target/release
```

本机原始结果在 `build/transfer-blind-0f0MrF/results`。用以下命令复查，无需执行作者源码。[审计器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/identification/audit.py)独立重建生成器、测量、见证、基线、命令效果、成对得失和汇总。它不能从记录证明作者当时的全部内部计算。

```sh
D=docs/validation/identification
R=build/transfer-blind-0f0MrF/results
python3 -IB "$D/audit.py" "$R"
python3 -IB "$D/replay.py" target/release "$R"
python3 -IB "$D/coefficients.py" "$R"
python3 -IB "$D/blind_spot.py" "$R"
```

需要重建档案时，仅对审核过的下列摘要运行合成台架。新目录须在 `build/` 下。复现同一冻结程序不能增加独立试验数。

```sh
mkdir -p build
run=$(mktemp -d build/slide.XXXXXXXX)
python3 -B -m examples.transfer_lab.bench --publish --out "$run/public"
python3 -B -m examples.transfer_lab.bench --candidate examples/transfer_lab/discovered.py \
  --sha256 a6c06cafc4786bedc11dc51d9aec4cfa91917f5c16877c853054f67c07571724 --out "$run/results"
```

| 材料 | SHA-256 |
| --- | --- |
| 公开题面 | `0e9c8ab6a0d4bdaa70fdd89fd56460d34ecced8fbcec6b19b2aa04d77b0953ac` |
| 来源表 | `8a7731d364158434e9d5ec3981f86e1b9eba351bbdc85b10cb2dafa3cbb42cbc` |
| 预先计划 | `558731f3c75a21c77e45c3f04c61825d0205338239cc8d8e27f0194a82d413e3` |
| 评分台架 | `e2ac2b59ee02e82deb9840a24a021af009a2c60c5bbc8b03ecb38e6d791d05fd` |
| 逐台档案 `episodes.jsonl` | `246d822b374a97438a5ee7b29b0045d802cdfeecfc850bf335ee06c74e64a20f` |
| 原始汇总 `summary.json` | `0fa18f9cdc180079584a5c291f32f1f59ba09ade165538575a6e46b8e39b2f41` |
