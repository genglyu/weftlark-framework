# Weftlark Rust · coding agent entry

See the [project index](https://github.com/genglyu/weftlark) for repository ownership and [compatibility](https://github.com/genglyu/weftlark/blob/main/COMPATIBILITY.md) for cross-language checks.

This is the recommended Rust implementation. The language-independent protocol is a separate repository pinned under `protocol/`. Work from the framework root. [Short index](llms.txt) · [Human walkthrough](docs/quickstart.md) · [Contribution guide](CONTRIBUTING.md).

Read [repository boundaries](CONTRIBUTING.md#文件结构与依赖方向) and [extension names](docs/naming.md) before creating a file. The root crate owns `src/`. Put optional packages under `crates/`, Rust demonstrations under `examples/rust/<feature>/` and foreign runtime bridges under `bindings/`. Keep Rust bridge sources here. Maintain [C++](https://github.com/genglyu/weftlark-cpp) and [Python](https://github.com/genglyu/weftlark-python) in their own repositories. Python in `tools/` supports development checks only. [Cross-language checks](docs/repositories.md) run from the Python checkout. [Language roadmap](ROADMAP.md#语言支持路线).

## Find the right boundary

Rust is the active framework. C++ and Python stay frozen, including their submodule pins. The [hub](https://github.com/genglyu/weftlark/blob/main/benchmarks/README.md) owns environments, practice profiles, participants, skill packages, recordings and research reports. Develop reusable components, API examples and unit tests here. Protocol conformance stays in the protocol repository.

For concurrent forecasts and nested calls, query `python3 -B protocol/reference.py --topic composition-v1`. Run the [two examples](docs/parallel.zh-CN.md) and `cargo test --locked --manifest-path crates/Cargo.toml -p weftlark-component`. Exercise stale returns, conflicting writers, ancestor stops and late exit proofs. Keep a peer's inferred intent separate from authority.

For thinking time and task progress, query `python3 -B protocol/reference.py --topic deliberation-v1`. Read [bounded search](crates/supervision/src/deliberation.rs) and the [rail study](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/deliberation.md). Test both good tracking with an ineffective task and a long method that fits. Use `tools/check.sh current`. Keep mandatory responses and independent handback active.

For competing explanations, query `python3 -B protocol/reference.py --topic hypothesis-v1`. Start with [the same program across plausible cases](crates/supervision/src/hypothesis.rs) and [399 simulation results](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/hypothesis.md). Keep per-case support, opposition, uncomputed methods and separate forecast checks. Run `tools/check.sh current` for the projections. Check historical tables in the hub.

For revised prediction models, query `python3 -B protocol/reference.py --topic model-revision-v1`. Check [adaptive history access](crates/supervision/src/model_revision.rs) against the [three-arm study](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/model-revision.md). Use `tools/check.sh current` for synthetic windows. The hub checks the outcome table. Preserve the first changed input, uncalled starts, missing readings and lost confirmations.

For simulation inputs, query `python3 -B protocol/reference.py --topic sensor-view-v1`. Inspect the [typed receiver](src/sensor_view.rs) and [public replay study](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/sensor-view.md). Test the release adapter with `python3 -B protocol/checks/test_sensor_view.py -- target/release/weftlark-sensor-view`. Keep fixture selection and scoring outside the controller.

For docking and peer observation use the [historical participants](https://github.com/genglyu/weftlark/blob/main/participants/studies/README.md) and [paired checks](https://github.com/genglyu/weftlark/blob/main/reports/README.md). Run `sh tools/history/check.sh` in the hub with this sibling checkout. Framework-only checks require no reports.

For multi-item targets query `python3 -B protocol/reference.py --topic completion-v1`. Run `cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml --example completion`. Inspect [the verifier integration](examples/feedback/tests/completion.rs) before mapping an empty candidate queue to a result. Keep the original roster and regrade at submission.

For a first downstream controller, run `cargo run --locked --offline --manifest-path examples/feedback/Cargo.toml`. The [standalone app](examples/feedback/README.md) uses two path dependencies. Compare `bias`, `same` and `held`. For the independent expectations query `python3 -B protocol/reference.py --topic feedback`. The [audit exporter](examples/feedback/export/Cargo.toml) is optional and has a separate lock.

- Local skills propose. The [resource and platform](src/runtime.rs) serialize the final write. Acknowledgement, measured effect, task outcome and exit are independent facts. A missing reply cannot prove that an action never reached the platform.
- [Components](crates/component/src/lib.rs) manage calls and cleanup. Device replacement also needs [membership](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/runtime/membership-v1.md) and [use checks](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/profiles/execution/use-v2.md). A new instance cannot inherit an earlier instance's authorization.
- Keep blocking I/O, allocating helpers and model calls outside control callbacks. The default crate stays dependency-free and `no_std`. Tools, simulations, examples and UI have separate manifests.
- For interface questions, inspect [the pinned specification](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/SPEC.md) and [protocol instructions](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/AGENTS.md). Change shared semantics and independent fixtures there first. Check the exact submodule diff before committing a framework update.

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
| Control or evidence guarantees | Read [the model](https://github.com/genglyu/weftlark-protocol/blob/3952ac5617453327c721b8f9e3850f5140efd67e/FORMAL.md) and [verification bounds](docs/verification.md). With the optional tools installed, run `python3 -B protocol/formal/mutations.py` and `tools/check.sh proofs` |
| Reference and agent docs | `tools/check.sh docs`. For full validator checks see [the guide](docs/reference.md) |
| File names, local links, package names and example features | `python3 -B -m unittest tools.checks.layout` with Cargo and the protocol checkout |
| Package separation and optional installs | `tools/check.sh components` |
| Rust and protocol integration | `tools/check.sh current` after [dependency preparation](docs/validation.zh-CN.md) |
| Exporter or a new protocol pin | `python3 -B tools/export_reference.py --write`, review `docs/openapi.json`, then run the docs and integration checks |

Use [validation groups](docs/validation.zh-CN.md) for archived or simulation-dependent work. Keep synthetic traces separate from live measurements. Report what ran, what was skipped, first divergent case and remaining assumptions. Do not claim hardware authorization or timing guarantees from a passing example.

When changing a proved rule, review the theorem statement, the implementation and the [independent Rust checks](tools/verification/src/proofs.rs). Keep both cover goals reachable in each harness. Never disable unwinding assertions to obtain a passing result. A finite check of the public API does not prove every Rust execution implements the abstract model.
