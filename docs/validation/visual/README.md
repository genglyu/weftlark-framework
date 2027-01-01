# 机械臂到达目标，能证明它预测对了吗？

后续的[动作预测与注意力中断试验](../attention/README.md)将预测提前登记，用连续推进的仿真检查局部求助、复核和恢复。两批的时钟、终止方式与分母不同。

2026-12-29 UTC · [模型怎样进入反馈回路](../../harness.zh-CN.md#模型怎样进入反馈回路) · [交互记录摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visual/interactions.json) · [离线试验结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visual/results.json) · [复现脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tools/check_visual.sh)

**三次到达目标的动作，第一步预测分别偏了 99.56、113.01 和 114.36 像素。** 三场中，关节的方向都与程序的假设相反。机械臂先向错误的方向走了两步，第三帧里目标恰好移动到了附近。验收保留这三次成功，运动模型则需要修正。

这是一个可停表的合成 MuJoCo 试验。验证对象是感知、数值提案、写入和独立评分之间的关系。没有运行 Skydive、另一个模型会话、厂商手模型、SO-101 或正式 RoboHarness 基准。没有操作硬件。下列两场交互和 233 场离线试验分开计数。

## 模型在当前任务中做了什么

两次均由编写台架的当前 Codex 会话实际交互。知道平面双连杆的构造、颜色标记、运动范围和目标切换时机。运行时用随机数产生目标，接口在结束后才给出种子和结论。看图决策时能读到当前 RGB、帧编号、上次指令和限值。精确目标、关节实测、深度、外参、速度和评估器真值没有交给提案函数。开发者能接触源码和文件系统，未实施人员盲测或进程权限隔离。

| 交互方式 | 目标种子 | 写入 | 最后两次偏差 | 累计等待答复 |
| --- | ---: | ---: | --- | ---: |
| 先看图给一步，再写工具计算余下各步 | 1551876141 | 7 | 0.976、0.980 mm | 102.23 s |
| 每步都由本次会话看图给关节增量 | 2284699831 | 8 | 0.314、0.308 mm | 229.82 s |

第一场手工给出肩、肘增量 `[340, 160]` mrad。随后在当前任务目录中编写[视觉工具](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/aim.py)，用四种标记估计两臂向量和目标，通过余弦定理反解，限制每步增量并预测下一帧。后六次将工具建议逐条交给同一写入端，最后一次是零增量保持。归档代码经过排版，逐帧复核得到相同的建议。

第二场随机选择肩关节方向，结束后揭晓为正向。每步由当前会话直接给数值，用脚本保存预测和传递指令，决策期间没有调用视觉计算程序。先给出两个方向对应的位置假设并试动，下一帧与正向吻合。其后六次在提交前给出一个末端位置预测，事后读出粉色标记的质心，与预测相距 0.13 至 0.80 像素。首次双假设和末次保持都不纳入这六次。预测是本次交互的配套记录，未作为通过条件。

从提出问题开始，等待回复时模拟时间冻结。累计等待包括会话交互、工具制作与调度。两场目标不同，不能用来估算编程加速比。15 次交互回复没有一次在 250 ms 内返回。每个动作推进 250 ms **仿真时间**，这不能证明真实时间闭环可用。

## 固定程序的对照

[试验驱动](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/study.py)重新加载保存的程序，不调用模型。每场重新建立运行绑定。固定数值组仅复用同一种子、静止目标下的增量与结束意图。它也收到新帧，但不会使用其中的像素。视觉组根据每帧调整。试动组先让肩关节增加 100 mrad，对比前后两帧的上臂方向。测得转角绝对值在 80 至 120 mrad 内才使用其符号，否则请求帮助。估计只在本场有效。这是有两个明确方向假设的[局部辨识](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/probe.py)，没有训练模型权重，也没有自动发布技能。

第一批用种子 7101 至 7116，初始关节为 `[-450, 1150]` mrad，俯视高度 1.15 m，每个种子配六场。同一目标下的正向、反向初始 RGB 逐字节相同。第二批另取种子 8401 至 8432，每个种子配四场。用目标种子加 1,000,000 另取起始肩角 −570 至 −280 mrad、肘角 800 至 1,560 mrad、相机高度 1.08 至 1.25 m 和整周内的相机偏航角。每一对仍保持起始读数与画面相同。后者改变了视角、起始状态和目标，未改镜头类型、杆长、颜色或动力学参数。

| 控制办法 | 目标 | 肩方向 | 固定起姿，成功 / 失败 / 未知 | 变化起姿与相机，成功 / 失败 / 未知 |
| --- | --- | --- | --- | --- |
| 每帧修正 | 固定 | 正 | 16 / 0 / 0 | 未测 |
| 复用上一行的数值 | 移动 | 正 | 0 / 16 / 0 | 未测 |
| 每帧修正 | 移动 | 正 | 16 / 0 / 0 | 32 / 0 / 0 |
| 先试动再修正 | 移动 | 正 | 16 / 0 / 0 | 32 / 0 / 0 |
| 每帧修正 | 移动 | 反 | 0 / 1 / 15 | 3 / 0 / 29 |
| 先试动再修正 | 移动 | 反 | 16 / 0 / 0 | 32 / 0 / 0 |

第二批在正向臂上测到 +97.37 至 +101.61 mrad，反向臂上测到 −101.56 至 −97.98 mrad。没有专门试动时，正向和反向臂接受完全相同的首个建议。用归档程序和首帧**事后复算**它对下一帧的预测，正向偏差 0.01 至 0.27 像素，反向偏差 89.39 至 123.73 像素。反向通过的三个种子为 8413、8425、8427。判定运动模型是否有效，不能只查最终成败。

以 8413 为例，末端到原目标的距离从 181.6 像素增至 207.7，第二次动作后为 240.1。此时新目标距末端只有 17.4 像素。最后一张图中，末端离新目标 1.5 像素，离原目标仍有 224.4 像素。这是对同一条轨迹测两种距离，不能据此推断原目标一直不动时闭环会走出什么轨迹。

另外 9 场计入离线总数。1 场重做首次交互的首步数值和后六步工具响应。其余 8 场采用种子 42，包含正向对照、驱动失效、缺失目标标记、上拍答复、跨运行答复、没有答复、增量超限和提前声称完成。无驱动时试一次即求助。没有目标标记时不写入。旧答复和不合格答复均未产生新写入。声称完成且四次保持都得到回执，独立验收仍判失败。沉默与无效答复保留未知。总计 96 + 128 + 9 = 233 场、1,564 个观测、1,514 次已回执写入。所有场次的相机帧和物理轨迹都在新建的 MuJoCo 实例中复算。

## 试验边界和验收

- [合成台架](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/arm.py)为零重力、无接触的两个转动关节。连杆长 0.24、0.19 m。以 0.002 s 积分，每动作 125 步，最多 12 个动作。肩方向反转时调整参考角，使初始机械姿态保持不变。关节目标限制为肩 −1,800 至 1,700、肘 100 至 2,500 mrad，每步各不超过 350 mrad。
- [RoboHarness 932a6b1](https://github.com/BinceQu/RoboHarness/tree/932a6b11c04e432518743d6cabb0488d68804829) 的 SharpaWave 客户端和 Dex 评估器配合本地独占测试服务。`sense_rgb` 在同一观测中读取关节和 512 × 480 RGB。图像由服务线程创建的渲染器采集。[宿主](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/host.py)核对导出的 PNG 与客户端解码结果。仿真评分在提案函数之外进行。
- [单步消息](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/exchange.py)在本例内有效。帧标识由运行绑定、步号、模拟时刻、图像摘要、上次目标和限值共同确定，无法用内容相同的前一帧延长许可。该标识用于对应数据，不提供身份认证。回复只有 `frame`、`delta_mrad` 和 `finish`。空增量 `null` 表示请求复核。一个非空回复只产生一个整组位置候选。宿主校验回复等待时间，转换到 µrad，经已有 Rust 仿真写入端提交。相机协议和任何具体模型均未成为织翎基础协议的依赖。
- 第三帧前切换目标，不给算法额外通知。最后两个动作后的真实平面偏差都须不超过 9 mm，且两个关节速度绝对值每次均不超过 0.04 rad/s。移动目标还要求两个样本都在切换之后。证据不足或中途求助保留未知。只覆盖采样时刻，不证明连续轨迹、碰撞、抓持或真实机械臂安全。
- [复算器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/replay.py)读取归档的模型、初态、命令和日志，不调用原 SDK 或模型重新决策。它重新渲染每帧、检查动作与回执、比较正向动力学结果和终态。随后[对照检查](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/visual/audit.py)重算离线建议、成对条件和统计。开发和评估由同一会话组织，使用同一物理引擎。

## 复现

在框架根目录准备 Rust、可信的上述 RoboHarness 源码和具备 EGL 的 Python。实测 Python 3.14.4、MuJoCo 3.10.0、NumPy 2.5.5、SciPy 1.18.1、Pillow 13.0.0。[文件清单](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/dex.sha256)在导入前核对所用 SDK 与评估器。使用全新输出目录。

```sh
export WEFTLARK_SIM_PYTHON=/path/to/venv/bin/python
export ROBOHARNESS_ROOT=/path/to/RoboHarness
tools/check_visual.sh build/visual-repeat
```

脚本生成 `trials.jsonl`、`objects/` 和 `results.json`，逐帧复算要求与采集相同的渲染环境。脚本与[本次汇总](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/visual/results.json)比较各组场数、结论分布和求助次数，允许亚像素数值差异。首轮交互的模型答复和墙钟耗时不能由此重新生成。

要在暂停的模拟器中交互，沿用上述环境和已构建的扩展。运行时查看 `public/00.png` 和对应 JSON，在终端一次提交一行 JSON。例如 `{"frame":"替换为当前帧的完整摘要","delta_mrad":[100,0],"finish":false}`。每次动作后重新读取新帧。`--hidden-direction` 在两种方向中随机选一种，退出后揭晓。不要把真实设备连接到这个停表例子。

```sh
export MUJOCO_GL=egl
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$WEFTLARK_SIM_PYTHON" -B -m examples.visual.host "$ROBOHARNESS_ROOT" build/my-arm --hidden-direction
"$WEFTLARK_SIM_PYTHON" -B -m examples.visual.replay build/my-arm
```

本机保留 `build/visual-interactive-01`、`build/visual-direct-01`、`build/visual-study-03` 和 `build/visual-study-04`。前两项用 `examples.visual.replay` 复核。后两次用全新目录分别运行 `examples.visual.audit`，汇总文件逐字节一致。原始逐帧数据只在本机保留。
