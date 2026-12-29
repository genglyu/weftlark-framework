# Control architecture

[Overview](../README.md) · [中文说明](../README.zh-CN.md)

## Separate decisions from implementation

An S number identifies a decision. An L number identifies its engineering owner. Each decision has one owner, and several owners can share the same transport, clocks and observations. Sublevels preserve the existing L0–L7 numbering. They describe code boundaries within the same process.

| Engineering boundary | Decision | Owns | Example implementation |
| --- | --- | --- | --- |
| L7 · Task source | — | External goal and time budget | Synthetic `Order` |
| L6 · Mission planning | S3 | Choose a resource and commit to a mission | [assign](../layered_robot_control/mission.py) |
| L5.2 · Skill orchestration | S2 | Choose a skill and bind its generation | [select_skill](../layered_robot_control/skills.py) |
| L5.1 · Motion planning | S1 | Generate short-lived targets and correction allowances from observations | [reference](../layered_robot_control/motion.py) |
| L4 · Interfaces | — | Typed requests, feedback and results | [Contracts](../layered_robot_control/contracts.py) |
| L3 · Adapters | — | Transport, clock alignment and units | Synthetic local events |
| L2.1 · Feedback policy | S0 | Compute normalized per-axis corrections | [feedback](../layered_robot_control/feedback.py) |
| L2.0 · Platform constraints | — | Axis limits, time checks and projection | [Profile and Session](../layered_robot_control/runtime.py) |
| L1 · Execution | — | Drivers, acknowledgments and watchdogs | Outside this prototype |
| L0 · Physical system | — | Sensors, actuators and independent protection | Synthetic response only |

### Decision boundaries

```text
L7    Order
       ↓
L6    S3   choose a resource                   → Mission
L5.2  S2   select a skill for this generation   → SkillRequest
L5.1  S1   turn observations into motion        → Reference
       ↓   local session checks time and authority
L2.1  S0   respond to current feedback         → correction
L2.0       intersect platform and skill limits  → Candidate or rejection
```

The arrows show data flow. L4 defines the messages and L3 supplies the observations. They carry no policy decisions. The session validates inputs before calling S0 and checks its result afterwards. It emits a candidate only. A physical system would still require independent supervision and execution evidence.

**Example.** An external order requests a hand shape. S3 assigns the available hand. S2 selects flexion once. Its handoff, `Skill.request()`, exposes only the resource, skill name, generation and deadline. S1 owns the mapping from flexion to actual angles, including hardware-specific scaling. S0 sees the reference, local samples, previous candidate and time. Neither the goal text nor the skill name is in its frame.

The [demo](../layered_robot_control/demo.py) wires policies together. Its S1 updates can be slower than S0 ticks. A caller with an existing mission can start at S2, and an application with an existing skill can still construct `Session` directly. In this prototype S3 assigns a fixed goal, S2 picks one skill and the caller supplies the generation. Retrying, switching skills and coordinating resources are future extensions.

### Change one policy at a time

- Change which available device takes an order in S3. Change which skill to use in S2.
- Change the path of a flexion or turn in S1. Change how to correct local tracking error in S0.
- Change actuator limits or time checks in the platform profile and session. No policy may enlarge its own authority.
- Keep planning, feedback, rejection and task completion distinct. For example, a stale observation can reject one tick without deciding that an entire task has failed.

The [boundary tests](../tests/test_layers.py) check direct imports, data fields, observation timing and S0 substitution. They guard code organization. They do not sandbox Python, isolate threads or certify hardware behavior.

## One skill generation

1. Bind a mission, skill and local profile to one resource. The caller starts a fresh session and resets any policy memory when the generation changes.
2. Submit monotonically increasing S1 references. One accepted reference may span several S0 ticks. A rejected replacement leaves the existing reference subject to its original expiry.
3. Provide exactly one sample per required stream in the same monotonic nanosecond clock. Each stream in this version supplies one value per axis in profile order. Feedback can repeat while valid. A changed reading at an already consumed sample time is rejected.
4. Require the entire proposed tick to fit strictly inside the relevant lifetimes. For tick end `e = now + tick_ns`, require `e < reference.expires_ns` and `e < sample.sampled_ns + lifetime_ns` for every stream. A sample must arrive by the decision time. Delayed delivery never extends its lifetime.
5. Run the policy on validated observations. Only a successful tick advances the candidate and consumed sample history. The observed event clock remains monotonic across rejections.

For each axis, S1 supplies target `r` and signed allowances `lo ≤ 0 ≤ hi`. The profile caps their magnitude. Given the previous candidate `p` and normalized local action `a`, evaluate the following.

```text
requested = r + a * (hi if a >= 0 else -lo)
allowed   = [r + lo, r + hi] ∩ [axis.minimum, axis.maximum]
                              ∩ [p - max_step, p + max_step]
candidate = clamp(requested, allowed)
```

An empty intersection rejects the whole tick. The per-axis `limited` flags record clipping. A missed tick does not accumulate extra step allowance. The profile expresses step limits per update, with physical units determined by each axis.

## Replace the local policy

This one-axis example deliberately disables learned corrections. Run it in the repository root or after installation.

```python
from layered_robot_control import Axis, Mission, Profile, Reference, Sample, Session, Skill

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
