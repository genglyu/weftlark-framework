# 独立学习、技能迁移与群体审核

**2026-12-29 · 合成试验**　[逐对结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/collective/pairs.csv) · [试验编排](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/collective.py) · [台架与判据](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/collective_bench.py) · [集合学习](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md) · [工业 AGV 规则](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md)

一号车学会的工位相对偏移可以给二号车使用。两辆车的零点不同，直接复用一号车的执行参数会留下固定误差。两只手还需要交换轴序和改变方向。车队能否安全错开交接时刻又取决于成员的组合。这里用可手算的合成条件区分这三件事。

## 结果

| 对比 | 对照条件与结果 | 适配或重新复测后的结果 |
| --- | --- | --- |
| 一号车到二号车，3 个工位标记 | 直接复制参数 0/3，每次误差 +11 mm | 使用二号车零点 3/3，每次误差 0 mm |
| 左手到右手，3 个两轴标记 | 直接复制参数 0/3，第二轴误差 35 至 50° | 镜像并适配零点 3/3，两轴误差均为 0° |
| 两车交接，3 个交接时刻 | 同拍交接时，各自跟随成功，3/3 有重叠 | 错开两拍后，3/3 无重叠且按时 |
| 成员回退后又恢复同一行为 | 两次都拒绝复用旧组合资格 | 新组合独立复测旧规则，3/3 通过 |

表中交接的对照使用同拍进入的基线。旧组合在成员改变后没有得到新的执行许可。最后一行报告两次阻止加载及新组合另做的 3 对比较。

共 **15 条复测分支、60 对比较**。其中前后均通过 30 对，基线失败而候选通过 24 对，两者都失败 6 对。6 对失败属于两条故意直接复制本体参数的分支，均拒绝采纳。其余 13 条按预先指定的判据通过。另有 15 次练习，合计 135 个不同的仿真运行和绑定、1,314 个执行事件。各分支重复使用部分固定条件，不能把这 60 对当作独立随机样本估计泛化成功率。

## 如何产生行为

- 每次练习由已选版本在指导下写入相对位置。用实际提交值解码并减去当时的标记，得到任务坐标中的相对偏移。迁移时只在接收者上做中性零点练习，不提供目标规则。三个零点样本为已知零点减一、原值、加一，拟合取中位数。没有随机噪声或随机训练。运行号为独立生成的标识，不参与行为计算。
- 一、二号车的原生位置分别是任务位置加 4 mm 和减 7 mm。目标相对偏移 30 mm，允许误差 2 mm。工位标记取 9、44、73 mm。第二个技能的偏移为 14 mm，标记取 21、50、81 mm。局部适配只负责转成各自的原生设定值。
- 左手原生值是 `[q0+1, q1-2]`，右手是 `[q1-3, -q0+2]`。共享偏移为 `[25,-14]` 度，每轴容差 1°。三个标记为 `[2,4]`、`[10,3]`、`[0,8]`。这里仅验证有符号的轴置换与零点适配，未模拟真实手指接触。
- 合成路口中 A 占用至第 `t` 拍，含该拍。B 在 `t` 或 `t+2` 进入并连续占用三拍，最晚允许 `t+3` 进入。分别计两车跟随、共同占用交集和时限。初次取 `t=4,7,11`，新组合取 `5,8,12`。两批各 1 次练习加 6 次对照，合计另存 14 份共同结果。
- 每次先检查 Lock 1。Rust 与独立 Python 逐事件核对 Scope 1，只有 Rust 最终提交的值送入合成台架。判据由台架按原生值反算。回执、效果、验收、退出分别记录。失败时不发出正常交还。时间为合成时钟，原生位置理想地直接到达设定值。

## 分支、裁决与审批

1. 一号学到 `gate=30` 后二号迁入。随后一号改为 31，二号独立增加 `bay=14`。按共同选择合并，两个条目均保留。在基线已改变后再提交旧候选被拒。
2. 从共同的 31 分出 29 和 32，双方都在原容差内。缺少裁决时抛出 `Conflict`。试验预先指定一号的分支，另测 6 对。该选择不表示 29 更优。二号再把新工位规则传回一号，一号保留自己的局部标定。
3. 固定两车的角色与选择后建立车队历史。二号单独回退，再恢复同一内容，车队原组合两次失效。一号未改选。车队在新范围重新引入旧的共享交接规则，独立复测并审核。
4. 6 条选择历史共 21 项选择，含 6 个初始版本、13 次采纳和 2 次回退。17 次工业选择每次先在无审批状态尝试，必须被拒且历史不动，再由隔离的模拟审批记录走通。4 次手部选择按普通集合学习处理。**全部审批均为测试身份，实际人工批准 0 次，现场执行 0 次。**
5. 工业选择固定行为树，只改变 `planner` 里的任务条目或本地适配。重复运行不会加速或省略条件。对每个节点注入否定、未知和异常，见[顺序与保持测试](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/test_collective.py)。[归档与审批测试](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/collective.py)另查自审、错批、撤回、成员审批缺失、旧版内容丢失、装载错配和降级打开。

## 复核

从框架根目录运行。依赖工作区的 Rust 工具链、Python 3.10+ 和可选 Git，不需要设备或模拟器服务。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --workspace --release
python3 -B protocol/conformance.py --collective -- target/release/weftlark-collective
python3 -B -m unittest tests.test_collective
python3 -B -m tests.native.collective target/release
trial=$(mktemp -d)/trial
python3 -B -m examples.collective --simulate-approvals --bin target/release "$trial"
cmp "$trial/pairs.csv" docs/validation/collective/pairs.csv
git -C "$trial/skills.git" fsck --full --strict
git -C "$trial/skills.git" log --all --graph --oneline
```

三次独立生成的 `pairs.csv` 逐字节一致，SHA-256 为 `84d43ac62a642097644759476285d8c206b6e9f7627bd1fc57d952d1c744360e`。运行号不同，含运行号的记录摘要和 Git 提交号会不同。没有 Git 时给示例加 `--no-git` 并省略最后两条命令。

`summary.json` 给出上下文、复测摘要、分支和计数，`conflict.json` 记录未裁决的冲突。各主体目录按内容保存完整记录。复测的 `change` 引用候选，`trials[].before/after.evidence` 引用证据索引，沿 `trace` 读取绑定和事件，群体另读 `joint`。本地裸库有 6 条选择分支、15 条复测分支、36 个提交，无远端。只导出小记录，原始证据需单独备份。

本例检验版本与程序逻辑。未验证真实车辆定位、刹车、通信时延、分布式互锁、现场人员身份、机械臂接触、真实车队调度或资源受限下的替代策略。没有向在用系统发布任何能力。
