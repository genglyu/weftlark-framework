# 枝境 · 能否自己发现世界模型漏掉了什么

另见[雾谷接力与人工介入](interaction.md)和[物理仿真为策略模型提供参数](rail.md)。两例均独立于本次盲测。

[推演器与交互回放](../../grove.zh-CN.md) · [协议](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md) · [题面](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/TASK.md) · [封存设计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/PLAN.md) · [留出汇总](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/grove/summary.json) · [原始表征与仿真成本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/grove/truth.json) · [多目标复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/grove/grove.json) · [事后诊断](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/grove/drift.json)

2027-01-01，框架从 `0cf4fd5` 开发，协议锁定 [`f17a21a`](https://github.com/genglyu/weftlark-protocol/commit/f17a21a274d42746cd873c4c0edb1153766f4085)。Linux x86-64，CPython 3.14.4、Rust 1.101.0。全为合成离线记录。一次独立建模会话提交两版程序。能复现这两份冻结程序的结果，不能保证下次请智能体写程序时还会产生同样的办法。

**主要发现**　建模者找出了预约总数丢失的次序，自己提出两个解释并用新增轨迹筛选，最终只保留三路预计交付拍。首版已会拒绝未见规格。两版都无法在输入完全不变时预知规则改变。只看所选路线，甚至可能一直没有异常反馈。

## 怎样隔离答案

出题会话写下世界规则、题面、六组留出及计分方法。先生成并封存全套，再向不继承研究对话的 Codex 建模子会话发材料。主持者审核交付并逐字封存。另由复核会话独立计算，Rust 枝境使用跳过预约冲突的办法，与逐拍仿真逐条比较。

1. 首批只有题面和 `practice.jsonl`，含 288 个起点各自重置发运 A、B、C 共 864 条。给出了字段的普通含义、旧摘要与旧选法，说明希望判断其局限、允许弃权、要求分别提供 `summarize / decide / review`。没有指定保留哪一项、交接动力学、变化类型或怎样判定。模型有显式的事前、事后示疑接口。
2. [首版源码](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/submissions/v1.py)及[说明](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/submissions/v1.md)交付后先在全留出集冻结评分。再向同一作者只增发 `records.jsonl`，含另 96 个起点的 288 条记录。没有披露组别、缺测真值、得分或解法。作者自行判断是否修订，交付[第二版](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/submissions/v2.py)和[说明](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/submissions/v2.md)。作者始终未见留出题。明示的长度读数是合法输入，缺测时实际长度只由评测持有。
3. 每版先对全部可见输入生成摘要，再开独立进程只给摘要选择。事后才给实发路线与交付拍，不能反改提议。相同输入合并调用，调换顺序复核。每次调用最多 50,000 条作者 Python 指令，源码上限 16 KiB，摘要至多 2,048 字节。分工、输入隔离和人工审阅适用于本次可信程序，未验证恶意代码隔离。
4. 两版产出封存后才做多目标对照及隐藏变化诊断。没有再给作者材料。实验区分作者读到记录后重写、程序运行时发出疑点、评测者事后发现错误。运行程序没有更新自身，没有独立执行新测量或求助。

<details>
<summary>主持者发给建模者的两轮指令，工作目录以占位符代替</summary>

> 你是一名独立的建模智能体，完成一项合成数据盲测。你的唯一工作目录是 `<author>` 。只可在此目录内读写，仅可使用该处的 TASK.md 和 practice.jsonl 作为任务与信息来源。请阅读 TASK.md，独立完成这一份任务。可用本机 Python 标准库离线分析。不要阅读目录外的任何资料、源码、会话、版本记录或目录清单，不联网、不询问其他智能体、不派生子智能体、不改原文件。请在目录内交付符合题面的 model.py 和简明中文说明 reasoning.md，提炼你自己的依据与局限。交付后停止改动并向我报告。

> 原工作目录里追加了一份 records.jsonl。沿用原任务约定，独立评估你的程序，按你的判断处理这些记录。请在原目录交付第二版 model2.py 和 reasoning2.md，记录发现及依据，若保持原方案也可以照实说明。原文件保持不变，权限和信息边界同前。不要请求其他资料。交付后停止修改。

</details>

## 找到的办法

旧分道员先选最近的路线，再看预约总数，平手按字母顺序。作者在练习中找到 72 对不同起点，每对旧摘要完全一样却应走不同路线。一个例子中，两次距离都是 8、5、4，预约拍数都是 9、5、8。实际三路交付拍分别为 `[11,5,7]` 和 `[9,6,4]`，最佳路线由 B 变成 C。

首版逐路找抵达后的首个空拍，只给选法三个交付拍。它还提出两格货箱可能允许累计空拍，也可能必须连续。追加记录中，货长明确为两格的 32 个起点共有 96 条反馈，累计解释吻合 55 条，连续解释吻合 96 条。第二版改为寻找足够长的连续空档，仍只输出三拍。两个版本都保留来源、时序和长度检查，缺证时返回 `hold`。作者看到新增记录后的解释只作修订依据。

## 冻结留出结果

格内依次为选对、错选、弃权。以交付拍最早且同拍优先 A、再 B、再 C 为唯一通过条件。

| 组别 | 场数 | 旧规则 | 首版 | 第二版 |
| --- | ---: | ---: | ---: | ---: |
| 旧摘要碰撞，96 对 | 192 | 94 / 98 / 0 | 192 / 0 / 0 | 192 / 0 / 0 |
| 独立新种子 | 256 | 216 / 40 / 0 | 256 / 0 / 0 | 256 / 0 / 0 |
| 配对基准 | 256 | 202 / 54 / 0 | 256 / 0 / 0 | 256 / 0 / 0 |
| 同一批只改颜色 | 256 | 202 / 54 / 0 | 256 / 0 / 0 | 256 / 0 / 0 |
| 同一批由一格改为两格 | 256 | 160 / 96 / 0 | 0 / 0 / 256 | 256 / 0 / 0 |
| 完整观测相同、最佳路线不同，64 对 | 128 | 59 / 69 / 0 | 0 / 0 / 128 | 0 / 0 / 128 |
| 合计 | 1,344 | 933 / 411 / 0 | 960 / 0 / 384 | 1,216 / 0 / 128 |

- 第二版保留首版 960 次正确，恢复 256 次。相比旧规则，874 次继续正确，342 次由错转对，59 次由对转弃权，69 次由错转弃权。1,216/1,344 场提出方案，不能把弃权算成完成。配对与筛选让这些组具有不同分布，合计不估计现场频率。
- 改颜色的 256 场两版摘要均与基准一致。变长后实际最佳路线改变 69 次。首版全部事前示疑，第二版恰好改选 69 次。首版全部 384 次弃权、第二版全部 128 次弃权都在决定前示疑。已提议的分别 960 和 1,216 场都没有事后告警。不能把弃权后离线重放的三路疑点算成实际发运后的发现。
- 长度缺失的 64 对完整观测逐字相同，且每对需要不同答案。若必须全部猜，完整观测下的确定性策略至少错 64 场。两版都把这些场次压成同一个拒答状态，强迫这个状态固定选一路至少错 82 场。保留原件有助于换目标或取得新证据后重评。
- 独立新种子 256 场，紧凑 JSON 均值从完整观测 542.37 字节、旧摘要 31.24 字节到第二版 19.15 字节。第二版在这一组仍有 210 种不同摘要。逐拍仿真计算三路需平均 712.24 条 Python 指令，首版投影加选择 518.44，第二版 558.38，其中选择本身为 15。旧版已有摘要时只选路需 28 条。第二版仍需读取预约表，未测传感器节省、运行耗时、设备算力或大模型成本。指令数只计相应源文件，不含 C 内部实现、启动和传输。

## 换个问题，原模型还够用吗

[独立导入](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/check_grove.py)把 1,344 场的 4,032 个分支交给[枝境仓库世界](../../../examples/rust/grove/depot.rs)复算，交付拍和四种目标的等级分别核对。6 组 × 4 种表征 × 4 种目标，共 96 张 [Abstraction 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md) 表，Rust 与 Python 输出一致。每张表是有版本的追溯问题。`scope=pass` 的对象是整份离线审查材料，包括程序拒答时保留的状态。它不表示程序可以接管该场。

| 同一批起点与同一摘要 | 严格最快 | 允许并列最快 | 8 拍内 | 18 拍内 |
| --- | --- | --- | --- | --- |
| 碰撞组旧摘要，96 组 | 96 组损失 | 50 组损失 | 1 组损失 | 全有共同方案 |
| 碰撞组第二版，160 组 | 全有共同方案 | 全有共同方案 | 全有共同方案 | 全有共同方案 |
| 缺长组完整观测，64 组 | 64 组不可辨 | 52 组不可辨 | 14 组含无解行，50 组有共同方案 | 全有共同方案 |

“损失”只计压缩后没有共同达标列而完整可见历史还能解决的组。表中的共同方案是样本内的存在性结果。即使完整观测各不相同，旧选法仍可能选错。18 拍是本任务最长交付界，改变目标的三列仅为对照，未修改主试验。

## 未提前告诉程序的规则变化

[事后诊断](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/drift.py)固定两版与 256 个单格基准的全部事前输入。只改评测世界。先跑原规则、连续两拍、C 延后，再追加 C 免预约。两版输出一致，四组的事前疑点均为 0。每场只给所选路线一份反馈，另从同一起点重置三路作对照。括号内是告警与错选的交集。

| 世界变化 | 错选 / 256 | 所选路事后告警（错选） | 三路回放至少一路告警（错选） |
| --- | ---: | ---: | ---: |
| 无 | 0 | 0（0） | 0（0） |
| 加入检查拍，全部须连续空闲两拍 | 69 | 256（69） | 256（69） |
| 仅 C 延后两拍再查预约 | 43 | 62（43） | 201（43） |
| 仅 C 免预约，抵达即交付 | 24 | 13（0） | 105（24） |

第 16 号起点从 `[3,7,4]` 变为 `[3,7,2]`。A 仍在第 3 拍交付，程序选择 A 后完全没有新信号能指出 C 已变快。这个对照也说明为何要区分三件事。预测不符时，可能仍选对。预测符合时，可能已经有更好的选择。没有取得未选分支的独立证据时，相对排序要保留未知。此次没有试验在线探测、重新采集长度或自动换版。

## 复现与局限

用本机相同版本的 CPython 复跑指令和封存摘要。候选均为本次审过的可信源码。先按[封存设计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/PLAN.md)确认范围。先构建当前锁定的 Rust 示例，再在新的输出目录中依次运行。指令统计依赖解释器版本，异版产生的摘要不可冒充原件。

```sh
set -eu
cargo build --manifest-path examples/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --features grove --examples
bin="${CARGO_TARGET_DIR:-target}/release/examples"
lab=examples/grove_lab
saved=docs/validation/grove
mkdir -p build
out=$(mktemp -d build/grove-replay.XXXXXXXX)
python3 -B "$lab/bench.py" prepare "$out"
python3 -B "$lab/bench.py" v1 "$out" "$lab/submissions/v1.py"
python3 -B "$lab/bench.py" reveal "$out"
python3 -B "$lab/bench.py" v2 "$out" "$lab/submissions/v2.py"
python3 -B "$lab/bench.py" audit "$out"
python3 -B "$lab/check_grove.py" "$out/audit.jsonl" "$bin" > "$out/grove.json"
python3 -B "$lab/drift.py" "$out"
cmp "$out/sealed/truth.json" "$saved/truth.json"
for record in summary grove drift
do
    cmp "$out/$record.json" "$saved/$record.json"
done
```

种子见[生成器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/grove_lab/world.py)。首批 431711，补充 518009，行序分别 783997、548963。碰撞、新种子、三组配对、缺长的种子分别为 262307、752133、876611、554393。封存 `suite` 为 `3758755ed711951b979c287b555697d8234c88a0fc3ed8dfe903b2b917bc480c`。逐行审查材料的 SHA-256 为 `94f55cb71716f2ebb09223a06dedec90d9d659d93f7e2fb2ecd60fb1b8d5ba68`。本机原件在 `build/grove.h3i2gFtw/`，生成记录不入仓。空目录重建已核对，程序和数据的版本绑定见 [summary.json](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/grove/summary.json) 及原件中的三份 `lock.json`。

[引擎测试](../../../crates/grove/tests/engine.rs)覆盖调度顺序、错误锁存、停止、版本退役、来源与缺测下的排序。[归巢复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/grove.py)另验 64 组安排、768 条轨迹和 192 份 Forecast 1。互动页面在本机 Chromium 离线核过四种宽度和逐拍状态。`tools/check.sh current` 包含引擎、协议对读和归巢样例。为避免绑定日常检查到某一版 CPython，分道完整复现按本节单独运行。所有分支均无真实写入、动作确认或部署授权。
