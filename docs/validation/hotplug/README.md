# 加入、换代与联合工位的首次写入

[第三方扩展教程](../../../examples/hotplug/README.md) · [信息流](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md) · [成员与占用](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/membership-v1.md) · [使用时刻](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v1.md) · [联合触发](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint.md)

**2026-12-30　协议 0.2，子模块 `f58bbd0`。** 本次只用合成事件、进程间通信、模拟整数电机和已有的离线记录。先检查接入是否改变应用，再查在途回复是否仍有权写入，最后逐项查明能否退出。不同检查的分母、输入与证据来源分别列出。

## 1　一个应用，两种外部实现

[复核程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/hotplug.py)在空临时目录建立下游 Cargo 工程，只修改两个依赖的路径。编译完成后再把本地 Python 程序和端口文件装到临时目录，运行期间启停不同的控制进程。开始和结束核对框架及应用源文件的内容摘要、二进制字节和宿主进程身份。接入方实现 `axis.increment`，分别每拍走 1 mm 或最多 3 mm。两种算法都读取每次请求的位置。组合需要工位 1、2 和共享的交接位，另一项独立任务使用工位 3。目标均为 6 mm，初值全零。

[结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/hotplug/bench.json)有 83 次宿主调用。另一个 Python 实现按记录核对 5 次能力选择、64 个成员事件、11 条首次写入检查，以及事件前后持有的资源。10 次确知写入、1 次确知未写。旧回复和重复回复在进入写入检查前即被拒绝。

| 回放序号 | 发生的事 | 观察到的结果 |
| --- | --- | --- |
| 3、6、11、16–17 | 缺少执行端，随后 A、B 补齐。A 走了一步后有更快的备用端加入 | 首次无法匹配，后续组合没有被抢占 |
| 20–25 | B 进程退出，旧回复送达。新 B 加入，旧 B 的离开消息再次到达 | A 已写 1 次、B 为 0 次。旧回复失效，旧离开消息不能移除新 B，旧占用仍阻止重用 |
| 28–37 | 缺少 B 退出证明，随后补齐 | 交接位、A、B 三处占用一直保留到第 36 次。期间 C 仍能推进。新组合改用备用端和第二代 B |
| 39–54 | 将第 12 次的旧回复交给新组合，再重放一次已消费的新回复。备用端停止接新单 | 拒绝原因依次为 `wrong_request`、`no_request`。既有任务仍能完成两轮独立写入，各到 6 mm |
| 55–65 | A 在 7 ms 采样，12 ms 才使用。C 到期后进程退出 | A 的 5 ms 入口条件已过期，20 ms 的位置条件与 150 ms 的绑定截止不能替代它。C 已到 3 mm，仍占用 `motor.C` |
| 66–83 | A 换代，旧回复再次到达 | 拒绝旧回复。新实现从实读的 1 mm 走到 4、6 mm。C 仍缺退出证据 |

每次调用按设定的合成时刻串行处理。写前检查和离散增量在同一模拟时刻完成，模拟电机在单拍结束后无惯性。用模拟读回和退场检查构造证明。这里没有应用现场版本锁或工业审批，也没有为全任务出具物理成功证明。未测进程创建、通信阻塞、断电恢复、墙钟抖动或机械制动。不能用这个台架推断独立输出可同时启动。

## 2　成员变动与边界输入

Rust 和[独立 Python 实现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/lifecycle_peer.py)各通过 Membership 1 的 51 案与 Use 1 的 74 案。[差分复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/lifecycle.py)再比较 1,709 份成员输入和 1,526 份使用输入。包括字段缺失、时刻超过 2⁵³ ns、追加 257 个条件和大规模清单。随机种子依次为 20261231、20261230。没有按通过数反推可靠性。

独立的一条 2,817 事件记录使用种子 20261232。初始 1,024 个成员，组成 512 对，每对独占两个端点和一个工位。128 对中有一员明确离开再以同清单的新代次返回，另有 128 对中一员静默超期。对前一组先试旧代续期及未经清场的重新绑定，再分别提交完整和缺项证明。64 对完整退出后重新绑定，其余 64 对保留原占用。

最终在线 896 个成员，含已忙成员。运行中 320 对，另有 192 对待退出。1,536 项占用中有 576 项仍属待退出组合。两个实现的逐事件回复和终态相同。协议没有统一数量上限，本次未测量分布式一致性、吞吐或最大容量。

## 3　许可还有效，几何条件已失效

[早期 SLAM 数据复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/check_delivery.py)读取锁定散列的两份逐行表、256 行边界表和第三轮汇总日志。每轮 96 条，首次接收通过 70、72、72 条。在接收时刻用原几何重算，各有 37、36、37 条已经不符，均仍在 80 ms 许可内。该例以整数关系 `24 × t_ns < 1,000,000,000` 表示入口条件。第一拍不符的整数时刻为 41,666,667 ns。

