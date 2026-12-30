"""Installed driver profiles, register enumeration and live sampling.

Only compiled MuJoCo metadata is used for enumeration. No scene identifier,
task verdict, pose of the falling ball or list of configured modules.
"""

import math
from collections import defaultdict
from dataclasses import dataclass

import mujoco as mj

from .hardware import ARRAY, DEPTH, SWITCH


@dataclass(frozen=True)
class Driver:
    output: str
    width: int
    delay_ns: int
    rated: dict


# Lab profiles. Timing figures are inputs to the scheduling model.
SUPPORTED = {
    SWITCH: Driver("trigger", 1, 100_000, {"height": ["mm", 150, 250]}),
    ARRAY: Driver("array", 3, 240_000, {"height": ["mm", 150, 250]}),
    DEPTH: Driver("depth", 1, 190_000, {"depth": ["um", 1000, 110000]}),
}


def project(slots):
    sample = slots["bundle"]

    def center():
        return sample()[1]

    return center


def gate(slots):
    sample = slots["distance"]

    def signal():
        d = sample()
        return d is not None and 0 <= d <= 400_000

    return signal


def registers(model, i):
    if (
        model.sensor_type[i] != mj.mjtSensor.mjSENS_RANGEFINDER
        or model.sensor_objtype[i] != mj.mjtObj.mjOBJ_SITE
        or model.sensor_dim[i] != 1
        or model.sensor_cutoff[i] != 0
        or model.sensor_noise[i] != 0
        or model.sensor_delay[i] != 0
        or any(model.sensor_interval[i])
        or any(model.sensor_history[i])
        or model.sensor_plugin[i] != -1
        or model.nuser_sensor != 5
    ):
        return None
    row = model.sensor_user[i]
    if any(not float(v).is_integer() for v in row):
        return None
    product, serial, channel, period, firmware = map(int, row)
    if serial <= 0 or not 0 < period <= 2**31 - 1:
        return None
    return product, serial, channel, period, firmware


def _watch(arrays, rows):
    """Keep live views of just these rows, including noncontiguous modules.

    Advanced NumPy indexing would copy the registers and silently make
    subsequent loss invisible. Ordinary slices keep watching the actual bus.
    """
    start = prior = min(rows)
    for index in sorted(rows)[1:] + [max(rows) + 2]:
        if index != prior + 1:
            for data in arrays:
                view = data[start : prior + 1]
                yield view, view.tobytes()
            start = index
        prior = index


class Device:
    def __init__(self, plant, ordered):
        self.plant = plant
        self.rows = tuple(ordered)
        m = plant.model
        self._registers = tuple(registers(m, i) for i in self.rows)
        self.product, self.serial, _, us, _ = self._registers[0]
        self.period = us * 1000
        self.driver = SUPPORTED[self.product]
        self.name = f"bus.{self.serial}"
        self._model = m
        self._data = plant.data
        self.addresses = tuple(int(m.sensor_adr[i]) for i in self.rows)
        self.sites = tuple(int(m.sensor_objid[i]) for i in self.rows)
        registers_live = (
            m.sensor_user,
            m.sensor_adr,
            m.sensor_type,
            m.sensor_dim,
            m.sensor_objtype,
            m.sensor_objid,
            m.sensor_cutoff,
            m.sensor_noise,
            m.sensor_delay,
            m.sensor_interval,
            m.sensor_history,
            m.sensor_plugin,
        )
        self._views = tuple(_watch(registers_live, self.rows)) + tuple(
            _watch((m.site_bodyid, m.site_pos, m.site_quat), self.sites)
        )

    def calibration(self):
        m = self.plant.model
        return dict(
            registers=self._registers,
            channels=[
                dict(
                    index=i,
                    site=s,
                    address=a,
                    body=int(m.site_bodyid[s]),
                    position=m.site_pos[s].tolist(),
                    rotation=m.site_quat[s].tolist(),
                )
                for i, s, a in zip(self.rows, self.sites, self.addresses, strict=True)
            ],
        )

    def live(self):
        return (
            self._model is self.plant.model
            and self._data is self.plant.data
            and all(view.tobytes() == before for view, before in self._views)
        )

    def read(self, data):
        raw = tuple(float(data.sensordata[a]) for a in self.addresses)
        if not all(math.isfinite(v) and (v == -1 or v >= 0) for v in raw):
            raise ValueError("invalid_range")
        if self.product == SWITCH:
            value = 0 <= raw[0] <= 0.4
        elif self.product == ARRAY:
            value = tuple(None if d < 0 else round(d * 1e6) for d in raw)
        else:
            value = max(0.0, raw[0])
        return raw, value

    def connect(self, slots):
        if slots:
            raise ValueError("sensor_has_inputs")

        def sample():
            raw, value = self.read(self.plant.data)
            self.plant.reads.append((self.plant.now, self.name, self.addresses, raw, value))
            return value

        return sample


def scan(plant):
    model = plant.model
    groups, ignored = defaultdict(list), []
    for i in range(model.nsensor):
        fields = registers(model, i)
        if fields is None:
            ignored.append(("unrecognized", i))
        else:
            groups[fields[1]].append((fields, i))

    devices = []
    for serial, rows in groups.items():
        (product, _, _, period, fw), _ = rows[0]
        driver = SUPPORTED.get(product)
        if driver is None or fw != 1:
            ignored.append(("unsupported", serial))
            continue
        rows.sort(key=lambda item: item[0][2])
        required = [(product, serial, c, period, 1) for c in range(driver.width)]
        if [r[0] for r in rows] != required:
            ignored.append(("channel_layout", serial))
            continue
        devices.append(Device(plant, [r[1] for r in rows]))
    return devices, ignored
