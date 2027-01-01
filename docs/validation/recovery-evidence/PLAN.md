# 搬运失败后的历史证据试验

## 范围与锁定

仅本地合成仿真。使用冻结的 recovery_lab/bench.py 与 policy_v3.py。主种子 20270302，独立复测种子 20270411。生成全部场景，按真实首次轨迹筛选发生失败的案例。正常与应停场景单列计数，应停但已经失败的案例仍纳入。主批首次运输掉落的标准、衰减、应停分母分别核对。选取不依赖补救结果。标签和种子只用于评分分组，不交给选择器。

## 证据条件

A 使用当前观测，恒定线性衰减率未知，范围 0 至 0.03/mm。B 对当前表面再采一次，实际扣费。C 在新仿真首次运输前实际插入一次表面与位置采样，共扣 2 单位，再从失败后当前读数与实际位移约束衰减。没有首次运输就没有历史基线，也不产生该费用。D 可作为单独的高精度理想对照，不能与原精度证据混用。

采样记录包含读数、位置、采样时刻和余额。使用同一模拟时钟，读数区间需包含量化误差。摩擦下限截断为 0.01 时，下降量只能提供单侧约束。无位移、不可比较或缺失数据时保留未知。未知率区间与观测约束取交集。新增采样从同一任务总预算扣除，不重置物体、夹爪或时间。

## 后续接入

V3 仅接收原接口的 id、target、station、budget、observations、history，使用原动作参数。选择端只接收允许公开的采样、时间、余额及明确的不确定性，不接收场景标签、真实衰减、种子或未来结果。首次物理提议需通过 Rust 接入和 Recovery 复核，后续动作遵循获选路径和时间约束。独立复算动作、成本、全过程与最终释放效果，持物时停止保留责任。

按种子及条件报告分母、成功、拒绝、主动停止、失败、持物余留、费用和退步。保存逐例原始数据于新建 build 目录。冻结前不运行评分，不依据评分修改策略或物理模型。

## 实施与复核

最初方案的 B 仅再读表面。首次评分前收到修订约定，B 在实际首次经过运输的分支对当前位置追加 surface 和 pose 各一次，计 2 单位，与 C 的前置读取配平。未经过运输时不追加。以下记录按此约定执行的修订顺序。

首次评分前，将 B 的追加观测调整为在原位置再读 surface 和 pose 各一次。仅在首次经过运输且 V3 请求读取表面时追加。每次触发付出的采样费与 C 相同，两种做法触发的次数可以不同。C 的历史采样在首次 carry 之前执行，保持原预算连续。现场权限撤销和身份未知仍按原观察处理。选择端使用原始表面区间和位置，历史证据包含同一任务和物件绑定、来源、采样及到达时刻。当前证据的有效窗口预设为首份采样后 10 拍，获选后的执行上限为接收时刻后 20 拍。每拍一百万纳秒仅为模拟时钟。

任务在首次动作前绑定预分配工单、目标、起始预算、方案与判据版本和允许尝试次数。历史结果进入证明，当前与历史原始观测进入快照摘要。Rust 数值判据和 Recovery 1 接收必须同时通过。每一步与独立物理实现比对，协议结果与 Python 参考复核比对。未知、被拒或策略未提出物理动作时不执行。

首次结果的 B 样本数检查遗漏了两次追加观测，已保存在 build/recovery_evidence_7bi3qxn7/initial_results.json。修正检查为逐拍连续后，正式结果为 results_corrected.json。无门控对照使用同一 C 起点、同一冻结 V3，独立运行 baseline.py。已完成正常任务另列，不计入 144 个首次失败。结果中的增退以无门控物理成功和门控协议验收配对计算，成本包括首次尝试、预取和补救。完整逐例轨迹由各结果文件中的 records 指向新建构建目录。

```sh
cargo build --manifest-path crates/Cargo.toml --locked --offline --release -p weftlark-wire --bin weftlark-recovery --target-dir build/recovery-api-check
cargo build --manifest-path examples/Cargo.toml --locked --offline --release --features wire --example recover_evidence --target-dir build/recovery-api-check
python3 -IB docs/validation/recovery-evidence/study.py --run \
  --picker build/recovery-api-check/release/examples/recover_evidence \
  --replay build/recovery-api-check/release/weftlark-recovery --output build/reproduced_evidence.json
```

用 `python3 -IB docs/validation/recovery-evidence/baseline.py --run --results build/reproduced_evidence.json --output build/reproduced_baseline.json` 读取刚生成的结果。输出已存在时脚本停止。完整复现使用 [reproduce.sh](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-evidence/reproduce.sh)，每次新建输出目录。
