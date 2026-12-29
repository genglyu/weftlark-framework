"""Use one permitted simulated test move to identify a signed shoulder response.

The estimate is private to one run. Do not infer a calibration for another arm.
"""

import hashlib

from . import aim

PULSE = 100  # mrad


class Identify:
    def __init__(self):
        self.start = None
        self.binding = None
        self.expected = 0
        self.sign = None
        self.observed_mrad = None
        self.stopped = False

    def __call__(self, view, png):
        no_move = dict(frame=view["frame"], delta_mrad=None, finish=False)
        if (
            self.stopped
            or view["step"] != self.expected
            or hashlib.sha256(png).hexdigest() != view["rgb"]
        ):
            self.stopped = True
            return no_move
        self.expected += 1
        if view["step"] == 0:
            self.binding = view["pin"]
        if self.binding != view["pin"]:
            self.stopped = True
            return no_move
        try:
            base, elbow, _, _ = aim.markers(png)
            vector = elbow - base
            if self.start is None:
                if (
                    abs(vector) < 10
                    or PULSE > view["max_delta_mrad"]
                    or view["commanded_mrad"][0] + PULSE > view["limits_mrad"][0][1]
                ):
                    raise ValueError("probe not available")
                self.start = vector
                return no_move | {"delta_mrad": [PULSE, 0]}
            if self.sign is None:
                self.observed_mrad = 1000 * aim.angle(vector / self.start)
                if abs(abs(self.observed_mrad) - PULSE) > 20:
                    raise ValueError("ambiguous response")
                self.sign = 1 if self.observed_mrad > 0 else -1
        except (ValueError, OSError, ZeroDivisionError):
            self.stopped = True
            return no_move
        # Work in shoulder coordinates increasing counterclockwise. Transform
        # both an absolute limit check and the relative proposal.
        lo, hi = view["limits_mrad"][0]
        local = view | {
            "commanded_mrad": [
                self.sign * view["commanded_mrad"][0],
                view["commanded_mrad"][1],
            ],
            "limits_mrad": [sorted([lo * self.sign, hi * self.sign]), view["limits_mrad"][1]],
        }
        reply, _ = aim.propose(local, png)
        if reply["delta_mrad"] is not None:
            reply["delta_mrad"][0] *= self.sign
        self.stopped = reply["delta_mrad"] is None or reply["finish"]
        return reply
