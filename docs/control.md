# Weftlark · Python motion and local feedback

[Weftlark](../README.md) · [System design](architecture.md)

This document describes the original single-generation Python experiment. The [Rust runtime](../src/runtime.rs) applies the [protocol](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) at the resource boundary. The [bridge](../examples/bridge.py) maps Python candidates to the native final writer, assigns one sequence per proposal and checks each simulated write. The runtime measures step limits from the last committed setpoint. The Python Session below uses its last candidate as a planning reference.

The control module converts a selected skill and current observation into a bounded candidate setpoint. It does not assign missions or infer task success. Local time, permission and axis checks remain in force when feedback policies change.

| Responsibility | Owner | Interface |
| --- | --- | --- |
| Resource assignment | [Mission planning](../weftlark/planning/mission.py) | Order → Mission |
| Skill selection | [Skill planning](../weftlark/planning/skills.py) | Mission → Skill |
| Motion generation | [Motion policy](../weftlark/control/motion.py) | SkillRequest + Sample + Profile → Reference |
| Local response | [Feedback policy](../weftlark/control/feedback.py) | Frame → normalized correction |
| Input checks and projection | [Session](../weftlark/control/runtime.py) | Profile + Reference + samples + policy → Candidate or rejection |
| Episode history | [Experience](../weftlark/experience.py) | Skill + ordered decisions → Episode |

For example, a hand mission can select flexion once. Motion generation knows the name of that skill and the local resource. Its request omits the original goal text. It can update the target as the fingers move. The feedback policy sees only the reference, current samples, previous candidate and time.

The [example](../weftlark/demo.py) uses one skill generation. It updates references every four local ticks, with one deliberately missing update. A caller with an existing skill can construct a session directly. The [boundary tests](../tests/test_layers.py) check direct imports, observation timing and policy substitution. A Python module boundary does not isolate untrusted code.

## One skill generation

1. Bind a mission, skill and local profile to one resource. The caller starts a fresh session and resets any policy memory when the generation changes.
2. Submit monotonically increasing motion references. One accepted reference may span several local feedback ticks. A rejected replacement leaves the existing reference subject to its original expiry.
3. Provide exactly one sample per required stream in the same monotonic nanosecond clock. Each stream in this version supplies one value per axis in profile order. Feedback can repeat while valid. A changed reading at an already consumed sample time is rejected.
4. Require the entire proposed tick to fit strictly inside the relevant lifetimes. For tick end `e = now + tick_ns`, require `e < reference.expires_ns` and `e < sample.sampled_ns + lifetime_ns` for every stream. A sample must arrive by the decision time. Delayed delivery never extends its lifetime.
5. Run the policy on validated observations. Only a successful tick advances the candidate and consumed sample history. The observed event clock remains monotonic across rejections.

For each axis, the motion policy supplies target `r` and signed allowances `lo ≤ 0 ≤ hi`. The profile caps their magnitude. Given the previous candidate `p` and normalized local action `a`, evaluate the following.

```text
requested = r + a * (hi if a >= 0 else -lo)
allowed   = [r + lo, r + hi] ∩ [axis.minimum, axis.maximum]
                              ∩ [p - max_step, p + max_step]
candidate = clamp(requested, allowed)
```

An empty intersection rejects the whole tick. The per-axis `limited` flags record clipping. A missed tick does not accumulate extra step allowance. The profile expresses step limits per update, with physical units determined by each axis.

## Replace the local policy

This one-axis example sets the local correction to zero. Run it in the repository root or after installation.

```python
from weftlark.contracts import Axis, Mission, Profile, Reference, Sample, Skill
from weftlark.control import Session

profile = Profile(
    resource="wrist",
    axes=(Axis("flexion", "rad", -1.0, 1.0, 0.02, 0.01),),
    tick_ns=2_000_000,
    freshness_ns=(("encoder", 8_000_000),),
)
mission = Mission("example", "wrist", "align", 100_000_000)
skill = Skill(mission, "track", generation=1, deadline_ns=80_000_000)

def follow_reference(frame):
    return tuple(0.0 for _ in frame.previous)

session = Session(profile, skill, initial=(0.0,), policy=follow_reference)
reference = Reference("wrist", 1, 0, 0, 10_000_000, (0.015,), (-0.01,), (0.01,))
session.submit(reference, now_ns=0)
sample = Sample("wrist", 1, "encoder", 0, 0, (0.0,))
candidate = session.step(now_ns=0, samples=(sample,))
assert candidate.values == (0.015,)
```

Try replacing the function with a bounded tracking-error correction. Keep training-only labels outside the policy input. Check rates of rejection, clipping, tracking error and recovery on unseen episodes before comparing policies.

## Deployment questions left open

The interpreter assumes one caller, one clock, trusted typed values, a pure policy and a fixed skill. It neither measures inference latency nor isolates untrusted code. A platform integration would need clock error bounds, authorization, cancellation, resource arbitration, collision checks, actuator acknowledgments, independent supervision and a validated response to expired inputs. A dropped setpoint can have different consequences for a hand carrying an object and a moving base.
