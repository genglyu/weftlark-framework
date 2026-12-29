# Layered Robot Control (LRC)

[English](README.md) · [架构与扩展示例](docs/architecture.md)

一个用于研究机器人分层闭环控制的 Python 框架。用同一套时效和动作约束，观察灵巧手与移动底盘在传感器迟到、上层未及时更新时如何响应。

首版是离线研究原型，使用 Python 3.10 及以上版本，运行只需要标准库。

## 快速体验

以下命令适用于已配置 SSH 且拥有私有仓库读取权限的 GitHub 账号。

```sh
git clone git@github.com:genglyu/layered-robot-control.git
cd layered-robot-control
python3 -m layered_robot_control hand
python3 -m layered_robot_control base --jsonl
python3 -m unittest -v
```

示例使用虚拟时钟和合成反馈。省略设备名称可同时查看两组记录。运行 `python3 -m pip install .` 安装后，也可以在任意目录运行 `lrc both`。

## 决策与工程边界

S0–S3 定义谁做哪类决定。L0–L7 定义工程模块和接口。每类决定有一个负责模块。时钟、传输、能力声明和日志供各层共用。

| 工程层 | 决策 | 职责 | 示例输出 |
| --- | --- | --- | --- |
| L7 外部任务 | — | 给出目标和时限 | 形成指定手势 |
| [L6 任务规划](layered_robot_control/mission.py) | S3 | 选择可用资源 | 将任务分配给手 |
| [L5.2 技能编排](layered_robot_control/skills.py) | S2 | 选择技能和执行代次 | 本次执行屈指技能 |
| [L5.1 运动生成](layered_robot_control/motion.py) | S1 | 根据观测生成短时参考和允许偏差 | 两个关节的目标角和修正区间 |
| L4 接口与 L3 适配 | — | 定义消息、统一单位和时间 | 带时间戳的观测 |
| [L2.1 局部反馈](layered_robot_control/feedback.py) | S0 | 根据本地观测提出修正 | 各轴归一化修正量 |
| [L2.0 平台约束](layered_robot_control/runtime.py) | — | 独立核验候选值 | 受限的候选目标或拒绝原因 |
| L1 驱动与 L0 物理 | — | 执行指令并提供独立回读 | 原型只提供合成反馈 |

例如换一只手时，S2 仍可选择“屈指”。具体关节角由 S1 针对该手生成。S0 只读短时参考、局部反馈、上一拍候选和当前时间，拿不到任务原文或技能名称。更换 S0 后仍经过相同的本地检查。

四个策略模块通过[数据契约](layered_robot_control/contracts.py)交互，由[示例程序](layered_robot_control/demo.py)组装。调用者已有任务分配时可从 S2 开始。这些边界可以在同一进程内实现。当前示例只选择一次技能，尚未实现自动重试或多设备协调。

本地控制器独立核对设备、代次、顺序和时效。每轴的候选值必须同时满足设备范围、单步变化限制和 S1 允许的修正区间。区间没有交集时拒绝整拍。

## 看懂两次拒绝

手部示例每 2 ms 更新一次。第一份编码器观测在 0 ms 采样，有效期 8 ms。到 6 ms 时，本次控制要持续到 8 ms，恰好触及失效边界。程序拒绝该拍并返回 `stale_sample`。8 ms 时收到新观测和参考，恢复计算。16 ms 时即使编码器正常，上层参考也无法覆盖下一拍，程序返回 `expired_reference`。

底盘示例使用线速度、角速度和里程计，周期改为 20 ms，两次拒绝分别发生在 60 ms 和 160 ms。两组示例都在本机即时生成，不需要机器人、仿真引擎、数据集或模型权重。

可从[接口](layered_robot_control/contracts.py)、[控制循环](layered_robot_control/runtime.py)、[策略示例](layered_robot_control/demo.py)和[边界测试](tests/test_runtime.py)开始阅读。四层是项目内部的职责约定，各层可选用规则、优化算法或学习策略。

## 边界

当前实现只生成候选值。没有驱动、硬件急停、避碰或实时调度器。拒绝某拍只表示这一拍未生成新候选，无法证明实际设备已停止。示例参数仅用于解释机制，不能直接用于真机。
