# 四车共享经验，能少练多少次停车？

**2027-01-01 · 一维解析仿真**　[试验前约定](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/team_braking/PLAN.md) · [逐个场景](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/seeds.csv) · [各轮成功数](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/curves.csv) · [独立复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/audit.json) · [集群共享](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/sharing.md)

四辆车各练各的路面，收车后才交换这轮学到的制动规律。如果消去各车已知的标定差异后，规律确实相同，**全队平均练习 52.2 次就达到独立学习要练 188.2 次的水平，少练 72.3%**。按达标用掉的单核 CPU 时间算，提速约 **2.53 倍**。若同名路面还存在未声明的车辆差异，直接合并甚至会让所有场景都无法达标。

![相同规律下共享更快，未声明的差异使共享效果反转](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/learning.svg)

## 同样的练习和计算预算

每轮每车练一次。四车共用一核，每个场景最多 96 轮、全队 384 次练习。每轮冻结估计，让四车各在八种熟悉的路面上试八个未用于练习的目标。仿真终点与目标相差不超过 5% 算停准。全队连续三轮各至少停准 218/256 次（85%）时记下第三轮，之后仍练满 96 轮。64 个场景逐一配对，表中成功率的分母都是 16,384。

| 标定后规律相同 | 达标场景 | 达标时全队平均练习 | 练 96 次 | 练 192 次 | 练 384 次 | 练满的平均 CPU |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 各自学习 | 64/64 | 188.2 次 | 74.84% | 86.49% | 93.52% | 265.0 µs |
| 同样的练习并共享 | 64/64 | 52.2 次 | 93.57% | 96.52% | 98.13% | 365.0 µs |
| 错开路面，各自学习 | 64/64 | 178.1 次 | 75.10% | 87.07% | 93.67% | 264.4 µs |
| 错开路面并共享 | 64/64 | 56.3 次 | 93.45% | 97.12% | 98.22% | 365.8 µs |

- **练习效率。** 主对照只改变是否分享，同车同轮的路面、目标、扰动与测量噪声相同。两组平均练习数之比为 **3.61**，以整组场景为单位配对重采样 4,000 次，95% 分位区间为 **3.26–3.99**。另两组让车错开练习路面，组内比较为 3.17 倍。没有证据说明错开路面还能稳定提高共享的效果。
- **算力成本。** 主对照练到达标需要 130.93 和 51.77 µs。练满相同轮数，共享多用约 38% 的 CPU。0.5 CPU 秒的预设上限从未触发，所以再用每个场景四组跑完所需时间的最小值作共同上限，平均 263.59 µs。允许把预算用足时，各自学习平均跑 95.16 轮，成功率 93.48%，共享跑 69.47 轮，成功率 97.60%。
- **再对齐实际练习数。** 补充分析把四组都截到共同上限内能完成的相同轮数，平均 69.02 轮。各自学习停准 **14,855/16,384（90.67%）**，共享停准 **15,995/16,384（97.63%）**。共同上限相同，较快一组可以有剩余算力。上限取自本机计时，复跑时轮数会变。
- **达标后的稳定性。** 主对照中各自学习有 13/64 个场景在达标后又跌破过 85%，共享有 9/64。练满时各场景最弱一辆车的平均成功率为 88.72% 和 96.24%。三轮达标用于比较学习速度，直接据此永久撤掉监督会漏掉后续退步。

## 达标后回落，是过拟合吗？

**能看到部分样本练习误差下降、对新目标表现变差，不能据此认定代码被优化过头。** 这轮程序、模型形式和路面固定，每轮只更新八个系数的估计。没有用验收结果挑参数。原先连续看同一套 256 题，挑出先达标又回落的时点，会放大波动。

[事后复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/regression.json)冻结首次达标、之后第一次跌破门槛和第 96 轮的参数。另给每种子每车每路面抽 512 个目标，合计每种子 16,384 个，同一批目标横跨各时点和两组。用已知的仿真噪声分布积分得到停准概率，真值只用于复核。表中只含原来回落的序列。

| 原来回落的组 | 新目标上的平均停准概率，达标 → 回落 → 末轮 | 回落时比达标差 | 在新目标上也从 ≥85% 降至 <85% | 末轮优于首次达标 |
| --- | --- | ---: | ---: | ---: |
| 各自学习 | 87.69% → 86.89% → 93.40% | 9/13 | 1/13 | 13/13 |
| 共享学习 | 88.28% → 84.83% → 97.67% | 8/9 | 4/9 | 8/9 |

