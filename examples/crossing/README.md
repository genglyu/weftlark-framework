# 枝境 · 雾谷接力

[推演器](../../docs/grove.zh-CN.md) · [界面接入](../../docs/interaction.zh-CN.md) · [验收与限制](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/interaction.md)

织鸟要把包裹送到对岸的巢。北、南两路中只有一座原桥完好。**多看一眼值不值一拍？** 试试自己做决定，再从第一次改选前的状态跑一遍原策略。界面的鸟、桥和地形是可复用的低多边形三维模型。送达与否由 [Rust 世界](src/lib.rs)结算，镜头和帧率不影响答案。

## 三次可以亲手做的对照

1. 默认“双岔雾”先点**连续推演**。织鸟走北岸，遇断桥修两拍，第四拍送达，超过三拍期限。点**同起点重来**，依次选**派侦察鸟探路、走南岸、送达巢台**。这次正好第三拍送达。也能直接点三维场景上的岸名选路。
2. 保持同一起点，换到**逆风口**。侦察要两拍，走对也来不及。试试花一拍携带折叠桥，任一岸都能在第三拍送达。改变准备动作可以让原本关键的未知量失去影响。
3. 回到**双岔雾**，点**切换起点**。这次原策略两拍就到。探路仍能按期，却多用了一拍。换成**晴谷**，起步就能看清桥，原策略也会选完好的桥。

每条路线走到岸边花一拍，最后交付再花一拍。到岸或侦察后才能在雾中确认桥况。遇断桥也可花一拍退回出发台，最多折回一次。超过期限继续记录实际送达。点击“退回上个决定”只恢复推演状态，不抹去导出记录。人可能还记得上次看见的桥，重玩不能当作独立盲测。

拖动场景旋转，滚轮或双指缩放，双击复位。俯视和缩放不增加观测。单步、暂停、在任一决定改选和导出均可离线使用。连续推演只负责定时请求下一步，切到后台或丢失三维上下文会暂停。没有 WebGL 2 时仍能用文字面板。动画耗时与读者思考时间不计入本例逻辑拍。

## 从框架根目录构建

**无界面**只依赖 Rust。三种固定策略各跑三种天气与两个起点。没有训练、摄像头或设备连接。此命令不需要安装 Node、浏览器或图形库。

```sh
cargo run --manifest-path examples/crossing/Cargo.toml --locked --release -- --batch
```

**外接操作台**只需增加 `view` 特性。`--watch` 发布只读视图，收到操作时拒绝。`--stdio` 先输出一行完整状态，随后每行接收一条当前 A2UI `action` 并返回新状态或错误。关闭标准输入即可退出。

```sh
cargo run --manifest-path examples/crossing/Cargo.toml --locked --release --features view -- --watch < /dev/null
cargo run --manifest-path examples/crossing/Cargo.toml --locked --release --features view -- --stdio
```

- [宿主](src/ui.rs)交付 `messages`、`scene` 和 `receipt`。只有 `messages` 中的元素属于 A2UI。三维客户端使用同一次决定的 `scene`，普通 A2UI 客户端只凭消息也能操作。`receipt` 仅指本轮受理。没有设备回执。
- 每次启动使用新入口。每次受理推进一个版本，重来、退回、换起点和人工选择另开分支。单机示例预设一位本地操作人，窗口为当前版本到下一版本，不模拟人的反应时限。单条输入最多 8192 字节，不计行尾 LF。此限额只适用于本例。
- `open` 保存原桥完好的方向，观测前为 `null`。维修和折叠桥另记。`delivered` 在送达前为 `null`，送达后表示是否按期。`comparison` 只在终局给出。切换情境保留完好的原桥方向，切换起点才更换该方向。

**离线三维网页**用同一份 Rust 构建 WebAssembly，内嵌 Three.js、样式和推演器。首次安装构建依赖需要网络或本机缓存。本次使用 Node 22。若目标已安装，可跳过 `rustup`。

```sh
rustup target add wasm32-unknown-unknown
cargo build --manifest-path examples/crossing/Cargo.toml --target-dir "${CARGO_TARGET_DIR:-target}" --locked --release --lib --features view --target wasm32-unknown-unknown
web=examples/crossing/web
engine="${CARGO_TARGET_DIR:-target}/wasm32-unknown-unknown/release/grove_crossing.wasm"
mkdir -p build
npm ci --prefix "$web" --ignore-scripts --no-audit --no-fund
node "$web/build.mjs" "$engine" build/crossing.html
node "$web/export.mjs" build/grove.glb
```

在支持 WebAssembly 的现代浏览器中直接打开 `build/crossing.html`。将“导出记录”保存为 `build/grove-crossing.json` 后，用同一版本的可信引擎逐帧复算。

```sh
node "$web/replay.mjs" "$engine" build/grove-crossing.json
```

复算覆盖初始帧、实际选项和返回帧，包括已退回的分支。摄像机操作和播放间隔不改变推演，不写入记录。复算只说明这段输入和结果一致，记录的完整性、来源与操作人的真实身份另验。

## 如何复用画面

- [模型工厂](web/assets.js)用本地坐标，Y 轴向上。可在其他 Three.js 世界调用 `bird`、`bridge`、`nest`、`flag` 和 `conifer`。鸟的包裹与折叠桥可切换，桥由两端位置和完好、断开、修补三种外观生成。静态零件按几何合并实例，颜色逐实例设置。
- [导出器](web/export.mjs)从同一工厂生成 `grove.glb`。取出 `Courier`、`Scout`、`Nest`、`Pine`、`Flag`、`Bridge_whole`、`Bridge_broken`、`Bridge_patched` 即可单独摆放。GLB 使用普通三角形和顶点颜色，源程序保留可调部件。尺寸为场景单位，无碰撞、质量或真实设备标定。
- [河谷](web/valley.js)只接收可见投影。雾中同时收起所有桥型，视角改变不会显示答案。[应用](web/app.js)把路标映射到本帧同名按钮。新增视图时不要在 JavaScript 重写可达条件、原策略或判分。
- 替换领域时先实现 `World` 和可见观测，再定义 [Plugin](../../crates/view/src/lib.rs)。如果文字足够，省去三维层。更高精度的动力学或真实传感器需要对应的仿真器和证据链。
