# 辨识方法过拟合后，哪些任务还可以继续

**2027-01-01 · 二维滑台 · 第三轮离线合成实验**　[上一轮](../revision/README.md) · [评测设计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/RECOVERY_PLAN.md) · [冻结的新版程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/recovered.py) · [接收端的独立检查](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/coverage.py)

**发现者在补测前就找到了旧探测程序失效的原因。** 同一批归零定位任务，旧辨识程序让 1,152 项全部停用。新程序靠本机重新探测完成 1,067 项。另做补充回放，只给没有发出命令的任务复核旧能力，又完成 57 项。两台没有得到新参数的滑台贡献了这 57 项。换回更早的条件，新程序却失去了上一版做成的 32 项。**保留新的探测方法作为候选，暂不替换默认方案。**

## 发现者怎样查出原因

上一轮的 V1 是逐机标定的仿射定位器。V2 在它上面学习一个局部补偿量和四个边界。异常区域从两轴均为 [15,45] 移到 [22,52] 后，V2 在 36 台机器上都交不出参数，1,152 项全部停用。本轮隐去这项变化，让一名没有继承会话的 `gpt-6-luna` 编码智能体重新调查。

| 交付顺序 | 作者可见的新增材料 | 作者的选择和可复核结论 |
| --- | --- | --- |
| 首次诊断 | [题面](brief.md)、[V2 程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/revised.py)、[两台匿名记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/records.json) | [补测前](diagnosis.md)已发现采样锁在 13–16 与 44–47 两段，47 处仍异常，无法夹住边界。保留连续非线性和斜边区域等解释 |
| 第一轮 | [作者请求](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/queries1.json)、[24 次回复](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/responses1.json) | 沿两个方向跨过原探测范围。[第一次修正](round1.md)将低边界缩到 21–24，高边界缩到 50–54 |
| 第二轮 | [作者请求](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/queries2.json)、[24 次回复](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/responses2.json) | 低端 21 仍正常，22 开始偏移。高端 52 仍偏移，54 恢复。沿所测截面，最后一个异常整数可以是 52 或 53 |
| 交付程序 | [第二阶段要求](assignment.md) | [V3 说明](model.md)与[代码](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/recovered.py)将探测点的选择改成根据本机已见读数逐步决定，另写 `local` 提议未受影响的命令 |

首次诊断时未交付局部恢复问题。作者看过 V2 的矩形假设和源代码，所以能检查它把什么写死了。场景机制、机器名、目标、评分真值及接收端算法未交给作者。盲测依靠独立上下文和读取约定，未以操作系统强制隔离。只有一位作者，不能据此估计其他智能体发现问题的概率。

### 分发给每台机器的内容

- 作者在两台来源机上合计用了 48 次诊断补测。接收者取得同一份 V3 源码，用本机原有 6 次标定与 2 次旧见证重新开始。不会继承来源机的读数和参数。
- 新机先在分散位置采样。相对原预测的最大轴残差 ≤3 当作正常，>6 当作变化候选，介于两者间时放弃拟合。出现变化后，沿两个方向优先细分仍不确定的边界。偏差取本机异常点残差中位数。
- 每台最多为拟合探测 20 次。模型保留必在区内和仍可能在区内的范围，完整求解避开二者之间的歧义带。探测没碰到异常时，完整路径会尝试沿用旧模型。这一分支仍可能漏检。
- 完整路径同时要求两个新见证和两个旧见证通过。参数和预测在打开新见证前冻结。每轴预测与读数差须 ≤4。新见证由程序按既定规则选点，评分方独立取得读数。旧见证用于核对原有能力，可以阻止启用新参数。局部检查不能将它们当作当前工况的读数。
- 每个目标从回零开始，只允许一次命令。读数逐轴有 ±1 以内的整数噪声，评分方独立按真实位置与目标两轴之差都 ≤4 验收。发出和成功分开。V3 在每项目标上最多查 40,401 个整数命令，限制预测误差 ≤3。原 V2 在两个逆解附近各查至多 121 个位置。测量预算相同，计算量不同，实验没有证明提速，也不能把全部差异归因给选点。

