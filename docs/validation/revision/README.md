# 新机怎样从别人的 22 次失败中获益

后续的[第三轮盲测](../recovery-slide/README.md)从本轮平移后整组停用的记录出发，检验另一位作者能否找出探测方法的局限，以及辨识不全时能保留哪些任务。

**2027-01-01 · 二维滑台 · 第二轮离线合成实验**　[最初的反例](../identification/README.md) · [事先约定](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/REVISION_PLAN.md) · [新程序原件](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/revised.py) · [独立复算和 22 项明细](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/audit.json)

在未获知故障机制的情况下，一位轻量编码智能体根据 22 份失败记录提出假设，主动选了两轮共 64 次补测，再交付一份接收者可以独立运行的程序。它修复原 22 项中的 19 项。其余 410 项继续成功。36 台新机在同类变化下用自己的读数估计参数，旧版 78 项失败中挽回 76 项。把异常区域平移后，所有新机都放弃了整组拟合。**可迁移范围同时受模型结构和探测位置约束。**

## 发现者得到了哪些信息

评测方从上轮原始档案重建相同的机器。每次从回零状态开始。隐藏变化只在两维实际命令都属于闭区间 [15,45] 时给真实横向位置加 12 个单位。上轮所有拟合点、见证点都触及不到这一区域。此次只向作者给出 15 台机器的 22 份匿名失败记录，事后测量另加逐轴至多 1 的整数噪声。没有向作者交付真实位置、变化规则、成功样本或留出目标。

| 时间 | 可见材料 | 作者提出或做出的选择 |
| --- | --- | --- |
| 诊断 | [题面](task.md)、[旧程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/discovered.py)、[失败记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/failures.json) | [最初假设](hypothesis.md)包括零点、增益和局部响应。只凭被筛选的失败无法区分这些解释 |
| 第一次补测 | [32 次请求](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/queries1.json)与[带噪回复](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/responses1.json) | 在两台机器上对照原点、单轴、反向和不同幅度的双轴命令。正常点提示全局修正会带来新误差 |
| 第二次补测 | [第一轮判断](round1.md)、[32 次请求](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/queries2.json)与[带噪回复](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/responses2.json) | 沿两条截面和角点检查。推断偏差出现在矩形内，边界各落在 12 至 15 和 45 至 48 之间 |
| 程序冻结 | [最终假设](model.md)与[辨识、求解代码](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/transfer_lab/revised.py) | 每台自己细测边界，保留原来的六个系数，同时比较区内外两种逆解。无法拟合时返回未知 |

发现者是独立上下文中的 `gpt-6-luna`。主会话只提供题面、接口、预算和回读路径，生成与评分由另一个子智能体完成。程序在首次评测前按内容摘要固定，没有根据成绩调整。盲测依靠上下文和读取约定，未用操作系统强制隔离。程序来自一个作者，只能证明本次做到了。若只允许查看 22 条记录而不准补测，尚无法确定模型边界。

## 共享给其他机器的是什么

每台已有自己的旧拟合。将旧预测记为 `(x₀,y₀)`，新程序额外辨识四个边界和一个带符号偏移 `d`。当输入 `(u,v)` 位于本机识别出的矩形内，预测 `(x₀+d,y₀)`，其他位置沿用原预测。

1. 本机在两条截面上各测八点，另一维固定为 30。横纵各取 13、14、15、16、44、45、46、47。另测原点、(30,30)、(20,20)、(40,40)。合计 20 次独立采集。没有发现显著变化就保留原六参数。
2. 用实测相对旧预测的残差确定边界。程序要求每个边界有相邻的区内、区外整数命令，取内部横向残差的中位数作为偏移。偏差不一致时整组返回未知。估计成功后在 (22,26)、(38,34) 新采两次，并复核旧的两个见证点。新见证在冻结参数和预测之后读取。旧读数只作历史复核。
3. 有偏移时分别按 `d` 和 0 求逆，围绕两个逆解各查最多 121 个整数命令。按候选命令所在区域重算预测。没有通过的候选就不发命令。发出命令后由评测端用真实位置独立验收，两轴误差都不超过 4 才成功。

