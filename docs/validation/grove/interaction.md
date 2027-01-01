# 雾谷接力 · 可选操作界面复核

[情境、玩法与构建](../../../examples/crossing/README.md) · [接入方法](../../interaction.zh-CN.md) · [协议说明](https://github.com/genglyu/weftlark-protocol/blob/main/guides/interaction.md) · [批次结果](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/grove/crossing.csv)

从框架 `130ce31`、协议 `f17a21a` 出发。协议 `b47eb27` 补充可选人机交互说明，基础行为仍为 0.2。以下都是离线结果。世界、成本、可用动作和三种程序在[同一份 Rust 源码](../../../examples/crossing/src/lib.rs)中固定，初态全部枚举，无随机抽样。判分只看模拟送达拍是否在该天气的期限内。

## 先探路在什么时候划算

每格依次给出北桥完好、南桥完好时的交付拍。原策略在未知时走北，遇断桥就修。探路策略仅在未知时探路。按情境选择的程序只在逆风时改为带折叠桥走北。

| 情境 | 期限 | 原策略 | 未知先探路 | 按情境选择 |
| --- | ---: | ---: | ---: | ---: |
| 晴谷 | 2 | 2、2 | 2、2 | 2、2 |
| 双岔雾 | 3 | 2、4 | 3、3 | 3、3 |
| 逆风口 | 3 | 2、4 | 4、4 | 3、3 |
| 按期场数 | | 4/6 | 4/6 | 6/6 |

只看总分会错过分歧。先侦察相对直走救回双岔雾的南桥局，也让逆风口的北桥局从按期变超期。携桥使未知时的两个起点可以共用一条合格路线。若北桥完好，直接走仍然更快。这个例子只检验人为给出的六个条件，规则没有训练，也没测人类表现或物理通行能力。

## 逐项反例与结果

| 环节 | 覆盖与结果 |
| --- | --- |
| [枝境](../../../crates/grove/tests/branch.rs) | 3 项新增与 8 项原测试通过。4 档终拍 × 6 档事件上限 × 3 档队列上限 × 2 个隐藏目标，共 144 组，与独立结果及改动前批次核对。反复读同一观察不重采，分支不补预算，终局与调度错误同现时保留错误 |
| [面板](../../../crates/view/tests/board.rs) | 10 项覆盖依赖卸载、重挂、只读、失效、菜单更换、重复、错主体、错动作和窗口边界。选中一项后同页其他选项一起失效 |
| [取景例](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/inspect_view.py) | 初版入口标识固定，重启后能误收上个进程的操作。改为每次启动新标识。日常回归跑 5 个进程。另用本机 `schema/check.sh` 核对 17 个进程，入口各异。1 个无参对照，3 次接收成功，8 个错误、3 个跨进程旧事件和 2 个超长输入均拒绝。8192 字节在换行和文件结束时均可接收，8193 均失败 |
| [过桥例](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tests/native/crossing.py) | 独立 Python 按合法动作序列和已走前缀推导按钮、可见字段、收据与比较结果。无界面和启用界面的 18 行一致。全人工菜单 60 路、原策略 6 路、混合 180 路，共 246 条完整路径，分别有 12、4、24 条按期。路径包含明知会超期的选择，分母不能用于比较人机水平 |
| [原生与 WebAssembly](../../../examples/crossing/web/check-engines.mjs) | 同一次入口和相同操作下，初始化、选项、420 次撤回、错误和长度边界等共 881 条响应逐字节一致。WebAssembly 无宿主导入 |
| A2UI 交互 | 过桥 31 个子进程、156 页、593 条服务端消息。14 种按钮产生 125 个已受理操作，另有 4 个旧事件或只读操作被拒绝。18 对完整条件的交付拍和按期结果与无界面一致 |
| 浏览器与 [导出复算](../../../examples/crossing/web/replay.mjs) | 本机 Chromium 153 软件渲染，桌面 1440 × 960，触控模拟宽 390 和 320。旋转、俯视、缩放、探路、暂停、退回、换情境、对照和导出可用。禁用 WebGL 可用文字送达。运行中丢失上下文时自动暂停，可用文字续行。正常与丢失两份导出记录 25/25、4/4 帧复算一致。两份各改一个结果和各重复一次点击，四份反例均拒绝。页面没有外部请求 |
| [资源复用](../../../examples/crossing/web/check-assets.mjs) | Three.js r174 的 GLTFLoader 在无外部资源条件下读出 8 个独立命名网格、7,816 个三角形。每个有 4 至 13 种顶点色，法线长度检查通过，重新导出字节一致 |

A2UI 检查使用本机承影的 `@chengying/kernel-protocol-a2ui/schema`，对照 v0.9.1 固定目录的 75 个文件，并使用 `@a2ui/web_core`、`@a2ui/react` 0.17.0、JSDOM 31.0.1 和官方组件。将每条消息交给严格处理器，等待组件渲染后点击真实按钮，回送产生的事件。另以 10 个有错的服务端消息样本检查，单靠结构校验拒绝 3 个，严格处理器拒绝全部 10 个。涉及根节点、引用和生命周期时需核对整组语义。上述验证与本地三维客户端的浏览器验证分别进行。

## 复核入口

在框架根目录运行。常规回归不要求 Node 或图形环境。Linux 本机使用 Rust 1.101.0、Node 22.22.1。`current` 包含本地 Unix 套接字检查，首次在受限环境被挡，获准在离线环境复跑后通过。`records`、全工作区格式检查与三个包的 Clippy 也通过。无界面过桥的普通依赖链只有 `grove-crossing → weftlark-grove → weftlark`。

```sh
tools/check.sh current
tools/check.sh records
cargo fmt --manifest-path crates/Cargo.toml --all -- --check
cargo fmt --manifest-path examples/Cargo.toml --all -- --check
cargo clippy --manifest-path crates/Cargo.toml --locked -p weftlark-grove -p weftlark-view --all-features --all-targets -- -D warnings
cargo clippy --manifest-path examples/crossing/Cargo.toml --locked --all-features --all-targets -- -D warnings
cargo run --manifest-path examples/crossing/Cargo.toml --locked --release -- --batch > "${CARGO_TARGET_DIR:-target}/crossing.csv"
diff -u docs/validation/grove/crossing.csv "${CARGO_TARGET_DIR:-target}/crossing.csv"
```

若需单独复核两种构建及 GLB，先按[网页构建](../../../examples/crossing/README.md)生成 WebAssembly、HTML 与资源包，再使用相同的 `CARGO_TARGET_DIR` 运行以下命令。网页中导出的记录按同页的方法复算。

```sh
cargo build --manifest-path examples/crossing/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --features view
node examples/crossing/web/check-engines.mjs
node examples/crossing/web/check-assets.mjs build/grove.glb
```

这批浏览器截图、导出记录、第三方组件复核脚本和日志留在本机 `build/grove-ui.DA2Ls8Xl/`。可查 `viewqa/final-summary.json`、`schema/README.md`、`branch/final-check/results.tsv`。未启动承影宿主、其他项目实验或真实设备，未验证实体手机、跨机交接、硬实时、物理保护或部署许可。