## 预先约定的六组

对同一台、同一目标和同一工况配对。前两行是同一批 36 台滑台，每台 32 项。后四行是另外 24 台滑台，每台也用同样的 32 个本机目标比较四种工况。一个机体在多种工况下重复使用。表内 5,376 个任务来自 60 台机体。完整路径各有自己的拟合和验证。前两行复用上轮 V1、V2 答卷。详见[独立复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/audit.json)。

| 条件 | 任务 | V1 成功 | V2 成功 | V3 成功 | V3 未发 | 对 V1 挽回 / 退步 | V3 新探测 / 新见证 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原停用，平移后 | 1,152 | 1,076 | 0 | 1,067 | 85 | 52 / 61 | 698 / 68 |
| 同机，无变化 | 1,152 | 1,152 | 1,152 | 1,152 | 0 | 0 / 0 | 720 / 72 |
| 新机，无变化 | 768 | 768 | 768 | 768 | 0 | 0 / 0 | 480 / 48 |
| 新机，同样平移 | 768 | 724 | 0 | 753 | 15 | 29 / 0 | 480 / 48 |
| 新机，逐机换边界与偏移方向 | 768 | 703 | 0 | 663 | 105 | 38 / 78 | 480 / 44 |
| 新机，移到另一侧 | 768 | 704 | 704 | 0 | 768 | 0 / 704 | 480 / 48 |

这六组里 V3 发出的 4,403 条命令均通过，973 项未发计入任务分母。V2 在平移和逐机改变组未发，移到另一侧时全部发出且有 64 项实际失败。退步按旧版成功而新版没有成功计，包含未发。

- **诊断与迁移。** 提供过匿名读数的两台完成 63/64。未提供记录的 34 台完成 1,004/1,088，对 V1 挽回 44 项又失去 61 项。这 61 项集中在两台没有拟合出参数的机器上。按拟合结果重新分组，36 台中有 34 台缩小了异常区范围，没有一台精确确定全部四个边界。能解任务不要求完整知道全部参数。
- **局限。** 在 `new.remote` 中，异常改到 u 为 [−45,−15]、v 为 [18,48]。24 台都找到了异常。两份新见证通过，旧见证 (−55,45) 却落在每台模型的边界歧义带里。整组检查因此返回未知，768 项均未发。“新机同样平移”的 753/768 不能代表任意变化后的表现。

## 只有部分证据时

这里 **不采用未知的新参数**。从同一初态另问，若完整路径不可用，能否继续沿用不依赖未知变化的旧能力。三个分支分别使用当下已经拿到的材料，互不合并。V2 停用分支只给当时的 V2 读数。V3 中断分支只给至多 8 次读数，先记录所有建议，再继续采集。V3 缺见证分支给已完成的探测，仍不给新见证。两种提案都看不到未来测量和评分真值。

**发现者与接收者有两套判断。** 发现者的 `local` 从测量残差推断正常点与变化点，可以另找一条不受影响的命令。接收端也可以只拿 V1 按原参数算出的那一条。二者都需通过独立的 [`Coverage`](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/coverage.py) 检查。后者由评测方事先另行设计，不能算作智能体凭观测自行发现。

接收端有一项额外先验。每轴原响应是百分之一刻度的仿射系数加整数截距，最近整数中点取偶。本轮工况稳定，至多有一个轴对齐的闭矩形，区内 x 加上某个绝对值至少为 3 的固定整数，y 和区外保持原样。噪声每轴至多 1。**只有独立依据保证这一范围，才能使用下面的推断。**

