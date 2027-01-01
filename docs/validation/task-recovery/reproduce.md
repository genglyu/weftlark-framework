# 从冻结材料复现搬运补救

在框架根目录运行，需要已检出的 `protocol` 子模块、项目 Rust 工具链与 Python 3 标准库。按[台架说明](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/README.md)仅运行审过的冻结版本。脚本会在本机运行这些程序。Python 语法检查和摘要核对不提供操作系统级隔离。

```sh
sh docs/validation/task-recovery/reproduce.sh
```

[入口脚本](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/reproduce.sh)生成新的 `build/recovery_review_*`，其中 `sources.txt` 依次指向首轮、三批复测、六例原件映射、六例对照、独立投影和 Rust 接收试验。它不会修改已提交的评分或启动设备服务。Cargo 依赖已备妥后可设置 `CARGO_NET_OFFLINE=true`。运行中不调用大模型。重放复用作者当时提交的程序、动作与问询，不能复现作者本身的创作过程。

| 阶段 | 工具 | 独立核对什么 |
| --- | --- | --- |
| 冻结程序重跑 | [台架](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/bench.py)、[配对复测](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/rescore.py)、[现场](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/examples/recovery_lab/field.py) | 首次动作与余额、公开输入和查询回信、逐步提议和状态 |
| 不运行策略的复算 | [物理规则](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/physics.py)、[逐步复查](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/audit.py)、[跨批配对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/seed_summary.py)、[直达条件](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/limits.py) | 轨迹、结果、费用、违规、挽回和退步。给 `limits.py` 的三批根目录参数追加 `--detail` 可以展开逐案记录 |
| 现场解释 | [首次干预](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/field_audit.py)、[逐例方案与程序对比](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/field_compare.py) | 对首次起点的局部反事实与实际补救分开，物理动作和观察序列分开 |
| 记录回放 | [投影](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/project.py)、[跨语言核对](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/crosscheck.py) | 原记录没有授权，另起受控分支独立观察并扣费。核对每份完整记录的 Rust 与 Python 结论 |
| 首次再接近之前 | [接收端试验](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/gated.py)、[Rust 示例](../../../examples/rust/wire/recover_pick.rs) | 在同一合成任务进程中逐次调用 V3。每次首次重新接近前向 Rust 发送接收端原件提取值，匹配后才逐步执行。另核撤销许可及缺失稳定保证 |

[最终检查](https://github.com/genglyu/weftlark-rust/blob/6bbb2d82e223c7742966d1deb2807e26155b1de7/docs/validation/task-recovery/verify.py)比较原始输入、受控轨迹和七项归档结果。每次运行先校验自己的原始记录摘要。CPU 负载会改变决策墙钟，含有这些时刻的轨迹与清单摘要也会变化。跨次比较排除相应时耗、随之变化的摘要及本地输出路径，保留逐案结果、费用和协议判定。

## 本次原始记录位置

这些路径相对框架根目录，仅留在实验机。其他工作副本直接运行上面的脚本。

| 记录 | 路径 |
| --- | --- |
| V1 与给定的 8 例 | `build/recovery_lab_wgodi7nh/` |
| V2 配对 | `build/recovery_rescore_43y_zseh/` |
| 六例原件与正式评分 | `build/recovery_field_l2mbsnu6/`、`build/recovery_field_score_4n9l3ti1/` |
| 早期漏计放置后复查，仅留作追溯 | `build/recovery_field_score_dnx4fgug/` |
| V1 至 V3 与固定策略 | `build/recovery_rescore_gzhyfc5m/{20261231,20270119,20270302}/` |
| 独立投影与 Rust 接入 | `build/task_recovery_projection_u5igg_ac/`、`build/gated_recovery_hs8wljt2/` |
| 工作区回归 | `build/recovery-api-check/check-pick-final.log` |
| 从头复现并比对七项结果 | `build/recovery_review_Fz2KWsWM/` |

每仿真拍是一个逻辑步骤。协议实例把一拍记为 1,000,000 ns，拍内另排采集和接收次序。该值没有实际设备时限的含义。
