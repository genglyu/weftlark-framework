# RoboHarness 的关节位置接口复核

本页记录初次接口检查。后续[工作区与技能形成试验](../authoring/README.md)增加了可编辑工作区、原版客户端驱动的动作反例、暂停时钟收尾和独立任务验收。

2026-12-29 · [接入职责](../../harness.zh-CN.md) · [适配器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/sim/roboharness.py) · [本地探针](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/roboharness_probe.py) · [逐场结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/roboharness/runs.json) · [拒绝测试](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/test_harness.py)

使用 BinceQu 团队 [RoboHarness 提交 932a6b1](https://github.com/BinceQu/RoboHarness/tree/932a6b11c04e432518743d6cabb0488d68804829)。复用了原版 [SharpaWave 客户端](https://github.com/BinceQu/RoboHarness/blob/932a6b11c04e432518743d6cabb0488d68804829/harness/SharpaWave/robot_config/robot_sdk/client.py)、[ShadowHand 客户端](https://github.com/BinceQu/RoboHarness/blob/932a6b11c04e432518743d6cabb0488d68804829/harness/ShadowHand/robot_config/robot_sdk/client.py) 和 [DexEpisodeEvaluator](https://github.com/BinceQu/RoboHarness/blob/932a6b11c04e432518743d6cabb0488d68804829/eval/dex/sim/base.py)。在新的临时目录运行自己的三方法测试服务，连接原客户端与评估器。两个客户端独立进程运行，各次实验使用独立绑定。未启动官方任务服务器、灵巧手训练或排行榜评测。

| SDK | 测量通道 | 动作轴 | 整组提交 / 回执 | 步数用尽 | 织翎验收 |
| --- | ---: | ---: | ---: | --- | --- |
| SharpaWave | 3 | 28 | 4 / 4 | 是 | 未知 |
| ShadowHand | 3 | 26 | 4 / 4 | 是 | 未知 |
| ShadowHand | 3 | 52 | 4 / 4 | 是 | 未知 |

实验用独立的滑动和转动关节组成合成台架。MuJoCo 3.10.0，零重力、零初态，2 ms 物理步长，每次提交推进 25 步，20 Hz。每拍用固定斜坡指令。任务没有物理成功判据。独占服务停止并关闭评估器后，给出仿真退出证明。`done` 仅结束步进。没有测量实际手部能力、相机输入、部署时延或已有智能体的并发写入。

## 接入约束

- 应用提供可信的工作区客户端、独占运行、核准规格、时钟及独立验收。`JointPosition` 支持 Dex v1 的绝对位置模式。安装前核对有序轴名、上下界、周期和模拟子步，关节单位必须显式填写。能力模板不能代替本次的实际规格。
- 每次读取一次 `joint_pos`，按输入表逐项取值。`ctrl` 用于复核目标回显。评估器以五位小数报告，示例在 µm 或 µrad 下只接受能按 10 的倍数回读的目标。控制器每拍需要一次完整授权，不使用批量动作跳过复核。
- 只在动作提交时推进的仿真环境无法凭空制造新观测。中断后停在当前步，本适配器不提供自由运行的传感器回路。出现回执缺失、读回被截断、步数或时钟不符时停止。无证据时禁止补发、判成功或声称实体已停稳。
- 可选择调用 `sense_rgb(now, camera)`，一次 SDK 观测返回关节读数和指定相机的 RGB。需核对相机名、分辨率、通道数和数据类型。与 `sense` 共用每步一次的读取限制。见后续[双关节臂验证](../visual/README.md)。原斜坡探针仍只读关节。
- 八项标准库测试另覆盖 257 轴、顺序错误、单位缺失、周期冲突、上下界不符、测量缺失、规格变化、回执丢失和相机输入异常。真实硬件、其他控制模式和完整评测服务需分别验证。

## 复现

准备可信的上述提交，可使用已有完整检出。探针只需两个 `harness/<机型>/robot_config/robot_sdk` 目录及 `eval/dex/sim` 下的 `base.py`、`hand_fleet.py` 和包入口。使用带 MuJoCo、NumPy、SciPy、Pillow 和 EGL 的 Python。先在框架仓构建扩展。

```sh
tools/build_sim.sh
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
export MUJOCO_GL=egl
python3 -B -m unittest tests.test_harness
python3 -B -m examples.roboharness_probe "$ROBOHARNESS_ROOT" SharpaWave
python3 -B -m examples.roboharness_probe "$ROBOHARNESS_ROOT" ShadowHand
```

本机取用带许可文件的离线副本在 `build/robo-check/RoboHarness-932a6b11c04e432518743d6cabb0488d68804829`。上游代码和本地仿真运行目录不进入框架仓。
