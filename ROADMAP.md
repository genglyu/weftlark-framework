# 织翎官方框架开发路线图

[总体路线](https://github.com/genglyu/weftlark/blob/main/ROADMAP.md) · [快速接入](docs/quickstart.md) · [安装与裁剪](docs/installation.zh-CN.md) · [协议路线图](https://github.com/genglyu/weftlark-protocol/blob/main/ROADMAP.md) · [验证入口](docs/validation.zh-CN.md) · [参与开发](CONTRIBUTING.md)

The framework implements the language-independent protocol. The priorities below are a development plan. Each milestone has an observable acceptance test. An application can adopt the core without installing a simulator, presentation layer or coding agent.

## 已有基础

- **核心**　Rust `no_std` 库支持有界委托、求助、撤销、最终写入和验收。默认构建无第三方依赖。分配器、工具、示例和仿真绑定按需选择。
- **扩展**　[组件宿主](docs/components.zh-CN.md)管理服务调用和退场。[外部应用](examples/hotplug/README.md)展示同名成员换代。软件清理与设备退出分别记录。
- **研究工具**　[枝境](docs/grove.zh-CN.md)比较策略，[物理引擎](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md)检验物理过程。[交互界面](docs/interaction.zh-CN.md)可选。当前结果按对应实验的初态、证据与时限解释。
- **互操作**　[协议](https://github.com/genglyu/weftlark-protocol/blob/main/README.md)独立维护，框架固定其提交。Rust 与独立 Python 实现可对读基础轨迹，保留的 C++ 实现供对照。
- **形式化验证**　[数学语义](https://github.com/genglyu/weftlark-protocol/blob/898ea59701850098437a194ad999782d19ea10eb/FORMAL.md)覆盖单资源控制权与验收的部分性质。[Rust 有界验证](docs/verification.md)直接检查公开 API，保留实现与模型之间尚未证明的假设。

## 语言支持路线

**Rust 是当前主实现。** [C++ 与 Python 已独立分仓](docs/repositories.md)。后续分别评估扩展支持和 Lisp 接入。每条路线独立声明覆盖的协议、工具链、平台与限制。各语言可以独立推进，共用协议轨迹和验收口径，尚无排期。新语言不增加 Rust 最小安装的依赖。

| 语言 | 当前状态 | 下一步与验收 |
| --- | --- | --- |
| Rust | `no_std` 核心、可选组件和回放工具 | 持续验证空缓存构建、无分配器和 `alloc` 两条路径。以独立下游工程复核公开 API、设备换代、撤销和退出 |
| C++ | [保留的对照实现](https://github.com/genglyu/weftlark-cpp/blob/main/docs/cpp.zh-CN.md)，支持离线基础版与 Scope 对读 | 已支持安装后由外部 CMake 工程链接。后续验证跨编译、异常边界、对象寿命和厂商驱动集成 |
| Python | [Python 原型](https://github.com/genglyu/weftlark-python/blob/main/docs/control.md)和[仿真绑定](bindings/python/Cargo.toml)各自构建。[独立对读示例](https://github.com/genglyu/weftlark-python/blob/main/examples/python_peer.py)随源码提供，读取子模块中的 `base/wire.json`，不在 Python 安装包内 | 基础包可独立安装。继续明确纯 Python 与可选原生加速的覆盖范围。在空环境导入、检查类型和错误、比较回放，验证取消与资源释放。保持独立读端用于对照 |
| Lisp | 研究选项，尚无官方实现，方言未定 | 先比较目标运行时的包管理、数值、字符串和外部调用。首个原型从离线 JSON Lines 读取器和规则组合开始，核对大小写、时间精度、缺证和撤销，再决定是否需要原生绑定 |

### 何时标记为支持

1. **可复现的独立客户端。** 给出干净环境安装、最小调用、清理和移除方法。写明是独立实现、语言绑定还是外部进程适配器。用[同一套名称](docs/naming.md)跨语言往返，不丢 token、单位、整数精度或未知值。
2. **按版本声明范围。** 提交支持矩阵和持续集成入口。基础轨迹至少包含成功、求助后撤销、角色拒绝和回执后未知。可选约定逐项列版本和未覆盖条件。共用同一个底层库的两个绑定只能检验转换与调用边界，独立性另用不同实现复核。
3. **部署前另行评估。** 进程、线程、内存、异常、取消、垃圾回收和实时边界按目标平台测量。只有明确获得授权的执行端才能写入。离线对读通过不授予硬件权限。

Multi-language support is planned per language and per protocol profile. Rust remains the primary framework. The C++ comparison, Python prototype and simulation bindings have limited scope. Lisp is exploratory. No release date or dialect has been selected.

## 第一阶段 · 让独立项目容易接入

| 方向 | 交付与验收 |
| --- | --- |
| 最小安装 | 从空缓存构建根库，再分别安装一个工具和一个示例。比较依赖树、包内许可和实际二进制，检查默认构建未引入 UI、仿真或网络服务 |
| 独立驱动示例 | 给同一应用接两种观测接口，分别演示接入、拒绝和换代。更换传输后对读候选、写入及结果，保留采样时间、误差和原始来源 |
| 发布与版本锁 | 对每组推荐组合记录框架、协议、工具链、平台及检查命令。从干净检出重现一次放行、一次撤销、一次效果未知 |
| 模型与实现的对应 | 从运行审计中还原每一步的模型变化。先覆盖同刻到期和拒绝、撤销换代与退出后验收，再处理不确定下发及跨资源组合 |
| 开发体验 | 从一份最小失败轨迹定位第一次偏差，说明是解析、状态机、最终提交还是独立验收。输出能在另一实现中重放 |

## 第二阶段 · 把热插拔、机群协作与故障恢复连起来

1. 用可配置的依赖图覆盖共享时钟、设备移除、同名替换和清理失败。分别记录故障发生、检测、目录变化、最后还能阻断写入的时刻。比较受影响与无关资源。
2. 将询问、开始、实际占用与退出分端记账。反复交错两侧的同意、断连和迟到回复，统计误放行、无谓阻塞、最长等待及每个成员的漏单数。
3. 在同一任务中保留未受损的分支。补救前检查当前物体位置、持续支撑和剩余验收时间。补救成功也要能追溯第一次失败和接管代次。

验收时看完整工单、各资源已写入的动作和仍未退出的责任。吞吐量或局部复归率只回答其中一部分。

## 第三阶段 · 让推演、学习与人工复核可以替换

| 模块 | 拟验证的问题 | 判据 |
| --- | --- | --- |
| 枝境与物理模型 | 哪些细节可以压缩 | 固定任务和预算，比较选择、结果、耗时及误放行。保存相同摘要却需要不同决策的反例 |
| 程序化学习与 Robo Harness | 编程智能体提交的改动能否独立验收 | 将生成、校验、采纳、执行分开。重放撤销、过期、本地参数失配和旧版退步，未获采纳的程序不能取得写入权 |
| 跨主体复用 | 共享收益来自策略、标定还是重新分配 | 在相同练习预算下冻结角色与候选集合，报告逐案挽回和退步、成功率、求助与推理开销 |
| 界面与人工介入 | 查看、提出建议、接管会不会混淆 | 以同一批事件比较无界面运行与只读面板。拒绝旧画面上的操作，验明实际接管后再更新显示 |

## 长期验证边界

持续测量目标平台的端到端延迟、抖动、截止失约、内存与故障降级。按平台分别发布测试方法、原始分母和未覆盖条件。虚拟时钟、仿真通过和本机基准都不能替代现场验证。涉及互操作语义的变更先在协议仓提出正反案例，再更新框架及锁定提交。各阶段以证据为准，尚未承诺发布日期。
