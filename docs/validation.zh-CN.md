# 织翎验证入口

[设计与维护方针](decisions.zh-CN.md) · [协议检查器](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) · [逐批历史摘录](validation-history.zh-CN.md) · [框架接入](framework.zh-CN.md)

改框架先跑 `tools/check.sh current`。改动会影响记录解释、示例输出或仿真绑定时，再运行对应组。查某次实验的效果，按[记录索引](#记录索引)找原版、输入和判据。

## 从干净检出开始

[任务进度与求助](validation/rehearsal/deliberation.md)比较局部程序、强制求助和可选求助。`current` 核对时间边界和逐场配对，物理外场由 Python 示例单独运行。

[工况假说与推演起点](validation/rehearsal/hypothesis.md)用 399 行结果复核三版各自的成功、共同保留和三档步长。`current` 运行表格复核和独立投影，不启动物理外场。

[自动改写内部模型](validation/rehearsal/model-revision.md)复核原 7 场和 30 条留出。常规回归检查历史窗口和 111 行逐场表。另有外场归档时可重建 56 个查询窗口。

[外部仿真与内部推演](validation/rehearsal/sensor-view.md)区分传感器读数、模型估计和事后评分。常规回归只检查接收器，双引擎试验按文内链接另行运行。

[共享经验后何时再试](validation/tray/README.md)用两个地图批次分别核对同输入重复计算、选择新视角、重查费用及各自失去的机会。当前回归含协议对读和两批汇总，完整逐案摘要可另查。

[沿用原设备的主动观察](validation/docking/probe.md)单列旧档重读、原接口改动作、同帧额外参照、延后验收和定向压力组。列出能逐条复核的成败相反记录。

[自主设计的停靠取证方案](validation/docking/station.md)给出额外读头的成本、误差穷举、异常对照和仍无法判定的九对场景。

[停靠挑战与交叉复核](validation/docking/README.md)单独记录开发、定向挑战和留出。当前回归核对统计与边界，整批复现另按该页执行。

在框架根目录运行。只检查[最小核心](installation.zh-CN.md)用 `tools/check.sh core`，仅需 Rust 和 Cargo。完整检查还需要 Python 3.10+。锁定的组件依赖中，`sha2` 0.11.3 要求 Rust 1.88+。本次没有测最低可用版本。本机已有项目工具链时可先执行 `. ./build/rust/env`。

```sh
git submodule update --init --recursive
git submodule status -- protocol
tools/check.sh docs
cargo fetch --manifest-path crates/Cargo.toml --locked
cargo fetch --manifest-path examples/Cargo.toml --locked
cargo fetch --manifest-path examples/hotplug/Cargo.toml --locked
tools/check.sh components
tools/check.sh current
```

| 入口 | 检查什么 | 需要什么 |
| --- | --- | --- |
| `tools/check.sh docs` | 目录、文档路径、协议派生文件、智能体入口、只读接口与导出结果。用[完整检查](reference.md#验证或更新资料)校验每份 HTTP 响应的结构 | Python 3.10+、锁定的协议。完整检查另装开发验证器，无需 Rust、网络服务或设备 |
| `tools/check.sh core` | 核心离线构建、默认存储与 `alloc` 两组测试 | 根清单、锁、源码和测试。无需协议、Python、组件及示例 |
| [`tools/check.sh proofs`](verification.md) | 四组 Rust 有界验证与可达性检查，单独运行。协议证明另用 `python3 -B protocol/formal/mutations.py` | Rust 检查用 Python 和 Kani 0.69.0。协议检查用 Python 和 Lean 4.24.0。均不影响最小安装 |
| [`tools/check.sh components`](../tools/checks/components.py) | 包与示例命名、工作区边界、裁剪后核心、下游应用、组件依赖和示例按需安装 | Rust、Python、组件与示例的本机 Cargo 缓存。全程离线 |
| [`tools/check.sh current`](../tools/check.sh) 或 `tools/check.sh` | Rust 工作区、示例、协议与文档检查 | 已检出协议、Python 标准库、Cargo 依赖。无需实验记录或其他语言实现 |
| [Python 仓](https://github.com/genglyu/weftlark-python) · `tools/check.sh current` | 安装包源码、独立读端和协议对读 | Python 3.10+、协议子模块、临时 Unix 套接字 |
| Python 仓 · `tools/check.sh integration` | Rust 与 Python 联合复核，含热插拔和原始证据比对 | [递归检出](repositories.md#cross-language-checks)及对应的 Rust 工具链 |
| Python 仓 · `tools/check.sh records` | 用当前实现复核选定原件和预期输出 | 与各自归档分开，检查程序退出状态与源码摘要 |
| Python 仓 · `WEFTLARK_SIM_PYTHON=/path/to/python tools/check.sh sim` | 原生绑定、监督、发现、外设接入、交接与推演 | 带 MuJoCo 的 Python、[绑定的独立构建依赖](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)和示例输入 |
| [C++ 仓](https://github.com/genglyu/weftlark-cpp) · CTest | 核心、可选示例与协议对读。另有 Python 仓 `tools/check.sh cpp` | CMake、C++20。选择回放后需要 nlohmann_json，协议测试另需 Python |
| [`tools/check_freestanding.sh`](../tools/check_freestanding.sh) | Rust 核心在无系统库和全局分配器时的链接与模拟写入 | WebAssembly 和 Cortex-M4 目标、Node.js、[指令仿真依赖](../tools/check_thumb.py) |

`current`、`records` 和 `sim` 使用检出的协议。核心、组件、示例和独立下游各用自己的锁。仿真绑定另按[仿真接入](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)准备依赖。记录缺失应标记未复核，不用当前输出代替原件。

## 分仓后的检查范围

[仓库、版本和迁移路径](repositories.md)列出各自的运行目录。分仓基线取自 `6bbb2d8`。首次复核使用协议 `bf5f125`，通过同一份基础版 73 案、644 事件和 Scope 1 的 12 案、168 事件。三种读端另在同一组 21,514 个扰动事件中各拒绝 11,789 次，模拟写入 632 次。各统计保留各自的分母。Rust 的三个归档读端在读取第一条输入之前核对 Python 仓提供的原始程序，缺件或内容变化会拒绝。此次没有重跑物理仿真或实机。

以下各批按当时版本解读。`docs/validation/` 中的旧命令在[分仓前快照](https://github.com/genglyu/weftlark-rust/tree/6bbb2d82e223c7742966d1deb2807e26155b1de7)或该批标明的更早提交中执行。当前实验脚本和选定数据见 [Python 仓](https://github.com/genglyu/weftlark-python/tree/main/docs/validation)。

## 2027-01-01 组件生命周期与同名替换

[四条协议轨迹、两个运行时的对照与复跑](validation/components/README.md)覆盖组件撤销、清理失败和换代时的调用。织翎核心、枝境、组件宿主分别在空缓存独立下游构建。跨层测试保留未退出的双手占用。第三方探针各自锁定，常规检查无需下载它们。仅内存服务，未测试设备。

## 2027-01-01 最小安装与独立示例

从框架 `4f03dab`、协议 `b47eb27` 出发，Linux x86-64，Rust 与 Cargo 1.101.0，Python 3.14.4。以下为本机构建与离线复核。[安装命令和取舍](installation.zh-CN.md) · [示例清单](../examples/README.md)

| 复核边界 | 结果 |
| --- | --- |
| 根目录首次构建 | 旧版热缓存构建得到 19 个命令，空缓存指定核心仍缺少 `serde_json`，删除示例后找不到过桥清单。新根工作区只有控制库。空缓存中仅保留根清单、锁和源码，默认与 `alloc` 均通过。核心与枝境的独立下游均无需注册表 |
| 裁剪与安装 | 核心源码包有 25 个 Rust 源文件及 4 项 Cargo 元数据。已有依赖缓存时，五个组件可以在无示例、无协议的源码副本构建。未开启 `core` 时拒绝安装 `skills`。依次选择回放、锁检查与示例，每次只增加一个程序 |
| 按组构建 | `core / view / grove / wire` 分别构建 3、1、3、13 个示例。界面依赖树没有 Wire、`sha2` 或枝境。过桥应用同前缀切换两种版本后再切回，18 行批量结果一致。原生与 WebAssembly 的 881 条回复逐字节相同 |
| 控制和回放 | `current` 的默认核心、带 `alloc` 核心、组件、指定示例分别通过 130、132、246、14 项，前两组有重叠。协议和项目两组 Python 单测通过 123、120 项。`records` 通过。无导入 WebAssembly 和 Cortex-M4 指令模拟各通过 12 项 |
| C++ 对照 | 新构建目录默认只建运行库。显式启用后 `native` 与 `skills` 通过。标准安装两组均为相同的 7 份 SDK 文件。单装示例仅得到 `weftlark-demo`，其输出与 Rust 的 `skills` 一致 |

本机集成检查需要临时 Unix 套接字，受限环境首轮拒绝绑定，允许本地套接字后完成。隔离安装检查的临时产物已改用构建目录，避免占满系统临时区。构建结论不包含 Cordis 运行时、全量物理仿真、真机或硬实时时限。

## 2027-01-01 整理复核

基线为框架 `3ba31f9` 和协议 `b1400d1`。下表使用本次整理的框架和协议 [`4d52eff`](https://github.com/genglyu/weftlark-protocol/commit/4d52eff04b288649ca9991d6efd42a382a7a402e)。Linux x86-64，Rust 1.101.0，Python 3.14.4。协议行为仍为 0.2。

| 范围 | 结果和可反驳的错误 |
| --- | --- |
| 当前实现 | 不带实验目录的独立副本通过。Rust 工作区 365 项、路径审查示例 3 项。无默认特性另跑 136 项，有重叠。基础协议 73 案 644 事件，Scope 1 为 12 案 168 事件。0.1 的 67 案未覆盖新增的维度用例 |
| Python | 当前组为协议 121、框架 120、原生对照 42 项。记录组另有 1 项程序静态审查及多组输出比对。仿真组 58 项。带仿真的总入口共 342 项 unittest，整理前的 313 项均有去向 |
| 检查器自身 | 4 种读端对读 17,435 条。旧检查器误收的 6 组变体均被拒绝，涵盖把次数 1 换成布尔值、重复字段、空行和拆行。记录生成程序即使输出正确字节后以 41 退出，整组也会失败 |
| C++ 对照 | 开启回放，CTest 13/13。包括 21,514 个扰动事件及 65,537 输入或输出的边界检查 |
| Rust 跨目标 | 无导入的 WebAssembly 在 Node.js 22.22.1 下以正反顺序跑完 12 项。Cortex-M4 指令仿真在 Unicorn 2.1.4 下通过 12/12。均为模拟写入，日志见本机 `build/maintenance.I6WahJI4/platform/` |
| MuJoCo 3.10.0 | 独立启动和总入口均通过。交接小测 16 场中成功 4、未知 11、失败 1。检查通过表示分类符合预期。没有重跑全部研究、Kit 或真机试验 |

本机日志保存在 `build/maintenance.I6WahJI4/r2-*.log`、`build/protocol-final.7g27uqjk/report.md`、`build/review-ctest.Qcy7eQes/second/`。这些文件不随仓库分发。计数按各自运行口径列出，不能相加当成独立场景数。

## 记录索引

按复核用途列出 45 个目录。某目录被脚本引用，只说明脚本使用其中的特定输入或检查程序。整批研究的成功率、算力、时延仍按原条件解读。同名功能的现行回归可独立存在。

| 用途 | 记录 |
| --- | --- |
| 按主题复核 · 表征与概念推演 | [枝境、分道盲测和隐藏变化](validation/grove/README.md) · [雾谷接力、操作界面与三维资产](validation/grove/interaction.md) · [复用物理仿真的时间与求助参数](validation/grove/rail.md) |
| 记录复核 | [工作区交付](validation/harness/README.md) · [滑台辨识](validation/identification/README.md) · [推演方法](validation/methods/README.md) · [外设接线](validation/peripherals/README.md) · [程序审核](validation/programs/README.md) · [补救证据](validation/recovery-evidence/README.md) · [组合规则](validation/routines/README.md) · [原任务补救](validation/task-recovery/README.md) |
| 仿真或示例会另取材料 | [注意力](validation/attention/README.md) · [工具制作](validation/authoring/README.md) · [光学接球](validation/catch/README.md) · [Codex](validation/codex/README.md) · [热插拔](validation/hotplug/README.md) · [车队停车](validation/team-braking/README.md) · [视觉反馈](validation/visual/README.md) |
| 按主题复核 · 接入与执行 | [维度](validation/dimensions/README.md) · [按需观测](validation/sampling/README.md) · [首次使用](validation/usage/README.md) · [交接](validation/transition/README.md) · [推演](validation/rehearsal/README.md) · [反应时间](validation/reaction/README.md) · [通信](validation/transport/README.md) · [RoboHarness](validation/roboharness/README.md) |
| 按主题复核 · 协作 | [同伴观测](validation/peer/README.md) · [异步互助](validation/assistance/README.md) · [多端询问](validation/inquiry/README.md) · [恢复视线](validation/visibility/README.md) · [任务组合](validation/swarm/README.md) · [集合学习](validation/collective/README.md) |
| 按主题复核 · 学习与适用范围 | [辨识修订](validation/revision/README.md) · [局部失效](validation/recovery-slide/README.md) · [夹爪分支](validation/wrist-branches/README.md) · [自身模型](validation/self-model/README.md) · [求助后复测](validation/achievement/README.md) · [选择偏好](validation/preference/README.md) |
| 按主题复核 · 补救 | [发现局限](validation/recovery-discovery/README.md) · [成对反例](validation/recovery-pairs/README.md) · [重写办法](validation/recovery-revision/README.md) · [退出与预算](validation/recovery-exit/README.md) |
| 0.1 历史基线 | [编译迭代](validation/iteration/README.md) · [跨语言探针](validation/languages/README.md) · [滑台推送](validation/rail/README.md) · [推送恢复](validation/recovery/README.md) · [迁移与实时测试](validation/rust/README.md) |

另存[早期原生循环逐轮统计](https://github.com/genglyu/weftlark-python/blob/main/docs/validation/2026-12-29-native.csv)。更新程序前先查清依赖它的原始输入、摘要锁和复核者。研究副本即使内容一致，也可能承担不同代次的溯源职责。

## 怎样复核旧记录

推送和恢复两批由 `f6fc3ce`、`1687aab` 配合协议 `f7673b9` 生成。以下用兼容两批的 0.1 框架 `57718b9` 与其锁定的协议 `6140a07`，在独立临时目录读原件。需要两仓历史和本机原始批次。没有这些轨迹时只能读仓内汇总。

```sh
root=$PWD
old=$(mktemp -d)
git archive --output="$old/framework.tar" 57718b98b36eb80f1b2e6ccc4cf9f3bf1f5f5f97
tar -xf "$old/framework.tar" -C "$old"
mkdir -p "$old/protocol"
git -C protocol archive --output="$old/protocol.tar" 6140a074e54a2014930e39179eb33b172296ec41
tar -xf "$old/protocol.tar" -C "$old/protocol"
(cd "$old" &&
  python3 -B -S -E -m examples.check_rail "$root/build/rail-verification/a683ce89a2584aac80a6" &&
  python3 -B -S -E -m examples.check_rail "$root/build/rail-recovery/993c99a5a0f24170ae43")
```

本机回读 1,852 场（含 4 场筛选），共 1,113,641 个事件、207,227 次模拟写入。复查前后 1,862 份文件摘要一致，见本机 `build/rail-archive-review.KtTadJ8l/report.md`。当前 0.2 读端对两批首场配置都返回 `unsupported_version`。只改版本号仍缺独立的 `inputs`，返回 `invalid_event`。旧档不能据此转成当前验收。

0.1 的 [C++ 跨平台探针原件](https://github.com/genglyu/weftlark-rust/tree/e346278b8cde18d323d13d0b599fc2761ffc0b4d/docs/validation/languages/targets)只声明执行轴。已从当前树撤下该组 5 份文件，原内容和权限完整保存在 `e346278`。恢复说明见[原平台记录](validation/languages/README.md)。C++ 对照实现继续维护。
