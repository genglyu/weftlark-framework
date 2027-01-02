# From a clean checkout to a simulated write

[中文安装与裁剪](installation.zh-CN.md) · [中文接入指南](framework.zh-CN.md) · [Protocol walkthrough](https://github.com/genglyu/weftlark-protocol/blob/main/guides/getting-started.md) · [Roadmap](../ROADMAP.md)

Weftlark gives a local skill bounded authority over one resource. The skill can propose a command or ask for assistance. The platform owns the final write. A separate evidence path determines whether the task succeeded and whether the resource can be released.

The examples below use a simulated writer. They need no robot, model account, ROS installation or physics engine. Run them from a shell with Git, stable Rust and Cargo. For the optional tools use Rust 1.88 or newer and Python 3.10 or newer.

## 1. Start with the library

```sh
git clone https://github.com/genglyu/weftlark-rust.git
cd weftlark-rust
cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml
cargo build --offline --locked --release
tools/check.sh core
```

The [independent feedback app](../examples/feedback/README.md) prints 14 cases. In `slip` the sixth write compensates for lost motion. In `jam` the issuer revokes after three writes with no progress. In `same` a second reading shares the original sensor bias and leaves the outcome unknown. No protocol checkout or registry cache is needed. The app uses the optional [supervision library](../crates/supervision/src/lib.rs).

For a fixed device, start with [a two-axis Profile](framework.zh-CN.md#固定接线的双轴模拟设备) and the core alone. Each vector follows its own declaration order. If the last command was +5 and `max_step` is 5, proposing −1 fails with `StepLimit` because the difference is 6. Check workspace geometry separately.

After `Resource::step` inspect the phase and candidate. A successful step can leave no candidate or an older one. Keep driving the clock when waiting. A 100 ms pulse committed at 100 ms with a sample valid until 200 ms fails with `StaleSample` because the entire pulse must finish strictly before expiry. Check the remaining grant before resampling and advancing the sequence. See the [call-by-call recovery table](framework.zh-CN.md#这一拍没有写入怎么办).

The root is a library. A root build alone leaves no application to launch. The default `no_std` package has no third-party dependencies. Choose `Inline` storage when the application knows its capacities and `alloc` when it needs dynamic storage. Deployment limits belong to the application. The protocol has separate input and output dimensions.

For a sibling Cargo project, add the following to its manifest. Use a checkout at a known commit and record `git rev-parse HEAD` with the application.

```toml
[dependencies]
weftlark = { path = "../weftlark-rust" }
```

## 2. Trace a decision before writing an adapter

For a read-only explanation first, see [local lookup and the optional OpenAPI export](reference.md). The commands below exercise the real Rust adapter against independently recorded answers.

```sh
git submodule update --init --recursive
git submodule status -- protocol
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-replay
python3 -B protocol/conformance.py --case C1-01 --emit
python3 -B protocol/conformance.py --case C1-01 -- target/release/weftlark-replay
python3 -B protocol/conformance.py --case C4-01 -- target/release/weftlark-replay
```

The first build of the optional tools may fetch crates. Keep the protocol at the parent commit's recorded revision. A leading `+` in the submodule status indicates a different checkout. The source archive from GitHub omits submodule contents. Use the Git clone above for conformance work.

Both checks should pass. In `C1-01` the simulated device receives one write, independent evidence establishes success, and an exit record closes the resource. In `C4-01` the device acknowledges the command but evidence of the effect is missing. The correct answer to verification is `missing_proof` and the outcome stays `unknown`. To compare the complete replies, run the same case with `--expect` in place of `-- target/release/weftlark-replay`.

## 3. Decide where the extension belongs

| Goal | Start here | Check before integrating |
| --- | --- | --- |
| Add a skill | [LocalSkill and Frame](../src/runtime.rs), [two-resource example](../examples/rust/core/skills.rs) | Return a local decision or a request for assistance. Keep model calls and slow I/O outside the control callback |
| Add a device | [Platform](../src/runtime.rs), [Use 2](use2.zh-CN.md) | Give one endpoint ownership of the write. Bind observations to the correct clock, frame, resource and generation |
| Replace a service | [Component host](components.zh-CN.md), [downstream app](../examples/hotplug/README.md) | Reject stale calls, drain the retiring generation and track physical occupancy separately |
| Compare plans | [Grove](grove.zh-CN.md), [physics bindings](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md) | Keep simulated evidence in its own run. Recheck every selected proposal on current observations |
| Add a user interface | [Interaction](interaction.zh-CN.md) | Display state and submit requests through the host. Bind user actions to the decision they refer to |

In a platform adapter, `try_write` may return `false` only when the device was left untouched. An uncertain delivery needs reconciliation at the platform. Blindly retrying can repeat the physical action. Keep invoking `tick` on the trusted clock during silence. A `barrier` call alone cannot prove a stop or an exit.

## 4. Observe a replacement and a blocked exit

This optional walkthrough uses the Python providers and a pinned Rust application. Start from a separate checkout in a new shell. The earlier Rust-only steps need no Python package.

```sh
git clone --recurse-submodules https://github.com/genglyu/weftlark-python.git
cd weftlark-python
cargo build --locked --release --manifest-path rust/examples/hotplug/Cargo.toml --target-dir target
python3 -B examples/hotplug/run.py target/release/example-cell protocol/guides/extensions-ports.json
```

Look for `partial` to identify the member that actually wrote. Then find `rebound_pair` and `held`. The new pair can work while another resource remains held because the host still lacks exit evidence. The supervisor exchanges records with its child processes over standard input and output.

## 5. Reproduce a result

Record the framework commit, protocol commit, selected Cargo workspace, feature set and command. [Validation](validation.zh-CN.md) lists cache preparation and the checks for each layer. In the Python repository, `tools/check.sh current` includes a [RoboHarness probe](https://github.com/genglyu/weftlark-python/blob/main/examples/roboharness_probe.py) that binds a local Unix domain socket. In a restricted environment, check socket permissions if that test fails during setup.

For an unexpected decision, keep the input and output through the first differing event. Read [Contributing](../CONTRIBUTING.md) before sharing a trace. The framework can test an adapter's decisions in a replay. Device timing, physical response and independent safety mechanisms need their own evidence.
