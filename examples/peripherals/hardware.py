"""Simulated bus and interchangeable MJCF modules. No matching policy here."""

from dataclasses import dataclass

import mujoco as mj
import numpy as np

from examples.catch import bench, mujoco_plant, policy

# Device registers in sensor_user. A bus address need not encode a role.
SWITCH = 101
ARRAY = 207
DEPTH = 310
UNKNOWN = 999


@dataclass(frozen=True)
class Module:
    model: int
    serial: int
    period_us: int = 2000
    firmware: int = 1
    shift_mm: int = 0
    reverse: bool = False
    omit: int = -1

    def parts(self):
        xs = (30, 0, -30) if self.model == ARRAY else (0,)
        for channel, x in enumerate(xs):
            if channel == self.omit:
                continue
            if self.model == DEPTH:
                pos = (0, 0, 120 + self.shift_mm)
                axis = "0 0 1" if self.reverse else "0 0 -1"
            else:
                pos = (x, -200, 205 + self.shift_mm)
                axis = "0 -1 0" if self.reverse else "0 1 0"
            yield channel, pos, axis


def assemble_model(scene, modules):
    sites, sensors = [], []
    for m in modules:
        for channel, pos, axis in m.parts():
            name = f"plug{len(sites)}"
            coords = " ".join(str(x / 1000) for x in pos)
            registers = f"{m.model} {m.serial} {channel} {m.period_us} {m.firmware}"
            sites.append(f'<site name="{name}" pos="{coords}" size="0.001" zaxis="{axis}"/>')
            sensors.append(f'<rangefinder name="{name}" site="{name}" user="{registers}"/>')
    xml = mujoco_plant.XML.format(z=scene.height_mm / 1000)
    xml = xml.replace("</worldbody>", "".join(sites) + "</worldbody>")
    return xml.replace(
        "</mujoco>", "<sensor>" + "".join(sensors) + "</sensor></mujoco>"
    ).encode()


class Plant(mujoco_plant.Plant):
    """Expose the old application-facing API only through the installed graph.

    The inherited light-ray API is reserved for the original lower presence
    beam and the separate post-interrupt diagnostic grid. There is no legacy
    path for the 205 mm trigger, vertical witness depth or ordinary writes.
    """

    def __init__(self, scene, modules):
        self.description = assemble_model(scene, modules)
        self.model = mj.MjModel.from_xml_string(self.description.decode())
        self.data = mj.MjData(self.model)
        self.data.qpos[0] = scene.x_mm / 1000
        mj.mj_forward(self.model, self.data)
        self.hit = np.empty(1, dtype=np.int32)
        self.direction = np.array([0.0, 1.0, 0.0])
        self.epoch = 1
        self.now = 0
        self.reads, self.writes, self.events, self.losses = [], [], [], []
        self.after_receipt = self.before_write = self.after_proposal = None

    def attach(self, run):
        super().attach(run)
        audit = run.audit

        def tee(event):
            self.events.append(event)
            audit(event)
            if event["op"] == "ack" and self.after_receipt:
                self.after_receipt(self, event["seq"])
            if event["op"] == "propose" and self.after_proposal:
                self.after_proposal(self, event["seq"])

        run.audit = tee
        self.ports()

    def ports(self):
        return self.binding.use(self.engine.run, self.now)

    def ray(self, x, height):
        ports = self.ports()
        if height == ports["learned"].ray_mm / 1000 and x == 0:
            return ports["trigger"]()
        if (x == 0 and height == bench.LOWER) or (
            self.engine.run.requests and round(height * 1000) in range(40, 281, 30)
        ):
            return super().ray(x, height)
        raise ValueError("undeclared_ray")

    def range_m(self):
        return self.ports()["depth"]()

    def ledge_positions_um(self):
        self.ports()
        return super().ledge_positions_um()

    def write_pair(self, values, seq):
        result = super().apply(values, seq)
        self.writes.append((self.now, seq, values))
        return result

    def apply(self, values, seq):
        if self.before_write:
            self.before_write(self, seq)
        return self.ports()["actuator"](values, seq)

    def advance(self, index):
        self.now = index * policy.STEP
        super().advance(index)
        # mj_step computes sensor positions before integration. Use the
        # updated transforms from the parent before the next sample.
        mj.mj_sensorPos(self.model, self.data)
        self.now += policy.STEP

    def disconnect(self, serial):
        """Drop a bus registration on this model. Never mutate the application."""
        rows = self.model.sensor_user
        selected = rows[:, 1] == serial
        if not selected.any():
            raise ValueError("device_absent")
        rows[selected, 1] = 0
        self.losses.append((self.now, serial))
        self.ports()  # notify now, even when the skill no longer requests a frame
