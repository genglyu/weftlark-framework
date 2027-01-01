# 组件热插拔与清理对照

[运行中更换组件](../../components.zh-CN.md) · [Component 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/component-v1.md) · [Rutis 探针](rutis/README.md) · [Cordis Verus 探针](cordis-verus/README.md)

2027-01-01，在 Linux x86-64、Rust 1.101.0 下对照两个 Rust 原生宿主和织翎实现。第三方探针分别使用独立 Cargo 工作区、各自的锁文件和单线程 Tokio 1.55.1，未加入框架依赖。输入为固定顺序的内存操作，无随机种子。调试版与发行版复跑不叠加分母。

**最容易误判的时刻在撤销和清理完成之间。** 两个运行时顺序切换成功后都能查到正确提供者。但应用之前取走的旧对象仍可操作，提供者退出的返回值也未必包含消费者的失败。两套探针的清理接口和切换顺序不同，以下次数用于核对具体行为，不能直接比较性能或可靠性。

| 观察 | [Rutis 0.26.0](rutis/src/main.rs) | [Cordis Verus 0.2.0](cordis-verus/src/main.rs) |
| --- | --- | --- |
| 等待每次切换完成 | 连续挂卸 2,000 次，消费者均指向当前提供者，独立计数 4,000 次 | 1,000 对 A→B，共挂卸 2,000 次。旧 A 的重复卸载均未影响 B，独立查询 2,000 次 |
| 已取出的旧引用 | 下一实例就绪后，1,999/1,999 次还能调用旧对象 | 1,000/1,000 次可修改旧对象的计数器。新对象计数不变 |
| 清理暂停 | 分别暂停在提供方撤下前、撤下后、消费者清理中，各 32 次。依次观察到根已不可查但派生服务仍可读 A、B 和派生服务均可用、B 可用但派生服务未就绪 | 暂停消费者清理，64/64 次拒绝同键 B。普通查询已看不到 A，清理回调仍能读原绑定 |
| 消费者清理报错 | 32/32 次提供者退出返回成功，异步错误接收器记录失败。另有提供者自身报错 32 次，重复退出只重放错误 | 普通回调失败时，32/32 次提供者退出返回成功，留有错误记录。可重试回调失败时，32/32 次留置旧提供者并拒绝 B。显式重试后 B 才能接入 |

这里的旧引用是应用自己保留的原始 `Arc`，对象内部未加撤销检查。织翎也无法收回已经交出去的裸句柄。需要在受控入口使用票据，并在执行端独立复核。尤其不能从一次卸载成功推断原消费者已清理或设备没有在途作用。

## 织翎如何复核

1. [语言无关轨迹](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/component-v1-cases.json)覆盖 4 案 137 步，包括撤销中的在途工作、迟到启动、共享依赖、跨类回报和名称复用。[Python](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_component.py) 从绑定关系作拓扑遍历，[Rust](../../../crates/component/tests/traces.rs) 驱动实际宿主。两边逐步比对同一份预期。
2. [Rust 生命周期测试](../../../crates/component/tests/lifecycle.rs)串行替换同名相机 1,000 轮，保留独立服务。每轮均核对旧访问、旧开启、旧撤销、重复结束和迟到清理结果。另验外域回报、未知结果、清理重试、未结启动及丢票。
3. [成员与组件联合测试](../../../examples/tests/component_membership.rs)分别核对软件可见性、成员目录的通知延迟和资源占用。相机重新就绪不能消去旧任务的双手占用。

从框架根目录运行，需要已检出的协议子模块。两个第三方探针按各自目录的说明单独运行。

```sh
python3 -B protocol/checks/test_component.py
cargo test --manifest-path crates/Cargo.toml --locked --release -p weftlark-component
cargo test --manifest-path examples/Cargo.toml --locked --release --features component,wire --test component_membership
cargo run --manifest-path examples/Cargo.toml --locked --features component --example wrist_components
```

插件探针原始输出留在本机 `build/rutis-probe.i7o9kKgy/` 与 `build/cordis-verus.dbUAKfsx/`，框架复核日志在 `build/component-check.z371hU6Y/`。未运行 Node、跨进程桥、Verus 证明器、物理引擎或设备。没有测试多线程竞争、最坏时延、重启恢复或现场清场。
