# 把 Codex 接入织翎后，哪些工作值得交给它

2026-12-29 UTC · [接入接口](../../framework.zh-CN.md#可选的-codex-建议方) · [机器人工作区](../../harness.zh-CN.md) · [试验源码](../../../examples/codex_lab/) · [离线复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tools/check_codex.sh)

**最有用的产物是一段可以在新机体上重复使用的程序。** Codex 读了 A 台的三条阶跃轨迹，写出一个根据响应设计动作的工具。A、B 两台各自用自己的记录拟合并练习，正常测试共通过 36/36。直接交换两台的动作表只通过 3/36。负载大幅变化后，旧表通过 0/24，同一程序重新拟合后通过 24/24，全程无需再次调用模型。

在线建议受时间限制。仿真机械臂在两个相同的初始场景分别请求一次帮助，两次答复都正确，只有给足时间的那次用上了。建议把**工具制作、异常解释、是否允许动作、验收**分开。控制端在没有答复时也要能按时处置，验收端还要发现局部没有察觉的失败。

[异常、复练与版本选择的后续试验](local.zh-CN.md)发现，临近动作结束时发出的预警，可能已经无法挽救本轮，却足以帮助下一轮。用预警决定何时重练，后续通过 420/420，首轮一并计算为 520/560。质量恢复后一直选最新版本只通过 28/132。保留原表并按当前响应选版后通过 132/132。改变表和决定哪一张适用都要留下记录。

最初这批共调用 11 次 Codex CLI，包括两次预试、六次配对看图、两次仿真中断和一次程序生成。只有程序生成使用了新的模型输出作为工具。后文数千场仿真均在检验这一次交付和对照组。全部为隔离的 MuJoCo 仿真，没有设备、工业审批、正式比赛成绩或跨任务成功率。

后来另用三次独立生成和一次接口修正，让 [Codex 自行设计局部中断与复练判断](guard/README.md)。同一张表在负载变化后，小动作仍能做完，大动作已经需要中断。三份可运行程序都能从轨迹预测失配，还要检验[单帧读错、接管太晚和负载恢复](guard/stress.zh-CN.md)时会不会作出多余的纠正。

## 调用边界

- [适配器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/codex.py)在监督进程使用 [Codex 非交互接口](https://developers.openai.com/codex/noninteractive/)与[命令行参数](https://developers.openai.com/codex/cli/reference/)。本机 CLI 为 0.180.0。未指定模型，回执没有确切模型标识。两种任务均只要求一轮结构化回答。启用临时只读目录，禁用子智能体、搜索、读记忆、shell 等工具，检查事件顺序和唯一最终回复。工作进程仍需可用的 CLI 与账号，模型仅收到任务文字及指定的合成数据。Rust 核心、离线回放、协议均无需账号。
- 宿主冻结一次请求的上下文。票据绑定上下文摘要、提示词、回复格式、图片顺序和剩余期限。答复仅可取一次，领域检查前后两次复核当前上下文和单调时钟。票据用于关联，不能授予写入权。网络与进程等待在工作线程中，约束动作的时限可以先到。实测耗时包含本机启动和外部服务等待，不能作为推理时延上界。
- [实测时的源码](https://github.com/genglyu/weftlark-rust/tree/ab219c0/examples/codex_lab)与[接口](https://github.com/genglyu/weftlark-rust/blob/ab219c0/weftlark/codex.py)保留在版本历史。后续加强事件格式检查、调用失败处理、宿主交付核对与无有效图像时拒发。[单元测试](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/test_codex.py)与[仿真接口测试](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/codex_lab.py)使用替身检查进程错误、错误方向、主动放弃、超期、上下文更改和证据不符。这些测试不计入实测调用。

## 求助时仿真继续运行

[中断程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/interrupt.py) · [两次实测](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/interrupt.json) · [事件与轨迹复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/live_audit.py)

种子 `12201`，每拍 250 ms。第 0 拍肩关节指令增加 350 mrad，第 1 拍观测与登记的方向预测冲突，局部保持设定值并求助。第 2 拍目标移动。给 Codex 的只有前两张 RGB 图和问题。此次标定已排除外力及电机失效，安装方向有正、反两种，另允许答复无法判断。两次均答反向。此处没有授予额外试动权。

| 从求助起算的期限 | CLI 耗时 | 织翎实际做了什么 | 独立结果 |
| --- | ---: | --- | --- |
| 1 秒 | 6.577 秒 | 仿真 1.25 秒退出。只有初始写入。回复返回时上下文已关闭 | `help_expired`，结果未知 |
| 60 秒 | 8.078 秒 | 仿真 8.50 秒接受建议，8.75 秒重新观察并复核，9.00 秒开始再次写入。共写入 10 次 | 11.25 秒结束，最后两拍误差均为 2.537 mm，速度合格 |

长时组重新观察时用的是移动后的目标。完成要求末两拍误差均不超过 9 mm、角速度不超过 0.04 rad/s，另需完成指定控制步数和最终预测核对。两次结束对应墙钟约 1.263 和 11.306 秒。退出后等待工作线程回收的时间另计。局部检查、提交、回执、退出和验收各有独立记录。`live_audit` 重建输入票据、时序、写入和物理轨迹，核对摘要。离线复算无法证明外部服务响应可重复。

### 有两种物理解释时

[配对问题](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/camera.py) · [原始答复摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/camera.json) · [试动的实际效果](../attention/README.md)

选用 `10303、10307、10309` 三个起点。反装与正装受短时外力时，两张可见图像逐字节相同。每个起点分别给出和省去已有反例提示，交替顺序。六次均报告顺时针并建议先做一次获准的小幅试动。耗时 8.246 至 14.623 秒，中位数 11.602 秒，六次都超过 1 秒期限。此组只记录建议，没有调用动作端口。两次早期预试分别选择直接反转与先试动，问题措辞和可用信息也不同，单列保存。无法据此把回答差异归因于某句提示。

## 一次生成，两台滑台分别形成记忆

[交付请求](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/slides.py) · [原始程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/shape.py.txt) · [预测与限制](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/author.json) · [打包与隔离](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/package.py) · [405 场统计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/results.json)

CLI 用时 85.304 秒。返回 7,917 字节的 Python 源码、可证伪的预测和适用假设。模型预测至少一张表能在 A 台三种练习条件下都合格。它从位置与指令估计各轴的二阶振荡、衰减，用卷积和数值优化安排目标增量，再考虑量化做离散微调。输入字段、表格格式、试练上限、目标与评分标准由宿主给定。模型没有看到保留集、评分真值或 B 台数据，也没有更新模型权重。

生成文件先作为数据保存。审阅后固定原始源码 SHA-256 为 `8cca787ec4a5b0c0da8e7cd6a6bbc004eba816066d604dd599e70b2e7f2181f8`。主机另行提供批准值。用 `bwrap` 隔离网络与工作区、清空环境、只读装入系统目录及工具，`prlimit` 限制 CPU 5 秒、地址空间 256 MiB、输出文件 512 KiB 和文件描述符 64 个，墙钟最多 10 秒。控制端仅解析通过检查的数值表。该配置只供已审阅的工具试跑，未经审阅的程序不能凭自身声称的摘要获得许可。

采用[既有台架及判据](../authoring/README.md#台架来源与判据)，从 [RoboHarness 932a6b1](https://github.com/BinceQu/RoboHarness/tree/932a6b11c04e432518743d6cabb0488d68804829) 复用原版 Dex 评测器和两个客户端。SharpaWave 与 ShadowHand 只是客户端名。两台模型均为零重力、无接触的独立双滑台，基础质量分别为 80/125 g 与 155/210 g。每组负载同时缩放两轴质量。每 50 ms 发一行，共 20 行，仿真步长 2 ms，量化间隔 10 µm，末四行保持目标。每个采样点行程绝对值不超过 32 mm，850、900、950、1000 ms 时每轴位置误差不超过 300 µm、速度不超过 4,000 µm/s。没有检查采样间极值。

1. 本地分别采三条阶跃响应，质量比例为 1.00、0.95、1.05。同一工具各生成 12 张表，各有 12 张通过三场练习。先最小化最差的归一化位置及速度误差，再按指令变化量和原始次序决胜。A 选索引 1，B 选索引 8，按零起算。使用 [Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) 记录交付，[Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md) 记录机体自身的候选、复测、选择和回退。
2. 两台各有 18 个正常保留条件。按本机拟合的表通过 36/36，对照组阶跃 0/36、斜坡 0/36、最小加加速度轨迹 5/36、交换两台的表 3/36。[先前交互式制作的另一工具](../authoring/README.md)也通过 36/36。此次没有证明 CLI 优于交互式编程。
3. 每台另测两种故障。失去驱动力后有回执，局部在第 17 次写入后求助，独立判失败。第 5 次观测缺失时只写 4 次，求助并保留未知。移除作者工作区后两台各重启成功 3/3，回退到原阶跃后各失败 3/3。恢复的是旧行为，任务仍须重新验收。
4. 另对 A 台用 2.16、2.20、2.24 倍质量重新采三条响应。保留集为 2.165 至 2.235 倍的 6 档质量与 4 个目标。原表 0/24，重新拟合 24/24。此处提供了新练习机会，未检验从未知变化中自行识别负载或运动中自动修复。

共 157 × 2 + 91 场，含练习、对照、故障与重启检查。A、B 表的规范 JSON 为 207 和 208 字节。存为 40 个无符号 16 位整数时，表内容各占 80 字节，另需程序、适用条件、版本与监测器。

## 同样的练习费用能得到什么

[固定条件](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/loads.py) · [配对核对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/audit_loads.py) · [同等试练结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/loads.json) · [扩大预算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/budget.json)

两台各用 0.8 至 2.6 倍的 10 个中心质量。每组在中心和 ±5% 采三条阶跃。保留条件为每个中心的 ±3%、±15% 与四个不同目标，共 320 个。比较两工具时按各自原序，只让双方试相同数量的表，取两者可提供数量的较小值，每组 2 至 10 张。一次练习指在一种条件下运行一张表。

| 策略 | 成功 / 全部 320 | 无合格表未执行 | 运行后求助 | 失败未求助 |
| --- | ---: | ---: | ---: | ---: |
| 原额定负载的固定表 | 150 | 0 | 169 | 1 |
| 重新拟合后直接拿第一张 | 263 | 0 | 51 | 6 |
| CLI 工具，本地选表 | 240 | 80 | 0 | 0 |
| 先前交互式工具，本地选表 | 264 | 32 | 24 | 0 |

两工具都实际执行的 240 个条件均通过。CLI 工具在 B 台的部分重载组只获前两个名额，没有合格表。因此要同时报告覆盖率和实际执行结果。总计 1,936 场，包括 60 次共用采样、两边各 354 次练习与 1,168 场实际测试。缺少合格表的条件不计作通过。

事后将[预算上限](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/budget.py)从 1 张扫到 12 张，相同机体、条件、动作表可复用已有证据，补做 1,454 场，其中 366 场为练习。CLI 工具上限为 6 时通过 288/320，16 个条件未执行、16 个求助。上限 7 和 12 时均通过 320/320，分别需 420 和 720 次练习。另一工具最多给出 10 张，共 354 次练习。这个拐点是事后观察，不能当成通用推荐值。

## 新条件下何时停止练习

[预先固定的策略与条件](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/stopping.py) · [分组统计与各组实际试用数量](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/stopping.json)

另取两台的 10 个中心质量，0.9 至 2.7 倍，每档相隔 0.2。阶跃和练习目标改为 (−11.2, +12.1) mm，训练仍只含中心和 ±5%。新测试采用另四个目标与三个偏差档，每档 160 个条件。排除已用于练习及上一批保留集的组合。先冻结全部选择再打开测试。策略只能依次查看已经试过的部分。

**预留余量**指连续通过三场且最差归一化偏差不超过 0.25，等价于这三场位置偏差均不超过 75 µm、速度均不超过 1,000 µm/s。若到上限仍不满足，选已合格表中得分最好的一张。0.25 是研究者事先设定的规则。无合格表则拒绝执行。表中练习量按每种规则实际需要看到的记录数计算，均另需 60 次共用采样。

| 策略 | 练习量 | ±4% 成功 | ±14% 成功 | ±24% 成功 | ±24% 求助 | ±24% 失败未求助 | ±24% 未执行 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| CLI，首次合格就停 | 120 | 160 | 136 | 77 | 72 | 11 | 0 |
| CLI，预留余量 | 147 | 160 | 160 | 88 | 59 | 13 | 0 |
| CLI，前 7 张择优 | 420 | 160 | 160 | 104 | 49 | 7 | 0 |
| CLI，全 12 张择优 | 720 | 160 | 160 | 139 | 20 | 1 | 0 |
| 交互式，预留余量 | 165 | 136 | 120 | 66 | 56 | 14 | 24 |
| 交互式，用尽已有表 | 339 | 136 | 120 | 68 | 56 | 12 | 24 |

本批实际跑完两种工具的所有练习供对照。1,119 次标定与练习加 1,920 次去重后的测试，共 3,039 场。每项策略都有 480 个预设条件，相同动作表与相同条件共享记录。没有将这些结果视为独立随机样本。结论仅适用于这个固定任务族。偏离标定越远，越要单独验证是否能识别失败。

## Rust 部署路径和证据复核

[局部技能](../../../examples/codex_lab/memory.rs) · [提交检查](../../../examples/codex_lab/replay.rs) · [独立动力学复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/physics.py) · [回放统计](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/native.json)

- 原滑台实验由 Python 选择本地动作、Rust 检查提交。另用 `LocalSkill<Inline<2>>` 仅接收动作表、目标和逐拍量化观测。两轴、20 行只在这项样例里固定。对 405 + 1,936 + 1,454 + 3,039 = 6,834 场逐拍复核，共 133,661 次写入和 1,094 次求助均一致。程序不读评分真值、模型源码或后续目标。缺少当前拍读数时，即使上次观测在资源有效期内也求助。
- [桌面回放外壳](../../../examples/rust/wire/slide_memory.rs)使用标准库解析 JSON。控制计算和模拟写入使用固定存储及整数运算。[独立指令测试](../../../examples/codex_lab/probe.rs)将 A 台所选的 80 字节表编入无堆分配器的模块。无导入 WebAssembly 与 Cortex-M4 指令仿真各验证正常写完 20 步、第 5 拍缺测时只写 4 步、末拍预测越界时停在第 19 步。这些检查没有测设备时限。
- 另从实际提交量、台架质量、刚度和阻尼复算运动。每拍做 25 次半隐式更新，途中不用 MuJoCo 的状态纠正计算。每个采样点的位置和速度与日志的数值差分别不超过 10⁻⁶ µm 和 10⁻⁶ µm/s，复算判决也须一致。这只检查两根独立线性轴的数值与记录，无法验证真实机械模型。

## 复现

### 先检查接口

在框架仓根目录运行以下检查，无需 Codex、模拟器或 RoboHarness。第一个命令用本机替身核对外部进程约束和学习规则，后两个命令核对 Rust 播放器及其同步通信。这里使用默认 Cargo 输出路径。

```sh
python3 -B -m unittest tests.test_codex tests.native.relearn
cargo test --manifest-path examples/Cargo.toml --locked --release --features wire --example slide_memory
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example slide_memory
python3 -B -m tests.native.slide_pipe target/release/examples/slide_memory
```

### 离线重做仿真

本机 Linux，Cargo 1.101.0、Python 3.14.4、MuJoCo 3.10.0、Pillow 13.0.0、NumPy 2.5.5、SciPy 1.18.1、EGL、Bubblewrap 0.11.1 和 util-linux prlimit 2.41.3。使用已核准的本地 RoboHarness 目录。[清单](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/authoring/dex.sha256)限定此次使用的文件。仓库根执行，输出路径须未使用。

```sh
export ROBOHARNESS_ROOT=/absolute/path/to/RoboHarness-932a6b11c04e432518743d6cabb0488d68804829
export WEFTLARK_SIM_PYTHON=/absolute/path/to/python
export MUJOCO_GL=egl
tools/check_codex.sh build/codex-new --loads --watch --relearn
```

脚本默认重跑基础滑台、接口检查和看图证据，不调用 Codex。`--loads` 增加两组负载与预算检查，`--stopping` 增加新条件下的停练检查。`--watch` 增加逐拍中断配对，`--relearn` 增加复练、负载恢复与小动作辨识。这两项都会启用停练检查。已有完整的停练归档时，可将 `WEFTLARK_CODEX_PRACTICE_ARCHIVE` 指向其 `stopping` 子目录复核存档并复用原选择。

默认重渲染两组图像并逐字节匹配。不同渲染器可能改变像素。可显式加 `--no-camera` 只做滑台与通用检查，不能据此声称核对了图片。本机复核也使用以下选项指定实际留存的原图，重新计算动作、时限关系和轨迹。滑台仍需可用的 EGL 环境。

```sh
export WEFTLARK_ATTENTION_ARCHIVE="$PWD/build/attention-04"
export WEFTLARK_CODEX_INTERRUPT_ARCHIVE="$PWD/build/codex-session-01/interrupt"
export __EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json
export LIBGL_ALWAYS_SOFTWARE=1 LP_NUM_THREADS=2
tools/check_codex.sh build/codex-recheck --loads --watch --relearn
```

原始数据留在本机 `build/codex-session-01`、`build/codex-loads-02`、`build/codex-stopping-04`。重跑目录为 `build/codex-replay-05`。未发布完整轨迹、工作区或账号数据。未纳入统计的尝试包括早期渲染缺失标记和未完成的预算批次。`codex-stopping-02` 和 `-03` 均在 A 台的同一处本地调用超时。该条件分开重跑两批各 96 场均完成。排查发现服务处理类的闭包会保留已关闭的评测器直到循环回收，改用[单次服务持有](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/roboharness_probe.py)后，连续 24 场残留对象从 24 降为 0。保留 5 秒超时和原始选择，丢弃中断批次的统计，整批重新运行。该现象不足以唯一确定超时原因。改用软件渲染重跑另一个[视觉试验](../visual/README.md)的 233 场，结果分组和求助数一致，总指令数由 1,514 变成 1,512。这里仍以原始图像核对给模型的输入。

### 重新请求模型时

只有显式传入 `--live` 才会在这些示例中访问已配置的 Codex 服务，发送示例文字、合成图像或阶跃响应并可能产生费用。新的回复、时长和选择需另记。以下为互相独立的入口。

```sh
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
"$WEFTLARK_SIM_PYTHON" -B -m examples.codex_lab.interrupt build/new-interrupt --live
"$WEFTLARK_SIM_PYTHON" -B -m examples.codex_lab.camera build/attention-04 build/new-views.jsonl --live
```

工具交付先在新的独占仿真中准备输入。运行下一组示例前按上文完成构建，以下使用默认的 Cargo 输出目录。

```sh
lab="$PWD/build/new-cli-lab"
room="$PWD/build/new-cli-room"
slide_study() {
    "$WEFTLARK_SIM_PYTHON" -B -m examples.authoring.study "$ROBOHARNESS_ROOT" "$lab" --bin target/release "$@"
}
slide_study prepare SharpaWave "$room"
"$WEFTLARK_SIM_PYTHON" -B -m examples.codex_lab.slides "$room" build/new-proposal.json --lab "$lab" --live
```

上一步只保存提案。先检查源码、假设和本地限制，由审阅方单独提供 `REVIEWED_SHA256`。下列命令仅供已通过审阅的工具。若没有合格候选，保留失败记录，停止该次选择。

```sh
"$WEFTLARK_SIM_PYTHON" -B -m examples.codex_lab.package "$room" build/new-proposal.json \
    --lab "$lab" --approved-sha256 "$REVIEWED_SHA256"
slide_study practice --producer codex.cli < "$room/proposal.json"
slide_study review
slide_study restore
```