1. 从六次原标定读数列举相容的原系数。原点把整数截距限制在三个值内，两次正轴测量把斜率限定在短区间。按精确舍入检查六个读数。原标定不充当本轮正常点。
2. 对每一种原响应，用本轮观测检查 y 保持不变。x 残差绝对值 ≤1 的点必须在区外，其余必须在区内。检查所有区内点是否能共享同一个偏移，并排除区内点的最小外接矩形已包含正常点的解释。没有剩余解释就停止。
3. 暂把候选命令也划进异常区。若它和已知异常点的最小外接矩形会包进任一正常点，则这条命令不可能受到该矩形影响。每种相容解释都必须得出同一结论，且每种相容原响应都必须让同一条命令达到目标容差。未知的区域可以保留。
4. 若完全没有发现异常，任何没测过的位置都可能藏着一块仅覆盖该点的异常区。这时推断能力很弱。不能把良好历史当成本轮的全面保证。

### 原停用批次

共 1,152 项。事后核对仿真真值，直接恢复全部 V1 命令有 1,076 项不受影响且成功，另 76 项会失败。整组等待则交付零项。表中“保留”只计这 1,076 项。“另救回”表示原命令会失败，另找了未受影响的命令完成。每一列都使用同一批目标。

| 此时可见的材料 | 只检查 V1 原命令，保留 | 作者建议经检查后保留 | 另救回 | 作者建议经检查后共完成 | 未获服务的原有成功 |
| --- | ---: | ---: | ---: | ---: | ---: |
| V2 停用时的 20 次读数，无补测 | 1,007 | 1,031 | 0 | 1,031 | 45 |
| V3 至多 8 次读数，模拟中断 | 978 | 1,012 | 0 | 1,012 | 64 |
| V3 实际探测结束，无新见证 | 1,072 | 1,015 | 19 | 1,034 | 61 |

只用 V2 留下的资料，作者的建议保留了 95.8% 的原有成功。1,007 项继续用同一命令，24 项改用另一条不受影响的命令。三行中两种受限方法均无命令进入真实异常区，也无已发失败。第三行直接检查旧命令反而覆盖更多目标。作者的残差规则有时会放弃整台，接收端仍可用不同的证据检查原命令。每个分支独立评分，不能直接把两列相加。

以未向作者提供记录的第一台机器 `transfer.2` 为例。V1 命令 `(14,29)` 用 V3 前八次观测还无法排除受影响。探测结束后，`(50,50)` 和 `(40,26)` 已知异常，`(21,40)` 正常。把 `(14,29)` 和这两个异常点包进同一矩形必然包含 `(21,40)`，可以排除这条命令受影响。原标定的位置误差也符合要求。32 条 V1 命令中，前八次观测能支持 29 条，完成探测但没有新见证时支持 30 条。实际受影响的两条始终未发。

### 局部建议也会误判

在 `new.remote` 的探测结束分支，作者提议 657 项。虽然都在真实异常区外，有一项受原标定精度影响，实际位置仍超差。接收端以位置不确定为由拦下，余下 656 项均成功，包含原本能做的 650 项和另外找命令救回的 6 项。无变化的新机上则出现相反的代价，即使 768 项全部可做，缺少见证时只支持 30 项作者建议。更多分组、拒绝原因和直接提案对照见[局部复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/local.json)。

### 完整路径实际未发时的补充对照

看到主试验成绩后才增加这条组合规则，使用[同批冻结的建议](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/fallback.py)，没有再叫作者调整。只处理 V3 未发且结果未知的任务。已经发过命令的不重试，见证明确反对的不绕过。先看原命令，再看此前封存的 `local` 建议。仅用当次探测先核一次，再加入当次新见证复核一次，两次都支持才可选。后来的见证只能否决。没有新增采样，不用真实效果选择分支。表中每项最多执行一次。

| 条件 | 完整路径成功 | 补用原命令 | 补用其他建议 | 合并后成功 | 仍未发 | 旧成功仍丢失 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 原停用，平移后 | 1,067 | 57 | 0 | 1,124 / 1,152 | 28 | 4 |
| 新机，同样平移 | 753 | 0 | 0 | 753 / 768 | 15 | 0 |
| 新机，逐机换边界与方向 | 663 | 58 | 4 | 725 / 768 | 43 | 16 |
| 新机，移到另一侧 | 0 | 627 | 29 | 656 / 768 | 112 | 54 |

