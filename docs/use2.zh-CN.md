# 把持续依赖接到最终写入端

[协议 Use 2](../protocol/USE2.md) · [端口的发现与安装](framework.zh-CN.md#在运行中接入第三方扩展) · [Rust 宿主](../crates/wire/src/membership/host/guarded.rs) · [无分配核心](../src/usage/guard.rs) · [接入测试](../crates/wire/tests/guarded_host.rs)

一个夹爪使用光束传感器。换算器把光束读数换成触发信号，驱动执行抓握。此时传感器仍在目录里，驱动也能访问。如果上游时钟已经失效，通知还在路上，应用靠多查一次目录仍可能放过这个动作。

**先确定这次动作依赖谁，再分段核实证据。** 安装方固定依赖与保护约定，观测方证明到当前为止发生了什么，执行端负责从检查到动作不可撤回之间的保护。最后单独核实有没有发生写入。协议规定可交换的事实，下面的 Rust 接法适用于同一管理域内的串行宿主。其他实现可以直接按协议处理。

## 1　从已选端口建立约定

先完成 [Capability 1](../protocol/CAPABILITY.md) 的解析和 [Membership 1](../protocol/MEMBERSHIP.md) 的 `Host::bind`。保留 `Lease<T>`、完整目录证据、所选方案与成员清单。先查端口版本与现场条件，要求 Use 2 的一侧不能因为缺证而改用 Use 1。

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

`PreparedUse::guards()` 返回原始名称和对应的 `Guard`。可据此在安装时建立索引。`usage::guard_seal` 将完整意图与名称关联。收到报告时须先核实实际来源、原件、监视代次和时间，再传递其中的标识。用本地期望值替报告补填标识会掩盖错接。摘要本身不验证来源。

## 2　把检查放在能阻止动作的位置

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

**监督与回收。** 在 `decision.next_ns`、`host.next_deadline()`、委托、互锁与设备端其他截止中取最早者，留足唤醒、判断和响应时间。对失效或未知立即执行平台约定的保护，保留在途动作与占用。续期、恢复、重新插入同型号设备和丢弃 Rust 对象均不能复活这次尝试或证明物理清场。按 [C4](../protocol/SPEC.md) 和原组合的[逐项退出](../protocol/JOINT.md)另行核实。

## 3　接入边界

- `Host` 是受信集成方使用的管理接口。`approved` 和 `check.current` 分别来自安装和最终复查。集成方要对照已核准的运行绑定、唯一写入者、完整委托、动作序号与整组动作值，核实所有实际依赖均已列出。`Host::access` 仍提供普通目录检查，不能充当选择 Use 2 后的放行通路。
- 只需要 `no_std` 核心时，用 `GuardedAttempt::new` 接收调用方准备的 `Window`、`Requirement` 和 `Guard` 切片。原名按 ASCII 顺序排序后再转成本地句柄。安装检查含重复项比较，适合在控制循环外完成。热路径由已安装的条数和调用方的证据读取成本决定。`cancel` 用于外部否决，`record` 另记写入事实。此层没有目录、网络或设备发现能力。
- 设备侧必须提供可核实的时间转换、监视中断锁存和写入保护。一次目录查询、两端快照、LLM 推演或前几轮成功都不能替代它们。部署时按实际资源和时限选取容量并测量最坏路径。没有可信证据时，保留未知，阻止普通动作。

## 4　只核对历史时

下面两种实现读同一套[协议案例](../protocol/use2-cases.json)。可以只运行其中一种，不需要启动设备或仿真器。

```sh
cargo build --locked --release -p weftlark-wire --bin weftlark-use
python3 -B protocol/conformance.py --use2 -- target/release/weftlark-use --use2
python3 -B protocol/conformance.py --use2 -- python3 -B examples/lifecycle_peer.py use2
```

[一致性与宿主复核](validation/usage/README.md)检查字段、判定、成员换代及关闭行为。[共享时钟反例](validation/hotplug/write-gap.md)另行检验目录迟报的影响，全部保留 `actual=null`。
