# Contributing to Weftlark · 参与开发

[Quickstart](docs/quickstart.md) · [接入指南](docs/framework.zh-CN.md) · [Roadmap](ROADMAP.md) · [License](LICENSE) · [Third-party materials](THIRD_PARTY.md)

**Choose the right repository.** Propose changes to observable behavior in [weftlark-protocol](https://github.com/genglyu/weftlark-protocol) with a written rule, fields, an independent expected result and a counterexample. Change Rust code, adapters, tooling, examples or documentation here. Keep new optional features outside the default core build.

## 从一个最小用例开始

1. 描述目标、资源、初态、预期和实际结果。行为缺陷请附最短可重放输入，保留采样时刻、代次、撤销和写入顺序。分清预期动作、实际写入、设备回执、测得的效果与任务验收。
2. 给出框架提交、协议提交、操作系统、工具链、构建特性和检查命令。复现资料使用合成数据或已获公开许可的输入。请移除令牌、内部地址、私有工单和可识别的现场图像。
3. 定位范围。核心见 [src](src/lib.rs)，可选宿主见 [component](crates/component/src/lib.rs)，协议工具见 [crates](crates/Cargo.toml)，集成示例见 [examples](examples/README.md)。下游项目可以独立实现技能与驱动。
4. 提交最小改动和对应测试。改动前用反例确认问题，改动后复查原本成功的路径。新增依赖写明用途、许可、运行阶段和如何关闭。避免把非必要的分配、阻塞 I/O 或模型调用带进控制回调。

## 本地验证

从框架根目录开始。最小检查可脱离网络、协议和示例运行。其他工作区在首次使用时需要取回锁定依赖。

```sh
git rev-parse HEAD
rustc --version
cargo --version
tools/check.sh core
git submodule update --init --recursive
git -C protocol rev-parse HEAD
tools/check.sh docs
cargo fetch --locked --manifest-path crates/Cargo.toml
cargo fetch --locked --manifest-path examples/Cargo.toml
cargo fetch --locked --manifest-path examples/hotplug/Cargo.toml
tools/check.sh components
tools/check.sh current
git diff --check
```

| 修改内容 | 另外核对 |
| --- | --- |
| 查询工具、Agent 导航或 OpenAPI | [接口查询指南](docs/reference.md)说明如何启用完整的 JSON Schema 与 OpenAPI 校验。检查生成物与原始答复相同，保留格式错误的输入行 |
| 核心、特性或依赖 | 在空缓存中构建默认核心，核对 `cargo package --locked --offline --list -p weftlark` 中的 `LICENSE` 和源码范围 |
| 协议提交 | 先将协议变更发布到独立仓库。提交精确的子模块引用，再从另一份递归检出验证 |
| 记录解释或示例输出 | 按[验证索引](docs/validation.zh-CN.md)选择 `tools/check.sh records` 和受影响的专项，保留首次分歧 |
| 物理绑定或设备相关能力 | 独立说明所需模型、引擎、时钟与授权。未经许可只提交离线复核，勿连接现场设备 |

## 评审与报告

Keep changes reviewable. Include the problem, the smallest useful example, the checks you ran and any untested configurations. For performance or learning claims report comparable inputs, budgets, denominators, regressions and unknown outcomes. A replay of an archived result and a fresh simulation are different experiments.

提交内容须有权按本项目的 [MIT 许可](LICENSE)分发。外部项目保留原许可和署名。涉及个人信息或访问凭据的材料请勿直接放进公开议题、日志或补丁。
