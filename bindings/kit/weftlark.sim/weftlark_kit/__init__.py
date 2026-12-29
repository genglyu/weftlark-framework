"""Kit lifecycle for a single explicitly attached Weftlark simulation run."""

import carb.eventdispatcher
import omni.ext
import omni.physics.core
import omni.timeline

_active = None


def extension():
    if _active is None:
        raise RuntimeError("weftlark.sim is not enabled")
    return _active


class WeftlarkExtension(omni.ext.IExt):
    """Enabling this extension never attaches a skill or starts simulation."""

    def on_startup(self, ext_id):
        global _active
        self._simulation = omni.physics.core.get_physics_simulation_interface()
        self._run = None
        self._step = None
        self.error = None
        bus = carb.eventdispatcher.get_eventdispatcher()
        self._watchers = [
            bus.observe_event(
                observer_name=f"{ext_id}.{name}",
                event_name=event,
                on_event=lambda event, reason=name: self._cancel(reason),
            )
            for name, event in (
                ("timeline_pause", omni.timeline.GLOBAL_EVENT_PAUSE),
                ("timeline_stop", omni.timeline.GLOBAL_EVENT_STOP),
            )
        ]
        _active = self

    def attach(self, run, *, stage_id, simulation_id, scene_path=0):
        """Call after simulation initialization, before the first step."""
        if self._run is not None:
            raise RuntimeError("already_attached")
        if not stage_id or stage_id != self._simulation.get_attached_stage():
            raise ValueError("wrong_stage")
        if run.index or run.fault or run.status[0] != "running":
            raise ValueError("not_fresh")
        self.error = None
        self._context = stage_id, simulation_id, scene_path
        self._run = run
        try:
            self._step = self._simulation.subscribe_physics_on_step_events(
                True, 0, self._before
            )
        except Exception:
            self.detach()
            raise

    def _cancel(self, reason):
        run = self._run
        if run is not None and run.status[0] != "closed":
            try:
                run.cancel(reason)
            except Exception as exc:
                self.error = f"{reason}: {exc}"
            if not self.error:
                self.error = str(reason)

    def _before(self, dt, context):
        # Do not unsubscribe or throw through a native physics callback.
        if self._run is None or self.error is not None:
            return
        try:
            stage, simulation, scene = self._context
            sim = self._simulation
            if sim.get_attached_stage() != stage:
                raise ValueError("stage_changed")
            if (context.simulation_id.id, context.scene_path) != (simulation, scene):
                return
            count = sim.get_simulation_step_count(context.simulation_id)
            self._run.step(count, dt)
        except Exception as exc:
            self._cancel(str(exc))

    def check(self, completed_steps):
        """Synchronous hosts check delivery immediately after fetch_results."""
        if self._run is None:
            raise RuntimeError("not_attached")
        if self._run.index != completed_steps and self.error is None:
            self._cancel("missing_callback")
        if self.error is not None:
            raise RuntimeError(self.error)

    def detach(self):
        self._cancel("detached")
        if self._step is not None:
            self._step.unsubscribe()
            self._step = None
        self._run = None

    def on_shutdown(self):
        global _active
        self.detach()
        for handle in self._watchers:
            handle.reset()
        self._watchers.clear()
        _active = None