在相同的截至回落轮的练习记录上，两组对数系数均方误差分别从 0.004113 降至 0.003992、0.003785 降至 0.003617，全部 22 条都改善。新目标的停准率是另一个指标。共享组回落时有 5 条低于 85%，其中 1 条在首次达标快照上就低于 85%。这种差别正是另留样本的价值。

包含未回落的场景，64 对首次达标到末轮的平均停准概率各自学习由 86.75% 升至 93.71%，共享由 90.53% 升至 98.28%。本例支持保留独立验收、旧工况和参数估计的误差范围。需要检验程序是否过拟合时，应另留**未参与任何搜索**的路面、载荷、机体与组合，固定选择规则后再测。[调参反例](../harness/README.md)另测了真实系数改变时的退步。

## 为什么共享能提速，又会在哪里失败？

每台车选择一个整数速度，仿真器根据速度和路面计算停车距离。练习只给带噪声的距离读数。把读数除以本车标定后的速度平方，再取对数，就能取得本次路面系数的估计。即使这次没停准，读数也提供了信息。每辆车保留各路面估计的和与样本数。共享时，每轮只传新估计，按来源车和轮次去重。接收方用自己的标定生成下一轮动作。

这个例子特意选了很有利于共享的条件。练满后，每车在每种路面亲自测了 12 次，共享后可用 48 次。每车的路面次序随机，求解方法和速度标定已知，学习只更新八个参数。四车没有自行发明制动公式，也没有探索不同的算法。路面直接可识别，留出的是新目标，没有测试陌生路面。

压力组在每种路面随机给四台车的对数系数分配 −0.09、−0.045、+0.045、+0.09 的偏差。共享时仍假设标定已经充分。四种偏差平均后相互抵消，各车越来越精确地估计出车队均值，自己的偏差却一直存在。

| 同名路面有未知差异 | 各自学习 | 直接共享 |
| --- | ---: | ---: |
| 达标场景 | 64/64 | 0/64 |
| 练满后停准 | 15,323/16,384（93.52%） | 5,059/16,384（30.88%） |
| 同一 CPU 上限且练习数对齐，平均 68.86 轮 | 90.78% | 31.03% |

未达标项在统计文件里截尾到 384 次，实际达标轮与耗时留空。此处无法估计共享达标的时间比。这个反例支持[集合学习](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md)中把可迁移内容与本机拟合分开。建议接收车先让本机估计和外来估计分别预测后续读数，必要时仅复用求解程序。此轮未测试自动识别差异的算法。

## 学成后，小程序能更快或更准吗？

把最后一轮的估计冻结，让同一个新目标经过三种[决策实现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/team_braking/policy.py)。枚举计算全部 226 个候选速度。直接解利用距离随速度单调增加，只比较实数解两边的整数。内化程序提前把本车标定和路面估计合成常量，生成一个只接收目标距离的 Python 函数。每车每种路面只需生成一次。

| 同一批 16,384 次请求 | 单次中位数 | P95 | 另一次计时中位数 | 停准 |
| --- | ---: | ---: | ---: | ---: |
| 逐个枚举 | 5.814 µs | 6.763 µs | 5.253 µs | 16,078 |
| 每次直接求解 | 0.259 µs | 0.304 µs | 0.255 µs | 16,078 |
| 内化成函数 | 0.182 µs | 0.280 µs | 0.184 µs | 16,078 |
| 空函数计时对照 | 0.046 µs | 0.061 µs | 0.047 µs | — |

计时使用主条件共享组，预热后每种方法逐项测六遍，包含计时器和调用开销。2,048 个函数的一次生成成本中位数为 0.142 µs。**相对枚举快 31.95 倍，其中大部分收益来自换用直接解法。单看预先固定参数，额外快 1.42 倍。** 两种条件、四组共 131,072 个末轮案例的三种动作完全相同。学习时就使用直接解法，没有刻意加入随机试错。成功率提升来自更好的估计。单独改写等价程序未提高成功率，也没有检验在设备截止时间内多完成多少任务。

### 补充小样本 · 轻量语言模型直接决策

