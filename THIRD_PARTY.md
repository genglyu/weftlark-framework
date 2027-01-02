# License scope and external materials · 许可范围

The [MIT License](LICENSE) covers the original Weftlark framework code, examples and accompanying documentation. Keep the copyright and permission notice with copies or substantial portions. External projects, publications, vendor assets, trademarks and data retain their own terms. A repository link or a recorded digest does not transfer rights to its target.

| Material | What this checkout contains | Where to check terms |
| --- | --- | --- |
| [Weftlark Protocol](https://github.com/genglyu/weftlark-protocol) | A pinned Git submodule with its own version history | [Protocol license](https://github.com/genglyu/weftlark-protocol/blob/main/LICENSE) at the recorded revision |
| Rust packages and native binding | A dependency-free default Rust library, optional package manifests and version locks | [Tools](crates/Cargo.lock), [examples](examples/Cargo.lock), [Python binding](bindings/python/Cargo.lock) and each resolved dependency's notices |
| Grove crossing viewer | Project scene and application sources. The [builder](examples/crossing/web/build.mjs) reads the installed Three.js license for the generated page | [Web package lock](examples/crossing/web/package-lock.json), [Three.js r174 license](https://github.com/mrdoob/three.js/blob/r174/LICENSE) and the notices embedded by the build |
| Simulation and visual tools | [Bindings](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md) and setup instructions. Vendor runtimes, drivers, images and credentials are supplied separately | [MuJoCo](https://github.com/google-deepmind/mujoco), [Isaac Sim](https://docs.isaacsim.omniverse.nvidia.com/) and the chosen runtime distribution |
| Publications and comparative studies | Citations, original analysis, small test cases, references to external projects and summaries | [Bibliography](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md), [program sources](https://github.com/genglyu/weftlark-protocol/blob/main/research/program-sources.md), [component study](https://github.com/genglyu/weftlark/blob/main/reports/validation/components/README.md) and the linked upstream sources |

**复现边界。** 部分[历史记录](https://github.com/genglyu/weftlark/blob/main/reports/validation-history.zh-CN.md)引用实验机上的目录、外部程序或其他项目的合成数据。公开仓库记录了选定结果和摘要。未附带的现场数据、原始采集、私有仓库和完整实验环境不属于下载内容，也不影响默认核心的构建。复核旧项目时应明确区分查阅结果、回放已有记录和重新运行实验。

**再分发。** 生成网页时保留构建器写入的第三方许可。打包工具、绑定或其他二进制前，按目标平台、实际启用的特性和最终交付文件核对直接及传递依赖。锁文件包含的候选依赖可能多于实际交付内容。仓库公开不会自动向 Cargo、PyPI 或 npm 发布包。