只用前两轮可逐项核对的 142 条，分别假设检查到首次使用耗时上界为 0、1、2 ms 或未知，共构造 568 个 Use 1 输入。与几何算式和 Python 结果一致，仍有机会通过的条数依次为 69、68、47、0。[结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/hotplug/delivery.json)中没有任何真实写入回执。第三轮只有汇总，未补造逐行记录。

## 4　工位回放与反例

[冻结数据复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/check_station.py)从 SLAM 的 `first_use_93QYHz` 读入离线记录。逐行比较原结果、当前 Rust 和独立 Python。三方在 290 份能力输入、216 份成员输入、380 份联合链路上的使用输入和 5,310 份单独使用边界上完全一致，共 6,196 份。单独边界的首用结论为通过 1,276、失败 2,950、未知 1,084。均无车端实际写入证据。[结果与输入摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/hotplug/station.json)另列以下分组。分组间可能使用相同情景，不能相加当作独立实验。

**对时与撤销。** 对时后静默回拨 5 ms，下一次读时仍可大于上一次。2,360 条里沿用旧映射会放过 420 条，其中 102 条与同刻几何不符。已知仅有这一次有界跳变并计入误差时，可放过 390 条，本组无错误放行。连续失效否决在该组全部拒绝。另在 7,080 条撤销又恢复的反例中，只检查两端身份会错误放过 1,158 条，要求连续证明时放过 0 条。全部拒绝的策略没有证明可用率。真实系统需提供持续监视或能覆盖整段的保守界。

**共同触发。** 从交接、检查两阶段按阶段、重复号和故障配对，核实三种实现收到相同的初始条件。以下计数均为模拟信号。

| 方式 | 配对情景 | 只有一侧出脉冲 | 共同触发边沿 |
| --- | ---: | ---: | ---: |
| 独立启动 | 304 | 128 | 无此端口 |
| 收齐就绪后分别发送 | 304 | 64 | 无此端口 |
| 唯一写入端持续核实两侧 | 304 | 0 | 112 |

共同边沿不等于工艺许可。最后一组仅 96 条的 `allow` 为真。物理同步仍需各执行器与独立测量的证据。

**逐项退出。** 独立的 76 场链路中，72 场匹配、28 场联合脉冲、24 场工艺提交、20 场结果确认、16 场信号排空、**0 场完成 Membership 整体退出**。原资料没有覆盖新增的只读时钟和工位写入端，72 个已选组合的未决责任全部保留。另算的 16 场假设补齐证明后可退出，仅供对照，未记入原结果。

## 5　接入方怎样验证新设计

[工位示例](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/station.py)单独构造 30 次跨协议检查。它使用[两种端口](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint-ports.json)，故意让只支持分发的实现匹配要求共同边沿的请求。随后用完整许可、组合摘要、映射代次及监视连续性核对旧票、换代、撤销后恢复和未知。完整条件下仍可能缺少写入记录，此时实际使用未知。

退出时分别查 A、B 的端点退出、工位写入端排空、时钟输入停用、两条通道排空、触发器空闲和现场清场。逐一删除证明，再更改用途、对象、出证方、选择、退出屏障、时间和结论。只有全部核实的一条释放占用。受信的示例宿主核对证明原件，两套协议实现核对宿主提交的记录。模拟证明没有现场效力。

## 6　新增的共享上游检查

[三层依赖与时钟故障](dependencies.md)另核对 192 个选定的依赖图、45 组共 2,880 次最终检查。上游失效后，目录迟收通知和手写名单漏掉上游都会造成错误放行。五工位例子可以单独运行。机群归档与第 4 节分开统计。第 1 节的构建摘要已包含两个 Rust 入口，原 83 次调用的结果未变。

[目录重读与不可撤回时刻](write-gap.md)另将最后检查和假定写入分开，按同一次故障比较初查、中途复查和写前重读。

## 复核命令

从框架根目录运行，保持 Python 断言开启。第一组只需本仓库与协议子模块。回放网页可以本地打开。`summary.json` 中 `source` 覆盖当次构建的源码和清单，源码变化后应重新核查差异。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --workspace --release
python3 -B -m tests.native.lifecycle target/release
out=$(mktemp -d)
python3 -B -m tests.native.hotplug --save "$out/bench"
python3 -B -m examples.station target/release --save "$out/joint.json"
printf '%s\n' "$out/bench/flow.html"
```

第二组另需指定的只读 SLAM 归档。未运行车端、领域项目代码或服务。将结果分别与 `delivery.json` 和 `station.json` 比较，包括输入散列。缺少归档时仍可运行第一组。

```sh
python3 -B -m examples.check_delivery ../SLAM-test/outputs/observation_evidence_kRRjom target/release/weftlark-use
python3 -B -m examples.check_station ../SLAM-test/outputs/first_use_93QYHz target/release
```