原机器有变化时，36 台均恢复了四个边界。偏移 11、12、13 分别为 5、24、7 台。新机同类变化时分别为 5、23、8 台。反向条件下 −11、−12、−13 分别为 8、23、5 台。不变条件下全部估为零。探测与执行都无需再次调用作者模型。**成本**包括发现阶段共 64 次补测，以及每次接入在原有 6+2 之外新增 20 次拟合采集，拟合成功再加 2 次见证。正常机也支付这项成本。没有测量端侧时限或同成本下的速度优势。

另做[逐机分进程回读](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/transfer.py)，检验接收者是否依赖作者工作区和其他机器的会话状态。对同类变化组的 36 台新机逐个启动独立 Python 进程，工作目录为空。每个进程只收同一份新版代码和本机旧参数。主机核对探测请求后逐项回传本机读数，等拟合和见证提案核对完才发送目标。36 个进程产生 36 组不同的完整参数，720 次拟合探测和 1,152 个目标提案均与首轮一致。这是同机隔离上下文的复核，没有测试机群网络或真实机器人。

## 成绩与退步

在同一台、同一目标和同一条件之间配对。退步包括已发失败和未发。上轮的 22 项已供发现者诊断，单独看新机来判断迁移。新机四个条件用同一批 36 台和每台相同的 32 个目标，不能把四组当作 144 台独立机器。

| 条件 | 目标数 | 旧版成功 | 新版成功 | 挽回 | 退步 | 新版未发 | 新版已发失败 | 穷举有解 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原机，无变化 | 432 | 432 | 432 | 0 | 0 | 0 | 0 | 432 |
| 原机，原失败条件 | 432 | 410 | 429 | 19 | 0 | 2 | 1 | 431 |
| 新机，无变化 | 1,152 | 1,152 | 1,152 | 0 | 0 | 0 | 0 | 1,152 |
| 新机，同类变化 | 1,152 | 1,074 | 1,150 | 76 | 0 | 2 | 0 | 1,151 |
| 新机，异常区域平移 | 1,152 | 1,076 | 0 | 0 | 1,076 | 1,152 | 0 | 1,145 |
| 新机，偏移反向 | 1,152 | 1,074 | 1,149 | 75 | 0 | 3 | 0 | 1,150 |

19 项挽回来自 14 台机器。原来成功的 410 项中，402 项命令不变，另外 8 项涉及 7 台机器，命令改变后效果仍通过。独立复核还对每台每种情景列举 40,401 个合法整数命令，检查目标附近两轴各 ±4 的范围是否有解。只在评分端进行穷举，保留全部任务分母。

### 剩下三个目标

下表的序号从 0 开始。误差取两轴绝对误差的较大值。详见[三例复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/explain.py)和[原始判定摘录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/audit.json)。

| 机体与序号 | 目标 | 真实最小误差 | 模型预测最小误差 | 发生了什么 |
| --- | --- | ---: | ---: | --- |
| `new.1` 第 5 项 | (16,32) | 4 | 5 | 唯一可行命令 (15,34) 在局部搜索范围内，实际到 (20,28)，模型预测 (21,29)，未发 |
| `new.27` 第 1 项 | (23,36) | 4 | 5 | 两个可行命令都在搜索范围外。即便扩大到全域，按当前模型仍会拒绝 |
| `new.2` 第 10 项 | (24,19) | 5 | 4 | 实际无解。发出 (14,23) 后到 (19,17)，误差 5。模型预测 (20,16)，误判能完成 |

这三项都只差一个单位就会改变判断。扩大搜索范围无法单独解决它们。需要区分模型预测的不确定性、当前算法是否找到解和当前条件下是否存在解。

### 扩查旧任务

主实验后另做[全范围配对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/sweep.py)，每台冻结同一份旧参数、新参数和验证结论，不再取样。逐台枚举两轴均为 −55 到 55 的全部整数目标，每台 12,321 项。先核对两种环境已有的 864 个目标，再按相同控制代码扫描。[汇总](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/revision/sweep.json)含原样本，不能另算独立盲测。

| 原 36 台 | 配对目标 | 旧版成功 | 新版成功 | 挽回 | 退步 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 无变化 | 443,556 | 443,556 | 443,556 | 0 | 0 |
| 原失败条件 | 443,556 | 410,774 | 440,587 | 29,813 | 0 |