无变化的两组维持全成功。原停用组里恰有两台没有得出 V3 参数。`transfer.8` 原可做 32 项，补回 30 项。`transfer.16` 原可做 29 项，补回 27 项。合计 64 个请求，原本可做的 61 项中补回 57 项，未发 7 项。四组共补回 775 项，均未进入真实异常区，评分端未观察到补发后失败。条件保证缺失时不作局部补发。详见[逐机结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/fallback.json)。这组规则尚未经过新一轮留出。

## 回到更早的任务

[补充回归](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/retention.py)使用上轮其余四组，沿用当时的机体、目标、阶段和噪声种子。单列这些条件，避免新场景的收益掩盖已有技能退步。[独立复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/retention_audit.py)逐项核对旧记录与新判定。

| 条件 | 目标数 | V1 成功 | V2 成功 | V3 成功 | 相对 V2 退步 | 受退步影响的机器 | V3 未发 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 最初 36 台，无变化 | 432 | 432 | 432 | 420 | 12 | 1 | 12 |
| 最初 36 台，原异常区 | 432 | 410 | 429 | 397 | 32 | 22 | 35 |
| 上轮另 36 台，原异常区 | 1,152 | 1,074 | 1,150 | 1,058 | 92 | 34 | 94 |
| 上轮另 36 台，原异常区反向 | 1,152 | 1,074 | 1,149 | 1,058 | 91 | 31 | 94 |

四组都没有 V3 已发失败，也没有挽回 V2 未成功的项目。原 22 次失败，V2 救回 19 项，V3 只救回其中 4 项。原来 V1 成功的 410 项，V3 仍完成 393 项，另外 17 项未发。两部分相加正好解释相对 V2 少掉的 32 项。

[事后定位](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/limits.json)显示，在最初机器的原异常区，逐个把这 32 项旧成功命令代入 V3，全部位于 V3 不能判明的边界带。无变化条件下的 12 项则集中在 `new.23`。第 17 次观测出现 4 个单位的残差，落入作者预留的 4–6 未分类范围，整台提前停止。

## 两个不能消除的盲点

- **模型范围内也能漏掉整块。** 在冻结后的补充反事实中，给 `new.clean` 加一块 u 为 [−45,−15]、v 为 [−8,22]、x 增 12 的区域。逐台核实 24 台的原拟合、V2 与 V3 所有拟合和见证位置都在区外，因此相同噪声下读数与选择不变。三版各有 21 台合计 54/768 项从成功变成已发失败。例如 `recovery.0` 的第 11 个目标 (−38,−27)，指令 (−45,−8) 的实效由 (−39,−26) 变成 (−27,−26)。这是[冻结命令的复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/recovery-slide/gap.json)，没有将失败反馈给下一项目标。
- **模型范围本身需要依据。** 在原停用记录中，`transfer.0` 的 (−1,−14) 通过局部检查，实际到达目标 (−5,−27)。如果另有未声明的第二块异常恰好覆盖该未测命令，x 再加 12，现有读数完全一样，实际会到 (7,−27)。无法独立确认单区域假设时，接收端返回 `unproved`。

[Identification 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/identification-v1.md) 仍冻结无法辨识的联合参数。局部继续只适用于另有依据的既有能力，不能据此激活新参数。这里的 `supported` 只说明当前合成模型下有足够依据做这次离线比较。连续动作还涉及整条轨迹、共享资源、时限、撤销、保护与独立结果验收。未改协议、Rust 默认行为或设备授权。

## 复查与重建

在框架根目录运行。三轮共用机体种子 `731947`。上轮档案来自框架 `9584d08`。补测噪声另以 `recovery-probe-v1`、轮次、机体、命令和重复序号区分。新机取 `recovery.0` 到 `recovery.23`，测量用 `recovery-test-v1`、机体、阶段、命令及重复序号区分。相同输入和阶段共享噪声。原始逐台输出留在本机 `build/`。以下复核从冻结输出重建目标真值与判据，`limits.py` 还调用已审阅的 V3 预测函数。

