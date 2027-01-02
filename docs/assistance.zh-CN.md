# 两车异步互助的接入与复核

> 下列命令在 Rust 仓运行。独立 Python 读端与跨语言对照分别在 [Python 仓](https://github.com/genglyu/weftlark-python)运行 `tools/check.sh current` 和 `tools/check.sh integration`，详见[版本选择](repositories.md)。

[协议案例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/assistance.md) · [完整样本](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/assistance-example.json) · [Rust 入口](../crates/wire/src/assistance.rs) · [SLAM 离线复核](https://github.com/genglyu/weftlark/blob/main/reports/validation/assistance/README.md)

乙车 C 需要换料，先请甲车 D 看一眼料盒。读码的时间窗在 273 ms 关闭，换料动作到 300 ms 才受理。**可以保留“在 271 ms 采用了哪一条结论”，同时要求独立证据说明从那时起料盒一直受控。** 动作端使用自己的新观测，甲的路线单独清退。

当每辆车只能看见一部分，先用[多资源共同询问](inquiry.zh-CN.md)核对各个视角、共同占用和时序。这里的采用时刻仍由实际使用端确认。

## 读三份记录

在框架根目录执行以下命令。输入每行一份完整档案，建议先读下面三行输出中的 `read`、`admission`、`action.actual`、`outcome` 和 `channel`。不需要控制器或仿真服务。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release -p weftlark-wire --bin weftlark-assistance
python3 -B - <<'PY' | "${CARGO_TARGET_DIR:-target}/release/weftlark-assistance"
import copy, json
from pathlib import Path

original = json.loads(Path("protocol/examples/cooperation/assistance-example.json").read_bytes())
print(json.dumps(original))

stale = copy.deepcopy(original)
stale["action"]["first"]["facts"]["station"]["evidence"] = stale["read"]["remote"]["raw"]
print(json.dumps(stale))

pending = copy.deepcopy(original)
pending["channel"]["events"].pop()  # 去掉 release，留下 retire
print(json.dumps(pending))
PY
```

| 输入 | 读取 | 保管 | 动作附加判定 | Use 2 实际写入 | 工单 | 原通道 |
| --- | --- | --- | --- | --- | --- | --- |
| 合成原件 | pass | pass | pass | written / confirmed | pass | released |
| 将旧图冒充新的控制观测 | pass | pass | fail | written / confirmed | unknown | released |
| 路线已请求退出，清场证据未到 | pass | pass | pass | written / confirmed | pass | held |

第二行故意保留新时间和原写入报告。Use 2 单独看到的时间仍然成立，跨档案比对才发现旧图。若连原来的 38 ms 采样下界也照抄，Use 会直接报告 `unavailable`。审计时应保留实际写入，在外层判定否决时另查后果。若没有 `action.actual`，写入为 `unknown / unobserved`。

## 谁持有哪份证据

| 阶段 | 接入方提供 | 复核依据 |
| --- | --- | --- |
| 发问 | 乙冻结 `request` 和只读组合，在自己的时钟上收集证据 | [只读端口](peer.zh-CN.md)及双方时钟映射。只读端不获取执行句柄。若甲需要移动，另行申请路线与动作 |
| 采用 | 两路原始采集的保守时刻、处理、发出、接收、登记、就绪、末查、实际采用及证明 | [读端](../crates/wire/src/assistance/read.rs)要求处理均已完成、最坏检查耗时有余量，采用时刻落在有效窗内。单有到包、读码成功或 `checked_ns` 均不足 |
| 保管 | 工位以不可变的 `H(read)` 关联同一工单、料盒和独立保管监视 | [`Continuity`](../src/usage.rs) 逐段核对闭区间，从实际采用到首检。失联或保管空档不能靠后来恢复的快照补齐 |
| 发起动作 | 乙持有自己的委托、版本、C3 候选、新控制样本、首检和后续监督 | [Use 2](use2.zh-CN.md) 核对当前条件和至写入的保护。`admission` 另查工单、角色、读端、保管和跨段证据。两套检查只能增加限制 |
| 工单验收 | 独立验收者核对本工单的实际效果和采样下界 | [动作与验收](../crates/wire/src/assistance/execution.rs)保留实际写入、监督和动作周期。读端条件通过、程序返回成功或路线归还均不能代替效果 |
| 归还 | 路线责任方提供原 Membership 组合和逐成员、逐资源的退出记录 | 按原 `job / pin` 查成功绑定及清退。未找到原绑定为 `unknown`，未清退为 `held`。`released` 只核销原责任，后继组合可能已再次占用 |

读取过后若尚无动作档案，保管只核对到 `decision_ns`。需要晚些时候再发起动作，就补上持续监视到新首检的证据并重查独立许可。读端未赶上时，其他互不依赖的工单可以继续。原路线的退出责任始终独立。

## 原始采集经过了转发或融合

`assistance::reply` 严格解析一行原文。`assistance::review` 和命令行按原始采集标识直接比较，适用于已确认所有相关标识都指向采集原件的输入。跨封装时，在本地索引中将两路 `raw` 和各项 `facts[*].evidence` 展开到全部原始采集。索引应在本次复核前冻结，不能直接采信发送者提供的独立性声明。

```rust
use std::collections::{BTreeMap, BTreeSet};
use weftlark::Digest;
use weftlark_wire::{assistance, parse};

fn inspect(
    line: &mut [u8],
    index: &BTreeMap<Digest, BTreeSet<Digest>>,
) -> Option<serde_json::Value> {
    let archive = parse::parse(line)?;
    assistance::review_with_origins(&archive, |id| index.get(id).cloned())
}
```

同一相机可以先后产生新采集。集合元素是采集标识，不能用相机名、发件人或转发次数代替。缺少父记录、存在环或来源不完整时省略相应索引项。首检遇到重合为 `fail`，缺项或空集为 `unknown`。监督中才暴露的重合不会重写首检，却会阻止验收成功。独立效果、工位互锁及清场的原件仍由各责任方核对。

已知的原始采集标识和外层包装标识都保留到退出核查结束。即使没有动作，也不能用读图原件或路线的选择依据证明通道已空。若独立证明本身也经过封装，责任方须先核实其内容、来源和用途。索引只展开上述采集与控制事实，不能识别未申报的别名。

这些函数在 `weftlark-wire` 做离线复核，没有设备写入、调度或授权能力。`None` 或 `invalid_assistance` 表示档案格式错误，保留原件并另查写入与占用。真实装载由接收方提供受信的请求、索引、监视和时钟。切勿把示例中的固定摘要当作独立证明。

## 如何复核

```sh
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test assistance
```

[专项测试](../crates/wire/tests/assistance.rs)覆盖改时间、换封装、共享来源、保管空档、撤销、实际写入与原组合退出。[跨语言对照](https://github.com/genglyu/weftlark-python/blob/main/tests/native/assistance.py)逐项比较协议仓的合成预期。另见[归档回放](https://github.com/genglyu/weftlark/blob/main/reports/validation/assistance/README.md)，分列主机计时、假定采用和车间仿真结果。两轮同为 113/128 次读端合格，实际命中的场景有 102 轮重合。工单完成数还取决于未整轮完成时另一单的进展。
