# 如何复算中断和复练试验

[主要结论](README.md) · [试验设计](plan.zh-CN.md) · [原稿故障和补测约定](preflight.zh-CN.md) · [交接时间扫描](windows.zh-CN.md) · [源码](https://github.com/genglyu/weftlark-rust/tree/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/guard) · [复现脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/tools/check_guard.sh)

## 离线运行

使用[上一轮的本地环境与 RoboHarness 文件清单](../README.md#离线重做仿真)，另需 NumPy 和 SciPy。从框架根目录运行。下列目录是示例，输出选择未用过的位置。所有检查都可在没有 Codex 账号和网络的机器上使用已审阅的答复。必须先备好本地构建、模拟器和第三方依赖。

```sh
export ROBOHARNESS_ROOT=/absolute/path/to/RoboHarness-932a6b11c04e432518743d6cabb0488d68804829
export WEFTLARK_SIM_PYTHON=/absolute/path/to/python
export MUJOCO_GL=egl
tools/check_guard.sh build/guard-new --windows --mixed --latency
```

默认执行接口测试，重算并封存两套首轮决定，复练和验收新目标，再通过原版 RoboHarness 客户端与织翎 Rust 执行端检验首轮求助。每个 SDK 在独立进程中加载。本机用 Mesa 软件渲染，环境变量为 `__EGL_VENDOR_LIBRARY_FILENAMES=/usr/share/glvnd/egl_vendor.d/50_mesa.json`、`LIBGL_ALWAYS_SOFTWARE=1`、`LP_NUM_THREADS=2`。没有使用图像输入。

| 范围 | 核对内容 | 报告 |
| --- | --- | --- |
| 默认 | 先封存两台的逐拍决定，再核对执行、中断、配对接管、练习、留出目标和交付自带的预测 | [主比较](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/results.json) · [预测](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/claims.json) |
| `--windows` | 16 个固定交接时刻，共 20,160 场 | [时刻扫描](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/windows.json) |
| `--mixed` | 轻微受力与持续变化叠加，改变交接延迟，再用同一帧读数对照真实受力和测量异常 | [扰动](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/mixed.json) · [接管](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/deadline.json) · [读数](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/transient.json) |
| `--corroboration` | 包含 `--mixed`，再比较复核历史范围、延迟、两路共因错误和复核路漏看冲击 | [复核路](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/corroboration.json) |
| `--history` 及三个目录 | 回放之前的 1,280 对中断与 140 组复练，取回旧标定记录，复核阶跃及小动作 | [旧记录](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/replay.json) · [阶跃](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/probe.json) · [小动作](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/codex/guard/gentle.json) |
| `--latency` | 在同长前缀及实际执行的前缀上分别测量包含进程通信的墙钟时间 | 本地 `latency.json`，不参与确定性比较 |

需要核对旧记录时追加 `--history` 和三个目录，依次是既有的停练、中断、复练归档。缺少这些目录时先用原来的 `tools/check_codex.sh build/previous --watch --relearn --no-camera` 生成。若已装好仿真扩展，给本次归档加 `--review` 可从原始记录和程序重算各项报告，不再启动 SDK 或覆盖归档。旧相机实验不属于本次比较。

```sh
tools/check_guard.sh build/guard-all --windows --mixed --latency \
    --history build/previous/stopping build/previous/watch build/previous/relearn
tools/check_guard.sh build/guard-all --review --windows --mixed \
    --history build/previous/stopping build/previous/watch build/previous/relearn
```

仅复核物理判据与对照表时，可在有完整 `first.json`、`design.json` 和 `budget` 的归档上单独执行[标准库程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/guard/inspection.py)。它不引用模型或仿真项目。重新计算首次违规、只求助、授权接管、后续验收与练习场次，检查与主报告一致。无法凭此单步验证控制器源码、物理积分或 SDK 执行链。第二个参数可省略，指定时会生成新的 UTF-8 CSV。

```sh
python3 -ISB examples/codex_lab/guard/inspection.py build/guard-all build/paths.csv
```

`comparison.csv` 按台架、从零起的记录号、方案定位，表号和受力轴从 1 起。每个首轮有 7 个选择，共 8,820 行。时间留空表示相应事件没有发生。`separate` 为手写主对照，`original` 用原硬性退出同时决定复练，`motion` 加上位置余量与位移，`projection` 再加末拍外推。`a1`、`b`、`c` 是三份可运行程序。

## 复核路试验

[预设条件](corroborate.zh-CN.md) · [解读](evidence.zh-CN.md) · [重算程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/guard/corroboration.py)

在相同的离线环境中，可以一次生成并核对，或在完成后只回放。复核需要 Linux Bubblewrap。没有新增模型请求。

```sh
tools/check_guard.sh build/guard-with-review --corroboration
tools/check_guard.sh build/guard-with-review --corroboration --review
```

已经有 `--mixed` 的原始归档时，也可单独建立新目录。在框架根目录运行，仍用已核过清单的同一份 RoboHarness 和仿真环境。

```sh
export PYTHONPATH="$PWD/build/sim/exts/weftlark.sim"
primary=build/guard-all
second=build/guard-corroboration
mkdir "$second"
for sdk in SharpaWave ShadowHand
do
    "$WEFTLARK_SIM_PYTHON" -B -m examples.codex_lab.guard.corroboration \
        "$second" "$primary" --source "$ROBOHARNESS_ROOT" --sdk "$sdk"
done
"$WEFTLARK_SIM_PYTHON" -B -m examples.codex_lab.guard.corroboration \
    "$second" "$primary" --compare docs/validation/codex/guard/corroboration.json \
    > "$second/results.json"
```

每次重建使用 660 场持续负载、360 对单帧试验和新增的 520 条原动作记录，合计 1,900 条。新增记录包括 40 场对照、240 场受力和 240 场只有两帧读数不同的重放。生成时另做 788 场新记录对应的原交接试验、1,014 场相对各自首轮归档额外需要的交接试验，含重新模拟的连续报警时刻。相同读数和交接时刻的结果在各个复核条件之间共享。复核时逐场复算物理积分与评分，倒序重算原程序各拍回答，核对每个方案的选择与归档摘要。

- 每台 `.jsonl.gz` 各 950 行。`trial` 为新增首轮记录，已有的沿用主归档和 `transient` 对应记录。`source` 是原记录的摘要。`decisions` 按信息条件、程序、复核方法索引，`extras` 存原记录缺少的交接时刻。`opened`、`tick` 是首次预警和实际退出拍号，每拍 50 ms，无预警时前者为空，完整执行时后者为 20。
- 汇总中 `single`、`double` 分别代表单帧与双帧设计。`force` 是真受力且两路正确，`masked` 是复核路漏看受力，`sensor` 只有主路读错，`shared` 两路同错。`immediate`、`repeat` 为首报和主路连续两次报警，`last2_50` 表示首次报警时覆盖最近两拍、审查晚一拍到达。`hand` 是手写主对照。`attention` 只计有可选预测性预警的场次，主机强制退出计入 `stops`。`queries` 是提出复核的总次数，`read` 与 `acquired` 分别按每场不同的双轴观测计读取与采样。
- 本机 `build/corroborate-01` 和 `build/corroborate-02` 分别取 `build/codex-guard-02` 和 `build/codex-guard-01` 的原归档。逐行解压与汇总结果一致。`build/corroborate-recheck-01` 复用第二份主归档并重新生成复核试验。逐场数据留在本机。

核对单帧错误到报警的间隔时，每条读错的记录紧随对应的受力记录。第一次可见差异在受力开始后的下一拍。下面只数复核后仍误中断的场次，键是从读错到首次预警相隔的拍数。A1 当拍复核为 `{1: 120}`，B 六拍复核为 `{6: 1}`。

```sh
python3 -ISB - "$second" <<'PY'
import collections, gzip, json, pathlib, sys
for slot, mode in (("a1", "last1_0"), ("b", "last6_0")):
    lags = collections.Counter()
    for path in sorted(pathlib.Path(sys.argv[1]).glob("*.jsonl.gz")):
        with gzip.open(path) as f:
            for r in map(json.loads, f):
                if "single_force" in r["decisions"]:
                    visible = r["case"]["force"][0] + 1
                if "single_sensor" in r["decisions"]:
                    d = r["decisions"]["single_sensor"][slot][mode]
                    if d["tick"] < 20:
                        lags[d["opened"] - visible] += 1
    print(slot, mode, dict(lags))
PY
```

## 数据边界

- 每个原始交付保留收到的 Python 文本和精简回执。离线检查重建请求摘要和对应的输入。修正只应用已审阅的一处替换，重新核对修正后的全文摘要。CLI 本机版本为 0.180.0，未指定模型，回执没有确切模型名。三次生成均选 `high`，修正用 `medium`。
- 每个程序放在独立的 Linux Bubblewrap 环境，禁用网络，清空环境，只读提供系统文件、审阅文本和驱动。每次调用都重新创建函数命名空间。只传三项列表。进程以标准输入输出交换一次前缀与一份答案，两项判断须为布尔值，另计进程 CPU 时间。读不到有效答案就停止本轮检查，禁止当作“可以继续”。这套限制仅用于已经审阅的模拟程序。
- `first.json` 记录每次不干预时的完整仿真、当时可见的各拍回答、实际退出选择和不同交接时刻的独立轨迹。即使一次动作在 500 ms 已求助，也可从原动作的独立对照获取后续输入。那些回答仅用于等长观测分析。实际求助分支不再取后续帧。复核时对程序逐拍倒序送入完整前缀，检查结果不依赖调用顺序。
- 原动作不干预组和备用控制组直接使用原机体 XML 运行 MuJoCo。每个不同的请求时刻从头重跑，检查交接前每次指令、读数和物理状态相同。独立计算用 2 ms 步长、隐式速度阻尼和对应外力，复算轨迹并核对每一拍。裁判保留全部物理历史。
- `active-*` 在原版客户端里用每个有效程序和主手写对照独立发起新一轮。Rust 核对每次观测、提交、回执、求助与退出。没有接管授权时到求助为止。未完成也未违规时留为未知。备用控制的成绩单独计，不向这些已关闭的委托追加写入。
- `budget` 目录记录另行试练的样本、候选、评分、独立资格检查与后续测试。保留所有策略会用到的两组结果。实跑次数和每种部署选择会用的次数分开统计。每个重置任务有自己的运行标识。

## 实际执行与回放

主试验包含 1,260 场原动作仿真和 1,549 场在不同请求时刻交接的仿真。[运行端](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/codex_lab/guard/active.py)另对手写主对照与三份程序各做 1,260 场，一共 5,040 场、89,592 次写入、1,802 次求助。这 5,040 场用于检查截至求助时的行为，不能再加进接管成功率。各程序的目标、记录、写入次数、中断时刻与物理验收均和独立计算核对。复练与后续目标另有 2,860 场。

两次运行中八份 `active-*/episodes.json` 逐字节相同。每份清单引用相应运行的记录摘要。两次重建的 `comparison.csv` 共用相同的 8,820 行。报告比较不使用 CPU 或墙钟分位数。

## 运行代价与证据位置

原始 CPU 时钟记录在 `timing.json`，个别程序的中位数落在时钟分辨能力之下。另用单调墙钟复测，每份程序共 24,417 次相同输入的判断，含重新封装前缀、进程通信和解析。下表只算该方案实际退出前和退出当拍。手写规则在宿主内调用。未包含 SDK、取样、下发、初次启动进程或上层模型生成的时间。

| 首轮实测 | 判断次数 | 中位数 | P99 | 最大 | 超过 5 ms |
| --- | ---: | ---: | ---: | ---: | ---: |
| 手写主对照 | 24,417 | 0.0025 ms | 0.014 ms | 0.52 ms | 0 |
| A1 | 22,650 | 0.485 ms | 2.43 ms | 28.17 ms | 38 |
| B | 22,543 | 0.459 ms | 2.57 ms | 35.78 ms | 42 |
| C | 21,784 | 0.659 ms | 3.61 ms | 35.33 ms | 74 |

以上均为本机共享负载下的一批结果。5 ms 来自交付任务的性能目标，仿真本身按同步时钟推进。不得据此推断设备周期或硬实时保证。

本机首批在 `build/codex-guard-01`。固定时刻扫描在 `build/codex-guard-windows-01`。小动作初次尝试在同一进程中加载两个同名 SDK，第二台被来源检查拒绝，未合并统计。随后按 SDK 分进程完整重做于 `gentle-02`。`build/codex-guard-audit` 只为只读复核提供上述目录的统一入口。另一次全新运行在 `build/codex-guard-02`。停练、中断、复练分别取本机 `build/codex-replay-05/stopping`、`build/codex-replay-06/watch`、`build/codex-replay-08/relearn`。完整轨迹与本机计时只留在实验机。

## 重新生成

只有显式 `--live` 的入口使用已配置的 Codex 服务，会发送合成试验说明并可能计费。新输出只按数据保存，不能自行替换已审阅版本。复现已有成绩不需要执行此步。

```sh
"$WEFTLARK_SIM_PYTHON" -B -m examples.codex_lab.guard.brief build/new-monitors --live
```

重新请求原始 A 的单处修正时，`python3 -B -m examples.codex_lab.guard.repair a build/new-repair.json --live` 读取仓库内的原稿和已记录的接口错误。这会把原稿发给模型，仍须另行检查和固定新结果。
