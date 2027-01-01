# 腕部相机离线实验复算

[实测结果](README.md) · [主计划](PLAN.md) · [附加对照](CONTROL.md) · [生成器与独立检查](sim/SELF_CHECK.md)

本机 Linux、`/usr/bin/python3` 3.14.4、NumPy 2.4.4。只需 Python、NumPy 和编译 Rust 示例用的项目工具链。程序在各步创建本机子进程，`forkserver` 需要本地进程间通信权限。不要在控制周期中运行。仅重放已审查的本地来源。评测端对运行期文件访问的检查不能隔离不可信代码。

## 新建一次实验

从框架仓库根目录运行。保持脚本和结果相互独立，避免把原始记录提交到 Git。以下命令复制本页目录下的脚本至新的工作目录。所有步骤均为离线操作，原件保留在该目录中。

```sh
cargo build --manifest-path examples/Cargo.toml --target-dir target --locked --release --features wire --example branch_selection
reader="$PWD/target/release/examples/branch_selection"
mkdir -p build
work=$(mktemp -d "$PWD/build/wrist-replay.XXXXXXXX")
cp -R docs/validation/wrist-branches/. "$work/"
cd "$work"
export OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1
/usr/bin/python3 -B sim/sim.py
/usr/bin/python3 -B sim/check_sim.py
/usr/bin/python3 -B eval/test_eval.py
/usr/bin/python3 -B eval/run.py results/main
/usr/bin/python3 -B eval/report.py results/main
/usr/bin/python3 -B exchange.py results/main "$reader"
/usr/bin/python3 -B eval/lineage.py results/main --save
/usr/bin/python3 -B audit/audit.py results/main > audit.json
/usr/bin/python3 -B audit/check_scores.py results/main
/usr/bin/python3 -B review.py results/main review.html
```

`report.py` 核对原件摘要、练习与考核帧去重、计量、批处理与逆序单帧检查、配对增损。`lineage.py` 用本地程序再生成各代候选、选择与状态，首次运行带 `--save`，此后去掉该参数核对原记录。`audit.py` 用独立的计分逻辑复算图像命中和同伴混合系数。`check_scores.py` 共享作者的图像特征提取，另外实现整批匹配和损失计算。`review.html` 生成后可离线打开，原图由仿真数组直接显示。

[计划摘要](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/wrist-branches/plans.json)固定了[主计划](PLAN.md)和作者、生成器、公开说明、评测器 `design / workers / run` 的字节以及练习安排。主批在开始前生成，补测在启动后根据预定的工具和种子另算。`exchange.py` 按[练习交换示例](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/exchange.md)从主批或补测的实际记录投影，每轮 `batch` 绑定确定性样本索引、步种子、帧数和换装标记。`run` 取实际步骤 JSON 紧凑字节的摘要。先用原生复核程序打开原件。Rust 核对投递、前驱和预算，不判断图像内容。修改实验需要另立计划，不应从结果自动替换已有摘要。

## 机制对照及补测

```sh
/usr/bin/python3 -B eval/repeat.py results/main results/repeat
/usr/bin/python3 -B eval/repeat.py results/main results/repeat --check
/usr/bin/python3 -B eval/lineage.py results/main results/repeat --save
/usr/bin/python3 -B sim/contrast.py results/main > contrast.json

/usr/bin/python3 -B multi/prepare.py . study
/usr/bin/python3 -B study/eval/run.py study/results/verified
/usr/bin/python3 -B study/eval/report.py study/results/verified
/usr/bin/python3 -B exchange.py --multi study/results/verified "$reader"
/usr/bin/python3 -B audit/audit.py --multi study/results/verified > study/audit.json
/usr/bin/python3 -B audit/check_scores.py study/results/verified
/usr/bin/python3 -B multi/pose.py study/results/verified > study/pose.json
/usr/bin/python3 -B review.py study/results/verified study/review.html
cp eval/lineage.py eval/repeat.py study/eval/
/usr/bin/python3 -B study/eval/repeat.py study/results/verified study/results/repeat
/usr/bin/python3 -B study/eval/repeat.py study/results/verified study/results/repeat --check
/usr/bin/python3 -B study/eval/lineage.py study/results/verified study/results/repeat --save
```

`repeat.py` 只改变收件内容。P 中三次读取同一份本机成果，不能投影成三条独立的同伴交付。`contrast.py` 从每次选中的 JSON 程序重放半对比度观测。`multi/prepare.py` 保留原程序和原夹爪，另配四款新夹爪，每指两个指垫，五个种子各加 1,000,000。补测的 4 至 7 是该批次内的工具号。两批分别核对，不能按数字直接合并。

## 查阅原始结果

本机本次运行在 `build/wrist-branches.TV8vQCew/`。主批、机制对照、补测及其机制对照分别取 `results/main`、`results/repeat`、`multi/results/verified` 和 `multi/results/repeat`。`multi/results/main` 是本地进程通信被拒时仅生成输入的目录，不含练习，未计入。各次实际源文件由 `manifest.json` 索引，原件、逐次候选、状态、预测与计时只留在本地。`by_group.jsonl` 分解每个种子、工具和检查点。`summary.json` 的 `F-all` 仅列本次实际新跑的部分，比较完整预算时加回 `S-old`。单个步骤的 CPU 计入收件拷贝和摘要、载入、练习、导出，未计进程启动、评测端存档和真实网络。

同一环境可用 `eval/report.py FIRST --compare SECOND` 在两次主测完成后比较非计时记录。浮点库、归档格式和解释器版本可能影响逐字节复算。重跑的 CPU 时长应单独报告。
