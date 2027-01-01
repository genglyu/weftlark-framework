# Contributing to Weftlark · 参与开发

[Quickstart](docs/quickstart.md) · [接入指南](docs/framework.zh-CN.md) · [Roadmap](ROADMAP.md) · [License](LICENSE) · [Third-party materials](THIRD_PARTY.md)

**Choose the right repository.** Propose changes to observable behavior in [weftlark-protocol](https://github.com/genglyu/weftlark-protocol) with a written rule, fields, an independent expected result and a counterexample. Change Rust code, adapters, tooling, examples or documentation here. Keep new optional features outside the default core build.

## 文件结构与依赖方向

[扩展与跨语言命名](docs/naming.md) · [协议开发规范](https://github.com/genglyu/weftlark-protocol/blob/main/CONTRIBUTING.md) · [文档索引](docs/README.md) · [给智能体的入口](AGENTS.md)

**选择放置位置时，先判断谁需要安装这份代码。** 只有最小控制库必须提供的功能才进入根包。外部应用可以自己定义接口实现、组合服务和设备，不需要修改框架。新项目可采用[命名示例](docs/naming.md)，独立实现只需满足双方选定的协议。

| 位置 | 职责与边界 |
| --- | --- |
| `protocol/` | 单独发布、精确固定的协议子模块。优先查询 `python3 -B protocol/reference.py --topic use-v2`。互操作判据和通用反例只在协议仓维护 |
| [src/](src/lib.rs)、[tests/](tests) 下的 Rust 集成测试 | 根包 `weftlark` 提供无第三方依赖的 `no_std` 控制核心。保留无分配器路径。运行库不读取子模块、示例、设备 SDK 或研究记录 |
| [crates/](crates/Cargo.toml) | 独立 Cargo 工作区。`component` 管组件，`wire`、`json` 和 `replay` 处理接口和回放，`grove` 推演，`view` 展示。每个包就近放 `src/` 和 `tests/`，运行依赖不能指向示例或验证归档 |
| [cpp/](cpp) | C++ 对照的 `include/weftlark/`、`src/`、`tests/` 和 `tools/`。保留根 [CMake](CMakeLists.txt) 入口和已安装的 `weftlark::runtime` |
| [weftlark/](weftlark) | 独立 Python 原型、离线读取器与研究工具。保留 [pyproject.toml](pyproject.toml) 的包边界，导入库不要求安装示例 |
| [bindings/](bindings) | 与宿主语言或引擎相接的薄适配层。[Python 原生模块](bindings/python/Cargo.toml)和 [Kit 扩展](bindings/kit)各自构建。运行时依赖、所有权和错误传播写在对应接入说明 |
| [examples/](examples/README.md) | 下游应用与组合示范。Rust 按 `rust/<feature>/` 注册，C++ 放 `cpp/`。Python 保留既有模块入口，新多文件场景在独立包内组织。应用独有的资源和依赖跟随应用 |
| [tests/native/](tests/native)、[tools/](tools) | 跨实现、安装与端到端检查放前者，统一命令、生成器、验证工具放后者。库内部测试随实现。工具不回流成运行库依赖 |
| [docs/](docs/README.md) | 按主题维护接入方法和设计决定。验证材料去 `docs/validation/<topic>/`。生成的 [OpenAPI](docs/openapi.json) 通过 [导出器](tools/export_reference.py) 更新 |

**新增目录的判断。** 核心责任有现成模块时优先扩展该模块。可独立安装、可替换或引入额外运行依赖的功能单独建可选包。独立语言实现拥有自己的源码、清单、测试和支持声明。只做跨语言调用的代码进 `bindings/<target>/`。没有可运行内容时只记录路线图。根目录只保留构建入口、包目录、公共治理文件和导航。新增根职责要更新本表和[结构检查](tests/native/layout.py)。

**保持构建方向。** 下游应用选择组件，组件按需依赖核心。新特性声明谁启用、资源代价、关闭方式及缺失时的回答。可选依赖留在独立清单和相应锁文件。运行代码不从 `docs/validation` 导入实现。默认构建无需网络、仿真器、桌面或协议检出。

## 选择变更流程

- **共同语义**　先写协议行为和独立预期，发布协议后再更新子模块。框架提交说明所支持的版本，重跑新旧输入。不要从 Rust 枚举或生成器反推协议。
- **框架接口**　添加示例和回归测试。变更公开函数、包名、安装目标或路径时说明影响、迁移方法和旧能力去向。代码版本、协议版本、运行代次和行为学习版本分别记录。
- **下游扩展**　先从[独立应用](examples/hotplug/README.md)验证无需修改核心即可接入。写明接口与服务名、依赖、可用条件、权限、实际反馈及退出方式。保留同名替换、启动失联、清理失败与旧请求反例。
- **文档与智能体**　更新[文档索引](docs/README.md)和受影响的 [AGENTS.md](AGENTS.md) 或 [llms.txt](llms.txt)。新示例给出最少依赖、可复制的命令和预期结果。历史资料保留原始口径。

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
python3 -B -m unittest tests.native.layout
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
