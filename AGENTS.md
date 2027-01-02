# Weftlark Rust · coding agent entry

See the [project index](https://github.com/genglyu/weftlark) for repository ownership and [compatibility](https://github.com/genglyu/weftlark/blob/main/COMPATIBILITY.md) for cross-language checks.

This is the recommended Rust implementation. The language-independent protocol is a separate repository pinned under `protocol/`. Work from the framework root. [Short index](llms.txt) · [Human walkthrough](docs/quickstart.md) · [Contribution guide](CONTRIBUTING.md).

Read [repository boundaries](CONTRIBUTING.md#文件结构与依赖方向) and [extension names](docs/naming.md) before creating a file. The root crate owns `src/`. Put optional packages under `crates/`, Rust demonstrations under `examples/rust/<feature>/` and foreign runtime bridges under `bindings/`. Keep Rust bridge sources here. Maintain [C++](https://github.com/genglyu/weftlark-cpp) and [Python](https://github.com/genglyu/weftlark-python) in their own repositories. Python in `tools/` supports development checks only. [Cross-language checks](docs/repositories.md) run from the Python checkout. [Language roadmap](ROADMAP.md#语言支持路线).

## Find the right boundary

Rust is the active implementation. Keep C++ and Python frozen, including their submodule pins. For experiments read the [hub suite](https://github.com/genglyu/weftlark/blob/main/benchmarks/README.md) and [Rust participant](examples/rust/grove/shared/README.md). Add shared tasks, conditions, graders and reference recordings to the hub. Keep implementation-specific policies and unit tests here. Protocol conformance stays in the protocol repository.

For thinking time and task progress, query `python3 -B protocol/reference.py --topic deliberation-v1`. Read [bounded search](crates/supervision/src/deliberation.rs) and the [rail study](docs/validation/rehearsal/deliberation.md). Test both good tracking with an ineffective task and a long method that fits. Use `tools/check.sh current`. Keep mandatory responses and independent handback active.

For competing explanations, query `python3 -B protocol/reference.py --topic hypothesis-v1`. Start with [the same program across plausible cases](crates/supervision/src/hypothesis.rs) and [399 simulation results](docs/validation/rehearsal/hypothesis.md). Keep per-case support, opposition, uncomputed methods and separate forecast checks. Run `tools/check.sh current` for the projections and version comparisons.

For revised prediction models, query `python3 -B protocol/reference.py --topic model-revision-v1`. Check [adaptive history access](crates/supervision/src/model_revision.rs) against the [three-arm study](docs/validation/rehearsal/model-revision.md). Use `tools/check.sh current` for synthetic windows and the outcome table. Preserve the first changed input, uncalled starts, missing readings and lost confirmations.

For simulation inputs, query `python3 -B protocol/reference.py --topic sensor-view-v1`. Inspect the [typed receiver](src/sensor_view.rs) and [public replay study](docs/validation/rehearsal/sensor-view.md). Test the release adapter with `python3 -B protocol/checks/test_sensor_view.py -- target/release/weftlark-sensor-view`. Keep fixture selection and scoring outside the controller.

For advice to skip work, query `python3 -B protocol/reference.py --topic reconsideration-v1`. Read [the host contract](examples/feedback/README.md#reconsideration) and [the paired study](docs/validation/tray/README.md). Run `cargo run --locked --offline --release --manifest-path examples/feedback/Cargo.toml --example tray`. Compare `shared` against `solo`, then `once` and `defer` against `shared`. Check `lost` even when total completions improve. Use `python3 -B tools/checks/tray.py <tray-executable> --full` for the independent CSV hashes. Never count a handoff request as independent completion.

For changes to sensing or approach, query `python3 -B protocol/reference.py --topic active-observation` and read [the example](examples/feedback/README.md#active-observation). Check `Report::resolved` against both cross-readings, and `actual` against every original success. Run `python3 -B tools/checks/docking.py --audit-probe <docking-executable>` for the optional full replay.

For same-run passive evidence, query `python3 -B protocol/reference.py --topic evidence-window-v1`. Check [binding, event phase and uncertainty](crates/supervision/src/evidence_window.rs). Run `cargo run --locked --offline --release --manifest-path examples/feedback/Cargo.toml --example docking -- --station holdout`. Compare archive, missing readings and out-of-contract errors in the [paired study](docs/validation/docking/station.md). Never backfill absent historical readings.

For independent comparisons of actions and verifiers, query `python3 -B protocol/reference.py --topic cross-review-v1`. Run `cargo run --locked --release --offline --manifest-path examples/feedback/Cargo.toml --example docking`. Inspect the [paired study](docs/validation/docking/README.md) and [host API](crates/supervision/src/cross_review.rs). Preserve per-start outcomes, the independent truth and the original split. Replaying a published benchmark does not create a fresh holdout.

For multi-item targets query `python3 -B protocol/reference.py --topic completion-v1`. Run `cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml --example completion`. Inspect [the verifier integration](examples/feedback/tests/completion.rs) before mapping an empty candidate queue to a result. Keep the original roster and regrade at submission.

For a first downstream controller, run `cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml`. The [standalone app](examples/feedback/README.md) uses two path dependencies. Compare `bias`, `same` and `held`. For the independent expectations query `python3 -B protocol/reference.py --topic feedback`. The [audit exporter](examples/feedback/export/Cargo.toml) is optional and has a separate lock.

- Local skills propose. The [resource and platform](src/runtime.rs) serialize the final write. Acknowledgement, measured effect, task outcome and exit are independent facts. A missing reply cannot prove that an action never reached the platform.
- [Components](crates/component/src/lib.rs) manage calls and cleanup. Device replacement also needs [membership](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/runtime/membership-v1.md) and [use checks](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/profiles/execution/use-v2.md). A new instance cannot inherit an earlier instance's authorization.
- Keep blocking I/O, allocating helpers and model calls outside control callbacks. The default crate stays dependency-free and `no_std`. Tools, simulations, examples and UI have separate manifests.
- For interface questions, inspect [the pinned specification](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/SPEC.md) and [protocol instructions](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/AGENTS.md). Change shared semantics and independent fixtures there first. Check the exact submodule diff before committing a framework update.

## Get just enough context

Run `git submodule status -- protocol`. An uninitialized checkout needs `git submodule update --init --recursive`. Preserve intentional local submodule edits. Record both revisions when comparing implementations. For GitHub links into `protocol/` use the protocol repository and its pinned commit. Refresh those links along with the submodule.

```sh
python3 -B protocol/reference.py --topic use-v2
python3 -B protocol/reference.py --operation commit
python3 -B protocol/reference.py --case T-09
python3 -B protocol/reference.py --case C4-01
```

Look at `steps[].line` and `steps[].expected`. T-09 shows a structurally valid message refused for its role. C4-01 shows an acknowledgement without proof of effect. The [OpenAPI contract](docs/openapi.json) describes an optional static export. It exposes no controller, device or code execution. Prefer the local queries when a checkout is available.

## Verify the change

| Area | Run from the root |
| --- | --- |
| Core only | `tools/check.sh core` |
| Control or evidence guarantees | Read [the model](https://github.com/genglyu/weftlark-protocol/blob/fe5ce5c258dce6708ee9472f87571ab7e6eb54d4/FORMAL.md) and [verification bounds](docs/verification.md). With the optional tools installed, run `python3 -B protocol/formal/mutations.py` and `tools/check.sh proofs` |
| Reference and agent docs | `tools/check.sh docs`. For full validator checks see [the guide](docs/reference.md) |
| File names, local links, package names and example features | `python3 -B -m unittest tools.checks.layout` with Cargo and the protocol checkout |
| Package separation and optional installs | `tools/check.sh components` |
| Rust and protocol integration | `tools/check.sh current` after [dependency preparation](docs/validation.zh-CN.md) |
| Exporter or a new protocol pin | `python3 -B tools/export_reference.py --write`, review `docs/openapi.json`, then run the docs and integration checks |

Use [validation groups](docs/validation.zh-CN.md) for archived or simulation-dependent work. Keep synthetic traces separate from live measurements. Report what ran, what was skipped, first divergent case and remaining assumptions. Do not claim hardware authorization or timing guarantees from a passing example.

When changing a proved rule, review the theorem statement, the implementation and the [independent Rust checks](tools/verification/src/proofs.rs). Keep both cover goals reachable in each harness. Never disable unwinding assertions to obtain a passing result. A finite check of the public API does not prove every Rust execution implements the abstract model.
