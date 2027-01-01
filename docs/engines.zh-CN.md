# 在仿真进程内执行织翎

[控制接口](framework.zh-CN.md) · [运行绑定](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) · [Rust 扩展](../bindings/python/src/lib.rs) · [步进入口](../weftlark/sim/native.py) · [Kit 扩展](../bindings/kit/weftlark.sim/weftlark_kit/__init__.py) · [原有推送试验](simulation.zh-CN.md)

[枝境](grove.zh-CN.md)比较策略方针。本文介绍由 MuJoCo 或 Omniverse Kit 中的 PhysX 推进物理过程的任务执行场景。物理引擎也能承担[内部推演](validation/rehearsal/README.md)，此时模型独立运行，使用自己的时间和状态。

[接球案例](validation/catch/README.md)在两种引擎的原生步进中使用同一份局部记忆和验收器。练习与版本选择可以在 MuJoCo 上完成。

**怎样选择推演细节。** 比较路线时，枝境可以只保留下一段能否接续。若跨栏后起步失稳，回到物理引擎核对落脚与支撑。若问题是新目标来不及到达，再考察采样、固件计算、总线排队和旧目标保持。[zLLM 步态案例与对照设计](https://github.com/genglyu/weftlark-protocol/blob/main/research/co-simulation.md)给出这几种判断的依据。文中的 QEMU 与电气联合仿真来自外部项目，当前织翎适配器没有接入该链路。

## 运行方式

这是可选的、同步的仿真入口。装载时用独立的 [PyO3 工作区](../bindings/python/Cargo.toml)把 Rust 编译成 Python 模块。构建和测试使用 Linux x86_64，扩展采用 [CPython 的稳定 ABI](https://pyo3.rs/v0.30.1/building-and-distribution.html)。控制周期内由同一进程的仿真适配器调 Rust。普通 Rust 核心、JSON Lines 工具和可选仿真绑定分别构建。

```sh
# 首次构建需要取得独立工作区的依赖
export PYTHONPATH="$(tools/build_sim.sh)"
python3 -B -m tests.native.embedded
# 在已经许可且配置好的本地 Isaac Sim 容器环境中
tools/check_kit.sh
```

第一个测试需要 [MuJoCo](https://mujoco.readthedocs.io/en/stable/python.html)。第二个测试默认使用本机已有的 `nvcr.io/nvidia/isaac-sim:6.3.0`、GPU 0、空应用、离线扩展目录和只读挂载。用 `WEFTLARK_ISAAC_IMAGE`、`WEFTLARK_SIM_GPU` 选本地镜像和设备。使用者自行配置容器授权。脚本不拉镜像、不连接网络、不接受许可。`build/sim/exts` 仅存测试所需模块，完整 Kit 日志位于 `build/kit-*.log`。

## 一个运行的责任边界

1. 仿真宿主创建 `Archive`、发布行为版本、按本次平台、场景和新运行号调用 `prepare`。可信装载方给出经过复核的 `pin` 和实装字节。`Run` 调用 `claim_simulation` 登记一次性身份。Rust 再检查版本、能力、实装摘要和仿真范围，按明确给定的上下界和截止时间建立委托。私有进程里的调用者受信，示例没有跨主机鉴权。
2. 平台的 `sense(now)` 可以给 `Reading` 或暂不观测。技能 `decide(now, reading)` 只能返回 `Action`、`Attention` 或空。没有新观测时沿用先前样本原有时效。`apply(values, seq)` 只收到经 Rust 整组批准的值。回调必须在同步物理步前完成全部目标设置，明确返回 `True` 后才记回执。回调出错、部分设置或回执丢失均停止本次运行，保留未确认状态，不能重试。平台负责处理可能已生效的写入。
3. 暂停、超时和求助都调用平台的 `barrier(reason)`。等待中的请求可用 `offer(pin, request, hint)` 交给当前运行。建议在下一拍送达，之后另取新观测，由 `review` 决定能否恢复。即使恢复成功也要重新提议。在下次回调到来前，仿真时钟不推进。
4. 独立检查器在最后一次物理结果收回后提供 `Assessment`。`complete` 区分停止写入、效果、任务判据和已退出。没有动作时不判任务成功。`audit` 回调可保留每次实际提交、回执和效果。仿真结果不产生真机授权或真机验收。

## 绑定模拟器

**MuJoCo**　创建模型和数据后调用 `engine = MuJoCo(model, data, run)`，宿主在每步调用 `engine.step()`。它先核对该数据实例的时间，执行同步决策，再调用 `mj_step`。重置需要新运行。它没有安装进程全局的 `mjcb_control`，也不会随引擎的子积分额外发命令。原始场景和被动检测数据由应用保存。

**Omniverse Kit**　按 [Kit 扩展加载机制](https://docs.omniverse.nvidia.com/kit/docs/kit-manual/latest/guide/extensions_advanced.html)增加 `--ext-folder /path/to/build/sim/exts --enable weftlark.sim`。启用本身不指定场景、不启动时间线、不驱动任何物体。用已初始化场景的 ID、物理后端 ID 和场景路径显式 `attach`。扩展按 [Omniverse Physics](https://docs.omniverse.nvidia.com/kit/docs/omni_physics/110.0/dev_guide/physics_umbrella/physics_umbrella_runtime.html) 的步进事件读取后端步号。见[完整启动和退出](../tests/native/kit_check.py)。

```python
import weftlark_kit

hook = weftlark_kit.extension()
hook.attach(run, stage_id=stage_id, simulation_id=backend.id, scene_path=0)
try:
    for i in range(steps):
        sim.simulate(dt, i * dt)
        sim.fetch_results()
        hook.check(i + 1)
    outcome = run.complete(steps, assess())
finally:
    hook.detach()
```

`scene_path=0` 是这里全场景手动推进使用的值。其他场景须传实际回调值。必须按步检查回调计数。在驱动循环里先取回上一步结果，再允许下一步决策。缺回调不能倒推上一拍执行过。暂停、停止、场景切换和解绑都不能直接续用旧许可。

## 验证边界

2026-12-29 的 12 项[进程内测试](../tests/native/embedded.py)包含长名称、4,097 路输出、原样本过期、丢回执、写前中断、求助和重新复核，以及 MuJoCo 3.10.0 的时钟重置。Kit 使用本地 Isaac Sim 6.3.0 镜像 `sha256:7c1caf570b36406db126cf1ba1627b4cd22d43607dc66e59cdb8cda8b65aa94a`，CPython 3.12.16、Omniverse Physics 110.4.8。暂停、停止和解绑前各设置过一次模拟值，之后无新增设置。步长不符和场景不符各零次设置。五个场合均撤销普通提交，结果未知。

这里只支持单一显式附着的同步步进宿主。重置、换场景前应用必须先解绑。Python 解释器、动态内存、插件回调和模拟时钟都没有真机实时性保证。外部实时监督、物理互锁和失联后的在途动作处理仍归设备平台。
