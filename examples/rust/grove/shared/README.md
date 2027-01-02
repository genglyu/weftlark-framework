# 共享策略实验的 Rust 参试程序

[总入口的环境与判卷](https://github.com/genglyu/weftlark/blob/main/benchmarks/README.md) · [示例安装](../../../README.md) · [枝境](../../../../docs/grove.zh-CN.md) · [入口](main.rs)

本例是普通用户态策略进程，只使用标准输入输出。它无法从输入中取得题号、完整路网、未来扰动或最终评分。测试宿主按场启动进程，每拍送入一份视图，程序返回一个建议动作。外场负责按当前状态应用、测量和验收。策略不能直接写入设备。协议回放使用另一个入口 `weftlark-replay`。

## 跑完整对照

把总入口 `weftlark` 和本仓 `weftlark-rust` 放在同一目录下，选[清单](https://github.com/genglyu/weftlark/blob/main/catalog.json)中配对的版本。在两仓的父目录运行。需要支持 Edition 2024 与 let 链的 Rust、Cargo 和 Python 3.10+。首次构建可能需要下载示例工作区锁定的依赖。无需物理引擎、设备或语言模型。

```sh
cargo build --locked --release --manifest-path weftlark-rust/examples/Cargo.toml \
    --target-dir weftlark-rust/target --features grove --example shared
cd weftlark
python3 -B -m tools.bench --exact --controller ../weftlark-rust/target/release/examples/shared
```

`--exact` 核实每拍输入与动作、回执及最终结果。去掉它可以测新策略。需要逐拍原件时在 `--controller` 前加 `--trace trace.jsonl`，文件名须未占用。命令退出成功表示按指定方式完成检查。基准包含预期失败、缺证和未归还的情况。只测 Rust 状态机时，在 Rust 仓运行 `cargo test --manifest-path examples/Cargo.toml --locked --features grove --example shared`。

## 参试策略做了什么

- [机群](fleet.rs)先共享一份局部地图，按已知边广度优先搜索。目标还不可达时去最近的未扫描点。按所需载重分车，遇阻按新视图重选。每拍串行行动，不能用于评估并发避障。
- [桌面](table.rs)移动后先支撑，按物件指定的手取放。位置不可见时尝试不同视角，重新持握后重置视角记忆。这个简单规则有时会多看一拍。
- [手部](hand.rs)把发起、补看和承接视为争用同一时隙的事件。对两种起手顺序和多个间隔，用枝境逐拍检查可能的承接拍有无冲突。任意一种公开延迟组合可能撞拍就放弃这个排法。这个小模型只检查当前一轮的固定排期。没有找到稳妥排期时，实验版仍试一次，失败照常计入。
- [展品交接](main.rs)只处理封存的无功能道具箱。标签不符或封签异常时转交异常工单。任务结果、验收和退出仍由外场核实。

运行时不会读取共享任务文件。跨语言替换时只需遵循总入口文档中的 JSON Lines 约定。仿真中的回执不产生真实执行权，策略通过也不能代替基础协议与所选扩展的独立测试。
