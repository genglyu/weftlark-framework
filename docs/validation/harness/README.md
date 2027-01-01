# 共享条件、模型调参与隔离控制的三项检查

**2027-01-01 · 本机离线**　[选型和隔离设计](../../robo-harness.zh-CN.md) · [接收方协议](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/adaptation.md) · [四车回落复核](../team-braking/README.md)

三项试验分别评估后端启动、隔离进程影响仿真、模型提出参数后能否换版。未将三者连成真机控制链路。另有[同名 RoboHarness 客户端对照](../roboharness/README.md)。

## 后端能否建立通道

| 已安装版本 | 合成请求 | 成功 | 启动到收到对应记录，毫秒 |
| --- | --- | ---: | --- |
| `@earendil-works/pi-coding-agent` 1.12.0 | RPC `get_state` | 3/3 | 279.8、276.3、275.7 |
| `@deepseek-ai/dsh` 0.3.0-rc.3 | ACP v1 `initialize` | 3/3 | 666.4、665.4、660.5 |

[握手记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/harness/handshake.json)来自同一台 Linux 主机、Node.js 22.22.1。每次启动新进程，使用空工作区、独立主目录和配置目录，不传入原环境或凭据。Pi 禁用了工具、技能和扩展，dsh 使用 ACP 配置。dsh 的 `agentInfo.version` 是适配端声明，包版本另取自安装清单。该配置协商出会话关闭、列举和恢复，图像提示为假，应按实际能力另选观测方法。未发提示或运行任何编程工作，协议请求和加载的功能不同。这些数字不能用来判断模型速度或长期稳定性。

[脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/harness/handshake.py)接受两个可信本机可执行文件的绝对路径。它隔开配置和目录，没有设置系统级网络隔离。运行前先核实版本与插件。下列命令均从框架根目录运行。

```sh
python3 -B examples/harness/handshake.py --pi "$PI" --dsh "$DSH"
```

## 隔离后能否改变模拟小车的运动

[反馈脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/harness/feedback.py)通过管道把位置、速度和目标交给一个固定的 Python 控制律。它由试验者预先写好。接收端核对代次、序号与宿主期限，限幅后才推进仿真。另一条轨迹从同一起点只用本地控制律。两者目标都是 0.75，初始位置和速度为零，步长 20 ms，最大加速度为 2。禁用建议与使用建议时控制增益不同，终点差异用于证明建议确实影响结果。

| 启动方式 | 接受建议 | 首次往返 | 后 99 次中位数 / P95 | 有建议 / 仅本机的终点绝对误差 |
| --- | ---: | ---: | ---: | ---: |
| 普通子进程 | 100/100 | 10.41 ms | 11.28 / 52.81 µs | 0.11239 / 0.30322 |
| Bubblewrap 命名空间隔离 | 100/100 | 15.13 ms | 14.72 / 31.59 µs | 0.11239 / 0.30322 |

[逐项结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/harness/feedback.json)保存相同状态下两条控制律的建议值。两种模式分别注入换代、篡改截止、布尔值冒充数值、迟到和无回信，每种各一次。10 次均被拒绝，回退与本地策略的第一步一致。迟到或无回信等待约 30 ms，已经超过一个 20 ms 仿真步长。**这个台架会等消息，不能放进实时循环。** 首拍预算为 100 ms，后续 25 ms。结果没有证明达到目标、真实机器人停稳或实时内核的最坏时限。

[Bubblewrap](https://github.com/containers/bubblewrap) 使用 `--unshare-all`、只读 `/usr`、独立临时目录和空工作目录，不挂项目或机器人设备。此处测的是该命名空间配置，未实测 Docker、Agensh、网络服务或未知代码的隔离强度。需要 Linux 允许相应用户命名空间，默认检查不依赖它。

```sh
python3 -B examples/harness/feedback.py
```

## 模型提出的最佳参数能否覆盖旧版本

[任务说明](../../../examples/harness/TASK.md)只给轻量模型 `gpt-6-luna` 五次读数、误差界和参数选择准则。回复禁止使用工具，未提供留出的真值和目标。这里通过子智能体取得[一次数值答复](../../../examples/harness/proposal.json)，随后由 [Rust 示例](../../../examples/rust/wire/robo_harness.rs)回放和打包。未通过前面的两种 CLI 请求模型，也没有自动执行生成代码。

旧系数为 400，每次误差最多 9 mm，五次读数允许的共同区间是 [433,438]。435 与 436 的最大误差都为 3，取较小值 435。这个偏差在局部可拟合范围内，但已经反驳原来的试用预期，所以先请求复核。接收方用 `Authoring 1` 检查原件与答复，重新核对当前快照和有效期，再由本机解码器只接受区间内的单个整数。

| [留出条件](../../../examples/harness/holdout.json) | 继续用 400 | 候选 435 |
| --- | ---: | ---: |
| 旧工况，真值 400 | 8/8 | 0/8 |
| 新工况，真值 437 | 0/8 | 8/8 |

[结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/harness/author-run.json)为确定性解析仿真。两个工况复用相同八个新目标，选速 25 至 180 cm/s，允许 5% 终点误差，无附加噪声。**拒绝全局替换。** 条件分支本身还要能在动作前识别，未验证这样的识别器。示例中的来源和时钟为合成占位，内容摘要只用于核对交付。未授予执行权，未改变已选模型。

```sh
python3 -B -m unittest discover -s protocol -p test_adaptation.py
cargo test --manifest-path crates/Cargo.toml --locked -p weftlark-wire --test harness
cargo run --manifest-path examples/Cargo.toml --locked --release --features wire --example robo_harness
```

[独立 Python 判读](https://github.com/genglyu/weftlark-protocol/blob/main/checks/test_adaptation.py)与 [Rust 测试](../../../crates/wire/tests/harness.rs)复核同一份 18 案表。Rust 还检查了畸形、补测和否决次序、来源、重新签发、过期、撤销、实际交付物与环境变化。需要宿主另行保证一次性编号跨重启不重用，保留受信的来源、选择历史和任务撤销记录。
