# Layered Robot Control (LRC)

[简体中文](README.zh-CN.md) · [Architecture](docs/architecture.md) · [Python example](docs/architecture.md#replace-the-local-policy)

A small Python framework for studying how a fast local controller responds when a slower planner or sensor misses an update. Run the same timing and command checks on a two-joint hand and a mobile base.

**Offline research prototype** · Python 3.10+ · Standard library at runtime

## Run a trace

Cloning this private repository requires an authorized GitHub account with SSH access.

```sh
git clone git@github.com:genglyu/layered-robot-control.git
cd layered-robot-control
python3 -m layered_robot_control hand
python3 -m layered_robot_control base --jsonl
python3 -m unittest -v
```

The example uses a virtual clock and a synthetic first-order response. All inputs are generated locally. Install with `python3 -m pip install .` to use the `lrc` command outside the checkout.

```text
hand   0 ms  candidate   0.0200  0.0200  limited
hand   2 ms  candidate   0.0300  0.0300
hand   4 ms  candidate   0.0300  0.0300
hand   6 ms  rejected   stale_sample
hand   8 ms  candidate   0.0500  0.0500  limited
```

At 6 ms the latest encoder sample is still less than 8 ms old. A new 2 ms command would reach the sample's expiry, so the session rejects that tick. Fresh feedback and a new reference arrive at 8 ms. At 16 ms the reference itself expires. The base encounters the same two conditions at 60 and 160 ms.

## Where decisions happen

An external order supplies the goal and deadline. Each decision has one engineering owner, with a [typed handoff](layered_robot_control/contracts.py) to the next stage.

| Engineering owner | Decision | Example output |
| --- | --- | --- |
| [L6 · S3](layered_robot_control/mission.py) | Which available resource takes this order? | Hand mission |
| [L5.2 · S2](layered_robot_control/skills.py) | Which behavior should run? | Flexion skill request |
| [L5.1 · S1](layered_robot_control/motion.py) | Where should the axes move, and how much may S0 change? | Target angles and signed correction limits |
| [L2.1 · S0](layered_robot_control/feedback.py) | What correction does the latest local observation suggest? | One normalized value per axis |

See [all engineering boundaries](docs/architecture.md#separate-decisions-from-implementation). The L2.0 session checks the resource, generation, order, time windows and axis constraints independently of the policy.

| Example | Axes | Required feedback | Local tick | Reference interval |
| --- | --- | --- | ---: | ---: |
| Hand | Two angles in rad | Encoder | 2 ms | 8 ms |
| Base | Forward speed in m/s and yaw rate in rad/s | Odometry | 20 ms | 80 ms |

See [contracts](layered_robot_control/contracts.py), [runtime](layered_robot_control/runtime.py), [examples](layered_robot_control/demo.py) and [tests](tests/test_runtime.py). Replace the demo feedback function with your own causal policy while keeping the same checks.

## Scope

The interpreter emits **candidate setpoints**. It has no hardware transport, emergency stop, collision model or real-time scheduler. Rejection produces no new candidate and says nothing about whether a machine has stopped. Timing values are illustrative. Do not use this example as a hardware safety controller.
