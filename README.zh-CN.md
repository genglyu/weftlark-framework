# 织翎 · Weftlark

[快速接入](docs/framework.zh-CN.md) · [命令行演练](docs/quickstart.md) · [开发路线图](ROADMAP.md) · [参与开发](CONTRIBUTING.md) · [MIT 许可](LICENSE) · [第三方材料](THIRD_PARTY.md)

[文档索引](docs/README.md) · [扩展命名](docs/naming.md) · [目录与开发规范](CONTRIBUTING.md#文件结构与依赖方向) · [语言路线](ROADMAP.md#语言支持路线) · [English](README.md) · [织翎协议](https://github.com/genglyu/weftlark-protocol) · [参考文献](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md) · [体系设计](docs/architecture.zh-CN.md) · [验证记录](docs/validation.zh-CN.md)

**织翎首先是语言无关的协议。本仓提供官方推荐的 Rust 实现。** 机器人把有范围和期限的任务交给局部技能，遇到异常时请求帮助。只有最终写入方可以提交普通动作。设备回执、物理效果和独立验收分别记录。

| 目的 | 推荐入口 |
| --- | --- |
| 理解一次动作 | [信息流与控制权](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md) · [有回执为什么还不能验收](docs/reference.md) |
| 开发自己的控制系统 | [最小构建](#运行推荐框架) · [运行中更换设备](examples/hotplug/README.md) · [输入与执行维度](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md) |
| 让智能体查协议 | [AGENTS.md](AGENTS.md) · [llms.txt](llms.txt) · [离线查询和导出](docs/reference.md) · [只读 OpenAPI](docs/openapi.json) |
| 核对具体保证 | [协议数学表达与证明](https://github.com/genglyu/weftlark-protocol/blob/7c6974bf0d8d9cf3ed77f7ecc0dfe76d19ebbfb5/FORMAL.md) · [Rust 验证与适用范围](docs/verification.md#怎样复核一次控制权交接) |

取回协议后，试运行 `python3 -B protocol/reference.py --case C4-01`。最后一条答复的 `code` 指出了验收还缺哪份证据。查询只读案例，无需设备。

复现时请使用[框架锁定的协议提交](protocol)。克隆后用 `git submodule update --init --recursive` 取回，在 `protocol/` 中查阅对应文件。网页中指向协议主分支的通用链接可能展示更新版本。

维护时先看[现行方针与待验设想](docs/decisions.zh-CN.md)。日常回归用 `tools/check.sh current`，见[验证分组与记录索引](docs/validation.zh-CN.md)。[历次实验](docs/validation-history.zh-CN.md)按各自版本和条件解释。

[可选组件宿主](docs/components.zh-CN.md)按 [Component 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/component-v1.md) 管理依赖和清理。可运行[腕部相机替换](examples/rust/component/wrist.rs)，观察原调用怎样失效、清理失败时谁在等待、同名新相机如何接入。

[织翎·枝境](docs/grove.zh-CN.md)用离散事件推演策略方针。全量物理仿真交给 [MuJoCo、Omniverse Kit 中的 PhysX 等引擎](docs/engines.zh-CN.md)。可用八只织鸟比较不同归巢安排，或复核[智能体自行简化分道模型的盲测](docs/validation/grove/README.md)。见协议 [Abstraction 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md)。

[雾谷接力](examples/crossing/README.md)可以无界面批量运行，也可以打开低多边形三维场景，亲自决定先探路还是携桥出发。[可选操作界面](docs/interaction.zh-CN.md)独立于推演器，可为其他程序装配只读面板和操作建议。

<details>
<summary>展开研究示例、接入方法和原始结果</summary>

- 从[信息流与控制权](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md)看谁能提议、撤销、写入和验收。第三方可以单独实现[协议](https://github.com/genglyu/weftlark-protocol/blob/main/README.md)，选用自己的语言、通信和调度框架。
- 按[第三方扩展指南](https://github.com/genglyu/weftlark-protocol/blob/main/guides/extensions.md)发布端口。用[独立应用](examples/hotplug/README.md)在运行时增加、移除或更换成员，无须修改框架。参见[交接回放与车队反例](docs/validation/hotplug/README.md)。
- [用代码演进技能](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md)让人或编程智能体交付可复测程序。见[研究资料](https://github.com/genglyu/weftlark-protocol/blob/main/research/program-sources.md)及[两版 365 字节转笔策略的离线复核](docs/validation/programs/README.md)。
- [用简单规则组合基本动作](docs/routines.zh-CN.md)演示智能体如何从失败记录修改策略，局部如何核对执行和结果。可直接运行 [Rust 夹持与抬升样例](examples/rust/wire/routine_pick.rs)，对照[56 组扰动](docs/validation/routines/feedback/README.md)。
- [推演方法也可以演进](docs/methods.zh-CN.md)。同一个选择器能按误差与预算判断滑台几何余量和计算任务时限。见[推演方法对照](docs/validation/methods/README.md)。

[外设发现与能力组合](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md)把驱动契约、实证范围、基础操作和已选记忆匹配到应用需要的端口。[框架接入](docs/framework.zh-CN.md#先选设备和能力再锁定运行)说明怎样装配、重新核验和在失联时阻断旧路径。

[加装外设的接球试验](docs/validation/peripherals/README.md)让同一份应用分别使用原生开关、经两次转换的三路测距和独立验收仪。两批 MuJoCo 对照中，每批 336 次换装与原应用的动作、求助、轨迹和验收一致。拔除已选设备后旧路径失效。可用[目录](docs/validation/peripherals/catalog.json)和[期望回复](docs/validation/peripherals/answer.json)独立复核接线。

**协议 0.2 的[感知与执行维度](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md)分别声明。** 一条信号可以触发双手，许多传感器也可以控制一个关节。轴数、通道数和名称长度由能力表给出。部署前核对本机资源和时限。见[跨规模试验](docs/validation/dimensions/README.md)。

[脑内推演实验](docs/validation/rehearsal/README.md)直接复用 MuJoCo 和 Omniverse Kit 中的 PhysX。任务前选解法，执行中按偏差重估和求助，练习后由局部技能保留经验。

[按需观测](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md)区分局部采样和高层求助，见[灵巧手历史复核](docs/validation/sampling/README.md)。观测及时到达时，还要检查有没有时间让动作生效。[接球实例](docs/validation/catch/README.md)把看哪里、看几次、何时闭合存成同一份局部记忆。另用独立传感器判定结果。

[取证与判别](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/discrimination.md)讨论哪一项额外读数能改变当前判断。[配对盲测](docs/validation/recovery-pairs/README.md)让编码智能体在初始观测相同、执行结果不同的场景中自行设计补救方法。

[机器人工作区](docs/harness.zh-CN.md)推荐以 Codex 等成熟 coding harness 承担工具制作和技能发现。用同一份分析工具为不同机体生成解法，局部练习、独立复测和重新装载各有记录。见 [591 场仿真及复现入口](docs/validation/authoring/README.md)。

[Codex 实际接入](docs/validation/codex/README.md)让模型在物理仿真继续运行时看图给建议，也让它根据三次阶跃响应生成可反复使用的工具。局部技能根据异常[重新练习和选择版本](docs/validation/codex/local.zh-CN.md)，Rust 核心保留提交检查。可用[离线脚本](tools/check_codex.sh)复核原结果，无需账号。

[Codex 设计的中断与复练判断](docs/validation/codex/guard/README.md)与手写规则在相同的旧技能上比较。分别统计提前报警、误中断、实际恢复、后续任务和练习开销。[复核程序](tools/check_guard.sh)可离线执行。

[双关节臂的视觉反馈](docs/validation/visual/README.md)比较模型直接给控制量、运行中编写工具和局部程序独立执行。先用一次试动分辨关节方向，再看目标是否到达。交互时仿真停表，控制时限需另测。

[动作预测与注意力中断](docs/validation/attention/README.md)让物理仿真在求助时继续推进。反装关节与短时外力能产生完全相同的首步图像。局部技能从复核过的经验估计纠正办法的适用范围，并在获准时用小幅试动检验解释。

[Robo Harness 的安全围栏](docs/harness-safety.zh-CN.md)对照公开项目与织翎的验证职责。[Rust 路径审查](examples/rust/wire/plan_review.rs)解释一条路径为何被否决。[接球试验](docs/validation/reaction/README.md)比较更快得到决策、提前出手与减少观测。

[组件选择](docs/architecture.zh-CN.md#优先复用已有组件) · [ROS 2 通信替换验证](docs/validation/transport/README.md) · [RoboHarness 接入实测](docs/validation/roboharness/README.md)

</details>

## 两个仓库，各自发版

[协议仓](https://github.com/genglyu/weftlark-protocol)规定对外行为，提供案例和[检查器](https://github.com/genglyu/weftlark-protocol/blob/main/conformance.py)。第三方可以独立实现。当前 0.2 是离线互操作草案，部署还需匹配技能、控制模式、轴序、单位、时钟和证据条件。[框架仓](https://github.com/genglyu/weftlark-framework)通过 `protocol/` 子模块锁定协议提交。通过 HTTPS 克隆后可匿名取得两个仓库。

<details>
<summary>按职责查找包、接口和案例</summary>

| 入口 | 职责 |
| --- | --- |
| [Rust 控制核心](src/lib.rs) | `weftlark` 是 `no_std` 库，可按设备预分配或启用 `alloc` 动态装载，无第三方依赖，禁止不安全代码。包含授权、技能、注意力、最终写入、审计、证据和可选[来源检查](src/scope.rs) |
| [Rust 回放程序](crates/replay/src/main.rs) | `weftlark-replay` 使用标准库和 serde 处理 JSON Lines，仅写入模拟设备。`--scope RUN` 绑定指定仿真运行 |
| [能力接入 Capability 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md) | [枚举和激活](crates/wire/src/capability/catalog.rs)、[组合求解](crates/wire/src/capability.rs)与[运行保护](src/capability.rs)分开。提供[七份接口示例](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1-optical-ports.json)及[独立 Python 复核](weftlark/capability.py) |
| [能力版本 Capability Set 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-set-v1.md) | [Rust 清单复核和匹配](crates/wire/src/capability/set.rs)区分本机各版承诺和异构来源。可将[本机历史](weftlark/capability_set.py)和允许披露的代码导出到 Git |
| [构型切换与分支演进](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/branches.md) | 用[腕部相机示例](src/visibility/body.rs)区分可共享的投影方法、本机参数和动态遮挡。用[练习分支筛选](crates/wire/src/collective/branches.rs)按任务保留多种取舍 |
| [按任务达标与保留互补方案](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/coverage.md) | [Rust 选择器](src/coverage.rs)只读事前条件。用[配对复核](docs/validation/self-model/README.md#只保留总分更高的程序会怎样)区分统一选法与事后逐案择优 |
| [求助后的能力进步](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/achievement.md) | [Rust 复核器](src/achievement.rs)分开首次通过、恢复与退步。[三个工位的对照](docs/validation/achievement/README.md)检验代做、讲解和选择帮手的效果 |
| [成员变化 Membership 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/membership-v1.md) | [扩展宿主](crates/wire/src/membership/host.rs)接受自定义句柄。原任务只依赖已绑定的成员，离开后保留未清占用 |
| [启动与监督 Use 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v1.md) | [本地检查](src/usage.rs)区分允许启动、实际写入及后续监督。另有[联合触发与退出](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/joint.md)的[工位示例](examples/station.py) |
| [连续证据与保护 Use 2](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) | [Rust 宿主接入](docs/use2.zh-CN.md)逐项核对已选端口、监视证据和检查到写入之间的保护。[离线复核](docs/validation/usage/README.md)记录拒绝、未知和实际写入的关系 |
| [帮对方重新看见](https://github.com/genglyu/weftlark-protocol/blob/main/examples/cooperation/visibility.md) | [主动互助接入](docs/visibility.zh-CN.md)区分建议、领单、停稳、退出和原机复采。[合成归档](docs/validation/visibility/README.md)复核删点副本的用途与连续条件起点 |
| [版本锁 Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) | [离线装载检查](crates/wire/src/lock.rs)和[运行入口](src/binding.rs)分开。可用 [Python 归档](weftlark/lock.py)保留旧行为、独立核对安装内容和准备回滚 |
| [连续控制与技能切换 Transition 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) | [Rust 写入端](src/transition/guard.rs)在同一委托内维持局部反馈，等待建议、预留恢复时间并确认接手。见[双引擎对照和三个项目的反例](docs/validation/transition/README.md) |
| [脑内推演 Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) | [Rust 接收器](crates/wire/src/forecast.rs)与[Python 编排](weftlark/forecast.py)核对分支、当前请求与时限。预测只能供选择和复核 |
| [工作区交付 Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) | [工作区与归档](weftlark/authoring.py)按需共享工具、知识和方案。[Rust 检查器](crates/wire/src/authoring.rs)只确认交付，不改变默认行为 |
| [学习记录 Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md) | [版本选择和回退](weftlark/learning.py)将练习、独立复测和装载分开，可把选择历史导出到 Git |
| [集合学习 Collective 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md) | [跨机体试验](docs/validation/collective/README.md)展示独立分支、镜像、目标标定、冲突裁决与群体复测 |
| [本机辨识 Identification 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/identification-v1.md) | [接收端](crates/wire/src/identification.rs)先冻结整组参数，再复核独立观测。[滑台盲测](docs/validation/identification/README.md)检验智能体自己提出的辨识程序与覆盖盲区 |
| [原任务补救 Recovery 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/recovery-v1.md) | [保持原目标与剩余预算](docs/task-recovery.zh-CN.md)，从当前现场决定能否再尝试。[搬运盲测](docs/validation/task-recovery/README.md)检验高层编写的补救流程。[证据对照](docs/validation/recovery-evidence/README.md)比较采样时机。[后续盲测](docs/validation/recovery-discovery/README.md)复核分段、求助和旧任务退步 |
| [集群共享](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/sharing.md) | [Rust 目录](docs/framework.zh-CN.md#机群怎样找到能复用的经验)按需查找可迁移的技能和知识，识别转发、版本分歧和合并需要 |
| [个体、作业组与机群](docs/mission.zh-CN.md) | [任务组合与邻域互助](docs/validation/swarm/README.md)分别检验成员效果、共同任务、交接位占用和求助范围 |
| [工业 AGV](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md) | [固定行为树与审批检查](weftlark/industrial.py)保留核准的执行顺序，任何迭代能力使用前需独立人工审核 |
| [C++ 对照](docs/cpp.zh-CN.md) | 原有 CMake、头文件、示例、FTLC 和 clang-repl 接入保留 |
| [独立 Python 实现](examples/python_peer.py) | 用协议字段和标准库复核结果。研究原型、推演和仿真编排仍可用 Python |

</details>

## 运行推荐框架

最小安装只需要稳定版 Rust 和 Cargo。根目录只构建 `no_std` 控制库。无需预热注册表、初始化协议子模块或安装 Python。已有工作树直接从构建命令开始。

```sh
git clone https://github.com/genglyu/weftlark-framework.git
cd weftlark-framework
cargo build --offline --locked --release
```

应用可用[路径依赖](docs/framework.zh-CN.md#在其他工程里使用)直接选库。[可选组件与安装说明](docs/installation.zh-CN.md)列出枝境、界面、协议工具和[独立示例](examples/README.md)。例如，只想安装一个双资源示例时，运行下面两行。

```sh
cargo install --locked --path examples --features core --example skills --root "$PWD/build/demo"
build/demo/bin/skills
```

[双资源示例](examples/rust/core/skills.rs)中手部和底盘同时求助，只有一个注意力名额。手部截止更早，先得到建议。两个技能各自用新观测复核后恢复。资源都已交还，底盘合成验收成功，手部仍为未知。

## 快速修改和完整验证

完整回归需要检出锁定的协议子模块、Python 3.10+ 和组件依赖。组件锁定的依赖要求 Rust 至少 1.88。开发机可先按[验证入口](docs/validation.zh-CN.md)预取依赖。只检查核心用 `tools/check.sh core`。

```sh
git submodule update --init --recursive
cargo check --locked --workspace --all-targets --message-format=json
cargo doc --locked --no-deps
tools/check.sh current
python3 -B -m examples.bridge
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example benchmark
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example periodic
```

[检查脚本](tools/check.sh)的 `current` 组无需任何实验记录。`tools/check.sh records` 另核对选定的程序和输入输出。将 `WEFTLARK_SIM_PYTHON` 指向带 MuJoCo 的解释器后，可运行 `tools/check.sh sim`。不传参数时先跑前两组，设置该变量后再追加仿真。见[当前检查与旧版复核](docs/validation.zh-CN.md)。

`benchmark` 测量内存控制循环，`periodic` 额外统计唤醒、超期和被扣留的模拟写入。参见[迁移时的实时内核与跨目标验证](docs/validation/rust/README.md)。

## 原生仿真接入

[MuJoCo 和 Omniverse Kit](docs/engines.zh-CN.md)可在模拟器进程内调用 Rust，支持固定步长、显式绑定、异常求助、独立验收和暂停撤销。`tools/build_sim.sh` 构建可选模块，`tools/check_kit.sh` 在本地已有的 Isaac Sim 镜像内验证生命周期。

## 全仿真推送实验

[实验设计与复现](docs/simulation.zh-CN.md) · [原双引擎结果](docs/validation/rail/README.md) · [超出模型范围后的恢复](docs/validation/recovery/README.md)

[推送示例](examples/rail.py)默认用 Cargo 发布构建执行最终检查。MuJoCo 另建模型推演，局部技能根据自己的下发与编码器历史形成减速规则，独立工位测量负责验收。Python 对照实现复核每条回复。

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-replay
python3 -m pip install '.[simulation]'
python3 -B -m examples.rail
python3 -B -m examples.check_rail BATCH --native
```

将 `BATCH` 换成打印出的目录。`--native PATH` 可指定其他实现，离线检查可多次指定。默认仅运行 MuJoCo。追加 `--matrix full` 或 `--matrix recovery` 运行配对设计。已有许可和本机 Isaac Sim 6.3.0 Docker 镜像时可追加 `--engines both`。仿真时钟在计算期间暂停。

## C++ 对照构建

现有项目可以保留原构建和链接配置。[设备接入与交互试验](docs/cpp.zh-CN.md)及[多语言对照](docs/validation/languages/README.md)继续保留。

需要 CMake 3.21+ 和至少支持 C++20 的编译器。构建默认使用工具链和 CMake 共同识别的最高模式，依次尝试 C++26、23、20。C++26 支持仍在完善，可用 `-DCMAKE_CXX_STANDARD=23` 固定版本。公开头文件保持 C++20 兼容。新构建目录默认只构建运行库。下面显式启用示例与测试，后者需要协议子模块和 Python 3.10+。

```sh
cmake -S . -B build/local -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON -DWEFTLARK_BUILD_EXAMPLES=ON
cmake --build build/local --parallel
ctest --test-dir build/local --output-on-failure
build/local/weftlark-demo
```

### C++ 快速迭代和回放

推荐 AI Agent 用可选的 [FTLC](docs/validation/iteration/README.md) 快速编译能独立运行的 C++ 示例。将 `FTLC` 设为编译器路径，运行 `tools/ftlc.sh`。若已在 `PATH` 中提供 `ftlc`，可直接运行。脚本输出结构化编译诊断，只访问模拟设备。需要预编译厂商库或特定 C++26 特性时，直接使用目标平台的工具链。正式回归继续使用 CMake。

使用可选的 `clang-repl`，可修改 [局部技能](cpp/tools/follow.hpp) 后直接运行下一条轨迹。交互环境只使用内存中的模拟设备。独立启动默认使用 C++26，可设 `WEFTLARK_CXX_STANDARD=23` 或 `20`。CTest 会传入本次构建所选的模式。

```sh
tools/repl.sh < tools/skill.repl
tools/repl.sh < tools/revoke.repl
```

跨语言回放工具另需 `nlohmann_json` 3.11+ 的 CMake 配置。JSON 解析用于离线回放和仿真实验。若已安装 `clang-repl`，可额外打开 `-DWEFTLARK_TEST_REPL=ON`。

```sh
cmake -S . -B build/full -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_TESTING=ON -DWEFTLARK_BUILD_EXAMPLES=ON \
  -DWEFTLARK_BUILD_REPLAY=ON -DWEFTLARK_BUILD_BENCHMARK=ON
cmake --build build/full --parallel
ctest --test-dir build/full --output-on-failure
python3 -B protocol/conformance.py -- build/full/weftlark-replay
python3 -B protocol/conformance.py -- python3 -B examples/python_peer.py
python3 -B protocol/conformance.py --scope -- build/full/weftlark-replay --scope trial.1
python3 -B protocol/conformance.py --scope -- python3 -B examples/python_peer.py --scope trial.1
python3 -B -m examples.bridge build/full/weftlark-replay
build/full/weftlark-bench
```

## 保留的 Python 研究原型

```sh
python3 -B -m weftlark hand
python3 -B -m weftlark base --jsonl
python3 -B -m weftlark both --summary
python3 -B -m unittest tests.test_runtime tests.test_layers tests.test_experience
```

[运动参考和局部反馈](docs/control.md)研究单项技能如何根据可用观测生成候选。手部每 2 ms、底盘每 20 ms 计算一次。两者各有 9 次决策、6 份独立观测、7 个候选和 2 次拒绝。[桥接示例](examples/bridge.py)将候选默认送往 Rust 最终写入检查，保留拒绝和未知结果。`python3 -m pip install .` 安装 Python 包与 `weftlark` 命令。

## 研究边界

织翎的名字取自鸟衔枝筑巢和人用熟悉针法织出新花纹这两个画面。长期目标是从少量示范理解意图，通过练习减少指导，在条件变化时重新观察或求助。当前包括合成轨迹、接触仿真和有限的局部规则提取，尚无通用训练、真机验收、分布式互锁或端到端实时保证。平台须自行验证最终写入、物理退出和测量可信度。
