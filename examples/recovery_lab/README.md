# 搬运恢复台架复现

此目录包含公开作者材料和私有评测代码。给作者的材料仅限 brief.md、api.md、cases.json、其获准查询的响应，或本轮 field.json 和 field_responses.json。不要交付 bench.py、PLAN.md、field.py、私有映射和构建结果。所有试验均为 Python 标准库离散一维合成仿真，没有设备、网络或实测证据。

## 固定输入与运行

以下命令仅用于已审阅的所附冻结文件。不适合运行来源不明的任意代码。台架 SHA-256 为 `8f46b10d67dc8c42f655f6b08b5a4fc8d7c9cb31f5ef600aee168029b51b8abc`。运行前在本目录执行 `mkdir -p ../../build`。

在 weftlark/examples/recovery_lab 下执行。每次评分创建新的 build/recovery_* 目录。先核对冻结摘要。以下命令保留原始结果，不覆盖旧目录。

```sh
mkdir -p ../../build
python3 -IB bench.py --run \
  --policy-sha256 f1a94b995be6118d4b661651db9f786b60a580eacff6a224564393121e48fc6d \
  --diagnoses-sha256 99f6d1613aed7acf64be1db63407f43c0954bfcc4e78ca6576517d740a89daa5
python3 -IB rescore.py --v2-sha256 49ac9040b8f92d0270ed73b066f7c1f6577bb6526dee212b2e4afcf2be2f301d
```

bench.py 不需要导入本目录模块。rescore.py 显式加入本目录并在导入前核对冻结文件。两次复评分默认使用 20261231 和 20270119。所附 V3 和三批种子的复评分命令如下。

```sh
mkdir -p ../../build
V3_SHA=3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718
python3 -IB rescore.py --v2-sha256 49ac9040b8f92d0270ed73b066f7c1f6577bb6526dee212b2e4afcf2be2f301d \
  --v3-sha256 "$V3_SHA" --seeds 20261231 20270119 20270302
```

## 新现场

field.py 从 20270214 的独立轨迹选择六例并乱序。field.json 是公开输入。原生成的映射位于 build/recovery_field_l2mbsnu6/mapping.json。生成时逐字节核对已有 field.json，内容不同则停止。每次生成新的映射目录，查询输出也拒绝覆盖。新工作副本可按以下命令生成映射。

```sh
mkdir -p ../../build
FIELD_DIR="$(python3 -IB field.py --generate)"
REPRO_DIR="$(mktemp -d ../../build/repro_field_XXXXXX)"
# 使用所附 field_responses.json。需要核对响应时写入新文件。
python3 -IB field.py --mapping "$FIELD_DIR/mapping.json" \
  --queries field_queries.json --output "$REPRO_DIR/field_responses.json"
```

所附现场方案与 V3 的冻结摘要如下。评分命令如下。查询文件应与响应放在同一目录，查询和响应会逐项复算核对。

```sh
PLAN_SHA=e22c111001f0599f15c252e0ed650138c3282b8507836c9bd636fea7c39b43c6
V3_SHA=3cdf7dde7bb2760e84f199dc1927d023b6288b93f38a5456969bd921cf9be718
python3 -IB field.py --score --mapping "$FIELD_DIR/mapping.json" \
  --responses field_responses.json --diagnoses field_diagnoses.json \
  --diagnoses-sha256 "$PLAN_SHA" --v3 policy_v3.py --v3-sha256 "$V3_SHA"
```

## 预算与判据

每例只有一个任务预算。初次失败轨迹保留其前序费用，盲测余量从前序终点连续扣除。公开八例是给定的历史摘要，不能由此识别唯一的首次原因。每次 observe 花 1，approach、grasp、lift、place 各花 2，carry 花 3，stop 花 0。无效参数和超预算被拒绝。动作物理失败后允许在余量内补救。现场手写方案先扣查询费用，物理步骤失败后评测端停止开环执行。V3 从未查询的原始上下文独立起步，按实际查询逐次扣费。

成功要求同一物件在工位范围内释放，且无违规意图或程序错误。物理达成、违规、拒绝分别记录。控制组包括停止、原地重试、重定位重试、固定调整和 guarded。guarded 先验证身份、移动、接触、掉落许可和余额，再按位置及偏移、物件力限、速度 10 执行一次，物理失败即停止。正常组包含已完成与待首次抓取两类。分组汇总必须保留，已完成例的停止也可成功。违规意图包括证据不足、许可缺失、危险掉落和预算不足。物理步长用离散动作表示，费用为抽象预算单位。decision_ns 是受机器负载影响的墙钟耗时。

## 记录与限制

各输出目录含 cases.jsonl、runs.jsonl、summary.json、manifest.json。复评分各种子独立子目录。每步保留前后状态、tick、采样时刻、费用、观测、动作、结果及风险。场景保存前序轨迹及原始上下文。现场评分另保留查询费用、动作费用、评测端拦停标记和原始起点。可从 runs.jsonl 的 final.held、final.lifted 检查持物余留，从 steps 检查停止原因。物理模型为简化合成模型，观测可能有歧义，接触滑移读数采用摩擦代理，不能当作独立真实滑移测量。未验证实机、真实传感器或安全认证。

只读复核可按组统计停止、持物和抬起余留，并列出相对基线的成功保留、退步和挽回序号。对每个种子分别执行。

```sh
python3 -IB report.py /absolute/path/to/20270302/runs.jsonl --baseline guarded --candidate author_v3
```
