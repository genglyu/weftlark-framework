# Weftlark · 织翎

[First integration](docs/quickstart.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [MIT license](LICENSE) · [Third-party materials](THIRD_PARTY.md)

[简体中文](README.zh-CN.md) · [Protocol on GitHub](https://github.com/genglyu/weftlark-protocol) · [References](https://github.com/genglyu/weftlark-protocol/blob/main/research/references.md) · [System design](docs/architecture.md) · [Integration guide in Chinese](docs/framework.zh-CN.md) · [Validation](docs/validation.zh-CN.md)

**Weftlark is a language-independent protocol. This repository is the recommended Rust implementation.** A local skill proposes an action or asks for help. The resource checks the current authority, observation and limits again at commit. Dispatch, acknowledgement, physical effect and independent acceptance remain separate.

| Goal | Start here |
| --- | --- |
| Follow one action | [Control and evidence flow](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md) · [Replay success and missing proof](docs/quickstart.md) |
| Build an integration | [Minimal Rust build](#build-and-run) · [Replace a device](examples/hotplug/README.md) · [Inputs and outputs](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md) |
| Query a case with an agent | [AGENTS.md](AGENTS.md) · [llms.txt](llms.txt) · [Local lookup and HTTP export](docs/reference.md) · [OpenAPI](docs/openapi.json) |
| Check a guarantee | [Protocol mathematics](https://github.com/genglyu/weftlark-protocol/blob/7c6974bf0d8d9cf3ed77f7ecc0dfe76d19ebbfb5/FORMAL.md) · [Rust verification, bounds and examples](docs/verification.md) |

[Guide index](docs/README.md) · [Repository layout](CONTRIBUTING.md#文件结构与依赖方向) · [Naming extensions](docs/naming.md) · [Language roadmap](ROADMAP.md#语言支持路线)

From a checkout with the protocol initialized, run `python3 -B protocol/reference.py --case C4-01`. The device acknowledged the command. Why is the outcome still unknown? Look at the last reply's `code`. This query reads fixtures only.

Use the [pinned submodule](protocol) for reproduction. Run `git submodule update --init --recursive` after cloning and read the matching files under `protocol/`. General links to the protocol’s main branch may lead to a newer version.

Use `tools/check.sh current` for routine development. See the [maintenance decisions](docs/decisions.zh-CN.md) and [check groups and record index](docs/validation.zh-CN.md) in Chinese. [Past measurements](docs/validation-history.zh-CN.md) apply to the versions and conditions in each study.

The optional [Rust component host](crates/component/src/lib.rs) implements [Component 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/component-v1.md). [Swap a wrist camera](examples/rust/component/wrist.rs) while a consumer has work in flight. See the [guide](docs/components.zh-CN.md) and [runtime comparison](docs/validation/components/README.md) in Chinese.

[Weftlark Grove](docs/grove.zh-CN.md) compares policies in discrete-event worlds. [MuJoCo and PhysX in Omniverse Kit](docs/engines.zh-CN.md) handle full physics simulations. Compare nesting strategies in an offline interactive replay, then inspect the [blinded routing study](docs/validation/grove/README.md) and [Abstraction 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md).

Try [Grove Crossing](examples/crossing/README.md) as a headless batch or a standalone low-poly 3D scene. Choose when to scout, branch from the same decision and compare delivery times. The [optional view crate](crates/view/src/lib.rs) also serves ordinary applications through A2UI panels. The host reviews every intent.

<details>
<summary>Integration examples and results from individual studies</summary>

Follow the [information flow](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md) from a task to a write and its evidence. [Independent extensions](https://github.com/genglyu/weftlark-protocol/blob/main/guides/extensions.md) can join and leave a running host. The [downstream example](examples/hotplug/README.md) loads user-supplied processes without editing the framework. [Results and a replay guide](docs/validation/hotplug/README.md) cover membership loss, first use and outstanding claims.

The [read-only peer example](docs/peer.zh-CN.md) uses `Host::inspect_selection` to check the selected routes without exposing device handles. [Two similar workstations](docs/validation/peer/README.md) show why an independent witness must be checked against the original acquisitions and shared physical dependencies. A conditional hypothesis confers no authority to move.

The [asynchronous assistance example](docs/assistance.zh-CN.md) follows a tray from a peer observation through independent custody, a separate local action and order verification. A route has its own release history. The [offline replay](docs/validation/assistance/README.md) compares two schedules with the same number of timely reads and different order totals.

The [multi-port inquiry example](docs/inquiry.zh-CN.md) pairs partial observations, checks visibility and uniqueness separately, and tracks the original station reservation. In the [offline comparison](docs/validation/inquiry/README.md), fixed and rotating priorities serve the same number of requests. Only one of them leaves a member waiting in every batch.

[Restoring a peer's view](docs/visibility.zh-CN.md) tracks when a helper accepts a job, when an independent witness verifies its exit and when the requester can use fresh local observations. The [offline replay](docs/validation/visibility/README.md) shows how a matching copy can hide an obstacle and how to check a Use 2 start time against the original task.

The optional [Use 2 profile](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v2.md) separates continuous evidence through the last cancellable check, protection up to irreversible use and the actual writer record. The [Rust host](crates/wire/src/membership/host/guarded.rs) checks each selected port, including shared upstream dependencies. The [guarded writer](crates/wire/src/membership/host/guarded/writer.rs) binds this decision to the pending C3 action and checks C4 evidence against the device's action interval. See the [integration guide](docs/use2.zh-CN.md) and [offline cases](docs/validation/usage/README.md).

[Code-based skill evolution](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md) connects program synthesis to local validation and version selection. See [research sources](https://github.com/genglyu/weftlark-protocol/blob/main/research/program-sources.md) and the [offline audit of two 365-byte programs](docs/validation/programs/README.md).

[Routine 1](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/routine.md) composes local actions with a bounded rule table. A [Rust example](examples/rust/wire/routine_pick.rs) separates dispatch, measured execution, local outcome and independent task inspection. The [paired replay](docs/validation/routines/feedback/README.md) checks a rule revision against missed picks and premature completion.

[Choosing a forecast method](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/methods.md) uses one [Rust reviewer](src/rehearsal.rs) for a sliding tool and a serial job queue. The [offline comparison](docs/validation/methods/README.md) shows when a cheap calculation is enough, when it wastes the remaining budget and when the inputs cannot resolve the question.

The [language-independent protocol](https://github.com/genglyu/weftlark-protocol) has its own repository and release cycle. This checkout pins it under `protocol/`. Third parties can use the [conformance runner](https://github.com/genglyu/weftlark-protocol/blob/main/conformance.py) without Cargo. The [C++ runtime](cpp/include/weftlark/runtime.hpp) stays available for comparison. The [independent Python peer](examples/python_peer.py) and Python research package remain usable.

**Protocol 0.2** derives the size and order of observations and actions from independent [input and output tables](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md). A single signal can drive a whole hand. Multiple sensors can guide one joint. Drivers must admit the complete resource before execution. Old 0.1 traces require the corresponding historical checkout.

[Internal simulation](docs/validation/rehearsal/README.md) uses existing MuJoCo and Omniverse Kit / PhysX environments in separate execution and prediction roles. The same example covers a wrong prior, repeated assistance, abstention and local memory with a reviewable rollback.

A [robot workspace](docs/harness.zh-CN.md) lets a coding harness such as Codex create new diagnostic tools and motion strategies. In a [two-slide simulation study](docs/validation/authoring/README.md), local providers practiced with the resulting motion tables, passed separate checks and ran after removal of the authoring workspace.

The [Robo Harness survey](docs/harness-safety.zh-CN.md) maps independent checks to Weftlark. A [Rust example](examples/rust/wire/plan_review.rs) reports a collision along a proposed segment or insufficient time coverage. A [MuJoCo comparison](docs/validation/reaction/README.md) separates decision latency, action timing and independent acceptance.

The optional [Codex CLI adapter](weftlark/codex.py) accepts a single scoped reply in a supervisory process. [Live calls and offline reproductions](docs/validation/codex/README.md) cover visual advice while physics advances and an offline tool generated from three step responses. [Follow-up simulations](docs/validation/codex/local.zh-CN.md) measure when local skills interrupt a task, practice again or switch between learned versions. The Rust core has no dependency on a model or network service. [Replay the records](tools/check_codex.sh) without a Codex account.

[Codex-designed monitors](docs/validation/codex/guard/README.md) run locally against the same learned motions as the handwritten controls. The [offline comparison](tools/check_guard.sh) measures warning time, unnecessary interruptions, actual recoveries, later performance and practice cost separately.

The [visual arm experiment](docs/validation/visual/README.md) separates direct numerical advice, feedback code written mid-task and a local probe for an unknown joint direction. Simulation pauses while waiting for a reply. Task acceptance and the accuracy of the predicted motion are scored separately.

In a [follow-up with advancing physics](docs/validation/attention/README.md), an inverted joint and an external load produce identical first images. A [pre-action prediction](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/residual-v1.md) can trigger a request for help. A local provider can learn when a previous correction may apply and test it with a permitted motion before reuse.

The optional [Capability 1 profile](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md) resolves installed drivers, verified operating ranges, services and retained skills into one typed wiring plan. The [Rust resolver](crates/wire/src/capability.rs) runs before Lock 1. A [per-use dependency check](src/capability.rs) permanently vetoes a lost or replaced path. The platform supplies discovery, trusted reviews and the physical interlock.

[Capability Set 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-set-v1.md) tracks the commitments of each receiver across revisions. The [Rust checker](crates/wire/src/capability/set.rs) separates local changes and withdrawals from capabilities offered only by a donor, then matches a pinned entry against a current snapshot. The [offline archive](weftlark/capability_set.py) can export readable diffs to Git with optional source text.

In the [MuJoCo peripheral study](docs/validation/peripherals/README.md), the same optical catch application used a switch or a three-channel range sensor through two automatically selected conversions. All 336 paired comparisons per batch retained the original decisions, motion and verdicts. Removing an active device required a new binding even with a spare available. [Replay a real inventory from the simulation](docs/validation/peripherals/catalog.json) with `cargo run --manifest-path crates/Cargo.toml --locked --release --bin weftlark-capability < docs/validation/peripherals/catalog.json`.

</details>

## Build and run

Stable Rust and Cargo suffice for the default `no_std` library. It builds with an empty registry cache and no protocol checkout, Python or example sources.

```sh
git clone https://github.com/genglyu/weftlark-framework.git
cd weftlark-framework
cargo build --offline --locked --release
```

[Components](crates/Cargo.toml) and [examples](examples/Cargo.toml) have their own Cargo workspaces and locks. See the [installation guide](docs/installation.zh-CN.md) for library dependencies, selective CLI installs and offline preparation. Install just one example with its required feature.

```sh
cargo install --locked --path examples --features core --example skills --root "$PWD/build/demo"
build/demo/bin/skills
```

In the [two-resource example](examples/rust/core/skills.rs) a hand and a mobile base request help at once. The hand has the earlier deadline. Each provider must check a fresh observation before resuming. The base succeeds while the grip remains unknown even after release.

<details>
<summary>Package and protocol feature index</summary>

| Package | Use |
| --- | --- |
| [weftlark](src/lib.rs) | `no_std` library with no external dependencies. Choose allocation-free `Inline<OUTPUTS, INPUTS>` or opt in to `alloc` for dynamic buffers and resource tables. Implements delegation, local feedback, attention, commit, revocation, auditing, evidence checks and optional [Scope 1](src/scope.rs). |
| [weftlark-wire](crates/wire/src/lock.rs) | Shared offline codec and [Lock 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/lock-v1.md) installer. Use `weftlark-lock` for preflight, [Endpoint](src/binding.rs) for typed delivery, and the [Python archive](weftlark/lock.py) for local version history. |
| [Sampling 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md) | [Allocation-free checks](src/sampling.rs) of measurement readiness and time left to intervene. [Python](weftlark/sampling.py) can audit multiple snapshots of the same exposure. See [hand experiments](docs/validation/sampling/README.md). |
| [Choosing what to measure](https://github.com/genglyu/weftlark-protocol/blob/main/examples/decisions/discrimination.md) | [Compare predictions](src/sampling/discrimination.rs) for a decision and review an actual measurement. A [paired simulation](docs/validation/recovery-pairs/README.md) starts with identical observations and different outcomes. |
| [Transition 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/transition-v1.md) | [Supervise local feedback](src/transition/guard.rs) while awaiting advice. Reserve time for recovery and require measured takeover within one grant. [MuJoCo and PhysX study](docs/validation/transition/README.md). |
| [Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) | [Rust receiver](crates/wire/src/forecast.rs) and [Python orchestration](weftlark/forecast.py) for optional, bounded model rollouts with no authority to write. |
| [Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) | [Export a workspace](weftlark/authoring.py) and check returned artifacts with the [Rust receiver](crates/wire/src/authoring.rs). A receipt grants no execution or promotion rights. |
| [Learning 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md) | [Review, select and roll back](weftlark/learning.py) a local behavior. Require evidence of applicability for reuse. Export the small history records as Git branches if needed. |
| [Collective 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md) | [Transfer and merge](docs/validation/collective/README.md) portable skills, fit each body separately and qualify groups against joint evidence. |
| [Satisficing and coverage](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/coverage.md) | [Choose a qualified plan](src/coverage.rs) using only evidence available at decision time. [Compare retained plans](crates/wire/src/collective/coverage.rs) on paired results, separating a fixed choice from hindsight bounds. |
| [Learning from help](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/achievement.md) | [Track first successes, restorations and losses](src/achievement.rs) across practice versions. [A paired placement study](docs/validation/achievement/README.md) compares helper selection rules on fresh tasks after assistance is withdrawn. |
| [Identification 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/identification-v1.md) | [Freeze a receiver's fitted parameters](crates/wire/src/identification.rs) before opening fresh witnesses. A [blind slide study](docs/validation/identification/README.md) tests a generated recipe and its coverage limits. |
| [Recovery 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/recovery-v1.md) | [Review a new attempt](src/recovery.rs) with the original goal, deadline and obligations intact. A [blind pickup study](docs/validation/task-recovery/README.md) tests a reusable procedure. Compare [sampling times](docs/validation/recovery-evidence/README.md) and [when generated programs ask for help](docs/validation/recovery-discovery/README.md). |
| [Sharing within a collective](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/sharing.md) | [Look up portable entries](examples/rust/wire/share_catalog.rs), deduplicate relays, check bytes on demand and flag transfers that would erase local work. |
| [Nested missions](docs/mission.zh-CN.md) | [Local coordination trials](docs/validation/swarm/README.md) separate member outcomes, group assessment, shared resource release and neighborhood requests. |
| [Industrial AGVs](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md) | [Deterministic behavior tree and review gate](weftlark/industrial.py). Every change requires independent human approval before use. |
| [weftlark-replay](crates/replay/src/main.rs) | JSON Lines process using `std`, serde and a simulated writer. The `--scope RUN` receiver binds to a single simulation run. |

</details>

To use the core library from a sibling Rust project, add this dependency.

```toml
[dependencies]
weftlark = { path = "../weftlark-framework" }
```

Start with [Platform and LocalSkill](src/runtime.rs). Call `tick` on a trusted monotonic clock even when no messages arrive. Keep slow work outside all callbacks. Use [Registry](src/registry.rs) for multiple resources sharing a clock. A [Scope](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/scope-v1.md) check must happen before advancing time. Protect every other path to the physical device separately.

## Iterate and compare

Use `tools/check.sh core` for core checks alone. Full conformance needs the pinned protocol checkout, Python 3.10+ and the locked component dependencies, which require Rust 1.88 or later. See [offline preparation](docs/validation.zh-CN.md).

```sh
git submodule update --init --recursive
cargo check --locked --workspace --all-targets --message-format=json
cargo doc --locked --no-deps
tools/check.sh current
python3 -B -m examples.bridge
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example benchmark
cargo run --manifest-path examples/Cargo.toml --locked --release --features core --example periodic
```

[tools/check.sh](tools/check.sh) runs the current implementation without research records in `current` mode. Use `tools/check.sh records` to compare selected saved outputs. Set `WEFTLARK_SIM_PYTHON` to an interpreter with MuJoCo for `tools/check.sh sim`. With no arguments the script runs `current` and `records`, then adds `sim` if that variable is set.

The [periodic probe](examples/rust/core/periodic.rs) measures wake-up delay, withheld writes and deadline misses on mock hardware. See the [historical real-time and portability results](docs/validation/rust/README.md) for PREEMPT_RT, Cortex-M4 emulation and WebAssembly. No device or hard real-time guarantees follow from these checks.

## Native simulation adapters

The optional [in-process bridge](docs/engines.zh-CN.md) runs a pinned Rust session in Python. [MuJoCo](weftlark/sim/native.py) and [Kit](bindings/kit/weftlark.sim) share the decision, dispatch and evidence interfaces. Build with `tools/build_sim.sh`. The Python extension has a separate lockfile.

## Closed-loop rail experiment

[Design and reproduction](docs/simulation.zh-CN.md) · [Original paired results](docs/validation/rail/README.md) · [Recovery study](docs/validation/recovery/README.md)

The [rail example](examples/rail.py) defaults to the Cargo release adapter. A separate MuJoCo model rehearses programs, the skill can learn a transition from encoder and command history, and an independent station gauge checks the load. Python verifies every protocol reply. The simulation clock pauses during computation.

```sh
cargo build --manifest-path crates/Cargo.toml --target-dir target --locked --release -p weftlark-replay
python3 -m pip install '.[simulation]'
python3 -B -m examples.rail
python3 -B -m examples.check_rail BATCH --native
```

Replace `BATCH` with the printed directory. Use `--native PATH` to select a different adapter. The audit accepts multiple `--native` flags. Add `--matrix full` or `--matrix recovery` to the runner for the paired designs. Use `--engines both` only with a licensed local Isaac Sim 6.3.0 Docker setup.

## C++ comparison implementation

Existing CMake projects can keep their build and link targets. The optional [language experiments](docs/validation/languages/README.md) remain separate from the framework.

```sh
cmake -S . -B build/local -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON -DWEFTLARK_BUILD_EXAMPLES=ON
cmake --build build/local --parallel
ctest --test-dir build/local --output-on-failure
build/local/weftlark-demo
```

Use CMake 3.21+, a compiler supporting at least C++20 and Python 3.10+ for tests. By default, the build selects the newest mode recognized by both CMake and the compiler from C++26, C++23 and C++20. C++26 support is partial. Set `-DCMAKE_CXX_STANDARD=23` to pin the mode. Public headers remain compatible with C++20.

A fresh CMake configuration builds just the library by default. Install using `cmake --install build/local --prefix /your/prefix`. Add `--component examples` in a separate install to copy only the enabled demo. A separate project can use `find_package(weftlark 0.2 CONFIG REQUIRED)` and `target_link_libraries(my_app PRIVATE weftlark::runtime)`.

### C++ tooling

For quick agent edits to the self-contained example, set `FTLC` to the compiler path or put `ftlc` on `PATH` and run [tools/ftlc.sh](tools/ftlc.sh). This optional path emits JSON diagnostics and runs a simulated device. See the [measurements and limitations](docs/validation/iteration/README.md). Use the target toolchain for vendor binaries or specific C++26 features, and CMake for regression checks.

With optional `clang-repl`, try a [small local policy](cpp/tools/follow.hpp) directly against the same runtime sources. Set `CLANG_REPL` to the executable if necessary. The standalone script defaults to C++26 and accepts `WEFTLARK_CXX_STANDARD=23` or `20`. CTest passes the selected build mode.

```sh
tools/repl.sh < tools/skill.repl
tools/repl.sh < tools/revoke.repl
```

The JSON Lines adapter needs the CMake package for `nlohmann_json` 3.11+. All JSON handling runs outside the native loop. Add `-DWEFTLARK_TEST_REPL=ON` to include the two interpreted examples in CTest.

```sh
cmake -S . -B build/full -DCMAKE_BUILD_TYPE=Release \
  -DBUILD_TESTING=ON -DWEFTLARK_BUILD_EXAMPLES=ON \
  -DWEFTLARK_BUILD_REPLAY=ON -DWEFTLARK_BUILD_BENCHMARK=ON
cmake --build build/full --parallel
ctest --test-dir build/full --output-on-failure
python3 -B protocol/conformance.py -- build/full/weftlark-replay
python3 -B protocol/conformance.py -- python3 -B examples/python_peer.py
python3 -B protocol/conformance.py --scope -- build/full/weftlark-replay --scope trial.1
python3 -B protocol/conformance.py --scope -- python3 -B examples/python_peer.py --scope trial.1
python3 -B -m examples.bridge build/full/weftlark-replay
build/full/weftlark-bench
```

Each trace runs in a new process. The [independent Python peer](examples/python_peer.py) uses the wire definitions and Python standard library. The [checker](https://github.com/genglyu/weftlark-protocol/blob/main/conformance.py) compares prescribed decisions and simulated writes. It cannot detect a hidden hardware path.

## Original Python experiments

Weftlark takes its name from *weft* and *lark*. Can a robot learn a few stitches, then knit a pattern it has never seen? Our [research design](docs/architecture.md) describes this longer-term objective. The original Python package explores motion and feedback within one skill generation.

```sh
python3 -B -m weftlark hand
python3 -B -m weftlark base --jsonl
python3 -B -m weftlark both --summary
python3 -B -m unittest tests.test_runtime tests.test_layers tests.test_experience
```

Install this package with `python3 -m pip install .` to use the `weftlark` command outside the checkout. Each example records nine decisions, six observations, seven candidates, two refusals and an unknown result. The [bridge](examples/bridge.py) passes those candidates through the native writer check. See [local control](docs/control.md) for timing and feedback rules.

**Scope** · Protocol 0.2 is an offline draft. Its tests cover bounded delegation, advice, expiry, revocation, generation changes and evidence accounting. They do not establish device compatibility, trained skill transfer, real-time operating bounds or physical safety. A deployment must independently validate its clock, authorization, single hardware write path, physical exit strategy and evidence.