本机 `dsh` 缺少 DeepSeek 凭据。由 `gpt-6-luna` 子智能体运行与复核仿真。主体比较完全在 Python 中完成，各车学习期间不调用语言模型。主试验后再从共享组抽取 32 个末轮案例，给轻量模型同样的六位小数输入，不提供真值。低推理档的一次直接作答和一次允许 Python 的作答都选对 32 个速度。另用两个独立会话直接作答计时。

| 32 题整批 | 预测误差最小的动作 | 仿真停准 | 从工具交题到收到整批回复 | 同批本地函数耗时中位数 |
| --- | ---: | ---: | ---: | ---: |
| 计时一 | 32/32 | 31/32 | 14.60 s | 4.12 µs |
| 计时二 | 31/32 | 31/32 | 16.53 s | 5.33 µs |
| 内化程序 | 32/32 | 31/32 | — | 见上两次本地对照 |

模型时间包括工具往返、调度和生成，本地对照在同一进程热跑 1,000 批。边界与算力不同，不能用两者相除估算模型的纯推理提速。32 题重复使用，不增加独立场景数。第二次第六题给出 163 而非 164 cm/s，仍在容差内。种子 41031 的第 3 号车在第 7 号路面上选了最优的 132 cm/s，目标 81.05 cm，预测 81.40 cm，仿真终点 86.18 cm，偏差 +6.32%。**选对动作与最终停准需要分开验收。**

## 复核与复现

在框架根目录运行，使用 Python 标准库。本机为 Linux、Core Ultra 9 285K、CPython 3.14.4。可按本机可用核心调整或去掉 `taskset`。练习在一个进程串行模拟，五遍重新初始化、轮换执行次序，取各轮累计 CPU 时间的中位数。计入决策、运动、读数、更新和共享合并。目标与噪声生成、评分、归档和离线分析另计。无真实通信、协议序列化、目录访问、并行硬件、实车时限或生产审批。

```sh
out=$(mktemp -d)
taskset -c 0 python3 -B -m examples.team_braking.trials --out "$out"
taskset -c 4 python3 -B -m examples.team_braking.timing --self-test --data "$out" --out "$out" --repeats 6
taskset -c 9 python3 -B -m examples.team_braking.audit --out "$out/audit.json"
python3 -B -m examples.team_braking.report --data "$out" --out "$out/publish"
python3 -B -m examples.team_braking.regression --data "$out" --out "$out/regression.json"
python3 -B -m examples.team_braking.luna --data "$out" --export-inputs "$out/inputs.json" > "$out/luna-scores.json"
cmp "$out/publish/curves.csv" docs/validation/team-braking/curves.csv
cmp "$out/luna-scores.json" docs/validation/team-braking/luna-scores.json
```

- [参数](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/manifest.json)与[仿真程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/team_braking/trials.py)生成完整逐次记录。[独立审计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/team_braking/audit.py)不导入估计器和控制程序，重建 196,608 次练习、49,664 份快照与对应曲线，末轮再逐案枚举。修改初始评分、重复练习、重复计时行、重复曲线或验收行都被拒绝。审计核对时间记录的一致性，无法证明计时来源。
- [曲线表](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/curves.csv)以各组成功数计。[逐场表](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/seeds.csv)的 `affordable_round` 是各组在共同 CPU 上限内能完成的轮数，`common_round` 取四组的最小值。每个 `pass` 列分母 256。`fell_below_after_hit` 标记达标后又跌破门槛。复核 CPU 与轮数时用同一次运行的档案。
- [计时实现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/team_braking/timing.py) · [首轮汇总](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/timing.json)与[分批数据](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/timing.csv) · [复测汇总](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/timing-repeat.json)与[分批数据](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/timing-repeat.csv)。本机原始仿真和计时记录位于 `build/team-poc.gXZNua/`，重复计时未计为新增经验。
- [模型输入与作答](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/luna.json) · [逐项评分结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/team-braking/luna-scores.json) · [计时入口](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/team_braking/roundtrip.py)。以上命令只回放已存答案。另测时给新会话调用 `python3 -B -m examples.team_braking.roundtrip start "$out/turn" "$out/inputs.json"`，按题意直接判断，再以 `python3 -B -m examples.team_braking.roundtrip finish "$out/turn" "$reply"` 交回 JSON 数组。每轮使用新目录。原始等待时间和新模型作答会变。
