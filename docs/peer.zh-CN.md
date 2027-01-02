# 在 Rust 宿主接入只读同伴观测

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

若收到答复之后还要等待其他工位，参见[异步互助的读取与交接](assistance.zh-CN.md)。在读取之后到动作之前，需要另证同一目标一直受控。

[协议案例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/peer.md) · [端口](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/peer-ports.json) · [依赖档案](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/peer-dependencies.json) · [两工位回放](https://github.com/genglyu/weftlark/blob/main/reports/validation/peer/README.md)

邻车看到固定码，只能约束它自己的站位。还要有目标车相对观测和独立工位见证，本例才会从目标车原有的多个位置解中选择一个。输出保留了原候选、视觉支持的候选和采用全部条件后保留的候选。上层可以据此决定下一次向谁补问。

## 离线读一份记录

在框架根目录使用已锁定的协议子模块，运行以下命令。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire --bin weftlark-peer
python3 -m json.tool --compact protocol/examples/cooperation/peer-example.json | "${CARGO_TARGET_DIR:-target}/release/weftlark-peer"
```

输入每行一个完整快照。原例有两份转发的固定码、一份来自同一帧的目标关系、一份工位见证。`before` 是 `["left.B","right.B"]`，`visual` 和 `after` 均为 `["left.B"]`，`selected` 为 `left.B`，状态是 `conditional`。这个结论依赖声明的标定、时钟、来源和场景。两个位置 ID 只在这一份问题里有意义。

| 读到的结果 | 如何解释 |
| --- | --- |
| `visual=null` | 缺可用的锚定或关系记录，或当前问题无法对齐 |
| `visual=[]` | 两路都有记录，但没有支持的本地候选。结合 `reasons` 区分空集和明确冲突 |
| `visual` 有一项，`after` 仍是原集合 | 检查工位见证、共同来源、时限和角色是否匹配。`status` 为 `unknown` 或 `conflict` 时不能采用该项 |
| `shared_raw` 或 `shared_roots` 非空 | 见证与本机或视觉链共享采集原件或因果来源。重复转发无助于核实 |
| `error=invalid_peer` | 格式、集合顺序或字段不符。此时没有选解结果 |

[命令行程序](../crates/wire/src/bin/weftlark-peer.rs)调用 [`peer::reply`](../crates/wire/src/peer.rs)，检查一行内的声明。它无法查验实体身份、安装记录、实时成员和前一行的冲突。在线接入不能拿对方传来的 `now_ns`、问题或候选子集作为本地依据。

## 在应用里接收

1. 用 `peer::port(role)` 建立需求。让 [`Host`](../crates/wire/src/membership/host.rs) 选择并绑定 `review` 适配器及 `anchor / local / relative / witness` 四个输入槽。把选出的实际提供者填入问题。这里限定各级端口的 `mode=observe`，种类为 `sensor / adapter / service`，独占项为空。两个视觉分支可以共用相机。见证的整条分支与另三条分支不能共用成员。
2. 由本地核定对象与端口的对应关系、原始候选、时间窗口和对齐依据。把 `lease.pin()` 放入新问题。核对依赖档案的 `assessment` 和每条边，把整份档案摘要作为 `independence`。用 `ObservationSet::new(question, &manifest)` 固定本次问题。此后所有事实都引用 `hex(&manifest_id(set.question()))`。更换成员、假设或先验时重新发问，不能替换旧报告的摘要。
3. 接收端认证来源并记录本地到达时刻。使用 [`parse::parse`](../crates/wire/src/parse.rs) 从原始字节解析，避免其他解析器先覆盖重复键。把 `via`、`received_ns` 和 `fact` 组成一份送达记录。每次接收都保留原件与复核结果，先处理 `tick`、离开及撤销，再复核所选成员。

```rust
use serde_json::Value;
use weftlark_wire::membership::{Host, Lease, Refusal};
use weftlark_wire::peer::ObservationSet;

fn on_delivery<H, T>(
    host: &Host<H>,
    lease: &Lease<T>,
    set: &mut ObservationSet,
    delivery: Value,
) -> Result<Value, Refusal> {
    set.record(delivery)?;
    set.review(host, lease, host.now())
}
```

同一次问题始终使用同一个 [`ObservationSet`](../crates/wire/src/peer/observations.rs)。它展开本地依赖，分别检查四条路径的根。`record` 检查格式、问题、实体和依赖，拒绝的送达也留在 `deliveries()` 中。`review` 复核完整集合、当前租约与观测时效。后续矛盾可能推翻先前的选解，应立即撤回依赖该解的普通推进依据并交给各处责任方复核。接收端单独留存历史，重启或资源不足时不能截断记录继续使用。

已有自己的依赖复核与完整存档时，可以导入 `weftlark_wire::peer::PeerReview`，对 `host` 调用 `review_peer(lease, now_ns, question, deliveries)`。该路径直接采用经本地核准的 `roots` 声明。两条路径均在管理端分配内存，不在实时控制循环中解析 JSON。

## 编写自己的扩展

[`PeerReview`](../crates/wire/src/peer/host.rs)通过通用的 `Host::inspect_selection` 实现。第三方可在自己的 crate 中定义扩展 trait 或普通函数，沿用同一接口，无须修改宿主。每次检查先核对宿主、时钟、租约和剩余期限。检查回调从叶子到根获得 `SelectedPort`、能力描述和按槽名排列的子结果，根的 `index` 为零。共享相机若在两条路径上出现，回调会看到同一成员和代次下两个不同的步骤，不能把步骤数量当作来源数。

该接口只提供描述和选择关系，不暴露设备句柄。回调应无外部副作用，某个上游即使已通过，后续分支仍可能否决整组。目录中没有共同成员也不能排除两块独立硬件采用同一份错误布置表。仍需复核物理依赖、时间关系与安装假设。

只读结论不能直接交给执行器。要使用选出的解，仍须由接收方建立本地观测，重新核实[首次使用和持续保护](use2.zh-CN.md)，独立判断制动、停稳、验收及清场。案例没有设备写入、跨机时钟保证或现场批准。

## 可复现的检查

```sh
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test peer
```

[接入测试](../crates/wire/tests/peer/host.rs)涵盖共享相机、成员换代、共用上游、依赖回路、缺失根和冲突重报。[跨语言检查](https://github.com/genglyu/weftlark-python/blob/main/tests/native/peer.py)包含 1,024 种集合组合、44 个变体和 2 个非法输入。它与[同构工位离线回放](https://github.com/genglyu/weftlark/blob/main/reports/validation/peer/README.md)分别检验逻辑和领域投影，不能相加估算真实成功率。
