# 织翎框架文档 · Framework guides

[何时重新尝试](../examples/feedback/README.md#reconsideration) · [共享经验的收益和漏做](https://github.com/genglyu/weftlark/blob/main/reports/validation/tray/README.md) · [接收端 API](../crates/supervision/src/reconsideration.rs)

[主动观察与动作变化](../examples/feedback/README.md#active-observation) · [不增加硬件的停靠对照](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/probe.md) · [逐起点反例](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/probe-twins.csv)

[组合多拍测量](../examples/feedback/README.md#evidence-window) · [自主设计取证方案](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/station.md) · [证据窗口 API](../crates/supervision/src/evidence_window.rs)

[动作与验收的交叉复核](../examples/feedback/README.md#cross-review) · [两轮对抗与旧任务退步](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/README.md) · [离线复核 API](../crates/supervision/src/cross_review.rs)

[从空目录搭建首个闭环](../examples/feedback/README.md) · [观察进展](../crates/supervision/src/progress.rs) · [验收来源](../crates/supervision/src/evidence.rs) · [逐件目标验收](../crates/supervision/src/completion.rs) · [可选审计导出](../crates/wire/src/audit.rs)

[织翎总入口](https://github.com/genglyu/weftlark) · [项目首页](../README.zh-CN.md) · [Quickstart](quickstart.md) · [Agent entry](../AGENTS.md) · [目录与贡献规则](../CONTRIBUTING.md) · [开发路线图](../ROADMAP.md)

**第一次接入**　从[按需安装](installation.zh-CN.md)选择最小构建，再看[本地技能](framework.zh-CN.md)和[可运行示例](../examples/README.md)。要写自己的扩展，先看[命名与接口规则](naming.md)，再接入[组件宿主](components.zh-CN.md)。

[仓库选择、历史版本与跨语言检查](repositories.md) · [语言支持计划](../ROADMAP.md#语言支持路线)

## 按问题阅读

| 你要判断什么 | 相关指南 |
| --- | --- |
| 怎样并行感知、推演和执行，把机器人封装成能力 | [并行接入与嵌套调用](parallel.zh-CN.md) · [工位例](../examples/rust/component/parallel_cell.rs) · [同伴观测的适用条件](../examples/rust/grove/partner_scope.rs) |
| 哪一层负责建议、决定、写入和验收 | [体系设计](architecture.zh-CN.md) · [Architecture](architecture.md) · [维护方针](decisions.zh-CN.md) |
| 想按名称查询协议或核对保证 | [本地目录与 OpenAPI](reference.md) · [只读接口](openapi.json) · [形式化验证与边界](verification.md) |
| 局部程序独立执行到哪一步 | [基本动作与组合](routines.zh-CN.md) · [Use 2 的持续保护](use2.zh-CN.md) · [失败后继续原任务](task-recovery.zh-CN.md) |
| 多设备能否共用一次观察 | [机群任务](mission.zh-CN.md) · [同伴观测](peer.zh-CN.md) · [异步互助](assistance.zh-CN.md) · [多方询问](inquiry.zh-CN.md) · [恢复视野](visibility.zh-CN.md) |
| 如何选择推演精度 | [方法选择](methods.zh-CN.md) · [枝境](grove.zh-CN.md) · [物理引擎绑定](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md) · [直线推送演练](https://github.com/genglyu/weftlark-python/blob/main/docs/simulation.zh-CN.md) |
| 如何接入人或编码智能体 | [交互界面](interaction.zh-CN.md) · [外部策略](harness.zh-CN.md) · [编码智能体接入](robo-harness.zh-CN.md) · [方案验证](harness-safety.zh-CN.md) |
| 如何看其他语言的实现 | [C++ 对照](https://github.com/genglyu/weftlark-cpp/blob/main/docs/cpp.zh-CN.md) · [Python 原型](https://github.com/genglyu/weftlark-python/blob/main/docs/control.md) · [语言支持计划](../ROADMAP.md#语言支持路线) |

## 判断一份结果是否仍然适用

先看[当前验证入口](validation.zh-CN.md)列出的命令和依赖。需要追溯当时的环境与局限时再用[历史摘录](https://github.com/genglyu/weftlark/blob/main/reports/validation-history.zh-CN.md)和 `validation/<专题>/` 中的原始说明。一次回放的成功只适用于被检查的版本、输入和判据。
