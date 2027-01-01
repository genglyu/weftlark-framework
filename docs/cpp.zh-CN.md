# C++ 对照实现的设备和技能接入

[项目入口](../README.zh-CN.md) · [语言支持路线](../ROADMAP.md#语言支持路线) · [协议 0.2](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md) · [C++ 接口](../cpp/include/weftlark/runtime.hpp) · [完整示例](../examples/cpp/skills.cpp) · [验证记录](validation.zh-CN.md)

官方框架已迁移到 [Rust](framework.zh-CN.md)。本页保留 C++ 对照实现及现有接入方法。C++ 运行时把**提议动作、最终写入、物理验收**交给不同的接口。它可以全程使用固定程序。模型推演、训练和外部任务板可以单独部署。第三方框架按[协议](https://github.com/genglyu/weftlark-protocol/blob/main/SPEC.md)实现同一组行为即可参加回放检查。

**源码路径迁移。** 从检出树直接引用头文件的构建请改用 `-Icpp/include`，对照源码在 `cpp/src/`，本地配套工具在 `cpp/tools/`。根 `CMakeLists.txt`、安装后的 `#include <weftlark/runtime.hpp>` 和 `weftlark::runtime` 保持不变。

## 先看一次控制权切换

[双资源示例](../examples/cpp/skills.cpp)里，手部和底盘各有自己的局部程序。两者在合成时刻 7 发现条件不明，暂停并各自发出求助。手部的求助到 25 过期，底盘到 42 过期。默认仲裁器优先选择手部。唯一的建议方按次处理，之后退出。时刻 22 以后两个程序都能独立提出下一拍。数字只用于验证先后关系。

| 时刻 | 手部 | 底盘 | 谁持有普通写入权 |
| --- | --- | --- | --- |
| 0–2 | 接单，第一拍 | 接单，第一拍 | 每个资源各自的执行端 |
| 7 | 等待 | 等待 | 两路暂停普通动作 |
| 9–12 | 收到建议，重新观测和确认，再提交 | 继续等待 | 手部恢复后仅手部可写 |
| 15–18 | 本地执行 | 独立复核，恢复 | 两个执行端各管自己的资源 |
| 22–23 | 第三拍 | 第三拍 | 无需额外建议 |
| 30–31 | 交还，持握未知 | 交还，合成到站验收成功 | 两个委托都已关闭 |

上层可以给出不同解法。若仍在原目标与权限内，局部技能复核后提出新候选。若要更换目标，授权方撤销旧委托，平台处理在途动作，取得退出证明后用更高代次重新委托。已经生效的动作有物理后果。禁止用旧代次补发或把一条建议解释成新授权。

## 用仿真验证控制权

[推送实验](simulation.zh-CN.md)让一个模型推演候选程序，局部技能持有减速规则，独立仪表检查工件。接线时可对照[通道与角色映射](../weftlark/sim/gate.py)和[平台推进顺序](../weftlark/sim/episode.py)。传入 `--native build/full/weftlark-replay` 可选择 C++ 对照程序，实验每拍只对其放行的设定值推进一次动力学，等待时由本实验平台保持上一设定值。任何一次仿真结束都不解除物理资源的交还义务。

## 接入一个设备

1. **划分冲突资源。** 每个可能互相覆盖的执行器组只有一个最终写入点。同一 `Runtime<N>` 拒绝重复注册同名资源，容量在编译期确定。它无法发现其他进程、第二个运行时或厂商程序的旁路。部署方负责封闭这些路径。所有注册资源使用同一受信单调时钟。异域采样经过有误差上界的换算后才可使用。
2. **声明真实能力。** [Profile](../cpp/include/weftlark/types.hpp) 绑定资源、能力标识、时钟、坐标系、环境版本、连接代号、代次下界、技能、周期、寿命、独立的 `inputs` 输入表与 `axes` 输出表。短向量使用内联空间，更大的向量和长名称可能分配内存。C++ 对照只用于有足够内存的离线试验，部分 `noexcept` 路径在耗尽内存时可能终止。`Values` 使用整数轴单位，转换和量化必须可核对。技能版本或能力不匹配会被拒绝。0.2 中每个资源固定一个能力组合。启动前确认初始设定、代次持久化和设备可接管条件。
3. **实现 `Platform`。** `try_write` 只在最终提交检查通过后调用。返回真表示提交成功，返回假必须能确认完全未写入。后者触发 `write_failed` 并进入退出。`on_barrier` 在等待和退出时通知平台。对有未决下发、可能失联或内部排队的设备，接入前还需要解决最终阻断和不确定下发的记录。不能把这类情况强行映射成布尔成功或失败。
4. **创建并持有运行时。** `runtime.bind(profile, platform, audit)` 返回一个稳定的 `Resource*`，失败返回空指针。`Audit*` 可省略。平台、记录器和运行时必须覆盖调用期。每个运行时由一个有序事件循环驱动。调用者负责串行化，禁止跨线程并发修改。回调中重入同一资源会被拒绝。
5. **绑定来源和时间。** `Input{at_ns, role, key}` 中的角色由已授权的通道决定，`key` 含资源、任务和代次。回放中来自文件的角色只用于模拟。实际接入时重新读取执行端时间。`receive` 不提供联网或鉴权。`tick(now)` 必须在没有输入时也按期调用，`deadline()` 返回最早需要处理的委托或求助期限。没有后台定时器。
6. **保留证据。** 在 `Audit::record` 中把输入、类型化事件和结果复制到应用管理的有界缓冲区，慢速存储移出控制路径。要另存能力、校准版本、原始测量、审核条件和丢失记录。`Audit` 观察进入 `receive` 的事件。外部解析失败、局部策略内部计算和未产生事件的决策由调用方另记。

## 接入一个技能

### 在接收端绑定来源

需要区分预测、历史回放、仿真执行和实际设备时，在可信适配器内预先绑定[运行与来源](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/scope-v1.md)。如 `weftlark::Scope scope{"simulation", "trial.1"}`。外部输入由通道提供 `Origin`，先调用 `scope.check(origin, event)`，仅当返回空字符串时再进入 `receive`。初始化对应 `Role::issuer`。所有回复和归档都要保留接收端环境与运行标识。基础 `Runtime` 可以单独使用，只有显式接入此检查的入口才提供跨运行隔离。设备接入还需验证通道身份及其他写入路径。

### 在局部执行程序

实现 `LocalSkill::identity` 和 `decide`。`Frame` 提供当前委托、最新有效观测、上次已提交指令、序号和复核中的建议。回调只能在调用期间使用这些引用。未观测或过期时指针为空，收到测量还要检查 `clear`。回调返回 `Propose`、`Ask`、`Resume`、`Finish` 或 `std::monostate`。最后一项表示本次无新事件，不会主动取消已有候选。

```cpp
// The event loop retains a copy of the Key accepted for this job.
const auto decision = lane.step(now_ns, job, provider);
if (decision.ok()) {
    if (auto pending = lane.pending()) {
        // Only the final writer performs this part, with a new reading of local time.
        const auto result = lane.receive({read_clock(), weftlark::Role::writer, job},
                                         weftlark::Commit{pending->seq});
        record_result(result);
    }
}
```

上段是调用顺序，`read_clock` 和 `record_result` 由应用提供。正式代码见[双资源示例](../examples/cpp/skills.cpp)。最终写入检查以当时的时效和上一次成功提交为准。候选变旧、被后续观测替换、收到否决或委托退出后均不能提交。一次成功的 `step` 也可能只发出了求助或完成复核，不能据此认定产生动作。

**技能存放在提供方。** [Program](../examples/cpp/skills.cpp) 持有局部程序表，[Follow](../cpp/tools/follow.hpp) 展示可替换的简单规则。上层可以设计、演示或离线训练一个新版本，再通过领域评估将它部署给局部提供方。更换建议方无需重新下发每一拍。重新授权不会清空提供方持有的程序。版本更新、练习数据、发布与回退由应用管理。示例没有进行学习或证明技能已经熟练。

### 多个技能同时求助

`runtime.select<1>(now)` 推进所有资源的时钟并返回至多一个待回答请求。`select<2>` 可取两个。默认按最早截止排序，同期限按注册顺序。自定义排序函数可基于风险或经验，但必须有界、无副作用，满足严格弱序。它只能影响挑选顺序。

返回的是请求快照，调用本身不占用名额。异步求解器需要按 `(resource, task, generation, request)` 去重并自行限制在途请求数。到期、撤销和换代仍由资源执行端检查。`advise` 只能进入复核阶段，建议到达后要有新的实测依据和明确 `resume`。高耗时模型应在控制循环之外计算。

## 用 clang-repl 试验

已用 `clang-repl` 21 验证。可以设置 `CLANG_REPL=/path/to/clang-repl`。从框架仓库启动 `tools/repl.sh` 后逐行输入下列内容，也可以直接运行 `tools/repl.sh < tools/revoke.repl`。

```cpp
#include "lab.hpp"
using namespace lab;
Rig r;
r.send(0, r.grant);
r.send(1, Observe{{"mono","M12",1,0},1,true,{0}});
r.send(2, Propose{1,1,10,{10}});
r.send(3, Revoke{});
r.send(3, Commit{1});
```

最后一行返回 `wrong_phase retiring revoked unknown writes=0 barriers=1`。新建另一个 `Rig` 并省去撤销行，可观察一次写入。`%quit` 退出。

修改 [follow.hpp](../cpp/tools/follow.hpp) 后重新运行 `tools/repl.sh < tools/skill.repl`。多行声明放在头文件中，每条输入只保留一条完整语句。[lab.hpp](../cpp/tools/lab.hpp) 在会话中编译与库相同的源文件，专用于交互试验。正式构建只链接库，性能测试使用编译后的发布版本。

## 在其他工程里使用

新配置默认只构建运行库。要复用旧构建目录，显式指定选项以免沿用缓存。以下安装不要求协议检出或 Python。

```sh
cmake -S . -B build/lib -DBUILD_TESTING=OFF -DWEFTLARK_BUILD_EXAMPLES=OFF \
  -DCMAKE_BUILD_TYPE=Release
cmake --build build/lib --parallel
cmake --install build/lib --prefix "$PWD/build/install"
```

示例可以单独构建和安装。普通安装保留原来的 SDK 文件范围。启用 CTest 另加 `-DBUILD_TESTING=ON`，需要协议子模块和 Python。

```sh
cmake -S . -B build/demo-cpp -DWEFTLARK_BUILD_EXAMPLES=ON
cmake --build build/demo-cpp --target weftlark-demo
cmake --install build/demo-cpp --component examples --prefix "$PWD/build/demo"
build/demo/bin/weftlark-demo
```

在消费项目配置时提供 `-DCMAKE_PREFIX_PATH=/absolute/path/to/build/install`，并在其 `CMakeLists.txt` 中加入

```cmake
find_package(weftlark 0.2 CONFIG REQUIRED)
target_link_libraries(my_controller PRIVATE weftlark::runtime)
```

只需 `#include <weftlark/runtime.hpp>`。也可以用 `add_subdirectory` 后链接相同的目标。核心无第三方库依赖。

其他语言可参考[独立实现协议的方法](framework.zh-CN.md#自行实现协议)。
