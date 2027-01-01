# 同伴可以让出视线，接收车怎样确认自己恢复了定位

[协议说明](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility.md) · [请求与复采](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility-example.json) · [匹配副本](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility-view.json) · [条件起点](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility-starts.json) · [复核入口](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visibility/replay.py) · [摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visibility/summary.json)

2026-12-30 只读核对 SLAM 合成归档 `peer_sensing_HHJqSILe`。**领单前可以改问下一辆车。领单后若退出不明，原通道继续占用。** 同伴给出视线建议，只有 C 的复采能支持恢复定位。C 一直由工位保持，定位恢复也未授权行驶、发布地图或解除工位占用。

## 领单前后

`loss-alternate` 的 24000–24063 每个种子用四种布局。C 的前后雷达在 100、225、350 ms 开始三次采样，后雷达晚 17 ms。前两次不一致触发复核，第三次仍不一致，进入 `LOST`。420 ms 首次全景读码完整却无读数。D、E 在同一工位停驻，按各自的位姿拟合、固定码、C 相对位置和遮挡关系判断能否提出让路建议。下表复算原场景记录中的分配与 C 的本地结果，每行 256 问。

| 询问顺序或条件 | D 领单 | E 领单 | 无领单 | 领单后模拟失联 | C 恢复 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 只问 D | 126 | 0 | 130 | 0 | 126 |
| 只问 E | 0 | 188 | 68 | 0 | 185 |
| D 优先 | 126 | 67 | 63 | 0 | 192 |
| E 优先 | 5 | 188 | 63 | 0 | 190 |
| D 领单前光学不可用、代次不符，分别计 | 0 | 188 | 68 | 0 | 185 |
| D 优先，仅 D 领单后失联 | 126 | 67 | 63 | 126 | 66 |
| D 优先，首个领单者随后失联 | 126 | 67 | 63 | 193 | 0 |

仅 D 领单后失联时，恢复的 66 次全部来自此前就选了 E 的 67 问。没有一次把 D 未退的通道转派给 E。D 优先时，原布局、只移 D、只移 E、两车都移分别恢复 1、64、63、64 次，分母各 64。改变次序的效果依赖布局。共同时间源失效、缺少工位保持或复核时，各 256 问均未领单。

**两种退出假设分开计数。** [主动互助投影](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visibility/active.py)将该组 13 种策略及下组 8 种策略送入 Rust。使用相同的请求前缀逐项核对。

| 输入的证据 | 问数 | 通道仍被占用 | `recovered=pass` | 未知 |
| --- | ---: | ---: | ---: | ---: |
| 原档没有独立停稳和退出凭据，`stop`、`exit`、`recheck` 留空 | 4,352 | 2,233 | 0 | 4,352 |
| 仅在存有 C 自己复采的子集，附加假设的停稳和退出凭据 | 1,786 | 0 | 1,257 | 529 |

第二行复用第一行中已领单的请求。其余 447 问已领单且明确缺失后续，不补退出。1,786 问只对应 700 + 256 份复采记录，多种策略复用，不能当成独立试验。未知中 210 次采样不可用，319 次前雷达包虽有 `healthy=true`，但回波为零，达不到局部窗口至少 22 点的要求。

绑定、共同时间、顺序、领单和工位身份按离线假设编码。C 初查结束设为 510 ms，请求截止设为 6 s。同伴在 430、555 ms 开始两轮双雷达采样，620 ms 核实建议并模拟领单。第二行才假设按归档路线时长精确到达并停稳，保持 950 ms 后由独立工位确认通道退出。再过 12 ms，C 采新全景。能读码时再过 122、139 ms 用自己的双雷达复核。复采摘要、相机标记和雷达输入按原记录比对，模拟真值只复算评分。上述时刻、证明与身份均无真实设备见证。

## 提高匹配通过率时，副本会删掉什么

`loss-plate-seeds` 和 `loss-plate-repeat` 固定原布局，种子分别为 24200–24263、24300–24363。无薄板时，每组 64 问，原始匹配分别恢复 0、1 次。只改同伴的静态匹配副本，分别恢复 63、64 次。128 次全由 E 领单，1 次 C 采样不可用。相对位置扰动 240 mm 的副本均被拒，缺审批、范围失效、灯态未知各 128 次未领单，退出未知的 128 次继续占用。

[逐头复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visibility/scans.py)沿原回波方向与估计的 C 车身矩形求交，核对 36 mm 容差内的删点索引。重建副本并核对摘要，再按归档位姿、搜索范围和地图线段复算匹配窗口及内点。原始匹配有时在第一轮就被拒绝。为保持分母可比，下表只用原包和副本都记录到的第一轮后雷达。

| 128 场合计 | 原包 → 副本点数 | 进入窗口的点数 | 每场不变的内点合计 | 由低于 75% 到达门槛的场数 | 可提出让路建议 |
| --- | ---: | ---: | ---: | ---: | ---: |
| D | 25,710 → 20,770 | 21,277 → 16,337 | 14,516 | 127 | 0 |
| E | 31,787 → 27,030 | 20,915 → 16,158 | 15,389 | 123 | 128 |

