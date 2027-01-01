# 二维滑台适配任务

每次命令前滑台回零。命令 u、v 和测得位置 x、y 使用相同整数单位。
每台机器人可能需要不同的定位补偿。你只有下方四台来源机器的观测。
请设计一个可迁移的 Python 程序，自行决定本机探测、拟合、独立见证和目标求解方式。
新机器命令每轴须为 [-100,100] 整数，目标每轴为 [-55,55] 整数。
两轴位置误差均不超过 4 才成功。每台最多六次拟合探测，另最多两次独立见证。
见证不得用于拟合。独立见证以预测与读数每轴差不超过 4 为通过依据，
缺测或无法预测时保留未知。读数可能缺失，见证也可能反对拟合。
不允许依赖新机器的隐藏参数、评分数据或外部输入。

请只返回 Python 源码，实现以下纯函数
- probes(sources) 返回事先选定的命令对列表，最多六对。
- fit(readings, sources) 根据本机拟合读数返回一层参数字典或 None。
- witness(params) 返回一至两对独立见证命令。
- validate(params, readings) 返回字符串 accept、reject 或 unknown。
- predict(params, u, v) 返回预测位置整数对，或 None。
- command(params, x, y) 返回整数命令对，或 None。
sources 是下表对应的机器列表，每项含 robot 和 observations。
每条读数为 [u,v,x,y,aux]，缺失位置为 None，aux 是额外记录列。
探测返回实际命令及读数，实际命令可能与请求不同。见证读数只传给 validate。
params 为一层 dict，键为字符串，值为有符号 i32 整数。缩放比例由你定义，
请用源码注释说明。程序仅可导入 math、fractions，只用确定性计算。
允许的内建为 abs、all、any、bool、dict、enumerate、float、int、len、list、
max、min、range、round、sorted、str、sum、tuple、zip、isinstance、set、
reversed、map、filter、next、type、divmod、pow。可使用 _ 变量。
禁止私有属性、双下划线名称、类、异常处理、with、global、nonlocal、del、raise，
不访问文件、网络、时钟或随机源。
评估方会在看候选前固定目标、测量判据和预算。请同时说明何时拒绝或保留未知。

## 来源观测

每行依次为 robot,u,v,x,y,aux。

```csv
robot,u,v,x,y,aux
source.0,-90,-80,-93,-75,30
source.0,-90,80,-109,96,17
source.0,90,-80,110,-116,19
source.0,90,80,95,57,30
source.0,0,0,1,-8,18
source.0,70,0,79,-26,30
source.0,0,-70,8,-83,28
source.0,30,55,28,42,25
source.1,-90,-80,-100,-117,31
source.1,-90,80,-61,67,25
source.1,90,-80,47,-71,13
source.1,90,80,86,111,37
source.1,0,0,-8,-2,12
source.1,70,0,52,14,27
source.1,0,-70,-25,-84,30
source.1,30,55,32,67,30
source.2,-90,-80,-64,-110,17
source.2,-90,80,-106,60,30
source.2,90,-80,109,-75,21
source.2,90,80,67,95,14
source.2,0,0,3,-9,37
source.2,70,0,70,7,25
source.2,0,-70,21,-82,38
source.2,30,55,17,56,12
source.3,-90,-80,-101,-62,36
source.3,-90,80,-82,108,18
source.3,90,-80,103,-94,21
source.3,90,80,121,74,21
source.3,0,0,11,8,38
source.3,70,0,91,-6,18
source.3,0,-70,4,-67,21
source.3,30,55,50,60,18
```
