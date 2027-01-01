# 接球时让感知和动作一起形成局部记忆

2026-12-29 · [实验入口](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/study.py) · [程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/catch/program.json) · [版本与汇总](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/catch/summary.json) · [前后配对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/catch/paired.csv) · [跨引擎对照](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/catch/comparison.csv) · [离线复核](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/audit.py)

**案例要回答的问题**　能否通过练习把连续追踪简化为“在一个位置检测亮度变化，等一段时间，执行一组动作”？如果光斑没有出现、时机已过或接球失败，谁负责唤回注意力？

## 谁在工作

1. **发现。** [搜索程序](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/search.py)在 MuJoCo 3.10.0 中评估 4 个感知高度、23 个延迟、1 或 2 帧连续亮，合计 184 个候选。每个候选用静止起落的 240、260 mm 两个高度和 250 mm 加单帧闪光各试一次，共 552 场。球质量 40 g，半径 20 mm，时间步 2 ms，重力 9.81 m/s²。无随机采样。11 项同时满足验收、离线接稳、无求助及闭合几何余量至少 3 mm。优先选读取少、余量大的程序。
2. **执行。** [局部技能](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/policy.py)只见一条灰度通道和采样时刻。先暗后亮，阈值 180。选中的光线高度为 **205 mm**，连续两拍变亮，以第一拍为起点等 **100 ms**。随后两侧同步闭合，每拍一组设定值，共五拍。触发后停止上方光线采样。等待 210 ms 无合格信号、首帧常亮、丢帧或动作已迟到时求助。动作表、运动学夹具、阈值、搜索空间、选优规则以及验收方法均由人设计。
3. **独立证明。** [下方检测器](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/judge.py)要求起始时为空。在 280–320 ms 每 2 ms 检测一次，322 ms 再看一次。结合横向遮挡和分辨率 50 µm 的向下测距，要求距离在 29–34 mm 内，计入量化误差后的垂向速度小于 0.08 m/s。另从两侧对四块夹板分别测距，末三拍在 1 µm 分辨率下位置不变才允许交还。五条接收回执本身不能证明球或夹具已停稳。
4. **中断。** 局部技能或独立验收器可触发求助。每次只安排一次 9×9 诊断采样，停止普通写入。本例没有自动重抓。无独立证据保留未知。离线评分另外用仿真球心检查空间范围、持续时间和垂向速度。仿真真值参与练习筛选和事后统计，运行中的策略与验收器不读球心。
5. **保留和回退。** [Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md) 固定技能、监测、验收和环境要求，只有 `memory` 变化。单次行为版本为 `6d5524f4556c78cb2725c500766189fe6f7c4263b6782de3321518a000239876`。试验选择后从归档重开，255 mm 加闪光确认接稳。回退为基线后重新绑定，反例再次失败并求助。Git 保留版本和复测索引，原始证据单独保存。

传感器是 MuJoCo 和 Kit / PhysX 中的几何射线及物体表面颜色。仿真不渲染整幅图像，未建模真实相机曝光、滚动快门、照明或端侧功耗。控制对象为理想运动学夹具。没有使用或重启已有的灵巧手训练实验。

## 效果与代价

在 552 场练习中，单看光线遮挡会误放行 13 场。加入测距与速度后，213 场物理接稳全部确认，误放行 0。这些记录用于设计验收器，独立复测另列。

[复测计划](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/plan.py)固定 6 组未参与选择的高度与横向偏移，每组各做无闪光、单帧闪光。基线为 170 mm、单帧、46 ms。另有 10 个异常条件。下表只计算 12 个常规条件。

| MuJoCo 指标 | 基线 | 选中程序 |
| --- | ---: | ---: |
| 物理接稳且通过验收 | 6/12 | 12/12 |
| 高层求助与诊断 | 6 | 0 |
| 仅无闪光 6 场的触发采样 | 336 | 225 |
| 全部 12 场的触发采样 | 372 | 450 |
| 下方检测与测距 | 408 | 540 |
| 夹具退出测距 | 144 | 144 |
| 诊断光线 | 486 | 0 |

单帧基线被闪光提前触发，因此会更早停止读取。避免误触发后，全部常规条件的触发采样总数上升。射线调用次数不能换算成能耗或等价的视频处理量。

**换成 PhysX 时只传递同一个候选和行为清单。** 使用离线 Isaac Sim 6.3.0、`omni.physics.physx-110.4.8`、CPU 动力学与新的 USD 场景。分别安装环境、绑定运行、产生证据并复核。两个引擎均有 12/12 个常规条件接稳通过，最小闭合余量 3.492 mm。两个引擎各有 10/10 个异常触发求助。持续闪光、接后滑脱各有一次明确失败。首帧常亮、遮挡、传感器静默、暗色、迟到、验收丢失、验收常亮、偏轴各有一次未知。最后两类验收故障中球实际接稳，依然保留未知。

### 范围外仍可能碰巧成功

[装载检查](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/catch/admission.py)只认当前选择与外部台架声明，要求 MuJoCo 版本、球体规格、周期一致，高度区间在 240–260 mm 内，横向区间在 ±2 mm 内。误差区间跨界或证据缺失都不准默认装载。版本或引擎不符、已知范围外也拒绝。试验检查了 30 个越界声明、1 个不同引擎、1 个缺失和 1 个跨界声明。该声明由实验夹具提供，实际系统需独立证据。

另行安排了两套 30 场越界挑战，未作为选择依据。两个引擎都没有出现误放行。以下“未确认”包括未满足保守验收条件的情况。

| 执行环境 | 物理接稳 | 确认接稳 | 接稳未确认 | 判失败 | 未知 |
| --- | ---: | ---: | ---: | ---: | ---: |
| MuJoCo | 19 | 12 | 7 | 17 | 1 |
| PhysX | 16 | 11 | 5 | 18 | 1 |

## 复现

先准备[仿真扩展](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/engines.zh-CN.md)和装有 MuJoCo 的 Python。每次使用新路径。最后一步可选，要求已配置的本机许可和已有离线镜像。

```sh
WEFTLARK_SIM_PYTHON=python3 tools/check_catch.sh build/catch
git --git-dir=build/catch/history.git log --oneline --graph --all
tools/check_kit.sh --catch build/catch
```

本机原始记录在 `build/catch-check/study5/` 和 `build/kit-GZnywWOH.log`。MuJoCo 共 552 场练习、44 场配对、30 场越界、2 场装载与回退，共 628 场。Kit 使用 22 场复测与 30 场越界。复核逐拍回放触发与求助、比较完整指令和回执、核对独立验收与退出，并复算真值。复核依赖记录当时的代码和本地环境摘要。

```sh
python3 -B -m examples.catch.audit build/catch-check/study5 --kit-log build/kit-GZnywWOH.log
```
