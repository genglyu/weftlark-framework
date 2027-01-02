# What the Weftlark proofs establish

[中文说明](#怎样复核一次控制权交接) · [Protocol mathematics](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/FORMAL.md) · [Rust proof harnesses](../tools/verification/src/proofs.rs) · [Validation groups](validation.zh-CN.md)

The [protocol](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/SPEC.md) defines observable behavior. Its Lean proofs quantify over arbitrary finite paths in two projections. This repository uses [Kani](https://model-checking.github.io/kani/) to check bounded scenarios against the actual public `Resource::receive` implementation. Each harness calls [the runtime](../src/runtime.rs) with symbolic inputs and a recording platform. There is no alternate implementation of the gate.

**A concrete distinction**. A verifier can establish that a task has already failed while the resource still has a valid pending command. When a condition also calls for immediate interruption, the platform must enforce it. The [paired test](../tests/execution.rs) runs the same sequence with and without a veto. Both end in `failure`. Only the path without a veto invokes the simulated writer.

The separate [Hypothesis 1 projection](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/formal/Hypothesis.lean) checks a fixed program on a finite list of remaining cases. Its conditional result requires both coverage of the actual case and sound positive claims on that case. The [Rust tests](../crates/supervision/tests/hypothesis.rs) exercise roster, phase and time checks outside that projection. The Kani checks below do not cover the optional planner.

[Deliberation 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/formal/Deliberation.lean) relates the handback bound to the individual reserves, checks whole slices, rules out extension on recheck and characterizes the first fitting method. The [Rust tests](../crates/supervision/tests/deliberation.rs) also exercise identity, priority and ticket consumption. Neither the arithmetic nor a successful [simulation](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/deliberation.md) establishes a physical time bound, a feasible candidate or an effective watchdog on a device.

## How the checks correspond

For [Evidence Window 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/execution/evidence-window-v1.md), `Evidence.consensus_exact` and `Evidence.refinement` cover the three-valued answers of the surviving explanations. A nonempty subset preserves a unanimous definite answer. The [host checks](../crates/supervision/tests/evidence_window.rs) cover binding, phase, ordering and missing slots separately. The [error sweep](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/station.md) tests the domain model. Neither proof establishes calibration, complete modeling or the reliability of a real sensor.

For [Reconsideration 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/planning/reconsideration-v1.md), `Evidence.bounded_deferral` bounds the number of deferral replies between qualifying local records. The host supplies identities, active alternatives and original evidence to [Review](../crates/supervision/src/reconsideration.rs). [Conformance checks](../crates/supervision/tests/reconsideration.rs) exercise timing, expiry and replacement. Only the [paired study](https://github.com/genglyu/weftlark/blob/main/reports/validation/tray/README.md) measures the cost of actually revisiting a view. The theorem gives no scheduling or discovery guarantee.

For [active observation](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/examples/learning/active-observation.md), `Evidence.feedback_equivalence` covers any finite number of steps under causal feedback. It requires equal observations at related states and preservation of that relation by each shared action. [Replay of opposite outcomes](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/probe.md) checks individual pairs for a fixed controller. A pair alone cannot establish that universal premise. The optional 18-cell projection in `Report::resolved` has its own independent tests.

For [Cross Review 1](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/learning/cross-review-v1.md), Lean's `Evidence.indistinguishable` proves that a fixed three-way verifier avoiding both mistakes on identical observations with opposite ground truth must abstain on both. The [docking experiment](https://github.com/genglyu/weftlark/blob/main/reports/validation/docking/README.md) checks equality of all visible frames. The proof assumes that equality. The tests cover the [batch bindings](../crates/supervision/tests/cross_review.rs) and counts separately. The Kani harnesses below exercise the control core, with no offline evaluator in the loop.

| Rust harness | Variables and independent check | Related protocol property |
| --- | --- | --- |
| `commit_window` | Vary tick, TTL, expiry, deadline, arrival, commit time, sample and error within the clock domain. Vary clear, initial and requested `i32` values and positive step. Compare permission with signed `i128` time and `i64` distance arithmetic. Check the callback, returned command and retry at the exact end. | [C1 and C3](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/formal/Control.lean) · `entire_tick`, `ordered_writes` |
| `help_and_review` | Vary measurement time, uncertainty, clearance and review time after advice at 2. Resume requires the earliest sample to be later than 2, unexpired and clear, with the request still open. No retry may reuse the old candidate. | [C2](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/formal/Control.lean) · `pending_only_running`, `proposal_origin`. The Rust check also exercises the actual clock guards. |
| `barrier_and_regrant` | Vary both nonzero `u32` generations, including exhaustion. Revoke or veto then lift the veto. Try granting before and after exit, reuse the task and sequence, send the previous key first. Check the actual writer count and key. | [C3](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/formal/Control.lean) · `no_return`, `ordered_writes` |
| `evidence_and_exit` | Vary delivery order at time 3, another barrier, the exit flag, prior violation and all three grades. Test acknowledgement, exit before verification, and a violation after judgement. | [C4](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/formal/Evidence.lean) · `need_new_effect`, `success_origin`, `failure_sticks` |

Each harness also requires two reachable cases. For instance, `evidence_and_exit` must exhibit both success without exit and exit with an unknown outcome. These witnesses guard against accidentally excluding meaningful inputs. The checks do not establish equivalence of Rust and Lean for every event stream.

The optional [Completion 1 review](../crates/supervision/src/completion.rs) feeds the target grade into C4. Lean separately characterizes the pass and fail conditions for an already validated roster of grades. The Kani harnesses cover the core gate only. The [Rust integration tests](../examples/feedback/tests/completion.rs) check expired item readings, replacement proofs, missing dispatch and a history failure. None can establish that a physical survey found every object.

## Reproduce

The verification crate has its own [manifest](../tools/verification/Cargo.toml) and lockfile and depends only on the local core. It is outside the default Cargo workspace. The minimum library, `tools/check.sh core` and `tools/check.sh current` need no formal toolchain. The Rust checks work without the protocol checkout. To inspect both, initialize the pinned submodule first.

From the framework root with Python 3.10+, Cargo and rustup, follow the [Kani installation guide](https://model-checking.github.io/kani/install-guide.html). The [CI workflow](../.github/workflows/check.yml) pins the Linux x86-64 bundle and verifies its SHA-256 before setup. The first installation needs network access and a compatible Rust toolchain.

```sh
cargo install --locked kani-verifier --version 0.69.0
cargo kani setup
tools/check.sh proofs
```

For a single question, use `python3 -B tools/verification/check.py --only evidence_and_exit`. The [runner](../tools/verification/check.py) checks the verifier version, exact harness name, process result, verification status and both cover goals. It sets Cargo offline for verification. Give different checkouts separate target directories if you override `CARGO_TARGET_DIR`.

For comparison with the pinned model and ordinary tests, run these separately. The Lean command requires [Lean 4.24.0](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/formal/lean-toolchain). The replay command requires the optional tools workspace dependencies.

```sh
git submodule status -- protocol
python3 -B protocol/formal/mutations.py
cargo test --locked --offline --test execution confirmed_failure_and_a_platform_veto_have_different_effects
cargo test --locked --manifest-path crates/Cargo.toml -p weftlark-replay --test conformance
```

### Bounds and remaining assumptions

- One serialized resource, one axis, zero numeric sensor channels (`Inline<1, 0>`), one trusted local clock, fixed identities and a synchronous writer that records every call and returns true. The observation still carries a measurement interval and a clear flag. The particular event orders are explicit in each harness.
- Kani 0.69.0 with CBMC 6.11.0 uses a [loop unwinding bound](https://model-checking.github.io/kani/tutorial-loop-unwinding.html) of 7 with a separate bound of 33 for `memcmp.0` on 32-byte identifiers. The runner uses Kani's experimental CBMC argument forwarding. Unwinding assertions stay enabled. Review both the bound and the loop name when updating tools or identifier storage.
- Some internal checks are unreachable for these fixed paths. The toolchain can warn about unsupported constructs in the compiled program and will fail if they are reachable. An unwinding failure, missing witness, timeout or solver failure is inconclusive. Investigate it before making a verification claim.
- Other event sequences, arbitrary resources and dimensions, dynamic storage, parsing, driver queues, unknown transport delivery, scheduling and physical effects require separate evidence. In particular, an in-memory callback says nothing about sensor reliability, stability or a hardware deadline.

## 怎样复核一次控制权交接

先看[协议数学表达](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/FORMAL.md)中的假设，再按问题挑选上表的一项 Rust 验证。模型回答任意有限路径上哪些性质成立。实现检查把一段具体的交互顺序固定下来，在声明的输入范围内用符号变量覆盖不同取值，核对实际调用和返回。普通回放继续负责检查报文、拒绝码和跨实现的一致性。

例如同一时刻先收到效果记录再结束任务，旧记录不能用于这次验收。交换交付顺序，若采样下界也足够晚，任务可以成功，资源仍可处于退出中。运行 `python3 -B tools/verification/check.py --only evidence_and_exit` 核对这条路径。只想看消息格式可运行 `python3 -B protocol/reference.py --case T-31`。

发现分歧时保留最短输入、框架与协议提交、真实写入回调、编译器和验证器版本。若涉及拒绝或未知，保留原始证据缺口。对照源码检查公式和实现是否使用了彼此独立的判据。当前未证明完整 Rust 实现精化了协议，未验证真机或实时性。
