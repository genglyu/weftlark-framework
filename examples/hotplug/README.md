# 给正在运行的应用增加能力

[接入口约定](../../protocol/EXTENSIONS.md) · [端口文件](../../protocol/extension-ports.json) · [Rust 宿主](../../crates/wire/src/membership/host.rs) · [运行记录与限制](../../docs/validation/hotplug/README.md)

这里有一个独立的 Cargo 应用和两个由用户编写的 Python 控制程序。应用需要把滑块移到 6 mm。它只指定端口、工位和时限。运行期间可以加入另一种控制程序、撤下原来的成员，再以同名新代次接入。应用进程保持运行。模拟电机的每次写入都经过 Rust 执行端。

## 跑一次完整的更换

从框架根目录用 Bash 或 Zsh 执行。需要 Rust 2024 工具链、Cargo 锁定的依赖、Python 3.10 或以上和已检出的协议子模块。请保持 Python 断言开启。无需模拟器、ROS 或设备。

```sh
cargo build --locked --release --manifest-path examples/hotplug/Cargo.toml --target-dir target
python3 -B examples/hotplug/run.py target/release/example-cell protocol/extension-ports.json
```

在输出中找 `partial`。组合中 A 已写一次，B 退出前没有写入。旧组合要保留这段历史。等退出证据收齐，`rebound_pair` 显示备用成员和新一代 B 接手后的读数。只有 C 的占用仍在 `held` 里。C 的进程已经结束，现场退出证据依然缺失。

也可以从仓库外构建应用，编译结束后才安装扩展，并让另一个实现独立核对每步。以下命令生成离线网页，`--save` 后的子目录必须尚未存在。

```sh
out=$(mktemp -d)
python3 -B -m tests.native.hotplug --save "$out/bench"
printf '%s\n' "$out/bench/flow.html"
```

在网页里点“拒绝旧回复”，再回到原始请求。两次回复都可以来自名为 B 的成员，绑定的组合和代次不同。拖动时间条可逐步检查独占资源。日志 `trace.jsonl`、`membership.json` 和 `usage.jsonl` 与网页同目录。

## 写自己的控制程序

下面的完整例子复用已编译的程序。只在临时目录创建一个新策略和一段接入配置。`300_000` 是合成时钟中的申报时延，单位为 ns。该值未经实测。`Bench.bind` 的第二个参数是测试期待的选择，传给解析器的需求由 `Bench.need` 构造。

```sh
work=$(mktemp -d)
cp examples/hotplug/{provider,run}.py "$work/"
cat > "$work/two.py" <<'PY'
from provider import serve

def step(position, goal):
    return max(-2, min(2, goal - position))

serve(__file__, 300_000, step)
PY
PYTHONPATH="$work" python3 -B - <<'PY'
from contextlib import ExitStack
from run import Bench

with ExitStack() as stack:
    bench = Bench(stack, "target/release/example-cell", "protocol/extension-ports.json", None)
    bench.join("D", 1, station=1, script="two.py")
    bench.bind("demo", ["D"], station=1)
    for ms in (1, 2, 3):
        bench.tick(ms)
        bench.commit("demo", "D")
        print(bench.positions("demo"))
    bench.host("retire", job="demo", pin=bench.bound["demo"]["pin"])
    bench.tick(4)
    bench.survey("demo")
PY
```

输出依次是 `{'D': (2, 1)}`、`{'D': (4, 2)}`、`{'D': (6, 3)}`。括号里的数是实读的模拟位置和这次绑定内的累计写入次数。与 [steady.py](steady.py) 和 [bounded.py](bounded.py) 比较，可以改变每拍的算法，同时保留端口语义。

## 自己实现一端

| 位置 | 实现责任 |
| --- | --- |
| [安装和发现](run.py) | 只启动本地明确安装的进程。用首次握手取得能力声明，核对实现、工位和资源。平台另给复核记录。发现退出时撤下这一代，沉默到期也要处理 |
| [端口适配](provider.py) | 从标准输入逐行收 JSON，向标准输出逐行回 JSON。首条按接入配置返回声明。随后按 `axis.increment` 接收任务、组合、实例、代次、序号、采样时间、当前位置和目标。只回请求摘要和 ±3 mm 内的整数增量 |
| [应用](src/main.rs) | 使用 `Host` 预选、复核和绑定依赖，只为原组合接收本次未消费的回复。`axis.pair` 依赖工位 1、2 及共享交接位，两个输出分别记录 |
| [最终写入](src/axis.rs) | 用 `Resource` 和 Use 1 在模拟写入端核实许可、观测、入口条件和时限。独立读取位置。要求完整的成员与占用退出证据后才能重用资源 |

`Host<H>` 可携带用户自己的驱动、进程或消息通道句柄。外部提供者不用链接框架。更换通信层时沿用同一语义，自己处理身份、时钟、延迟及故障。新端口需要双方理解其语义，已有接口无法自动解释未知设备。控制程序的摘要用于核对内容，不能代替安装授权。

这里采用单一可信宿主、同步调用、预装的本地程序和离散整数电机。进程退出在下一次调用前轮询，阻塞读取本身没有实时保证。真实接入需要独立处理失联、阻塞、监视中断和在途动作。`axis.pair` 允许部分写入。需要单一共同触发的应用见[联合工位接入](../../protocol/JOINT.md)。
