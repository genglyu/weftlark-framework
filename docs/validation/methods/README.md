# 什么时候值得先粗算

同一套[推演方法选择](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/methods.md)用于滑台余量和队列耗时。**先粗算在滑台上少调用了 99 次量具算法，在队列上只省了 9 次求和，额外粗算的代价超过了节省。** 本例给两步分别指定 1、4 ms 的逻辑成本，所有时间均为假设。量具读数已经采集，跳过算法不节省采样。

## 滑台的末端会不会越过挡板

独立解析[夹具 URDF](../../../examples/methods/slide.urdf)并核对原文件摘要。唯一滑轴沿 +x，行程 0 至 200 mm。工具碰撞盒中心距工具原点 50 mm，半长 50 mm。假定刚性、朝向固定、沿轴单调伸出、挡板静止，最小余量在末端。问题限定余量恰好为零也通过。名义长度 100 mm 来自几何，±4 mm 是另外给定的覆盖假设。

末端工具原点至挡板的距离取 92 至 108 mm，隐藏长度取 96 至 104 mm，量具读数等于隐藏长度加 −1、0 或 1 mm。按整数穷举 459 个评分组合。Rust 示例独立生成 187 个不同的可见输入，未传入隐藏长度。每个答案按对应组合逐项评分，方法调用按可见输入计数。

| 判断办法 | 正确 | 误判可行 | 误判不可行 | 未知 | 名义计算 | 量具计算 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 只看名义值 | 399 | 30 | 30 | 0 | 187 | 0 |
| 名义长度 ±4 mm | 243 | 0 | 0 | 216 | 187 | 0 |
| 上一行未知时再用量具 | 413 | 0 | 0 | 46 | 187 | 88 |
| 直接用量具 ±1 mm | 405 | 0 | 0 | 54 | 0 | 187 |

分步判断相对直接用量具多答对 8 个边缘组合。例如空间和读数都为 104 mm，量具单独允许长度 105 mm，给定的名义范围则最多 104 mm。**其余 46 个未知正好对应 16 组相同输入、相反真值的情况。** 空间与读数均为 100 mm 时，真实长度可以是 99、100 或 101 mm。只用这两项证据并要求本表零错误，就要保留这些未知。

## 两个计算同意时仍会出错

另做两例超出名义覆盖的检查。直接代入末端公式和沿全行程每毫米枚举都使用同一工具长度。

- 空间 106 mm，实际长度 112 mm，两个计算都给出余量 +6 mm，真实为 −6 mm。已知量具读数 111±1 mm 与名义范围不相交，示例先使旧问题失效，不调用任何方法。若要只采信量具，需重新核实依据并提出新问题。
- 空间 104 mm，读数 105 mm，与表中实际长度 104 mm 的输入完全相同。把实际长度换成 106 mm，量具仍在容差内，真实余量从 0 变为 −2 mm。两个方法仍算出 +4 mm。错误的覆盖声明不会总被一致性检查发现。

## 换成无插队的单线程队列

三份任务清单分别为 `[2,2,2]`、`[2,5,8]`、`[8,8,8]` ms，完成时限逐毫秒取 5 至 25 ms，恰好按期也通过。只知每项 2 至 8 ms 时，三项总计 6 至 24 ms。63 个问题中粗算能直接答对 9 个，余下 54 个需逐项求和。分步和直接求和均答对全部 63 个。

| 按每个可见输入算一次 | 先粗算，必要时再细算 | 直接细算 |
| --- | ---: | ---: |
| 187 个滑台问题 | 187 + 88 × 4 = 539 ms | 187 × 4 = 748 ms |
| 63 个队列问题 | 63 + 54 × 4 = 279 ms | 63 × 4 = 252 ms |

看过原表后修改选择顺序，保留各方法和误差界。修订版在队列上直接求和，滑台仍按原顺序。7 ms 预算下两版对 250 个问题的分级完全一致。另有一个 6 ms 的短窗例。空间 102 mm、读数 104 mm，旧版先花 1 ms，细算 4 ms 加下游预留 1 ms 恰好到截止，必须跳过。新版直接细算，余量为 −3 至 −1 mm，答复从未知变为不可行。这是同表开发回归，未做独立留出测试。

## 复核

从框架根目录运行。[脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/methods/check.py)核对[示例](../../../examples/rust/wire/method_choice.rs)的快照、运行绑定、方法、分支、调用时间、跳过原因、轨迹及 [Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) 答复。[结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/methods/results.json)共 514 条原输出，每版各 250 个格点和 7 个演示例。四个演示例重复格点。原有效的 256 份答复涉及 252 个不同问题，换到修订版一律失效。另将 260 条失败或未知答复强行指定为推荐，均被拒绝。两个读端同读合计 1,030 条。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --offline --release --bin weftlark-forecast
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --offline --release --features wire --example method_choice
folder=docs/validation/methods
python3 -IB "$folder/check.py" target/release/examples/method_choice \
  target/release/weftlark-forecast | diff -u "$folder/results.json" -
```

第二个二进制参数可省略，省略时追加的反例只经 Python 读端复核。本次只验离散推算和报文。没有验证实体几何、动力学、设备时限、执行授权或实际加速。
