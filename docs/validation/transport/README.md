# 同一批事件经 ROS 2 传递后能否复现

2026-12-29 · [协议通信边界](https://github.com/genglyu/weftlark-protocol/blob/main/guides/transport.md) · [回放程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/ros2_replay.py) · [Jazzy 记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transport/jazzy.json) · [Lyrical 记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/transport/lyrical.json)

**两套镜像都通过 308 个案例、1,054 个请求及其回复。** 每套双向发送 2,108 条消息。最大请求 9,819,948 字节，最大回复 459,574 字节。Jazzy 使用 Linux amd64 镜像，Lyrical 使用 Linux arm64 镜像，在本机 amd64 上跨架构运行。两套均使用 `rmw_fastrtps_cpp`。已经配置的 SLAM 服务和设备没有接入。

1. 主机上以 Rust 回放器和离线检查器直接处理合成记录，按协议期望逐项核对。包括基础 644、Scope 1 的 168、Lock 1 的 30、Learning 1 的 28、Forecast 1 的 38、Sampling 1 的 62、Collective 1 的 62 条。
2. 增加 10 条不同到达时刻的对照与 12 条 3 输入、65,537 输出试验，另用独立 Python 接收器给出期望。相同的提交在执行时刻 3 获准，时刻 8 因剩余时间不足被拒绝。时刻是合成输入，保持采样和候选身份不变。
3. 容器禁用外部网络，只读挂载中继脚本。两个本地 ROS 2 节点经两个话题交替传递原始请求和对应的原始回复，每次只允许一条在途。`UInt8MultiArray` 保留空字节、重复字段和其他不合法的 JSON 样本，接收端仍能按协议判断。
4. 比较双向原始字节流，重启 Rust 接收器，重新处理从 ROS 2 取回的每条请求。再次比较全部回复。过程中任务、技能和授权逻辑没有导入 ROS 2。

这是本机回放，未测多主机网络、真实重连或负载下的时限。相同的决策要求输入顺序、授权和实际到达条件等价。真实执行不能照抄回放者的身份与时刻，应由受信接收端绑定角色、读取时钟，独立处理静默和超时。见[通信边界](https://github.com/genglyu/weftlark-protocol/blob/main/guides/transport.md)。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --workspace --release
python3 -B -m examples.ros2_replay --image ros:jazzy-ros-base --wide
python3 -B -m examples.ros2_replay --image ros:lyrical-ros-base --wide
```

使用已经存在且本机可执行的 ROS 2 基础镜像。程序按本地镜像 ID 运行，载荷只有合成案例。两次输出的字节流摘要应一致。`--wide` 额外包括大于 65,536 项的独立试验。
