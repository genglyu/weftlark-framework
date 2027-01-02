# 两辆观察车各看见一半，怎样一起回答

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

[协议案例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/inquiry.md) · [三组两时隙](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/inquiry-example.json) · [Rust 分配函数](../src/inquiry.rs) · [档案复核](../crates/wire/src/inquiry.rs) · [SLAM 归档对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/inquiry/README.md)

有一张换料工单需要核实车身和料盒。D 只能看车身，E 只能看料盒。此时要解决三个问题。谁能在同一时隙取得两端的发送名额？两份观测合起来能说明什么？交回发送名额之后，工位还由谁负责？

织翎用同一个问题标识把这些记录关联起来。**排队只用当时的请求和可用名额。观测可以晚些到，清退也可单独完成。** 所有示例都在本地读取记录，不打开设备、不产生动作。

## 先看一次请求的去向

在框架根目录执行，要求锁定的协议子模块已就位。以下三个入口都按行收发 JSON。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire --bin weftlark-inquiry
python3 -B -m json.tool --compact protocol/examples/cooperation/inquiry-example.json |
  "${CARGO_TARGET_DIR:-target}/release/weftlark-inquiry"
```

| 问题 | 端口与请求者 | 成组时隙 | `seen` | `unique` | 尚未归还 |
| --- | --- | ---: | --- | --- | --- |
| Q0 | A、C 服务 A | 1 | pass | unknown | 无 |
| Q2 | B、C 服务 C | 2 | pass | pass | B |
| Q1 | A、B 服务 B | 未成组 | unknown | unknown | 未启动 |

第一槽 B 给 Q2 暂留，C 在服务 Q0。第二槽 B 和 C 重新投给 Q2，A 只拿到 Q1 的一半。两次单侧暂留都算入 `metrics.partial`。Q0 的两张图无法排除遮挡后的第二件，Q2 则另有独立清点证明。全部读图通过也不能替 B 归还发送通道。

### 查看每名请求者的等待

```sh
python3 -B - <<'PY' | "${CARGO_TARGET_DIR:-target}/release/weftlark-inquiry" --series
import json
from pathlib import Path

batch = json.loads(Path("protocol/examples/cooperation/inquiry-example.json").read_bytes())
print(json.dumps([batch]))
PY
```

`members.B` 的 `missed=1`、`max_wait=null`、`max_unserved_slots=2`，表示本批两槽均未成组。C 虽也有一次单侧暂留，随后成组，所以 `max_wait=1`、`max_unserved_slots=null`。等待以完整逻辑时隙计。实际排队时长仍需申请方与接收方的时钟记录。

持续运行时把同一运行与时钟代次的连续批次放进同一数组，按批号递增，逐批照录上批末尾的 `held`。不能只换批号，所有问题和端口确认都要按新情况重新出具。成员可以在不同批次提出不同数量的请求。`max_miss_run` 只累计有请求且全未启动的连续批次。没有提出请求的批次会打断计数。保留稳定的请求者身份，即使端口临时改名或设备退出。

### 在本机比较固定顺序和轮换

以下小环需要相邻的冻结版 `weftlark-python` 检出。无需 SLAM 原始档案。用[样本生成器](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/inquiry/projection.py)构造两份独立的五批记录。每批五个新问题、两个时隙，假定端口全部可用并在槽末归还。

```sh
PYTHONPATH=../weftlark-python python3 -B - <<'PY' | "${CARGO_TARGET_DIR:-target}/release/weftlark-inquiry" --series
import json
from docs.validation.inquiry.order import rank, ring
from docs.validation.inquiry.projection import project

n = 5
for mode in ("fixed", "rotate"):
    history = []
    for i in range(n):
        origin = i if mode == "rotate" else 0
        batch, _ = project(mode, i + 1, ring(n), rank(n, origin), 2)
        history.append(batch)
    print(json.dumps(history))
PY
```

两份记录都成组 20/25 问。第一行 `P3` 连漏五批，`P4` 每批都成组，二者各有五次单侧暂留。第二行每个成员各漏一批。把 `n` 改为 127 可核对大环。这里没有观测输入，`seen` 和 `unique` 的通过数均为零。

### 另查下游工位

将同一份 Q2 对照[工位占用历史](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/inquiry-station.json)。先不给历史，再给到 `retire` 为止，最后给出完整的退出记录。

```sh
python3 -B - <<'PY' | "${CARGO_TARGET_DIR:-target}/release/weftlark-inquiry" --station
import json
from pathlib import Path

