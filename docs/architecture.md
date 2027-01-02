# Weftlark · Embodied intelligence system design

[Theory](https://github.com/genglyu/weftlark/blob/main/THEORY.md) · [Overview](../README.md) · [简体中文](architecture.zh-CN.md) · [Protocol](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) · [Rust runtime](../src/runtime.rs) · [Python local feedback](https://github.com/genglyu/weftlark-python/blob/main/docs/control.md)

Suppose a robot watches someone knit a sweater. To make the same pattern in a different size it needs to infer which loops connect, check each new stitch and recover a dropped loop. The observed finger trajectories describe a particular pair of needles, yarn and grip.

Weftlark organizes research around three questions. What does the robot believe about the current situation? What should it do next to reach the goal? What can it learn from this attempt?

## What the current decision needs

A flock may schedule access to a shared nest using counts and deadlines. An individual can inspect the orientation of a twig on video while a contact model predicts whether the weave will hold. Keep the observable history, its projection, the dynamics and the acceptance criterion independently versioned. A transition between representations retains commitments, elapsed time, outstanding effects and uncertainty.

[Abstraction 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/abstraction-v1.md) groups trials by the state available to the selector. One plan must meet the criterion on every row of a group to witness sufficiency there. A counterexample even with identical full observations calls for new evidence or different options. Missing results stay unknown. The test concerns those trials only.

Timely completion can support a promise about the chosen route. Another route may have improved without changing that feedback. A ranking claim needs evidence about alternatives. See [Grove](grove.zh-CN.md) and the [blinded routing study](https://github.com/genglyu/weftlark/blob/main/reports/validation/grove/README.md).

Grove compares policies under explicit assumptions. For example, a fleet can compare dispatch rules across a range of settling times. If a rule works only when a loaded vehicle settles quickly, that threshold gives [MuJoCo or PhysX in Omniverse Kit](https://github.com/genglyu/weftlark-python/blob/main/docs/engines.zh-CN.md) a specific physical question to investigate. Reassess the policy over the resulting range and keep the vehicle configuration, load and model assumptions attached.

## From demonstration to independent performance

| Responsibility | Knitting example | Information to share |
| --- | --- | --- |
| Interpret intent | Infer the pattern and size. Identify incidental pauses. | Goals, constraints, completion conditions and ambiguities |
| Organize the task | Break rows into knit and purl stitches. Check existing skills against the current materials. | Subgoals, dependencies, prerequisites and missing skills |
| Estimate and predict | Combine images of needles and loops with joint readings. Predict relative positions through a brief occlusion. | State, time, evidence and uncertainty |
| Execute a skill | Coordinate both hands to insert a needle, wrap yarn and pull a loop through | Short-lived motion targets, permitted deviations and feedback |
| Verify and recover | Check that the new loop passes through the old one. Change viewpoint if unsure. Recover a dropped stitch. | Success, failure or insufficient evidence, recovery options and costs |
| Practice and remember | Vary yarn, initial grasp and needle size. Evaluate on held-out conditions. | Skill versions, operating conditions, failure cases and test results |

These responsibilities can run concurrently. As the fingers track a reference, vision updates the loop position and the planner waits for the stitch outcome. If a practiced skill can manage the wrap independently, the planner can check milestones and intervene on exceptions. Unfamiliar materials may call for more frequent observation and guidance again.

## Coding harnesses and skill formation

A single model can help plan the current task, invent a diagnostic tool, propose a causal explanation and write a controller. Each contribution has a different lifetime. A current suggestion must arrive in time for revalidation. A reusable tool stays available for another workspace. A hypothesis needs evidence and a way to disprove it. The local provider decides how to practice and which candidate to submit. Independent review and a scoped selection determine what can be loaded for a future run.

Use an existing coding harness such as Codex at the center of the editable workspace. [Authoring 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) standardizes the handoff to the receiving provider. It leaves tool design, programming language and model choice open. The [simulation study](https://github.com/genglyu/weftlark/blob/main/reports/validation/authoring/README.md) separates reusing a design tool from copying the resulting motion. A verifier can initiate another design task even when the local monitor never asked for help.

## Reusing ways to solve new problems

Weftlark takes its name from two images, a bird building a nest and a knitter combining familiar stitches into a new pattern. Move the nest to a different fork. The old twig positions may be useless, but the builder can still reuse ways of securing a first twig and checking its support.

Consider an experienced paper folder designing a new bird. Finger movements, a straightedge technique and a crane diagram each save different work. A method for designing crease patterns can produce a new diagram. A habit of testing an uncertain fold on scrap paper can guide the designer across many shapes. Check the fold on different paper, test the design method on unseen shapes, and include wasted paper and rework when evaluating the choice to experiment. These are different claims about reuse, with no fixed number of control layers.

A planner may introduce an information-gathering goal during ordinary work, before a fault or an interrupt. An obscured right wrist view may prompt a request for a side view from the left wrist. The reusable part might be how to identify what is missing, obtain evidence and decide when to stop looking. Another robot may use a different sensor. A hypothesis remains a proposal until checked, and a physical probe needs its own authority.

## System boundaries

- **Perception and state estimation** maintain estimates of the body, objects, space and contacts. Keep capture and arrival times. During an occlusion, retain the age of the last measurement and label predictions separately.
- **Body and world models** predict how an action changes the robot and its surroundings. A finger can track its target while a pen slips. Compare short action alternatives and revise predictions as observations arrive.
- **Cognition, planning and skills** share goals and observable completion criteria. The planner selects skills, allocates resources and handles exceptions. A skill owns a local objective and termination conditions. Multimodal models, search and rules can each contribute.
- **Motion and local feedback** propose actions within a defined range. The platform owns adaptation to drivers, clock alignment, resource arbitration, execution acknowledgments and independent protection. A rejected request leaves the actual physical state to be measured.
- **Experience, memory and learning** preserve available evidence, predictions, actions, acknowledgments and later outcomes. Simulator truth may score an attempt. Deployment policies receive only information available at decision time. Episodes support retrieval, offline training and regression testing.

These responsibilities can share a network, run at different rates or sit in different processes. For a mobile robot, the passage through a doorway takes the place of a stitch, and the traversable region replaces loop geometry. Both can share observation timing, outcome checks and recovery principles while defining their own state variables and motion limits.

## How information reaches a writer

The [information flow diagrams](https://github.com/genglyu/weftlark-protocol/blob/main/guides/flow.md) trace the request from an external task board through capability selection, observations, proposals, writes and independent acceptance. [Membership](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/membership-v1.md) ties each active selection to specific provider instances. On removal, the affected selection retains its claims until the host can account for each dependency. [Use](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/use-v1.md) checks whether the evidence still covers the actual point of use. The [downstream example](../examples/hotplug/README.md) changes providers while the Rust application stays up.

A coding agent can inspect trajectories, build tools and propose executable policies or monitors. The recipient evaluates the candidate and decides whether to adopt it. The [program guidance](https://github.com/genglyu/weftlark-protocol/blob/main/guides/programs.md) separates reproducible decisions from timing assumptions and physical outcomes. The [pen audit](https://github.com/genglyu/weftlark/blob/main/reports/validation/programs/README.md) traces changed setpoints to individual transitions and to paired regressions in an archived simulation.

## Device abstraction and implementation languages

Before installation, [Capability 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-v1.md) separates a skill's needs from advertised operating ranges and independently checked host evidence. A local registry can supply native functions, explicit converters and selected memories. Resolve the complete dependency tree with its shared resource and timing constraints before committing to a device. A tie or incomplete search leaves the request unbound. Losing a selected dependency invalidates the old route. A replacement needs new checks, a new binding and a fresh grant.

**Weftlark defines shared behavior above the device abstraction. Implementations may use different languages.** The framework can specify how to request an action and verify its outcome. Actual capabilities depend on the device.

The [four-language rail replay](https://github.com/genglyu/weftlark/blob/main/reports/validation/languages/README.md) compares the same decision at each sample. For a short rule the call overhead can exceed the computation. Keep dense feedback near its observations and exchange goals, parameters and requests for review across boundaries. Preserve the original sample time and check freshness again at the device.

| Boundary | Owner | Responsibility |
| --- | --- | --- |
| Devices, firmware and drivers | Device provider | Existing languages, SDKs, control modes, inner loops, clocks and fault behavior |
| Adaptation and capability declarations | Platform integrator | Translate verified capabilities, units, frames, timing and acknowledgments. Preserve missing or unknown information |
| Perception, planning, skills, feedback, memory and learning | Framework users | Exchange information with agreed semantics. Choose languages, models, process boundaries and transports independently |

**Evidence for one action**

1. Declare the resource, modes, axis order, units, bounds, feedback sources and clock constraints. A velocity-only driver cannot fulfill a position request by relabeling a field.
2. Check skill prerequisites and issue a time-limited reference with bounded deviations. Local feedback proposes a candidate from observations available at decision time. Arrival time alone cannot establish freshness when capture time is unknown.
3. Local supervision retains veto authority. Give each resource one writer. Recheck capabilities and generations on reconnect and invalidate old permissions. The platform defines task-specific expiry behavior.
4. Record a proposal, dispatch, acknowledgment, observed effect and task verification separately. Closed fingers alone cannot prove a secure grasp. A stop acknowledgment still needs evidence of a stationary base.

**The resource determines scale.** A skill consumes an ordered snapshot with M numeric channels and proposes a complete command for N outputs. These finite dimensions are independent. A resource groups actuators requiring one authority and one commit. A sensor with no actuator can supply multiple resources. [Composition and admission](https://github.com/genglyu/weftlark-protocol/blob/main/base/dimensions.md) require conserving timing, identity and atomicity when scaling or partitioning.

**The protocol and the recommended framework have separate releases.** [Protocol 0.2](https://github.com/genglyu/weftlark-protocol/blob/main/README.md) defines bounded delegation, assistance and revalidation, a final authority check and evidence-based acceptance. The task board is external. Implementations can use fixed state machines, local controllers or optional high-level solvers. No specific layer count, language, connection or learning algorithm is required.

The [Rust framework](../src/lib.rs) preserves authority across sessions on each resource. When several skills request help, the default policy selects the earliest deadline. A custom policy may change their ranking. Advice still requires a new observation and local review, and the platform retains veto authority. Independent Python and C++ peers passed [synthetic replay checks](validation.zh-CN.md). Hardware integration, timing and recovery require further validation on each platform.

## A model can take several roles

A model can issue a numerical proposal for one observation, choose an informative test, predict the next measurement or write a controller for later use. An external task board supplies goals. Attention arbitration decides when to engage a model. Only the current resource writer can dispatch the proposal. A live controller must cover the entire time to effect, including queueing, inference, review and actuator response. A paused simulator can wait for a coding harness.

The [visual arm experiment](https://github.com/genglyu/weftlark/blob/main/reports/validation/visual/README.md) compares two mechanisms with identical starting pixels and opposite shoulder responses. One authorized motion can distinguish them. A moving target can also put the arm near its goal after an incorrect prediction. Keep the task result, the evidence about the model and the eligibility of a skill for later reuse separate. The [workspace handoff](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/authoring-v1.md) preserves the tools and proposals. Each receiver evaluates behavior under its own conditions.

[Residual 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/residual-v1.md) binds a pre-action expectation to the actual dispatch, acknowledgement and a comparable sample. One disjoint interval contradicts the prediction. Partial overlap or missing evidence can leave it inconclusive. Control and task acceptance remain separate.

## Reuse existing components

The optional [Component 1 host](../crates/component/src/lib.rs) tracks the exact service instances used by each consumer. Withdrawal closes the affected paths before cleanup. Consumers release dependencies only after cleanup succeeds. The physical resource owner separately checks permission, effects and release.

Prefer established tools for clearly defined roles. Examples include [MuJoCo or Omniverse Kit / PhysX](https://github.com/genglyu/weftlark/blob/main/reports/validation/rehearsal/README.md) for physics, [ROS 2](https://github.com/genglyu/weftlark/blob/main/reports/validation/transport/README.md) for delivery, [RoboHarness](https://github.com/genglyu/weftlark/blob/main/reports/validation/roboharness/README.md) for a development workspace and Git for small revision records. Choose each independently. The integration supplies explicit units, time bounds, sources, capability checks and failure behavior. Weftlark keeps authority, evidence and version selection consistent across those choices. A fixed local skill may require none of these external services.

## Optional internal simulation

An execution environment supplies measurements for its own run. An internal model explores alternatives from an authorized snapshot. Both roles can use existing engines such as MuJoCo or PhysX with separate state, clocks and evidence. [Forecast 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/planning/forecast-v1.md) records the question, model, conditions, trajectories and expiry. Its result can inform planning or answer a live request. Resumption requires observation and local review. Only actions actually taken can be compared with later measurements. Persisting a revised model or a learned shortcut requires a separate [learning review](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/learning-v1.md).

## Individuals and collectives

A hand, a robot or a swarm can each own a task, memory, skills and a selection history. A collective can itself fill a role in a larger collective. Members may learn independently, share a candidate, refuse a task or roll back locally. Each resource retains its own final writer. A fleet must demonstrate its joint outcome. Two vehicles can both follow their schedules and still occupy the same crossing.

[Collective 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/collective-v1.md) separates transferable task entries from the recipient's private fit. Transferring a left-hand skill may require a reflection, a joint permutation and new zeros. Two AGVs of the same design can require different mounting corrections. Compatible chassis behavior does not establish arm capability or clearance. Merge relative to a known common selection, explicitly resolve divergent edits and qualify the result on the recipient. A change of member selection invalidates the old group combination, including a return to previously selected content. See the [synthetic comparisons](https://github.com/genglyu/weftlark/blob/main/reports/validation/collective/README.md).

[Sharing within a collective](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/sharing.md) distinguishes a live observation, a delegated job, an acquired method and a joint skill. Ask what the recipient can do after the source leaves. In a [two-slide MuJoCo comparison](https://github.com/genglyu/weftlark/blob/main/reports/validation/codex/README.md), exchanging the final action tables passed 3 of 36 cases. Sharing the tool that generated them and fitting and practicing separately passed 36 of 36. This comparison does not measure time saved against learning from scratch. The [Rust directory example](../examples/rust/wire/share_catalog.rs) finds portable entries and checks their bytes before any local selection.

## Capabilities can diverge

An arm with a parallel gripper can reuse a suction arm's procedure for reading an obscured label. It has no obligation to offer suction. The receiver evaluates a candidate against its own retained commitments. A change from grasping objects 20–80 mm wide to 20–40 mm wide changes the contract even if the skill keeps its name. The earlier evaluation still records losses against the original target.

[Capability Set 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/runtime/capability-set-v1.md) separates the local predecessor from a donor reference. Record the old and new requirements, explicit withdrawals and the implementation for each entry. A Git history can preserve both the readable changes and the old implementation. A current match still requires fresh evidence on the actual host. Retiring an entry does not release an existing obligation.

### Shared methods, local parameters and competing branches

Two grippers can use one wrist-camera projection program. Each attachment needs verified geometry and calibration. A forecast of self-occlusion depends on motion throughout exposure. A closer object can occupy a pixel inside the predicted silhouette. Keep the original image and treat a monocular projection as a hint about where to look first. A new attachment invalidates old frames even when the original tool returns.

The [practice example](https://github.com/genglyu/weftlark-protocol/blob/main/examples/learning/branches.md) tracks candidate ancestry separately from selections for use. Within one task, configuration and budget, reject violations and set aside incomplete evaluations before comparing trade-offs. Faster and gentler variants can both contribute to another generation. The host chooses how to generate candidates and must evaluate the final choice on fresh conditions before adoption.

## Industrial AGVs

Use a fixed, deterministic behavior tree by default. Preserve feedback, pre-commit checks, independent acceptance and the approved cycle. Repetition cannot silently speed up operations or remove checks. Consider a simplified component only after measuring a resource constraint on the target. Every iteration, including calibration changes, transfers and group policies, requires independent evaluation and explicit human approval before use. Recheck approval at loading. The [industrial policy](https://github.com/genglyu/weftlark-protocol/blob/main/guides/industrial.md) applies to these deployments.

## Optional sensing

A local skill can request an image without asking a planner for help. [Sampling 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/execution/sampling-v1.md) separates predicted sensor quality, timely arrival and remaining opportunities to affect the result. Record exposure, arrival, processing and actual use separately. Check both the decision cutoff and the time left for an action to have an effect. An agent may skip images because it already knows enough, because a correction is no longer possible or because it misjudged the risk. Compare paired gains and losses alongside independent acceptance.

## Learning from counterexamples

The choice of a skill, the timing of an observation and the decision to ask for help can each change while the skills themselves stay fixed. Record what the decision maker could know at the first point where the two versions diverged. If indistinguishable situations require incompatible actions and no timely observation can separate them, changing the selector alone cannot guarantee success. Revisit the available capabilities or the scope of the task.

In the [handoff study](https://github.com/genglyu/weftlark/blob/main/reports/validation/recovery-exit/README.md), six requests for help while holding an object became requests before pickup. To assess handoff, start both versions with the object already held. The same distinction matters for a service that rejects requests before a write begins. Measure recovery separately from admission.

[Comparison 1](https://github.com/genglyu/weftlark-protocol/blob/main/profiles/learning/comparison-v1.md) pairs a candidate with its baseline under a plan fixed by the receiver. Keep the history of selected versions and the evidence from rejected candidates. Once a disclosed failure informs a revision, retest that case as a known regression and use fresh conditions for the holdout. Selection for a future run still requires a separate decision.

## Skill learning

A testable interpretation of muscle memory is that a practiced skill could retain success and recovery on unfamiliar cases while requiring fewer high-level interventions and fewer live images.

The local provider retains its versioned procedure or parameters. A high-level teacher can guide discovery, simulation or training. After qualification, the local skill should remain usable within its declared conditions after a change of planner. Revoking a delegation leaves the procedure intact.

1. **Interpret a few demonstrations.** Infer possible goals and skill boundaries. Vary incidental initial conditions to test which relationships matter. Report prior training, demonstrations and practice separately.
2. **Practice with guidance.** Allow frequent observations and corrections. Keep the timing, reason and action for each intervention, including failed attempts and recovery.
3. **Consolidate a local skill.** Train a smaller closed-loop policy on stable segments. Restore observation, request help or replan when evidence is insufficient or operating conditions change.
4. **Evaluate independently.** Hold out objects, poses and environments. Compare continuous guidance, reduced guidance, fixed trajectories and feedback with recovery. Report success, unknown outcomes, interventions per success, observation rate, recovery time and energy. Retest earlier skills after learning new ones.

Count high-level interventions and visual observations separately. A pen may slip while joint tracking looks accurate. Intermittent vision can check predictions and prompt renewed observation or planning.

For example, compare two visually identical pens with opposite mass offsets. The policy receives monocular images and joint feedback. An independent evaluator checks five consecutive turns, drops, autonomous retrieval and success within three attempts. Report results separately by offset direction and vary occlusion and delay. Weftlark has yet to demonstrate this transfer. The [hand experiments](https://github.com/genglyu/Astra-hand/blob/main/research/RESULTS.md) use task-specific policies and evaluation criteria.

## Runnable subset

The [simulated rail experiment](https://github.com/genglyu/weftlark-python/blob/main/docs/simulation.zh-CN.md) closes a single-resource loop across a separate rehearsal model and either MuJoCo or PhysX. The local skill extracts an early slowdown rule from its own applied commands and encoder history. A new run needs fresh authority and evidence. [Paired trials](https://github.com/genglyu/weftlark/blob/main/reports/validation/rail/README.md) include cases where the model declines to propose a continuation.

The [Rust example](../examples/rust/core/skills.rs) exercises delegation, assistance, review, dispatch and acceptance. The original Python prototype assigns a resource and selects a skill using fixed rules. It generates motion references, applies local feedback, checks timing and limits, and records a decision history. Each synthetic hand or base episode uses one observation stream. Run this in the repository root.

```python
from weftlark.demo import episode

run = episode("hand")
assert run.decisions[3].rejection == "stale_sample"
assert run.decisions[3].observation.sampled_ns == 0
assert run.decisions[4].candidate is not None
assert run.summary()["task_outcome"] == "unknown"
```

This example shows rejection of a stale observation and recovery on a fresh one. Independent task verification, physical sensors, a learned world model, training and hardware execution remain open. See the [control rules](https://github.com/genglyu/weftlark-python/blob/main/docs/control.md) and [episode tests](https://github.com/genglyu/weftlark-python/blob/main/tests/test_experience.py).
