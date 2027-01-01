# 两个相似工位，怎样识别同伴观测的局限

[协议案例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/peer.md) · [记录投影](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peer/projection.py) · [独立回放和计分](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peer/replay.py) · [输入与结果摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peer/summary.json)

**一份观测可以在两种世界中得到完全相同的答复，却只在其中一种答对。** 例如 `20300-B` 的第一个输入，邻车 C 看到了 B，固定标记和工位电路都把 C 放在左室。Rust 从两个本地解中选出 `fit.0`。按左室真值评分，位置误差 0.65 mm。若车在右室、标记和电路同时错报为左室，这一答复就错了约 12 m。同一包的字节、依赖声明和判断过程都没有变化。

## 先复核证据，再用真值计分

2026-12-30 只读复核 SLAM 的合成归档 `peer_sensing_HHJqSILe`。种子 20300 至 20331，目标车与观察车分别为 B/C、C/D、D/B，共 96 对。左右两个 10 m 见方的封闭工位相距 12 m。每对共同保存一份本地输入和两份视觉记录。重算目标、地图、两个先验与两次双雷达扫描的联合摘要，96 对都与双方评分行相符，拟合候选也相同。每对只有一份本地采集，无法据此断言两次独立实采会逐位相同。

1. 保留原拟合结果，94 对各有两个解，`20326-B` 和 `20329-B` 无解。按归档的相机外参、固定标记与车身标记标定，把健康帧中可核对的读数换到观察车坐标。固定码给出观察车的可能站位。用每个目标拟合位姿乘上相对位姿的逆，独立反推与该解相容的观察车站位。此处假定不能隔墙观察，检查观察车、相机与目标在同室，距外墙留 95 mm。车身读数两两容差 85 mm、0.045 rad，锚定及相容解复核用 95 mm、0.055 rad。这些是本例筛选条件。
2. 每对枚举两份视觉记录、两种工位声明、是否披露与固定标记共用安装依据，共 8 份分开评估的快照。每份保留 4 个雷达原件和 8 个视角的影像、深度摘要。两条视觉命题共用这 8 个原件，重复转发锚定不会增加票数。不同假设不能合并为一次运行或用后到的快照清除冲突。
3. Rust 只收[示例格式](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/peer-example.json)的整包。投影不取模拟位姿、左右真值、条件名或评分。两个进程按正序和倒序回放，768 条答复逐条逐字节一致。封存后才打开 `scores.jsonl`，按平面位置误差 ≤ 0.10 m 且航向误差 ≤ 3° 判对，未选解单列。

| 工位声明相对于视觉记录所在侧 | 声明的共同依赖 | 有条件选解 | 冲突 | 未知 |
| --- | --- | ---: | ---: | ---: |
| 同侧 | 无 | 180 | 0 | 12 |
| 同侧 | 共用安装依据 | 0 | 0 | 192 |
| 对侧 | 无 | 0 | 184 | 8 |
| 对侧 | 共用安装依据 | 0 | 184 | 8 |

每行 192 份，合计 768 份含 752 种不同字节。4 对缺固定码，左右投影相同。对侧组即使本地无解，仍有 4 次能发现观察车站位矛盾，所以每组冲突数为 180 + 4。缺固定码的 8 次未能判断。冲突或未知都保留原候选集。此处两路命题均送达，支持集为空时 `visual=[]`。

对第一行**同一批答复**各打两次分。两路都正确时，选对 180 次，12 次未选解。两路同时标错且隐藏共同原因时，选错 180 次，12 次未选解。与原 `both` 和 `undeclared_common_error` 两组逐例位姿相同。披露共根或独立见证反对时，都没有选解。

复算原归档全部 11 种条件共 2,112 项评分，含 `inputs/twins.json` 清单外在 `tools/twins.py` 中加入的隐藏共因组。原策略强选左室时，选对 94 次、选错 94 次、4 次未选解。仅凭观察车所在室与目标身份的原规则可选对 188 次，缺固定码时也会选解。它与此处要求锚定的判据不同，各组复用同一批样本。

**证据边界。** 雷达头时刻、已解码的视觉读数和拟合来自归档。工位电路读数与身份绑定、连续静止、时钟映射、251 至 258 ms 的相机时刻、安装版本、依赖声明以及 `pin` 中的方案与清单摘要都是离线构造。原程序按情景给出电路值，没有独立接线记录。摘要能证明本次比对使用了哪些数据，无法核实现场接线、身份或未申报的共同原因。未重跑定位、图像解码或仿真，未申请运行租约、动作许可或实车验收。

## 复现

在框架根目录使用已锁定的协议子模块、Rust 2024 工具链、Python 3.10 以上及完整本地归档。脚本只用 Python 标准库，不执行 SLAM 代码。投影与计分都需要断言。若 `-O`、`-OO` 或 `PYTHONOPTIMIZE` 禁用断言，回放入口会直接退出，不生成报告。逐行输入与答复保存在新临时目录，摘要按紧凑、键序 JSON 逐行计算。

```sh
out=$(mktemp -d)
export CARGO_NET_OFFLINE=true
cargo build --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --bin weftlark-peer --target-dir "$out/target"
python3 -B docs/validation/peer/replay.py ../SLAM-test/outputs/peer_sensing_HHJqSILe \
  "$out/target/release/weftlark-peer" --save "$out/replay" > "$out/summary.json"
cmp "$out/summary.json" docs/validation/peer/summary.json
head -n 1 "$out/replay/answers.jsonl"
```
