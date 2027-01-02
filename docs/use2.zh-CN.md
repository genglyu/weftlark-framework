# 把持续依赖接到最终写入端

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

[协议 Use 2](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) · [端口的发现与安装](framework.zh-CN.md#在运行中接入第三方扩展) · [Rust 宿主](../crates/wire/src/membership/host/guarded.rs) · [无分配核心](../src/usage/guard.rs) · [接入测试](../crates/wire/tests/guarded_host.rs)

一个夹爪使用光束传感器。换算器把光束读数换成触发信号，驱动执行抓握。此时传感器仍在目录里，驱动也能访问。如果上游时钟已经失效，通知还在路上，应用靠多查一次目录仍可能放过这个动作。

**先确定这次动作依赖谁，再分段核实证据。** 安装方固定依赖与保护约定，观测方证明到当前为止发生了什么，执行端负责从检查到动作不可撤回之间的保护。最后单独核实有没有发生写入。协议规定可交换的事实，下面的 Rust 接法适用于同一管理域内的串行宿主。其他实现可以直接按协议处理。

## 1　从已选端口建立约定

先完成 [Capability 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md) 的解析和 [Membership 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/membership-v1.md) 的 `Host::bind`。保留 `Lease<T>`、完整目录证据、所选方案与成员清单。先查端口版本与现场条件，要求 Use 2 的一侧不能因为缺证而改用 Use 1。

在实时循环外调用 `Host::prepare_use(&lease, approved, &intent, classify)`。传入经过独立核准的完整意图摘要，不能让来件同时充当批准者。接收原始 JSON 可先使用 [`weftlark_wire::parse::parse`](../crates/wire/src/parse.rs) 拒绝重复键等非法形式。安装器再核对完整字段、保护约定及以下绑定。

- `run / clock / clock_epoch` 来自本宿主。这里把 `task` 对应到 `lease.job()`，`plan` 对应到方案摘要，`membership` 对应到 `lease.pin()`。`member` 必须是本组合的一员，`plan_until_ns` 不得晚于原方案截止。
- 此接法要求 `resource` 由这个任务持有独占权。直接声明该资源的端口须归执行成员且必须持续受保护。额外预留的资源可能没有直接声明者，批准方要另行证明执行成员与资源的关系。跨域任务可在各自责任域分别进行这种核实。
- `classify` 按方案顺序接收每个 `SelectedPort`，可用 `index / provider / member / incarnation` 对照已核准的安装清单。包括只读上游和嵌套转换器。不能仅从发到手上的报告构造义务表。未分类的端口返回 `None`，整次安装失败。

| 实际用法 | 分类回调返回 | 后续核查 |
| --- | --- | --- |
| 已读取的局部动作表，执行期间无须再访问该服务 | `Some(PortUse::Snapshot)` | 原有来源、版本、有效期和成员约束仍然适用 |
| 需要持续健康的读端、时钟、换算器或驱动 | `Some(PortUse::Live { guard, contract })` | 需要意图中对应的同名保护项，且保护约定的摘要必须与安装清单一致 |
| 未知设备或无法确认使用方式 | `None` | 拒绝安装，交还接入方核查 |

不同提供者不能共用一个保护项名称。共用同一监视者时，保留共同来源，分别按本次意图和实际用途核对证明。`authority` 独立保护授权和撤销。它不能兼作某个驱动的健康证明。声明的其他保护项也都参与检查。

需要用任务档案独立核对每一项从何时起必须连续成立时，调用 `Host::prepare_use_with_starts(&lease, approved, &intent, &starts, classify)`。[起点核对示例](visibility.zh-CN.md)保留原始判定，另查同时推迟 `since_ns` 和覆盖起点的情况。核对所需起点不明时拒绝准备，不能省掉该项重试。

`PreparedUse::guards()` 返回原始名称和对应的 `Guard`。可据此在安装时建立索引。`usage::guard_seal` 将完整意图与名称关联。收到报告时须先核实实际来源、原件、监视代次和时间，再传递其中的标识。用本地期望值替报告补填标识会掩盖错接。摘要本身不验证来源。

## 2　使用官方 Rust 写入端

使用 [`Endpoint`](../src/binding.rs) 的应用可以让 [`GuardedWriter`](../crates/wire/src/membership/host/guarded/writer.rs) 直接执行 C3。自有写入端可用第 3 节的回调。两种接法共用第 1 节的安装检查。每个 `PreparedUse` 只能选一条路径、开始一次。

### 从注册到提交

1. 在 `join` 后、首次委托前，以 `host.writer(member, incarnation, endpoint, names)` 接管空闲端点。传入建立该 [Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) 端点时使用的名字表。宿主核实成员实例、运行、执行时钟和仿真或物理域。同一成员实例的同一资源只能安装一次。丢弃写入对象后不能借重装把序号归零。新实例须重新接入。
2. 通过 `writer.deliver` 交付有来源的委托、观测、提议和其他事件，也可用 `writer.step` 调用局部技能。普通入口拒绝 `Event::Commit`。在控制循环外准备本次意图，以 `writer.start(&mut prepared)` 对照已经存在的待提交候选。用 `writer.endpoint()` 可以只读查看接收状态。
3. 安装器核对绑定摘要、成员实例、资源、任务、委托代次、连接代次、序号、受理时刻、候选与委托截止、周期，并按原始轴序计算整组控制值的摘要。另一个候选即使动作接近，也不能借用当前批准。开始后只会取消原键和原序号。新观测、替换提议或撤销等通过 `attempt.deliver` 交付。
4. 在本次检查时刻 b 驱动 `host.tick(b)`，处理到期和撤销。调用 `attempt.commit(&host, &lease, check, evidence, facts, read_clock)`。时钟回调在附加检查通过后读取本机派发时刻 d。`b ≤ d ≤ U` 且 C3 原始控制样本必须覆盖至 `U + tick_ns`。提交前再核实组合，随后由原 C3 复查限制、序号和占用。平台要把最终使用前所有剩余开销算入上界，独立阻断失效动作。
5. `Ok((decision, Some(write)))` 表示 C3 同步交给平台，`write.starts_ns` 是 d。`Ok((decision, None))` 表示附加条件否决，`Err(WriterError)` 表示写入端或宿主拒绝。独立调用 `attempt.record(actual)` 留存写入事实。只有确认后才能用 `attempt.watch(&host, &lease, check, evidence, facts)` 监督，不从回调次数推断设备是否写入。

完整的[双轴内存设备](../crates/wire/tests/guarded_host/writer.rs)把动作、互锁和时刻分别构造。可只跑这组接入检查。

```sh
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test guarded_host
```

### 哪些时刻能用于下一步

假设 b 为 100 ns，最坏耗时为 14 ns，动作周期为 3 ns。即使 d 也是 100 ns，控制样本若在 117 ns 到期仍然不足。它必须覆盖到最迟动作结束的 117 ns，终点要更晚。

| 当前证据 | 本机处理 |
| --- | --- |
| 确认 110 ns 实际写入 | 下一次派发和最终证明的采样下界都不能早于 113 ns。还要满足独立的屏障、时效与验收条件 |
| 已派发且有可信的耗时上界，尚无回执 | 保留至 117 ns 的占用下界。同一委托不能继续普通写入，也不能判定成功。独立退出仍要证明在途动作已结束 |
| 105 ns 撤销，随后才收到 103 ns 的写入证明 | 保留较早的写入事实。撤销继续生效，接收时钟不会倒退 |
| 回执称写入早于派发，或不早于本机已观察到的阻止屏障 | 报 `WrittenBeforeDispatch` 或 `WrittenAtOrAfterBarrier`。保留冲突原件，不恢复监督 |
| 拒绝派发却收到未定时的意外写入记录 | 报 `written / denied`，阻止验收与退出。取得同一意图的真实时刻后用 `writer.resolve_write_time(actual)` 补证，只能再以新的独立证据办理退出 |
| 退出后旧回执与已用的清场依据矛盾 | `writer.isolated()` 和 `host.isolated(resource)` 标记该资源。依赖它的方案被否决，已有准备对象也不能提交。迟到但与旧屏障相符的报告不会打断新一代 |

原委托未确认写入、监督失败，或监督截止尚未严格越过本次动作结束时刻时，后续候选会得到 `Unresolved`。仍有时间时应在原监督截止前完成复核。丢弃对象不会补齐监督。平台须独立处理异常及超时，把整个执行履历交给 C4 验收者。验收者应在 `history` 中计入监督空窗与已知违规。

`Endpoint::deliver_after` 将额外占用下界与原 C3 记录取较晚者，用于下一次派发和 C4 验收、退出。单独记录早先的违规仍走原通路。端点退出和组合释放分开办理。

**迟报如何处理。** 原 `WriteAttempt` 仍在时，把该动作的真实报告交给 `record`。收到第二份报告也要对照原先用于清场的占用区间。原对象已回收时，资源责任方依据外部档案独立认定冲突，调用 `host.isolate(resource)`。也可在启动时用它恢复未解决的隔离记录。该调用只供受信管理端使用，首次改变状态返回 `true`，重复导入返回 `false`，无效资源名被拒绝。

隔离标志属于本宿主同一规范资源名，普通撤销、换代、释放或拔插均不能消除。现场责任方须保护在途动作、隔离实际设备、重查受影响任务并记录处置。框架未实现跨宿主互斥、事故记录的自动持久化或在线解除隔离。重启不能当作清场。

## 3　使用自有写入端

`PreparedUse::start` 在循环外借出一次 `BoundUse`。控制路径上的调用关系如下，完整的内存端口例子见[接入测试](../crates/wire/tests/guarded_host.rs)。

| 位置 | 调用 | 必须具备的依据 |
| --- | --- | --- |
| 本地时钟推进 | `host.tick(now)` 与 `host.control(event)` | 先处理收到的变动和到期退出，静默也要推进时钟 |
| 最后可阻止点 | `attempt.first(&host, &mut lease, check, evidence, facts, ready)` | 重新读本地时钟、当前意图与授权，取独立监视证据、各项事实及最坏耗时上界 |
| 最终提交 | 在 `ready` 中同步交给本资源的 C3 写入端 | 仅在前两类核查通过后调用一次。平台仍有否决权，实际保护持续至不可撤回点 |
| 回查真实写入 | `attempt.record(actual)` | 取该次写入点的证据。即使前面拒绝也保留真实写入，缺记录用 `None` |
| 启动后监督 | `attempt.watch(&host, &lease, check, evidence, facts)` | 只有 `written / confirmed` 后才能进入。监督不提供写入回调，也不产生下一拍许可 |

`first` 和 `watch` 都要求同一宿主、同一成员组合，以及 `check.at_ns == host.now()`。另查本次最迟使用时刻，首次还要加上动作周期，两者均须早于成员、任务及方案的当前最早截止。目录误差不能由这一计算消除。

`Err(Refusal)` 表示宿主拒绝。`Ok((decision, None))` 表示附加检查未通过，可用 `attempt.condition(&decision)` 找回原始条件名。两种情况都会关闭这次尝试。`Ok((decision, Some(result)))` 只说明调用过 `ready`，仍须检查 C3 与平台返回的 `result`。调用方应将当前候选的处理、平台处置和返回值一起入账。不能把回调排队到下一拍，也不能缓存句柄后从旁路写入。

**证据的两个方向。** 假设在 50 ns 最后核实，最坏再需 10 ns。观测必须一直覆盖到 50 ns。若使用独立互锁，其保护需持续至 60 ns 之后。将观测的结束时刻写为 60 ns 等同于提前声称看到了未来。把互锁的排他终点填成 60 ns 又少覆盖了最后一刻。只有实际不可分割的检查和使用才能声明 `atomic`。授权不能选用 `invariant`。

**监督与回收。** 在 `decision.next_ns`、`host.next_deadline()`、委托、互锁与设备端其他截止中取最早者，留足唤醒、判断和响应时间。对失效或未知立即执行平台约定的保护，保留在途动作与占用。续期、恢复、重新插入同型号设备和丢弃 Rust 对象均不能复活这次尝试或证明物理清场。按 [C4](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md) 和原组合的[逐项退出](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint.md)另行核实。

## 4　接入边界

- `Host` 是受信集成方使用的管理接口。`approved` 和 `check.current` 分别来自安装和最终复查。集成方要对照已核准的运行绑定、唯一写入者、完整委托、动作序号与整组动作值，核实所有实际依赖均已列出。`Host::access` 仍提供普通目录检查，不能充当选择 Use 2 后的放行通路。
- 只需要 `no_std` 核心时，用 `GuardedAttempt::new` 接收调用方准备的 `Window`、`Requirement` 和 `Guard` 切片。原名按 ASCII 顺序排序后再转成本地句柄。安装检查含重复项比较，适合在控制循环外完成。热路径由已安装的条数和调用方的证据读取成本决定。`cancel` 用于外部否决，`record` 另记写入事实。此层没有目录、网络或设备发现能力。
- 设备侧必须提供可核实的时间转换、监视中断锁存和写入保护。一次目录查询、两端快照、LLM 推演或前几轮成功都不能替代它们。部署时按实际资源和时限选取容量并测量最坏路径。没有可信证据时，保留未知，阻止普通动作。

## 5　只核对历史时

下面两种实现读同一套[协议案例](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2-cases.json)。可以只运行其中一种，不需要启动设备或仿真器。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-wire --bin weftlark-use
python3 -B protocol/conformance.py --use2 -- target/release/weftlark-use --use2
```

[一致性与宿主复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/usage/README.md)检查字段、判定、成员换代及关闭行为。[共享时钟反例](https://github.com/genglyu/weftlark/blob/main/reports/validation/hotplug/write-gap.md)另行检验目录迟报的影响，全部保留 `actual=null`。
