# 基本动作组合的离线复核

2027-01-01 · [接入指南](../../routines.zh-CN.md) · [Routine 1](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/routine.md) · [样例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/routine-example.json)

## 四种问题各自有证据

| 复核对象 | 证据 | 结论边界 |
| --- | --- | --- |
| [跨语言解释](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/routine.py) | [独立 Python 实现](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_routine.py)与 [Rust CLI](../../../crates/wire/src/routine.rs) 对照 1,000 条合成记录，逐字段、逐类型一致 | 807 求助、7 局部结束、7 等待观测、16 待选择、11 待写入、151 格式拒绝、1 程序版本不符。分布由反例设计决定 |
| [核心](../../../tests/routine.rs)和[接入](../../../crates/wire/tests/routine.rs) | 18 项核心和 3 项装载、档案测试，含两组各三路的 729 种读数组合、极端整数、129 轴零输入、撤销、串单、沉默、容量和原件重用 | 测试将缺测与冲突分开，重算正确不证明来源真实。没有设备端时限 |
| [编码智能体改规则](feedback/README.md) | 一个开发反例，独立冻结的 56 组配对扰动，另有 10 个单帧边界。两种规则的 1,130 个历史前缀逐项一致 | 只在离散夹具上测执行与结果监督。缺证时可能实际持有仍求助，局部通过后还可能滑脱或夹错 |
| [已归档的固定腕转笔](hand/README.md) | 整数程序和原树的 30,822 拍布尔判断一致，另一个择时模型对照固定一对时刻 | 归档能支持判断保留，未证明新规则可直接控制手或授权择时 |

## 同样的写入，八种观测

[内存示例](../../../examples/rust/wire/routine_pick.rs)与夹具回放各自独立。八份输入都经 `Resource` 的三次 `Commit`，共 24 次模拟写入和 24 次设备确认。四次求助，四次进入正常结束复核。后四次中，工位记录缺失的任务仍为未知，另三次独立验收分别得到错件失败、稍后滑落失败、指定件通过。八次都没有退出凭据。

所有示例采用单域逻辑时钟，输入数值和工位记录来自合成事件。C3 与 C4 的分工只核到框架事件，未试验真实传感器、硬件接口、身份认证、连续持有、物理清场或生产审批。

## 复核入口

从框架根目录执行。Rust 1.101.0、Python 3.14.4。工具链和依赖已在本机缓存时可以加 `--offline`。

```sh
cargo test --locked --release -p weftlark --no-default-features --test routine
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-wire --test routine
cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example routine_pick
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-routine
python3 -B -m tests.native.routine target/release/weftlark-routine
python3 -B -c 'import json,sys; print(json.dumps(json.load(sys.stdin)))' < protocol/examples/decisions/routine-example.json | target/release/weftlark-routine
```

[默认检查](../../../tools/check.sh)含正式反例、内存示例和夹具结果对照。手的历史档案按[单独的指引](hand/README.md)复核，不要求使用者持有其他项目或重新运行仿真。

本次还在本地临时目录对 10,167 组字段、时点、时限和历史互换做了额外差分，结果一致。移除只适用于宿主的异常捕获用例后，以无外部导入的 WebAssembly 运行 17 项核心用例。Cortex-M4 仅完成无分配器链接，AArch64 仅交叉编译。这些附加检查没有纳入默认套件，不推断实机性能。
