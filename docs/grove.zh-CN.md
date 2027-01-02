# 织翎·枝境　Weftlark Grove

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

[体系设计](architecture.zh-CN.md) · [表征复核](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md) · [内部推演](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) · [Rust 接口](../crates/grove/src/lib.rs) · [分道盲测与复现](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/README.md)

**枝境是织翎的策略推演器。** 它研究在什么条件下采用哪种方针。例如，信息不全时先观察还是先行动，运力紧张时怎样分工，局部失败后何时重试、改道或求助。用离散事件表达可见信息、可选行动、资源占用、代价和结果，就可以从同一起点比较多种方针，并找出让原有选择失效的条件。

名字取自群鸟衔枝筑巢。我们把“同一情境，换一条决策分支试试”做成可以复演的短场景。首篇《衔枝归巢》的规则、织鸟、巢和交互图形由本项目设计。[教学模拟的启发与相关研究](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md#abstraction)单独列出。名称为项目工作名。

## 让参与者通过尝试形成程序

[`Practice<S>`](../crates/grove/src/practice.rs) 是可选的离线探索器。宿主给出一个可重置的离散世界、固定动作表、允许观测的状态键、练习预算和独立验收。观察者可以把相对时间纳入状态。实验条件和动作表改变时另建图。示例、配置、学习结果和反例由[项目总入口](https://github.com/genglyu/weftlark/blob/main/benchmarks/practice/README.md)维护。

用 `record` 保存每次尝试后实见的后继、明确失败、未知或经外部核实的完成。若耗尽预算后没有再观察的机会，应保留截断记录，不能凭空补一个失败后继。同一键和动作出现互斥结果后，当前图不再用这条边。`suggest` 按广度优先找到下一处未尝试的动作或已观察到的完成路径，同长度按菜单顺序打破平局。没有路径只说明图内缺少依据。

`candidate` 从指定起点提取局部规则，允许拼接不同次尝试。应用必须在独立重置的环境中复核整条路径，再另测未参与选择的条件。这种方法容易受状态混淆和组合规模影响。宿主负责限制内存、时长和练习次数。探索器不参与实时回调，也不分发写入权。

## 哪些问题交给物理仿真

| 同一任务 | 枝境比较的方针 | MuJoCo、Omniverse Kit 中的 PhysX 等物理引擎可以核查的条件 |
| --- | --- | --- |
| 多车搬运 | 分批发车还是到站排队，哪一组先领用工位 | 给定载荷和地面条件下的制动距离、转弯空间与停稳时间 |
| 夹取失败 | 在原处重试、换姿势、重新观察还是请求协助 | 给定姿态、夹持力和接触参数时，物体何时滑脱、能否保持到交接 |

**判断依据是物理细节能否改变决定。** 若已有的时间或能力范围足以支持选择，枝境可以直接比较方针。若结论取决于尚未核实的运动、碰撞或接触条件，可用[物理仿真](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)核查相关片段或完整任务。也可以直接从物理问题开始。三维画面只帮助人观察和介入，画面精细程度与推演采用的模型相互独立。

## 从物理仿真到策略模型

**一次建模可以支持多次提问。** 例如，在单台推送机构上，按期完成和少占用高级注意力哪一项更重要？先让人或高级智能定义“验收通过的一次推送”，再从物理仿真逐场取出验收耗时和求助次数。枝境可以用两者的联合频数比较许多组交付时限和求助额度。保持原控制程序时，每次改评分条件都能直接重算。

| 哪一部分改变了 | 例子 | 需要做的事 |
| --- | --- | --- |
| 问题 | 求助额度从 5 改为 6，只用于事后计分 | 同一份参数另算一遍，保留问题版本和新选择 |
| 参数 | 已按载荷分组，收到另一档载荷的同类物理仿真 | 核对来源与范围，另估分布，留出复测受影响的策略 |
| 运行规则 | 到第 5 次后拒绝新的求助 | 新动作会改变后续耗时和结果。原来求助 6 次的轨迹不能截成 5 次，需补推演 |
| 模型结构 | 多个机器人抢同一个高级决策席位 | 总次数无法推回每次请求的时刻、持续时间和等待顺序。请人或高级智能补上排队和超时规则，再决定哪些物理片段需要重算 |

枝境的 [`empirical::Model`](../crates/grove/src/empirical.rs) 给出一种离线实现，适合把一次完整程序压缩成一个有耗时的结果。也可以换用解析公式、分段模型或其他领域模型。程序只对调用方声明的条件和输入做检查。

1. 用 `Model::fit` 提供适用条件、预期起点和逐次结果。作用相同的转发要追溯到同一根。重复、缺行、额外起点、混用不同条件都会被拒绝。无结论的既定试验显式提供 `Unknown`。
2. `Completed { ticks, value }` 保持耗时与领域结果的对应。`value` 可以是求助次数、余量或多个相关量。`Failed` 和 `Unknown` 保留各自计数，不产生成功交付事件。这个实现不能直接计算失败后占用了多久。需要此类问题时从原始记录另建模型。
3. `estimate` 对每个不同的联合结果调用一次纯评分函数，按原频数加权。输入的条件版本必须仍然吻合。例如 `model.estimate(&scope, |ticks, requests| …)`。模型按样本计数，无法保留每个起点与另一程序的配对差值。需要配对分析时保留原行。
4. 同范围复核可用 `check_holdout` 拒绝起点复用。它只检查标识，不能证明独立。换引擎要单列对照。若必须保证每次都能满足某个上界，还需[单独的覆盖依据](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/methods.md)。离线模型没有写入权限。

[双引擎存档复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/rail.md)中，平均耗时和平均求助数都达标，逐场同时达标却只有 3/8。这个差异直接影响应该保留哪些参数。

以[《雾谷接力》的规则](../examples/crossing/src/lib.rs)为例，逆风时携桥、到岸、交付各用一拍，断桥处展开不另计时，正好赶上三拍期限。**如果展开还要一拍**，遇断桥就要四拍，原先“两种桥况都能按期”的结论随即失效。这里能推出的是方针对展开耗时的要求。实际结构能否按时展开并承载，仍要另验。这个假设变化只用于说明边界。

## 亲自改一次决定

第二个世界[《雾谷接力》](../examples/crossing/README.md)允许在途中介入。默认双岔雾，先用原策略直走，再从同一起点派侦察鸟。切到逆风口，看侦察的额外一拍怎样改变选择。只想比较结果，也可直接运行 `cargo run --manifest-path examples/crossing/Cargo.toml --locked --release -- --batch`。两条路径使用同一个 Rust 世界。三维渲染器可关闭，[面板插件](interaction.zh-CN.md)可单独使用。见[按期结果与跨端复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/interaction.md)。

## 回放《衔枝归巢》

在仓库根目录运行，默认使用 Cargo 的 `target` 目录。网页包含全部数据，保存后可以离线打开。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --features grove --examples
bin="${CARGO_TARGET_DIR:-target}/release/examples"
mkdir -p build
"$bin/roost"
"$bin/roost" --html > build/roost.html
"$bin/roost" --records > build/roost.jsonl
```

先点 **4 只 · 2 拍**，再点 **8 只 · 4 拍**。两次都只有一个编巢位，八只鸟都采用“有位才排”。第一种安排在东南西北四种风向下分别留下 8、6、6、8 根。第二种四次都是 7 根。若验收要求每一种风向都织入 7 根，只有后者达标。再把容量改成两根，看看全员排队何时也能达标。

### 这局究竟模拟了什么

- 每只鸟只带一根。第一拍抵达第一批，批间隔等于批大小，同拍按鸟号依次决定。每个编巢位一拍处理一根，挡风，抵达拍也计入期限。超时的占位持续到实际处理结束。自行编织当拍完成，四个固定风向各吹落每四只里的不同一只。
- 鸟决定是否排队时只能读到一个布尔量，下一空位是否来得及。三种规则分别是始终自行编织、始终排队、仅在来得及时排队。策略看不到风向、其他鸟的未来结果或评分。确定的预约次序与准确信号是本例假设。换成同时申报、过期目录或不同步到达时，需要另建模型。
- 2 种编巢位容量、4 种批大小、8 种期限，合计 64 种安排。每种安排独立运行 3 个策略 × 4 个风向。各档目标共享同一批已归档的 12 条轨迹，单独生成 6、7、8 根三个 [Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) 问题。按顺序选择首个在四种风向下都通过的策略，允许空选。浏览器只回放 Rust 给出的轨迹和决定。
- [独立复核](https://github.com/genglyu/weftlark-python/blob/main/tests/native/grove.py)用批内序号和容量直接计算每只鸟的完成拍，再核对全部事件、结果、轨迹摘要和 Python 读端。`--records` 中的 `twigs` 依次记录抵达、截止、完成、使用编巢台、实际织入。`stamps` 依次为逻辑拍、阶段、调度序号。图中进度按整拍结束显示。

## 加一个世界

应用可以直接依赖 `crates/grove`，不必修改控制核心。它是使用 `std` 的独立包。`weftlark` 核心仍可独立按 `no_std` 编译。下面的例子只做一次选择，路程是私有条件，策略只能知道能否准时。选了路以后还要等到达事件才产生模拟结果。

```rust
use weftlark_grove::{Agenda, Catalog, Limits, Stamp, World};

struct Trip(u64);
enum Event { Choose, Arrived, Declined }

impl World for Trip {
    type Event = Event;
    type View = bool;
    type Action = bool;
    type Output = Option<u64>;

    fn start(&mut self, q: &mut Agenda<Event>) {
        q.at(0, 0, Event::Choose);
    }
    fn observe(&self, _: Stamp, e: &Event) -> Option<bool> {
        matches!(e, Event::Choose).then_some(self.0 <= 4)
    }
    fn step(&mut self, e: Event, go: Option<bool>, q: &mut Agenda<Event>)
        -> Option<Option<u64>>
    {
        match e {
            Event::Choose => {
                if go? { q.after(self.0, 1, Event::Arrived) }
                else { q.after(0, 1, Event::Declined) }
                None
            }
            Event::Arrived => Some(Some(q.tick())),
            Event::Declined => Some(None),
        }
    }
}

fn main() {
    let mut worlds = Catalog::<u64, bool, bool, Option<u64>>::default();
    assert!(worlds.register("trip.1", |distance| Trip(*distance)));
    let limits = Limits { through: 4, events: 2, pending: 1 };
    let run = worlds.run("trip.1", &3, limits, |timely| timely).unwrap();
    assert_eq!(run.outcome, Ok(Some(3)));
    assert!(worlds.retire("trip.1"));
    assert!(worlds.run("trip.1", &3, limits, |_| true).is_none());
}
```

更复杂的应用可以让 `View` 带主体、可见历史和提议时限，`Action` 表示行动、询问、延后、求助或拒绝。只给观察者获准的视图。多主体共用一处工位时，让工位事件串行确认每次实际领用。若要模拟同时投票，先收齐同拍可见提议，再在后续阶段统一仲裁。显式记录占用、实际开始和退出。事后评分不能用提议次数代替。

| 接口 | 保证与宿主职责 |
| --- | --- |
| `World::start / observe / step` | 每个分支单独构造世界。`observe` 返回 `None` 时只推进环境。`step` 返回 `Some` 才有领域结果。宿主应重置记忆、随机数流、缓存和外部状态 |
| `Agenda::at / after` | 跳到下个事件，先拍号、后阶段、再按提交序。同拍可以追加同阶段或后续阶段。禁止回到过去。逻辑拍和真实耗时分开 |
| `simulate / Limits` | 终拍含端点，先判断越界，再扣事件预算。待办数量单独限额。队列耗尽而无终局、超过终拍、事件或队列超限、逆序、溢出均保留不同 `Stop`。调度错误会锁存。对外都视为推演未决 |
| `Branch` | `new` 推进到下一次选择或终局。`pending` 可反复查看已生成的视图。`decide` 消费一次选择，返回值只表示已提交。`outcome` 给出领域结论或停止原因。`finish` 把余下过程交给策略。`simulate` 共用这条路径 |
| `Run` | 记录调度戳、决策数和领域结果。事件内容、可见视图、动作、随机数和凭据由领域保留，单凭戳无法重建一次决策 |
| `Catalog` | 相同输入、视图、行动与输出接口下，运行中可注册不同内部事件类型和版本。每次点名版本，新旧并存。退役后拒绝新分支，在本目录生命期内不复用原名。升级只在分支边界生效 |

例如把同一问题交给解析程序和离散事件世界，各自在独立分支作答。先锁定可见输入、假设、代码与参数、误差和资源预算，再在同一起点复核两者是否改变选择。旧版退役时由宿主另行撤销未消费的问题和失效证据。目录只管理可信工厂，跨进程、重启后的版本身份和内容由宿主绑定。它不会下载程序、热换栈上代码或把旧分支状态迁入新世界。修改不可兼容的接口时另建目录和适配器，无法恢复的变量保持未知。

## 如何从同一处继续

评测方在 `pending()` 处记录决定前的可见视图、逻辑时刻和历史，再复制可独立分支的 `Branch`。一边由程序继续，另一边由人改选。两边都继承事件队列、当前等待的事件和预算，不能再调用 `start` 补回时间。若策略只允许看 `View`，不要额外向它暴露调度戳。对没有复制需求的世界和视图，单步和批次都不要求 `Clone`。

`Clone` 无法保证共享引用背后的可变状态彼此独立。带策略记忆、随机数、外部进程或物理引擎的世界需要宿主对这些状态另行处理。做不到时，先从可重放的起点复核前缀，或把比较留作未知。复制私有仿真状态只供离线评测，运行中的推演从当时可见快照和假设出发。见[分支测试](../crates/grove/tests/branch.rs)和[交互约定](https://github.com/genglyu/weftlark-protocol/blob/main/guides/interaction.md)。

## 检验模型保留了哪些决定

```sh
python3 -B protocol/checks/test_abstraction.py --emit | "$bin/abstraction"
python3 -B protocol/checks/test_abstraction.py -- "$bin/abstraction"
```

1. 冻结模型和选法，决定前的原始历史记作 `seen`，只交给选法的摘要记作 `key`。保留它们对应的实际内容和版本。同一原件衍生的多份转发不能算多次采集。
2. 每个起点独立评价每个候选，给出 `pass / fail / unknown`。精确的可比数值可用 [`Objective::grades`](../crates/grove/src/abstraction.rs) 转换。`AtMost(3)` 面对 `[Some(3), None, None]` 可以确认第一路在时限内。`FirstMinimum` 对同样的输入只能给三项未知。代价区间或概率风险由应用另定判据。
3. `abstraction::review` 核对 `Basis`、当前绑定和范围，再按摘要检查全组共同列。`common` 只证明样本内存在选法。`loss` 提示重做投影，`blind` 提示补证或改动候选，`no_plan` 提示该行没有合格候选，`unknown` 保留缺证。用 `against` 定位反证行。不同问题、模型、阶段或代次的结果不能相互沿用。
4. [分道例](https://github.com/genglyu/weftlark-python/blob/main/examples/grove_lab/check_grove.py)用 [`depot`](../examples/rust/grove/depot.rs) 独立跳过预约冲突，核对原逐拍仿真。私有真值只交给评测器。变换验收条件时重新生成整张表，保持样本与三路结果不变。

## 信任边界

[归巢示例](../examples/rust/grove/roost/main.rs)使用合成绑定与接收时刻，供离线检查。真实集成须核对原件、问题的时效和唯一消费，详见[推演器接入](framework.zh-CN.md#对接推演器)。`World` 与回调在同一进程，事件数不限制单次回调耗时、内存、系统调用或权限。对生成代码需另设隔离、资源上限和独立验收。推演线程不持有设备写入权，输出仅用于建议。控制、制动和退出仍按现场证据处理。
