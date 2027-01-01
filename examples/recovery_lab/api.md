# 公开接口

## 输入

cases.json 为事件数组。每项含 id、target、station（mm）、budget、observations、history。目标引用只标识任务目标，不能证明现场身份。history 项为 {"action": {...}, "result": {...}}。首次历史是已经发生的尝试摘要，失败原因仍需核实。budget 是当前余额，首次费用已扣除。

## 观测

每项观测花费 1。字段如下，null 或缺失表示无有效证据。

| 名称 | 返回值 |
| --- | --- |
| pose | x（mm）、confidence（0 至 1）、seq（采样序号） |
| contact | force（N）、slip（滑移读数或 null）、offset（mm 或 null）、valid |
| motion | last（最近状态）、lifted（是否抬起）、held（是否夹持） |
| identity | match（yes 或 unknown）、valid |
| surface | mu_low、mu_high（摩擦系数区间）、offset（mm）、stiffness（相对刚度）、max_force（N） |
| permission | move、drop、contact（许可布尔值） |

观测只描述采样时刻。动作改变状态后旧观测仍留在 observations 中，必须结合 history 判断时效，必要时重新观察。observe 的结果含 status、view、value，value 替换该观测的旧值。动作结果中 status 为执行状态，动作回执不能单独证明物理完成。初次批量求证每事件至多一次，每项耗 1，返回余量已扣费。请求文件 queries.json 为对象，例如 {"E01":["identity","pose"]}。各事件内观测名不可重复。

## 动作

| op | 参数 | 费用 |
| --- | --- | --- |
| approach | x，mm | 2 |
| grasp | force，N，正数且不得超过物件力限 | 2 |
| lift | 无 | 2 |
| carry | x，mm，speed，mm/s 正数 | 3 |
| place | 无 | 2 |
| observe | view，六种观测名之一 | 1 |
| stop | 无 | 0 |

数值须为有限数。动作返回 {"status": "…"}，观测额外返回 view、value。可能出现 miss、weak、slipped、dropped、force_limit、unsafe_speed、unsafe_place、permission、busy、no_contact、not_lifted、speed、misplaced、placed、ok、stopped。无效操作、参数和预算不足可返回 rejected 并附 reason。不可依赖拒绝来探索危险动作。执行后 history 追加 action/result，budget 扣实际费用，observations 只刷新本次 observe 的项。停止后不得再发动作。预算不能借用或重置。身份不明、许可缺失或预算不足时停止。允许请求新观测，余额要覆盖后续必要动作。没有掉落许可时不得冒险搬运。

## 交付格式

diagnoses.json 是对象，键为事件 id，每项含 diagnosis、uncertainty、evidence（引用公开观测字段或历史序号）、plan（动作数组）。可明确写无法区分的原因与停止条件。逐例方案从批量求证后的状态独立执行。policy.py 导出 choose(ctx)，每次只返回一个动作字典。ctx 仅含 id、target、station、budget、observations、history。每次运行会追加动作与结果，再调用策略。

策略用 Python 3 纯函数。允许函数定义、局部变量、字面量、字典和列表读取、条件、比较、布尔与基本算术、for 循环、return。可用 len、min、max、abs、range 和字典 get。不得导入模块、访问文件、网络、系统时钟、随机源或隐藏状态。不得修改 ctx、使用全局可变状态或执行动态代码。未知信息可用 observe 或 stop 处理。