```sh
D=docs/validation/recovery-slide
P=examples/transfer_lab
O=build/revision-blind-pxtAb7/results
R=build/recovery-blind-rObURS/results
T=build/recovery-retention-v9vlJw/results
python3 -IB "$D/audit.py" "$R" "$O" | diff -u "$D/audit.json" -
python3 -IB "$D/retention_audit.py" "$T" "$O" | diff -u "$D/retention.json" -
python3 -IB "$D/limits.py" --main "$R" --retention "$T" --candidate "$P/recovered.py" | diff -u "$D/limits.json" -
python3 -IB "$D/test_coverage.py"
for check in local fallback gap
do
    python3 -IB "$D/$check.py" "$R" | diff -u "$D/$check.json" -
done
python3 -IB "$D/fallback_audit.py" "$R" "$D/fallback.json"
python3 -IB "$D/fallback.py" "$R" --unconfirmed | python3 -c 'import json,sys
assert all(g["fallback_success"] == 0 for g in json.load(sys.stdin)["totals"].values())'
```

第一次运行在第 73 条转入新机时中断，原因是台架调用的 V1 预测函数未接入。仅修正台架，直接调用 V1 自带的预测函数，保留中断记录 `build/recovery-blind-8sult0/results`。新目录从头运行，前 72 条逐字节一致。程序、分组、预算和成功判据均未随成绩调整。

若缺少原始输出，先按[上轮重建说明](../revision/README.md#复查方法)生成 `O` 对应的旧档，随后在框架根目录执行以下命令，再将 `R`、`T` 指向新结果复查。仅运行已审阅的本地程序。台架的语法与摘要检查不能隔离任意外来代码。

```sh
D=docs/validation/recovery-slide
P=examples/transfer_lab
run=$(mktemp -d build/recovery.XXXXXXXX)
mkdir "$run/public" "$run/r1" "$run/r2"
python3 -B -m examples.transfer_lab.recovery_bench --publish --episodes "$O/episodes.jsonl" --out "$run/public"
cmp "$run/public/records.json" "$D/records.json"
for i in 1 2
do
    python3 -B -m examples.transfer_lab.recovery_bench --collect --episodes "$O/episodes.jsonl" \
        --queries "$D/queries$i.json" --round "$i" --out "$run/r$i"
    cmp "$run/r$i/responses.json" "$D/responses$i.json"
done
R="$run/main"
T="$run/retention"
python3 -B -m examples.transfer_lab.recovery_bench --evaluate --episodes "$O/episodes.jsonl" \
    --old "$P/discovered.py" --prior "$P/revised.py" --candidate "$P/recovered.py" \
    --sha256 d088cd2fb520ccde1370d1d0b7f8aa0fd0d43886ddef9e57b2a2f2e8e801593b --out "$R"
python3 -IB "$D/retention.py" --episodes "$O/episodes.jsonl" --candidate "$P/recovered.py" --out "$T"
```

| 输入或输出 | SHA-256 |
| --- | --- |
| 上轮 `episodes.jsonl` | `925a8b1a4a0dc9896d7c9d57bb81f78b0c7cf11a2e3c277ef79e0f2b465cdbd9` |
| `RECOVERY_PLAN.md` | `4d5afb12a299f54e92d728383be1e60d69bf249d4fa1a650ca865db49da379bb` |
| `recovered.py` | `d088cd2fb520ccde1370d1d0b7f8aa0fd0d43886ddef9e57b2a2f2e8e801593b` |
| `recovery_bench.py` | `a350eeff8af96019291e02752c83883384547a9c7f049c7349b637a83852580c` |
| `coverage.py` | `26a48641f2d7cc3c9d2a51827b69943bcedda10cd72b1a1c6414020fed964ef7` |
| 六组 `episodes.jsonl` | `3e8ae1ee41326773c140fcfc6aaa3bf3e100a55a0e2e815136dbe7610bb95d94` |
| 四组回归 `episodes.jsonl` | `bd7d8406209b4fff0df22105e5286d4b4a5a482ddbfbb1e320ecde8bd03b5d8f` |
