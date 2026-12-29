# Weftlark · 织翎

[简体中文](README.zh-CN.md) · [System design](docs/architecture.md) · [Devices and languages](docs/architecture.md#device-abstraction-and-implementation-languages) · [Control example](docs/control.md#replace-the-local-policy)

**Can a robot learn a few stitches and use them to knit a pattern it has never seen?**

Weftlark takes its name from *weft*, the yarn running across a fabric, and *lark*, a bird. The two images behind the project are a bird building a nest and a person combining familiar stitches into a new sweater.

We study how robots learn from demonstrations, practice with less supervision and reuse skills when goals or materials change. The framework connects perception, world models, planning, action and learning.

**Reference implementation** · Python 3.10+ · Standard library at runtime · Offline only

The design allows multiple languages and existing vendor drivers. Adapters declare what each device can actually provide. Cross-language conformance and hardware integration remain untested.

The first executable example follows an order through resource assignment, skill selection, motion and local feedback. A recorded episode preserves the observation, reference and decision at each tick. Hand and mobile-base examples use the same interfaces with different units and clocks.

## Run locally

Cloning this private repository requires an authorized GitHub account with SSH access.

```sh
git clone git@github.com:genglyu/weftlark.git
cd weftlark
python3 -m weftlark hand
python3 -m weftlark base --jsonl
python3 -m weftlark both --summary
python3 -m unittest -v
```

Install with `python3 -m pip install .` to use `weftlark hand --summary` outside the checkout.

## What the example tells us

A virtual hand receives a fresh encoder sample at 0 ms. The controller reuses that reading for several ticks. At 6 ms, the next 2 ms command would reach the observation's expiry. The session rejects it. At 8 ms a new sample and reference restore local computation. At 16 ms the reference itself expires.

| Example | Local tick | Distinct observations | Candidate setpoints | Rejections | Task outcome |
| --- | ---: | ---: | ---: | ---: | --- |
| Two finger joints | 2 ms | 6 | 7 | 2 | Unknown |
| Forward speed and yaw rate | 20 ms | 6 | 7 | 2 | Unknown |

Nine decisions can share six observations. A candidate records a proposed command. Only independent outcome evidence could establish that the robot accomplished its task.

## Research scope

| Area | Available now | Open research |
| --- | --- | --- |
| Perception and state | [Timestamped synthetic samples](weftlark/contracts.py) | Sensor fusion, occlusion, uncertain state |
| Body and world models | [A simple synthetic response](weftlark/demo.py) | Predict body motion, contacts and object state |
| Cognition and planning | [Resource assignment and skill lookup](weftlark/planning/) | Infer intent, decompose tasks, recover and replan |
| Skills and control | [References, feedback and local checks](weftlark/control/) | Transfer learned skills across tasks and embodiments |
| Experience and memory | [Single-episode records](weftlark/experience.py) | Retrieve comparable attempts and remember failures |
| Learning | [Evaluation questions](docs/architecture.md#skill-learning) | Acquisition, consolidation, composition and retention |

The examples use synthetic data and fixed policies. No learned model, physical driver, real-time scheduler or hardware safety controller is included. See [system boundaries](docs/architecture.md) and [offline tests](tests/).
