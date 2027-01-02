# 帮对方重新看见 · Rust 接入

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

[协议与样本](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility.md) · [无分配核心](../src/visibility.rs) · [档案复核](../crates/wire/src/visibility.rs) · [Use 2 宿主](use2.zh-CN.md) · [SLAM 合成归档](https://github.com/genglyu/weftlark/blob/main/reports/validation/visibility/README.md)

C 在门口失去定位。E 的位置估计可以帮助 E 判断自己有没有挡住视线。只有 C 在视线改变后重新取得的本机观测，才用于本例的复归判定。**让路任务由谁接下、谁还占用通道和 C 是否已经复归分别记录。** 每个接入方都要保留原来的运动控制、工位见证和本机验收。

## 在框架目录回放三份独立样本

先取到仓库锁定的协议子模块。以下命令只需 Rust 和 Python 标准库。每行一份完整输入，不连接机器人。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire --bin weftlark-visibility --bin weftlark-use
bin="${CARGO_TARGET_DIR:-target}/release"
python3 -B -m json.tool --compact protocol/examples/cooperation/visibility-example.json | "$bin/weftlark-visibility"
python3 -B -m json.tool --compact protocol/examples/cooperation/visibility-view.json | "$bin/weftlark-visibility" --view
python3 -B -m json.tool --compact protocol/examples/cooperation/visibility-starts.json | "$bin/weftlark-use" --use2-starts
```

| 输入 | 关注的输出 | 还需要另查什么 |
| --- | --- | --- |
| 让路与复采 | D 拒绝，E 领单。独立停稳、退出及本机复归均通过。`holder=E`，`held=false` | 样本中的站端证明是合成假设。其他任务和 C 的停车责任不变 |
| 匹配副本 | `original=7`，两步后剩 4、3 点。`allowed=["static_match"]` | E 的实际拟合和几何覆盖。删点后比例上升仍可能丢掉障碍物 |
| 起点核对 | `conditions.authority` 和 `conditions.clock` 均为 `pass`。保留 `wire` 原答复 | 这个样本独立复用 `USE2-01`，其中的模拟写入与 E 无关 |

## 在任务端接入

1. **冻结请求。** 查 [Capability 与 Membership](framework.zh-CN.md) 选定的成员和传感器链，冻结失效事件、时钟代次、通道、候选、见证人及复采需求。换成员须按当地组合规则重新选定。一个只读端口不能直接操纵让路车。
2. **按用途取观测。** 从可信原件建立 `weftlark::visibility::DataUse`。每次生成匹配副本调用 `derive`，交给消费者前按 `Purpose` 调用 `permits`。派生链中任何失败都保留。原件只能作为独立风险检查的输入，`Clearance` 和 `ReceiverPose` 始终拒绝。传感器在线但没有足够的有效点时，传入 `Grade::Unknown`。
3. **串行处理领单。** 每次请求由通道所有者保管一个 `Passage`。发单前持久登记未决占用，和接令、撤销、超时串行处理。核对事实、建议、领单结果后调用 `record`。只有证明未领单的 `Order::Declined` 可以继续。`Order::Unknown` 要留置对账。`may_ask_next` 只管同一请求内的顺序，不能代替全局资源账或发单去重。
4. **分别核销。** `stop` 使用订单摘要、停稳记录摘要与独立判断。`exit` 按同一停稳记录核对另外的退出见证。两步都通过才清除该次责任。`held()` 不代表通道全局状态。丢弃对象、程序重启或换代都不能清账。宿主仍负责原始 [Membership 退出](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/membership-v1.md) 和独立控制器。
5. **原机重采。** 每路样本下界严格晚于退出，采样上界不晚于本机复核。先核对 `own`，再按原机复归判据给出 `recovered`。即使已退出，缺前雷达或缺新图像仍可能无法恢复。

两个核心类型均可在 `no_std` 下使用。JSON、归档查询与摘要计算放在实时循环外。历史重读用 `weftlark_wire::visibility::review` 和 `review_view`。原始输入先用 [`parse::parse`](../crates/wire/src/parse.rs) 拒绝重复键。返回 `None` 时隔离错误记录，保留所有待核销义务。

## 把匹配材料与本地证据档案关联

单包只能检查已经声明的关系。接入端使用 [`review_with_origins`](../crates/wire/src/visibility/origins.rs)，按每个证明或复采原件的摘要在**接收方掌握的档案**中查来源。记录每个事件新增的依据，父项引用另按 `on` 检查。必须追溯改名、重打包和多次派生。

| 可信档案的答复 | Rust 值 | 本地回放值 |
| --- | --- | --- |
| 独立核实未借用匹配材料 | `Origin::Independent` | `"independent"` |
| 依赖一组已知匹配材料 | `Origin::Matches`，包含全部末步摘要 | 不重复的 `tip` 数组 |
| 不能确认 | `Origin::Unknown` | 缺项、`null` 或空数组 |

合并时核实同一运行、时钟、角色、绑定和使用区间。只能在同伴事实中借用匹配材料。已知输出禁止重新登记为另一条支路的原件。相同前缀可共享，已核对相同的整份档案先去重。重复 `tip` 或同一输出指向不同步骤时隔离冲突。遗漏来源、处理程序未按声明删点或见证不独立，仍需在实际采集和归档端查明。

`--origins` 仅读本地回放对象 `{history, views, origins}`，依次为原历史、匹配支路数组、每份证明或新样本摘要对应的来源表。输出形状与历史相同，结构错误为 `invalid_origins`。这份本地表不进入协议必选报文，不能接受对方自报独立。下面只改档案中的一处来源，模拟把 E 的副本重新包装成退出证明。第一行正常退出，第二行得到 `exit=fail, held=true`。

```sh
python3 -B - <<'PY' | "${CARGO_TARGET_DIR:-target}/release/weftlark-visibility" --origins
import hashlib
import json
from pathlib import Path

def load(name):
    return json.loads(Path(f"protocol/visibility-{name}.json").read_bytes())

h, view = load("example"), load("view")
step = json.dumps(view["steps"][-1], sort_keys=True, separators=(",", ":"))
tip = hashlib.sha256(step.encode("ascii")).hexdigest()
# 仅给固定合成样本列出假设，实用时逐项查档，查不到就保持未知。
origins = {a[k]["proof"]: "independent" for a in h["attempts"]
           for k in ("fact", "suggestion", "order")}
origins[h["attempts"][1]["fact"]["proof"]] = [tip]
for key in ("stop", "exit", "recheck"):
    origins[h[key]["proof"]] = "independent"
for obs in h["recheck"]["observations"].values():
    origins[obs["raw"]] = "independent"
for source in ("independent", [tip]):
    origins[h["exit"]["proof"]] = source
    print(json.dumps(dict(history=h, views=[view], origins=origins)))
PY
```

## 从任务侧核对 Use 2 起点

同意一份完整的意图后，仍应查明最早何时依赖每个条件。用任务侧安装清单、原始采用记录和时钟误差界独立生成 [`starts`](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility-starts.json)。`usage::candidate_id` 仅计算不含 `guards` 的比对标识。始终另验完整意图及每项保护契约，禁止从来件照抄起点。

[`Host::prepare_use_with_starts`](../crates/wire/src/membership/host/guarded.rs) 接收 `&lease, approved, &intent, &starts, classify`。在宿主当前时刻检查，资料格式错误返回 `Refusal::Invalid`，缺证或不符返回 `Refusal::Changed`。失败后保留占用，不得改走省略该要求的路径。成功得到原 `PreparedUse`，仍须按[写入端接入流程](use2.zh-CN.md)核实现场条件、监视独立性、撤销和实际写入。安装时还没有首检原件，实际适配器须在输入监视证据时排除重用。

离线运行 [`usage::review_starts`](../crates/wire/src/usage/starts.rs) 时，同时保留 `wire.first` 和附加核对后的 `first`。即使原判定允许，独立起点也可否决。对一个从 14 ns 起依赖上游的任务，把声明和所有覆盖记录同时推到 15 ns 并重算标识，原检查可通过，起点核对失败。见[定向回归](../crates/wire/tests/visibility/starts.rs)和[宿主接入](../crates/wire/tests/visibility/host.rs)。

```sh
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test visibility --test guarded_host
bin="${CARGO_TARGET_DIR:-target}/release"
```