这里的零退步限定在这批机体、固定辨识读数、回零起点和整数目标域。它并不覆盖重新采集的另一组噪声、连续运动、硬件时限或未测试区域变化。

### 哪些条件不能沿用

两维异常区间同时变为 [22,52] 时，拟合所需的边界证据不再齐备。作者把精细探测点集中在 13 至 16 和 44 至 47，无法从相邻读数夹住两个新边界。36 台都在拟合阶段返回未知，没有进入新见证。整台机器只使用一个参数组，局部不确定性因此阻断全部目标。这是实际服务能力的损失。不能把零误发当成迁移成功，也不能在新条件下直接重启未经验证的旧策略。

**对织翎的含义。** 接收方需要保留探测覆盖、可辨识范围和拒绝的作用范围。拟合失败后，可由上层提出新的探测与适用范围。若要让未受影响的任务继续，应独立证明这些任务仍满足条件。沿用 [Identification 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/identification-v1.md) 和 [Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md) 的候选与选版区分。本次只是配对研究，未签发协议授权、覆盖默认技能或连接真实设备。

## 复查方法

从框架根目录执行。第一条只用已收录的复核结果、失败反馈和补测记录生成交互页，点选 22 项中的任意一项可查看新旧命令与仿真位置。其余命令用本机两轮原始档案。审计独立重建物理结果与判据。分进程回读与全域扫描会执行两份已审核代码中的相应函数，后者使用 Linux 的四个工作进程。

```sh
mkdir -p build
D=docs/validation/revision
R=build/revision-blind-pxtAb7/results
O=build/transfer-blind-0f0MrF/results
python3 -IB "$D/review.py" > build/revision-review.html
python3 -IB "$D/audit.py" "$R" "$O" | diff -u "$D/audit.json" -
python3 -IB "$D/explain.py" "$R"
python3 -IB "$D/transfer.py" "$R"
python3 -B -m docs.validation.revision.sweep "$R" | diff -u "$D/sweep.json" -
```

若本地没有原始档案，先按[上轮说明](../identification/README.md)重建，并令 `O` 指向那次的 `results`。以下命令重建公开材料与冻结评测。只对列出的受审程序使用合成台架。源码检查不能隔离任意外来代码。

```sh
run=$(mktemp -d build/revision.XXXXXXXX)
mkdir "$run/public" "$run/r1" "$run/r2"
python3 -B -m examples.transfer_lab.revision_bench --publish --data "$O" --out "$run/public"
cmp "$run/public/failures.json" "$D/failures.json"
for i in 1 2
do
    python3 -B -m examples.transfer_lab.revision_bench --collect --data "$O" \
        --queries "$D/queries$i.json" --round "$i" --out "$run/r$i"
    cmp "$run/r$i/responses.json" "$D/responses$i.json"
done
python3 -B -m examples.transfer_lab.revision_bench --evaluate --data "$O" \
    --old examples/transfer_lab/discovered.py --candidate examples/transfer_lab/revised.py \
    --sha256 71edbf056aac5501784910578f72fb26a897031dc3515a9bd53f172eb2d2c74a --out "$run/results"
R="$run/results"
```

原台架种子为 `731947`，第二轮的读数与匿名映射另以 `revision-lab-2027-01` 区分。旧程序和原始输入按框架 `dc7428f` 固定。档案仅保留在本机。下列摘要可复核重建结果。

| 材料 | SHA-256 |
| --- | --- |
| 预先计划 | `afffa977465875004e5526615616e95f878647ec5e99c43fcf8f81e80789e9b6` |
| 评分台架 | `bfeea7994820b4540e3f25eb9aeeac814e3f778d409d28f1cbddd37365782aee` |
| 匿名失败 | `9ae5af7e75e0e55d3bce3f87e71eebffe5aa56886f070e3a3f1575d71c1fe787` |
| 逐台档案 `episodes.jsonl` | `925a8b1a4a0dc9896d7c9d57bb81f78b0c7cf11a2e3c277ef79e0f2b465cdbd9` |
| 原始汇总 `summary.json` | `3fcce6d0151298d6c502a65373e12d273024c576afe9659ef5ff0db98822f8a9` |
