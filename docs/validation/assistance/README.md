# 邻车帮忙读到标签，工位何时还能用

[异步互助](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/assistance.md) · [整包格式](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/assistance-example.json) · [Rust 复核](../../../crates/wire/src/assistance.rs) · [档案核对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/assistance/archive.py) · [投影](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/assistance/projection.py) · [回放与计分](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/assistance/replay.py) · [结果摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/assistance/summary.json)

**读到了什么、何时采用、之后托盘是否仍是原来那一件，须分别证明。** 2026-12-30 只读复核 SLAM 合成归档 `peer_sensing_HHJqSILe`。C 的本地读码器失效，请 D 观察。读端以查询开始为零点，须在 270 ms 前或当时就绪，末查要给使用留出 2 ms，最迟使用必须严格早于 273 ms。工位在 300 ms 决定是否引用结论。此时原始观测已经过期。

## 同一批场景的两轮记录

每行 128 轮，两个工位各 64 轮，种子 22020 至 22051 为近组，22100 至 22131 为远组。每轮两单。前两行比较采集安排，后两行用同一流水安排重测等待方式。两轮排序种子分别为 581002 和 581133，第二轮另以 581146 重排。复核沿用原机计时，未重跑感知或车间仿真。

| 组别 | 几何可用 | 按时就绪 | 两者均满足 | 读端合格 | 仿真整轮完成 | 只完成一单 | 完成单数 / 256 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 原时序 `original` | 126 | 0 | 0 | 0 | 0 | 64 | 64 |
| 提前采集 `pipelined` | 126 | 127 | 125 | 113 | 113 | 11 | 237 |
| 常规等待 `sleep` | 126 | 125 | 124 | 113 | 113 | 5 | 231 |
| 提前唤醒 `early_wakeup` | 126 | 126 | 124 | 117 | 117 | 7 | 241 |

`pipelined` 与 `sleep` 同为 113 轮，两组共同完成 102 轮，各有 11 轮仅一方完成，4 轮双方都未完成。各自未完成的 15 轮分别保住 11 单和 5 单，所以相差 6 单。第二轮提前 2 ms 唤醒并忙等到原时刻，较常规等待多完成 13 轮，同时退步 9 轮。样本重复使用，主机负载有波动，不能推定现场成功率。

## 可核实的时序

- **采集。** 上游雷达和相机时刻都是合成值。假定 1 ms 受理。原组 D、C 各在 100、225 ms 开始一对扫描，流水组 D 改为 40、165 ms，C 改为 60、185 ms。另一雷达头晚 17 ms。D 的全景从 25–95 ms 改为 55–125 ms。投影以点列及 8 帧图像和深度摘要为载荷引用，采集区间两端各放宽 2 ms。截止取最早下界加 250 ms 与 273 ms 中的较早者。`22029-cnc2-center` 四组都只记录 D 的第一次雷达拟合，保留缺测。
- **处理与传递。** 两个本地进程按合成时刻释放数据。D 取最后一个处理步骤的结束，C 取 `c_ready`。`sent_ns` 借用 D 完成序列化后的 `d_ready`，此后才加 20 ms 等待再发送。`arrived_ns` 取 C 处理本地拟合后收完包的时刻。两者之差包含调度与本地处理等待，无法据此量出网络时延。
- **末查。** 就绪取接收端登记完成和 249 ms 中的较晚者。`22118-cnc1-far` 流水组在 249 ms 就绪，271.089266 ms 才开始末查，加 2 ms 后超期。尽管 271.133772 ms 已经查完，仍须拒绝。四组合计 30 次因预算超期，其中 20 次实际查完时尚未过期。
- **可见性。** 512 条基础记录中，工位决策时有 9 条末查尚未结束，输入保留 `read=null`。其余未通过的有 125 次包晚、30 次预算不足、5 次观测证据不足。归档事后按姿态优先归因，不能把未来结果提前提供给读端。

## 采用与连续性

归档未独立记录读端实际采用时刻。对按时合格的 343 条，假定末查结束当刻采用，另造只读消费证明。**去掉这个时刻与证明，343 条全部变为未知。** 请求绑定、时钟映射与保管证明也按离线假设构造。原 `read_used` 是车间仿真中提交交换步骤的节拍，不能当作读端消费或设备写入回执。

对这 343 条各追加一个反例，保持请求、读取和结论不变，在 280 ms 附近留下证据空档。两段闭区间分别到该点前 1 ns、从该点后 1 ns 开始，只表达覆盖不足，不推测中断时长。恢复后 343 次保管连续性仍未知。原车间回放中这 343 轮均未整轮完成，另一工单共完成 169 单。全部 343 轮仍保留 C、MCR、二号机和对应托盘的占用，另有 174 轮保留一号机与对应托盘。

共 855 条投影，Rust 与协议的 Python 判据逐一比较。含复用的 343 次，读端通过 686 次，连续保管通过 343 次。归档的工单和 D 返程在答复后分别核对，855 条均有独立合成返程见证。投影不补造 Use 2、Membership 退出或联合结果，`action=null`，动作准入、通道归还和共同结果均为未知。

**更早的协议对照另计。** 归档固定框架 `5799c4b`、协议 `f58bbd0`。128 个场景各 15 条 Capability、7 条 Membership、17 条 Use 1，共 4,992 条。归档和当前 Rust、Python 的答复分别规范化后逐条一致。名义视觉到达预设在 125 ms，未经上述时序测量。2,176 条 Use 1 中 1,672 条无写入回执，504 条仅确认模拟内存锁存，均无设备执行证据。

## 离线复现

在框架根目录使用锁定的协议子模块、已缓存依赖的 Rust 2024 工具链和启用断言的 Python 3.10 以上版本。需保留原始归档。脚本核对 20 个文件和 128 份观测包的摘要，不运行归档代码。`replay/` 是 855 条主回放，`replay/control/` 是去掉消费证明的 343 条对照。

```sh
out=$(mktemp -d)
export CARGO_NET_OFFLINE=true
cargo build --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --target-dir "$out/target" \
  --bin weftlark-capability --bin weftlark-membership --bin weftlark-use --bin weftlark-assistance
python3 -B docs/validation/assistance/replay.py ../SLAM-test/outputs/peer_sensing_HHJqSILe \
  "$out/target/release" --save "$out/replay" > "$out/summary.json"
cmp "$out/summary.json" docs/validation/assistance/summary.json
```