batch = json.loads(Path("protocol/examples/cooperation/inquiry-example.json").read_bytes())
history = json.loads(Path("protocol/examples/cooperation/inquiry-station.json").read_bytes())
pending = {**history, "events": history["events"][:-1]}
for record in (None, pending, history):
    print(json.dumps(dict(inquiry=batch, question="Q2", history=record)))
PY
```

三行的 `answer` 都是第二槽、看到且唯一。`held` 都保留 B。工位 `station` 依次为 `unknown / held / released`，`outstanding` 分别为 `null`、`["door.C","tray.C"]`、`[]`。后两行指向询问前绑定的同一原始选择。空列表只核销该组合，无法判断现在是否已有其他工单进站。另见[异步互助](assistance.zh-CN.md)怎样核查实际采用、采用后的持续保管、动作和工单验收。

## 在自己的框架里分配一槽

`weftlark` 默认是 `no_std`。`Policy::key` 和 `ring_rank` 不分配内存。启用 `alloc` 后，使用 `Demand` 和 `allocate` 可一次核对任意数量的请求与名额，元素类型须实现 `Clone + Ord`。同一端口的别名须在调用前合并。下例只使用名字，不需要机器人对象。

```rust
use std::collections::BTreeSet;
use weftlark::inquiry::{Demand, Policy, allocate, ring_rank};

fn main() {
    let ports = ["A", "B", "C"];
    let mut order = [0, 1, 2];
    order.sort_by_key(|&i| ring_rank(ports.len(), 0, i).unwrap());
    let requests = order.map(|i| Demand {
        question: ["Q0", "Q1", "Q2"][i],
        member: ports[i],
        ports: BTreeSet::from([ports[i], ports[(i + 2) % 3]]),
    });
    let ready = BTreeSet::from(ports);
    let first = allocate(Policy::Common, &requests, &ready).unwrap();
    assert_eq!(first.started, BTreeSet::from(["Q0"]));
    assert_eq!(first.partial, BTreeSet::from(["B"]));
    let local = allocate(Policy::LocalFirst, &requests, &ready).unwrap();
    assert!(local.started.is_empty());
    assert_eq!(local.partial, ready);
}
```

1. 用能力目录确定观察者、实际共享的发送端和上游依赖。在共同次序内，只有符合当前批次及槽号、没有遗留责任、各自已确认可用的名额才能进入 `ready`。投票前冻结顺序。共同批号可以轮换环形起点，也可以换成应用的优先策略。
2. `allocate` 是一次纯计算。调用方负责落实同一轮最终票集、登记已启动的每个端口和撤回未配齐的暂留。若某端是否发送仍有疑问，应继续保留责任。对已启动的请求，本批不再重复竞争。每端归还后才能在后续槽中重新参与。
3. 以 `review`、`review_series` 或 `review_station` 核对一批、连续批次或工位关联。原始字节从 `reply`、`reply_series` 或 `reply_station` 进入，避免先丢掉重复键。无效输入返回 `invalid_inquiry`，结构化调用返回 `None`。保留原记录并追查未决资源。
4. 如果输入来自转发或融合，改用对应的 `review_with_origins`、`review_series_with_origins` 或 `review_station_with_origins`。向回调提供本地冻结的索引，按 `raw` 查得全部原始采集标识的集合。缺档返回 `None`。空集或缺档不能证明该次读取，两个封装共同引用同一原件则拒绝复用。独立清点、退出等材料须由相应责任方另核来源。

这些函数不建立网络共识，不推断隐藏的资源冲突。实际设备仍由宿主核实健康、权限、时限及物理清场。核心端使用集合时要按部署规模测量资源占用，单批 JSON 回放与连续历史复核都属于离线工作。

## 验证边界

```sh
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test inquiry
```

[专项测试](../crates/wire/tests/inquiry.rs)与[独立 Python 预期](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_inquiry.py)检查投票、错批、来源重叠、时间边界、跨批占用与工位退出。上面的工位历史是单独构造的合成例。不能把它补入缺少下游记录的 [SLAM 归档](https://github.com/genglyu/weftlark/blob/main/reports/validation/inquiry/README.md)。
