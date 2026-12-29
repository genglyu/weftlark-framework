# 具身智能框架 · Embodied Intelligence Framework（EIF）

[English](README.md) · [体系设计](docs/architecture.zh-CN.md) · [控制模块与示例](docs/control.md)

机器人看过示范后，怎样理解目标、调用已有技能、练习缺失的部分，并在遇到异常时重新规划？我们希望用同一套体系研究这整个过程。灵巧手和移动底盘是首批验证场景。

## 从一次操作看整个体系

以织毛衣为例。机器人需要理解成品和花纹，把它们拆解成针法，观察针尖和线圈，预测毛线的运动，再协调双手执行。完成一针后，还要检查新线圈是否真正建立。漏针时需要保留失败现场，决定局部补救还是退回上一步。

这个例子描述研究目标。当前可以运行的是手指屈曲和底盘转弯两个合成示例。

| 领域 | 已有实现 | 后续研究 |
| --- | --- | --- |
| 感知与状态估计 | [带采样和到达时刻的观测](embodied_intelligence/contracts.py) | 视觉、本体感觉、触觉融合及遮挡下的不确定性 |
| 身体与世界模型 | [合成环境中的简化运动响应](embodied_intelligence/demo.py) | 预测身体响应、接触变化和物体运动 |
| 认知与规划 | [资源分配与技能选择](embodied_intelligence/planning/) | 从示范理解意图、拆解任务、处理异常 |
| 技能与控制 | [运动参考、局部反馈、动作约束](embodied_intelligence/control/) | 跨任务复用技能，减少对持续高层干预的依赖 |
| 经验与记忆 | [单次操作记录和摘要](embodied_intelligence/experience.py) | 检索相似情境，保留失败原因和恢复经验 |
| 学习与评估 | [研究问题与评估设计](docs/architecture.zh-CN.md#技能如何学成) | 技能习得、巩固、组合、迁移和抗遗忘 |

## 运行示例

使用 Python 3.10 或以上版本。运行只依赖标准库。克隆需要有私有仓库读取权限的 GitHub 账号和 SSH 配置。

```sh
git clone git@github.com:genglyu/embodied-intelligence-framework.git
cd embodied-intelligence-framework
python3 -m embodied_intelligence hand
python3 -m embodied_intelligence base --jsonl
python3 -m embodied_intelligence both --summary
python3 -m unittest -v
```

执行 `python3 -m pip install .` 安装后，可在任意目录使用 `eif hand --summary`。

手部每 2 ms 计算一次。0 ms 的编码器读数有效期为 8 ms。到 6 ms 时，下一拍恰好触及失效时刻，系统拒绝该拍。8 ms 收到新观测和新参考后恢复计算。16 ms 时即使观测正常，参考本身也已无法覆盖下一拍。底盘周期为 20 ms，对应的两次拒绝发生在 60 ms 和 160 ms。

两个示例各有 9 次决策、6 份独立观测、7 次候选输出和 2 次拒绝。经验记录将任务结果标为未知，因为尚无独立的完成证据。重复读取一帧只算一次观测。

目前是离线研究原型。尚未实现真实传感器接入、学习式世界模型、技能训练和硬件执行。拒绝某一拍的请求不能证明实体机器人已经停稳。
