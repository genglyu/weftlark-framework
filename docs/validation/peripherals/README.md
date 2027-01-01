# 换一套传感器，接球应用能否照常运行

2026-12-30　[预先固定的判据](plan.zh-CN.md) · [原应用](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/bench.py) · [能力协议](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md) · [端口文件](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1-optical-ports.json) · [接入代码](https://github.com/genglyu/weftlark-rust/tree/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/peripherals) · [结果摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/summary.json)

**在这台 MuJoCo 工作台的已知接口和工况内可以。** 接球程序、练习参数、监测器和验收器都没改。平台一次性接入了外设驱动、两个转换器和应用所需的端口。之后外设型号、地址、出现顺序和可用性发生变化时，由 Rust 根据实际目录决定采用哪条路径，或说明无法接入的原因。更换设备不改变已选行为，仍需新的安装检查与运行许可。

## 从空机到接球

机器人原有两侧挡板、下方存在检测、挡板位置检查和求助后的诊断光线。接入层移除原始触发和垂直测距两条直连路径。外设由 [MJCF 模块](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/peripherals/hardware.py)添加，物理引擎编译后，[已安装的驱动](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/peripherals/drivers.py)只读注册信息、类型、通道与安装位姿。选择过程看不到试验组名、目标答案和运动真值。

[同一台架的七个总线状态](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/summary.json)在同一个已编译模型、同一份物理状态和同一个宿主上复核。模拟器已有模块，通过连接或撤销其注册来改变可见性。每次换代重新枚举，前六步不下发动作。最后一步保留原台架直接申请委托并执行。

| 总线上可见的外设 | 同一应用得到的结果 |
| --- | --- |
| 无 | 触发和独立测距均缺失 |
| 只接开关 | 仍缺独立测距，拒绝 |
| 开关与下方测距 | 可用，开关直接提供触发 |
| 再接三束阵列 | 两条路径均可用，选择声明总延迟较低的开关 |
| 拔走开关 | 选择三束阵列、取中央通道、距离转触发 |
| 再拔走下方测距 | 阵列仍能看见球，独立验收依赖缺失，拒绝 |
| 接回下方测距 | 重新核对阵列与测距，74 ms 触发，172 ms 开始闭合，5 次写入全部回执并接稳 |

这次原地接入使用 250 mm 高度、横偏 0 的单独场景。总线最后一次扫描和领取许可时的目录摘要完全相同。与同一初态下直接装好阵列和测距的新台架相比，去掉运行名和绑定后，观测、动作、验收和真值轨迹完全相同。

实际接球对照为每次安装重新编译 MJCF。原生开关和阵列都基于 MuJoCo `rangefinder`。前者直接提供布尔遮挡，后者给出按右、中、左排列的三路微米距离。另一个朝下的传感器给出米制距离。应用将其量化到 50 µm，并与原下方存在检测和挡板位置证据一起判断接稳。仿真引擎在物理步内会更新传感器，本试验的读数计数是驱动交给应用的查询次数，不能用作硬件采样或节电数据。

独立的[装机复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/peripherals/qualification.py)用另一份 `MjData` 和已知参考球位检查方向、中心与侧通道、空光束和 29、31、34 mm 测距。检查不推进当前任务。只有单一白球和指定几何条件下才允许用遮挡表示原光学触发。传感器的持续活性、代次、当前选择和资源占用在运行中另查。仿真配置中的周期和耗时是试验参数，几个参考点不能证明连续域的精度或现场时限。

## 原应用与新接线的边界

- [应用文件摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/application.json)覆盖基线 `ecc252a` 下全部 12 个 `examples/catch/*.py` 文件与练习凭据 `program.json`。原样调用 `bench.episode`。205 mm 处连续两帧后按原时序执行五次双侧位置指令，保留原求助、验收和离线评分。
- 后来同目录新增的[时延试验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/reaction.py)只从外部调用原应用。[清单核对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/peripherals/matrix.py)单独核实这份脚本的摘要，保留原应用清单和对其他新增文件的拒绝。
- 以 `search.BASE` 为父，在独立仿真归档重新选用行为 `6d5524f4556c78cb2725c500766189fe6f7c4263b6782de3321518a000239876`。没有重新训练、修改既有归档或改变部署默认选择。
- 新增的是[宿主与接线](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/peripherals/host.py)、传感器驱动、显式转换、[运行绑定](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/sim/capability.py)和[运行检查](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/sim/native.py)。传感器型号和通道地址没有进入应用。旧应用最初需要一份将自身 API 映射到端口的适配层。新语义、未知型号或缺驱动的硬件仍需接入方给出实现及证据。
- [Rust 解析](../../../crates/wire/src/capability.rs)从一次快照生成接线。新鲜枚举和复核通过后，才把当前句柄交给被选的转换器。Lock 1 固定行为与本次环境。每次检查不授予写入权。设备断开时监控可以阻断普通写入，实际停机和退出仍由平台证明。

## 配对结果

[逐场记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/paired.csv)保留每个场景的原结论、写入、回执、求助、物理持球和归一化记录摘要。初态采用原 12 场常规、10 场故障，另加 5 个高度 × 2 个横向偏移 × 有无单帧闪光，共 **42 个不同场景**。物理步长 2 ms，重力 9.81 m/s²，白球质量 40 g，挡板由运动学设定值驱动。用 `20261230` 和 `90017` 改变设备编号与传感器布置顺序，未改变物理初态。

每批 42 次原版与 336 次换装共 378 次完整接球运行。四种布置各有 84 次配对。每次仅剔除运行名和绑定摘要，再逐项比较观测、候选、写入、回执、求助、诊断、终止、验收记录及完整真值轨迹。**每批 336/336 次相同**。这说明本次换装保留了原有表现，包括原有失败。

| 场景 | 场景数 | 物理接稳 | 应用验收 |
| --- | ---: | ---: | --- |
| 原常规与新增组合 | 32 | 32 | 32 成功，均 5 次写入、5 次回执，无求助 |
| 强光干扰与接触后滑脱 | 2 | 0 | 2 失败，均请求检查 |
| 验收缺帧或验收信号卡住 | 2 | 2 | 2 未知，均请求复核 |
| 其他触发、时序和横偏故障 | 6 | 0 | 6 未知，均未出手 |

按场景计 34 次物理接稳、32 次成功验收、0 次误放行。两个种子和第二次完整复跑仅用于检查可重复性，不增加独立样本量。

## 哪些条件会使接线或执行失效

[27 个装机对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/admission.csv)中有 6 个可解析、18 个无可用路径、2 个最快方案并列、1 个搜索超预算，均未写入。拒绝覆盖缺设备、通道不全、同址冲突、固件未知、反装、偏移 1 mm、未声明的引擎延迟、周期不合、资源已占、记忆未选和证明到期等情形。未知设备可以与已验证设备共存。唯有模型声明支持且验证通过的端点才能入选。

[16 个执行中断](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/withdrawals.csv)覆盖回执后撤销开关、实际应用前断开、见证丢失、换代、记忆撤销、独占权冲突和有效期边界。全部 16 次拒绝重用旧许可，保留未知。仍有其他路径可选时也不在旧许可里改线。重置场景后，另一次申请在新代次上通过阵列完成接球。这项复测不代表原动作能无缝续接。

- 第 2 次回执后撤掉开关，174 ms 否决，累计 2 次下发与回执。第 3 次提出后若夹具被占，176 ms 下发前否决，仍是 2 次。
- 第 3 次已经交给适配器、写入模拟器前才撤掉开关，累计 3 次下发、2 次实际应用、2 次回执。本组共 5 次出现已下发但未确认的动作。此时不出具退出证明。
- 在 100 ms 静默等待和 176 ms 行动期间分别耗尽有效余量，两次均在对应时刻否决。

**接线是否真正影响了动作？** 在 250 mm、横偏 0 的另 4 场中，校验通过后把指定通道的有效返回改成空光束。遮住已选开关或阵列中束，均出现 `no_edge`，无写入。只遮住未选的阵列中束，原生开关路径成功。遮住独立测距时物理上接稳，原验收器得到 `miss` 并判失败。有效空读数可能与传感器故障混淆。若要区分两者，需提供独立健康信号或额外证据。

## 本机开销

两批串行运行，按场景轮转各布置的执行顺序。下表为两批各自的中位墙钟毫秒。整场包含建模、装机检查、内容归档、再次枚举、运行和验收。解析与装载列含快照封存和读取保留程序。各项中位数不能直接相加。[原摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/summary.json)另有各段 P95。

| 布置 | 初次枚举与复核 | 解析与装载 | 整场 |
| --- | ---: | ---: | ---: |
| 原有直连 | — | — | 7.30 / 7.44 |
| 开关与测距 | 2.85 / 2.87 | 0.56 / 0.55 | 21.42 / 21.47 |
| 阵列与测距 | 2.91 / 2.95 | 0.56 / 0.56 | 21.92 / 21.97 |
| 两种触发都可用 | 3.62 / 3.65 | 0.56 / 0.56 | 22.95 / 23.08 |
| 开关反装，自动改选阵列 | 3.57 / 3.60 | 0.56 / 0.56 | 23.35 / 23.33 |

换装组还编译了更多传感器，并在 Python 里核对实际寄存器、采样和接线。上述差值包含这些成本。仿真时钟每步固定推进，未把这些墙钟开销反馈到物理步。选路用的 0.57 和 0.81 ms 为声明的模拟耗时，不能据此证明 2 ms 硬实时、真实总线插拔、跨物体泛化或工业适用性。

## 复现与检查

从框架根目录运行。仅需 Python 3.10+ 即可用[独立实现](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/weftlark/capability.py)检查一份来自阵列路径的[目录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/catalog.json)与[预期回复](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/peripherals/answer.json)。目录含内容摘要，不能代替装机检查。Rust 入口和完整仿真另需项目工具链与已初始化的协议子模块。

```sh
d=docs/validation/peripherals
python3 -B -m weftlark.capability < "$d/catalog.json" | cmp - "$d/answer.json"
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release --bin weftlark-capability
target/release/weftlark-capability < "$d/catalog.json" | cmp - "$d/answer.json"
python3 -B protocol/conformance.py --capability -- target/release/weftlark-capability
python3 -B -m tests.native.capability target/release/weftlark-capability

# 仿真解释器需 MuJoCo 3.10.0 和 NumPy
WEFTLARK_SIM_PYTHON=python3 tools/check_peripherals.sh
# 在上一步打印的新目录内复核任一批，审核端无需加载 MuJoCo 或 Rust
tools/check_peripherals.sh --review build/peripherals.XXXXXXXX/first
```

运行机使用 `. ./build/rust/env` 和 `WEFTLARK_SIM_PYTHON="$PWD/../Astra-hand/.venv/bin/python"`。解释器复用该环境，未启动灵巧手项目。Rust 1.101.0，生成端 Python 3.14.4。[原判据复算](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/audit.py)和[外设复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/peripherals/audit.py)逐个检查绑定、端口、实际通道、动作和验收。每批 378 次配对运行、16 次中断、4 次信号干预、1 次新运行恢复和 1 次原地接入，共 400 个不同绑定。两批去掉墙钟计时后的全部记录相同。宿主二进制、驱动或接口内容变化会改变绑定摘要。比较相同物理记录可使用 `paired_traces`。

本机留存 `build/peripherals.IBbS3K1v/{first,repeat}/` 下的 `study.json` 与 `objects/`。上表使用这两批计时。加入末次原地执行前的两批 `build/peripherals.iIdYprU1/` 也保留在本机，配对轨迹相同，整场中位耗时较短，原版 5.42–5.63 ms，换装 16.95–19.04 ms。主机负载未隔离，不宜从批间差异推断性能变化。

Git 只保存判据、代码、可移植接线样例和汇总表。`tools/check.sh` 还会检查 85 个协议样例和 1,277 份跨语言输入。设置 `WEFTLARK_SIM_PYTHON` 时附加仿真设备装配与证据改动反例。协议本身不提供通用驱动下载、身份认证、分布式资源排他或现场停机保证。
