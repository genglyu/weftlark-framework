# Weftlark · 织翎

[简体中文](README.zh-CN.md) · [Protocol](protocol/README.md) · [References](protocol/REFERENCES.md) · [System design](docs/architecture.md) · [Integration guide in Chinese](docs/framework.zh-CN.md) · [Validation](docs/validation.zh-CN.md)

Weftlark studies how a robot delegates a bounded task to a local skill, requests help, transfers control and verifies the result. This repository provides the **recommended C++ framework**. The [protocol](https://github.com/genglyu/weftlark-protocol) has its own repository and release cycle. Other frameworks can implement it directly.

The [native runtime](include/weftlark/runtime.hpp) has no third-party dependencies. A local skill owns its procedure or parameters. A supervisor can supply advice. Only the resource's final writer can submit a candidate. Successful dispatch, device acknowledgement, independent evidence and acceptance are separate events.

The optional [Scope 1 profile](protocol/SCOPE.md) isolates runs and evidence sources. Use the [C++ scope check](include/weftlark/scope.hpp) before the resource clock. Both offline adapters support `--scope RUN` with a simulation-only receiver.

The [portability experiments](docs/validation/languages/README.md) compare Python, C++, Rust and Blood on the same local decisions. The Blood tests and cross-target probes are independent of the standard build.

## Build and run

Both private repositories require read access. The submodule pins the tested protocol commit. Existing checkouts can start at the submodule update.

```sh
git clone --recurse-submodules git@github.com:genglyu/weftlark-framework.git
cd weftlark-framework
git submodule update --init --recursive
cmake -S . -B build/local -DCMAKE_BUILD_TYPE=Release
cmake --build build/local --parallel
ctest --test-dir build/local --output-on-failure
build/local/weftlark-demo
```

Use CMake 3.21+, a compiler supporting at least C++20 and Python 3.10+ for tests. By default, the build selects the newest mode recognized by both CMake and the compiler from C++26, C++23 and C++20. C++26 support is partial. Set `-DCMAKE_CXX_STANDARD=23` to pin the mode. Public headers remain compatible with C++20.

The [synthetic example](examples/skills.cpp) gives a hand and a mobile base one shared attention slot. The hand has the earlier deadline. Both providers must check a new observation before resuming. The base has positive outcome evidence. The grip remains unknown even after the resource is released.

To use only the core, configure with `-DBUILD_TESTING=OFF -DWEFTLARK_BUILD_EXAMPLES=OFF`. Install using `cmake --install build/local --prefix /your/prefix`. A separate project can use `find_package(weftlark 0.1 CONFIG REQUIRED)` and `target_link_libraries(my_app PRIVATE weftlark::runtime)`.

## Iterate and compare

For quick agent edits to the self-contained example, set `FTLC` to the compiler path or put `ftlc` on `PATH` and run [tools/ftlc.sh](tools/ftlc.sh). This optional path emits JSON diagnostics and runs a simulated device. See the [measurements and limitations](docs/validation/iteration/README.md). Use the target toolchain for vendor binaries or specific C++26 features, and CMake for regression checks.

With optional `clang-repl`, try a [small local policy](tools/follow.hpp) directly against the same runtime sources. Set `CLANG_REPL` to the executable if necessary. The standalone script defaults to C++26 and accepts `WEFTLARK_CXX_STANDARD=23` or `20`. CTest passes the selected build mode.

```sh
tools/repl.sh < tools/skill.repl
tools/repl.sh < tools/revoke.repl
```

The JSON Lines adapter needs the CMake package for `nlohmann_json` 3.11+. All JSON handling runs outside the native loop. Add `-DWEFTLARK_TEST_REPL=ON` to include the two interpreted examples in CTest.

```sh
cmake -S . -B build/full -DCMAKE_BUILD_TYPE=Release \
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

Each trace runs in a new process. The [independent Python peer](examples/python_peer.py) uses the wire definitions and Python standard library. The [checker](protocol/conformance.py) compares prescribed decisions and simulated writes. It cannot detect a hidden hardware path.

## Closed-loop rail experiment

[Design and reproduction](docs/simulation.zh-CN.md) · [Paired results](docs/validation/rail/README.md) · [Per-engine counts](docs/validation/rail/summary.csv) · [Recovery study](docs/validation/recovery/README.md)

The optional [rail example](examples/rail.py) connects the native writer to a contact simulation. A separate MuJoCo model rehearses candidate programs. The skill can form a local transition from its own encoder and command history. An independent station gauge checks the load. Each event is also checked by the Python peer. Run in a virtual environment from this checkout after building the adapter above.

```sh
python3 -m pip install '.[simulation]'
python3 -B -m examples.rail --native build/full/weftlark-replay
```

Use `python3 -B -m examples.check_rail BATCH` on the directory printed by the runner. For offline Isaac Sim 6.3.0 with the local, licensed Docker image already configured, add `--engines both`. The default uses MuJoCo alone. Add `--matrix full` for all paired seeds and physics steps. Native integration tests can be enabled with `-DWEFTLARK_SIM_PYTHON=/absolute/path/to/python` alongside the replay option. The bench freezes simulation time during computation and measures no real-time deadlines.

## Original Python experiments

Weftlark takes its name from *weft* and *lark*. Can a robot learn a few stitches, then knit a pattern it has never seen? Our [research design](docs/architecture.md) describes this longer-term objective. The original Python package explores motion and feedback within one skill generation.

```sh
python3 -B -m weftlark hand
python3 -B -m weftlark base --jsonl
python3 -B -m weftlark both --summary
python3 -B -m unittest
```

Install this package with `python3 -m pip install .` to use the `weftlark` command outside the checkout. Each example records nine decisions, six observations, seven candidates, two refusals and an unknown result. The [bridge](examples/bridge.py) passes those candidates through the native writer check. See [local control](docs/control.md) for timing and feedback rules.

**Scope** · Protocol 0.1 is an offline draft. Its tests cover bounded delegation, advice, expiry, revocation, generation changes and evidence accounting. They do not establish device compatibility, trained skill transfer, real-time operating bounds or physical safety. A deployment must independently validate its clock, authorization, single hardware write path, physical exit strategy and evidence.