两端内点比例提高来自分母缩小。D 副本的 128 次拟合均报告 `weak_geometry`。另有一组在激光高度放入距车身 20 mm 的薄板。把每场两轮前后雷达的归档真值标签与[副本中的删点](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visibility/copies.py)逐一比对。整场遗漏表示该场薄板的所有返回点均被删。

| 观察车 | 原始总点数 | 其中薄板点 | 副本删除总点数 | 其中删除薄板点 | 整场遗漏 | 可提出让路建议 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| D | 125,195 | 3,675 | 9,560 | 3,351 | 8 / 128 | 0 / 128 |
| E | 131,381 | 4,443 | 9,379 | 4,337 | 49 / 128 | 128 / 128 |

100 mm 时 D、E 原包分别有 3,733、4,628 个薄板点，均未生成副本，删点数无定义。`--view` 共读 768 份原包和 512 份已有副本。每个返回点用轮次、前后雷达、该次采集摘要和原始点数组的零基下标标识，缺少物理逐束时刻。假设相对关系经本地核实，420–572 ms 为采集窗口，620 ms 读，670 ms 截止。原件摘要与归档告警输入一致，副本只供静态匹配。薄板分数在读后对照。不能由此判断避障效果、物理清场或 C 的位置。

### 同一份材料还可以证明退出吗

`--origins` 复核无薄板的 128 场，每场原包和副本两种分配前缀，另有 1 + 128 条假设退出后的记录，合计 385 条，均复用前述请求。同伴的事实证明分别引用匹配原件或副本末步，复核运行、观察车、C、时钟、绑定和有效期。新增路线、领单、站端见证和 C 自己的复采按合成场景假设不再取用同伴匹配材料。共同场景、地图和标定仍可相关。

种子 24200 的副本对照中，E 领单，在假设退出后 C 复核成功。另做两项仅改变本地来源记录的反例，保持请求、报告与所有摘要不变。

| 本地档案指认的复用 | E 的通道责任 | 退出 | C 的观测 | 复归 |
| --- | --- | --- | --- | --- |
| E 的退出证明也取自匹配副本 | 留置 | 失败 | 失败 | 失败 |
| C 的新前雷达输入取自该副本 | 已核销 | 通过 | 失败 | 失败 |

两项均为合成协议对照。实际部署还需独立维护来源档案，不能接受发送者自行断言独立。

## 守卫从何时起必须连续成立

[起点复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visibility/guards.py)与上述视线组分开。SLAM `ed5bfad` 的历史 `wire` 以框架 `5799c4b`、协议 `f58bbd0` 为基线，当前 Rust 和独立 Python 回读 1,920 份能力、896 份成员、2,176 份 Use 1，合计 4,992 份与原答复一致。换代、缺退出和退出不完整三组各 128 份均未换绑，完整退出后 128 份可换绑。504 次确认仅为模拟内存记录。该批退出信息不能用于前述视线组。

`guard-final` 来自框架 `4f6a33b`、协议 `55ec57a`。取 `metered` 的 343 轮和 `eager-cell` 的 232 轮，每轮 15 种条件。先按冻结任务、部署清单、成本记录和原 `observe.receipt` 构造去掉 `guards` 的完整候选及四项起点，再读声明。设询问从 b 开始，审查 t = b + 300 ms，区域和时钟从 b 起，保管从 b + 23 ms 起，授权从 t − 10 ms 起。23 ms 沿用原计划 25 ms 减 2 ms 误差，早于流水安排实际采用的合成下界 38 ms。

8,625 份原 Use 2 在 Rust、Python 和归档间逐字段一致。原 `first` 通过 1,725、失败 1,725、未知 5,175。`mistaken_start` 的 575 份把保管声明和覆盖一起改成 t − 1 ns，内部自洽。`--use2-starts` 单独检查四个起点，只有这 575 个保管起点不合格，合并后通过 1,150、失败 2,300、未知 5,175。与原场景另做的任务检查逐条一致。所有 `actual` 未知，均无工艺或设备执行证据。

## 离线复现

在框架根目录使用锁定协议、已缓存的 Rust 依赖和 Python 3.10 以上版本。入口检查归档清单及其中 439 个文件的摘要，不导入归档程序，不重做仿真、图像解码或位姿求解。机器可读摘要保留输入流摘要及来源版本。

```sh
out=$(mktemp -d)
export CARGO_NET_OFFLINE=true
cargo build --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --target-dir "$out/target" \
  --bin weftlark-capability --bin weftlark-membership --bin weftlark-use --bin weftlark-visibility
python3 -B -m docs.validation.visibility.replay ../SLAM-test/outputs/peer_sensing_HHJqSILe \
  "$out/target/release" > "$out/summary.json"
cmp "$out/summary.json" docs/validation/visibility/summary.json
```
