# 织翎怎样接入编码智能体

**建议先接 Pi RPC，保留 dsh ACP 入口，把 Cordis 用在工作区内部。** 织翎内置的是接收方的任务、证据和版本约束。Pi、dsh 和已有的 [Codex 对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/README.md)都能作为作者。固定技能不依赖其中任何一个进程在线。

[协议接入例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/adaptation.md) · [Rust 接收端](../crates/wire/src/harness.rs) · [合成调参](../examples/rust/wire/robo_harness.rs) · [本机握手与隔离实测](https://github.com/genglyu/weftlark/blob/main/reports/validation/harness/README.md)

模型交付后，见[机器人工作区与安全围栏的设计对照](harness-safety.zh-CN.md)。其中的[离线检查器](../examples/rust/wire/plan_review.rs)给出路径冲突位置和缺少的证据。[接球试验](https://github.com/genglyu/weftlark/blob/main/reports/validation/reaction/README.md)将计算变快、改变动作时刻和减少观测分开复核。

## 一台车发现另一台车的停车方法

1. 接收车从[共享目录](framework.zh-CN.md#机群怎样找到能复用的经验)取得可追溯的原件。来源负责声明练习过的条件、测量方法、已知失败、基线版本与可调边界。接收车另外检查自己的构型、标定、可用反馈、时限和当前环境。同一辆车换了轮胎也要重查。
2. 将目标要求与本机能力、当前条件与原技能覆盖分别比较。前一项要求本机能力覆盖所需范围，后一项要求原技能覆盖当前可能的工况。坐标、量纲、时钟或来源不明时先取证。局部可调的差异可以用固定拟合器，不强制唤醒大模型。
3. 推演显示偏差时，先检查输入假设和模型的适用范围。试用显示偏差时，再核对动作实际发生、传感器质量与观测时刻。可请求高层寻找解释、换视角、制作区分原因的工具或提出参数版本。推演失败不能替代实际失败，调参也不能消除设备故障。
4. 新版本先与旧版本在相同数据上比较，再接受未参与搜索的目标、载荷和机体检验。新工况进步而旧工况退步时，保留分支。只有部署时能独立识别工况，才有理由另测自动选择。无法区分时先观察或使用该任务已核准的退路。不得把仿真真值用作现场选择器。

### 三条时间不同的路径

| 路径 | 可以交付什么 | 等不及或发现偏差时 |
| --- | --- | --- |
| 本地技能和保护 | 已核准的反馈、预先允许的局部调整、否决与交还 | 每拍按本机证据判断。即使上层失联也依照平台的故障处置继续运行 |
| 当前任务的高层咨询 | 新观察意图、限时计划、一次性动作建议 | 预算足够才发出 `ask`。建议经重新取证、恢复检查和最终写入检查，失效的答复不能补发 |
| 异步代码制作 | 工具、推演程序、诊断、技能或拟合参数候选 | 在另一个工作区试验。独立复测、选择、装载和本次执行许可分开。事后验收也能发起工作 |

本机先用执行时钟从最迟有效干预时刻扣除重观测、复核、写入到生效及钟差的保守上界。没有可证明的剩余窗口就不能把保护寄托于这次答复。允许继续保持、转入哪条退路、能否在动作中途切换，由已验证的 [Transition](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) 与 [Use 2](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) 决定。智能体进程退出、授权撤销、写入已停止和机构已停稳需要各自的证据。

## 为什么先选 Pi，怎样保留 Cordis

| 比较项 | Pi | DeepSeek Harness（dsh） |
| --- | --- | --- |
| 推荐接法 | 独立工作进程，`--mode rpc`，标准流 JSONL，由宿主关联命令和事件 | 独立工作进程，`--profile acp`，标准流 JSON-RPC，按协商的 ACP 能力建会话 |
| 完成与取消 | `prompt` 成功可能仅代表受理。依照 `disposition` 区分无运行与已启动，后者等 `agent_settled`，不靠最后一个文本块或 `agent_end` 交付 | 区分 `initialize`、`session/new`、`session/prompt`、更新、`session/cancel` 和 `session/close`。会话恢复不恢复机器人委托 |
| 扩展 | TypeScript 扩展和自定义工具，Rust 宿主可只处理进程边界 | Cordis 通过服务、类型化事件及可清理的副作用组合插件，适合拼装观测、推演、计算与评估工具 |
| 主要约束 | 需要另设进程隔离，锁定发行版本、扩展、模型和工具清单 | 官方仍标记开发预览并提示兼容性变更。锁定版本及插件组合，升级前重放相同用例 |

判断依据见 [Pi RPC](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/rpc.md)、[Pi 扩展](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/extensions.md)、[dsh 发布说明](https://github.com/deepseek-ai/deepseek-harness)、[dsh 架构](https://github.com/deepseek-ai/deepseek-harness/blob/master/docs/architecture.md)和 [ACP 接口](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/acp/acp/README.md)。dsh 还提供 [pi-ai 模型适配器](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/llm/llm-pi-ai/README.md)，它复用模型接入层，不能据此认为两套会话或插件接口通用。

**当前首选依据是接入与维护成本。** 织翎已有 Rust 的能力目录、成员与接收生命周期，先用一个简单子进程做作者即可。需要动态替换推演器和观测工具的研究工作站适合直接选 dsh。把 Cordis 中销毁服务的事件翻译为撤销旧工作区的建议来源，原设备占用仍由宿主监督。插件重载用新代次，旧版本运行的工作无法替新版本作证。不需要将两套智能体循环嵌套运行。

本机只完成了两种产品的无模型握手。要比较长期稳定性，应固定相同模型、任务、工具权限和工作预算，交替执行冷启动、复用、取消、断线、恢复、插件变化和交付重放。按整单统计完成率、人工接管、尾时延、遗留进程及过期答复。单次握手成功、启动快或支持标准协议都不能推出可靠性排名。

## 隔离以后怎样控制

[Agensh 本机工作进程](https://github.com/microsoft/Agensh/blob/main/core/agent/README.md)可以使用本地 harness 和独立检出目录。[基准复现环境](https://github.com/microsoft/Agensh/blob/main/REPRODUCE.md)则用容器和路由器组织工作进程。织翎可以借用各自试验、交付候选和保留来源的做法。共享进度和合并成功不构成机器人动作成功。

- **控制宿主。** 保留驱动、时钟、唯一写入者、独立监督、手动干预和版本选择。只向工作区发经授权的只读快照，必要时提供带任务和代次的有限查询接口。收回结构化建议或作品字节，限制大小、数量、频率和期限。任何外来路径、脚本、插件或工具名都不能直接成为现场命令。
- **作者和试验环境。** 对可自行写代码、构建或加载插件的任务，推荐每个工作项有独立可销毁环境。只挂获准输入及独立输出目录，禁用无关设备、宿主控制套接字和任意出网。模型访问经受控代理。独立验收保留自己的数据和评分器。未知来源的程序或强隔离需求优先分机或虚拟机。容器与本机共享内核，仍须审查挂载、网络和资源额度。见 [Pi 隔离方式](https://github.com/earendil-works/pi/blob/main/packages/coding-agent/docs/containerization.md)、[dsh 限制](https://github.com/deepseek-ai/deepseek-harness/blob/master/SAFETY.md)和 [Docker 隔离说明](https://docs.docker.com/engine/security/)。
- **实时内核。** 现场优先将作者、编译和仿真放在另一台机器。本机部署时让实时线程读取预验证的固定容量数据，通信线程异步收件，过时数据按任务规则丢弃。实时线程不等模型、IPC 回执、磁盘、动态分配或构建锁。按目标平台安排控制核、IRQ、内存、I/O 和 GPU 负载，实测抢占、缺页、带宽竞争、热降频和超期后的保护。ROS 2、套接字或共享内存只是可换的传输。
- [PREEMPT_RT](https://docs.kernel.org/core-api/real-time/theory.html)改善可抢占性，[硬件和虚拟化](https://docs.kernel.org/core-api/real-time/hardware.html)仍会影响延迟。[容器默认资源配置](https://docs.docker.com/engine/containers/resource_constraints/)不会自动预留控制预算。[cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) 对实时调度的带宽限制还受内核配置影响。应分别压测无作者、空闲作者、满载编译、并行推演与断线重启，记录从采样到设备生效的最大观察值、分位数、超期次数和独立保护结果。已有[虚拟机测量](https://github.com/genglyu/weftlark/blob/main/reports/validation/rust/README.md)在 50,000 拍中跳过 9 拍，不能把这 9 拍归因于容器，也没有现场最坏时限保证。
