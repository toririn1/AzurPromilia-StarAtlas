"""Candidate gate for image-position confirmation, private prototype.

Does not detect new minimap geometry, player heading, game state or pixel identity.
Call begin once per fresh captured overworld sample; clear pending on context/scene
cut and never forward a pending candidate to route progress or collection checks.
"""
from dataclasses import dataclass
import math

@dataclass(frozen=True)
class PositionFix:
    area: int
    x: float
    z: float
    stamp: float

class PositionCandidateGate:
    """One scalar pending hypothesis, O(1), no capture, no timers.
    Preliminary constants intentionally conservative, not calibrated game speed.
    """
    def __init__(self):
        self.trusted = None
        self.pending = None
        self.context = None
        self.last_sample = None
        self.force_pair = True
        self._open = False
        self.pending_kind = None

    def discontinuity(self, stamp=None):
        """Scene/menu/map/capture close invalidates pending; next fix needs pair."""
        if stamp is not None and math.isfinite(stamp) and stamp > 0:
            if self.last_sample is None or stamp > self.last_sample:
                self.last_sample = stamp
        self.pending = None
        self.pending_kind = None
        self.force_pair = True
        self._open = False

    def begin(self, stamp, context, *, overworld=True):
        self._open = False
        if not overworld:
            self.discontinuity(stamp)
            return False
        if not math.isfinite(stamp) or stamp <= 0:
            return False
        if self.last_sample is not None and stamp <= self.last_sample:
            return False
        self.last_sample = stamp
        if self.context != context:
            self.discontinuity()
            self.context = context
        self._open = True
        return True

    def miss(self):
        """Explicit rejected localization breaks pending confirmation streak."""
        self.pending = None
        self.pending_kind = None
        self._open = False

    def accept(self, area, x, z, *, weak=False, kind="local"):
        if not self._open:
            return False
        self._open = False  # no two candidates from one acquired frame
        if not (math.isfinite(x) and math.isfinite(z)):
            self.pending = None
            self.pending_kind = None
            return False
        fix = PositionFix(int(area), float(x), float(z), self.last_sample)
        old = self.trusted
        near = False
        if old is not None and old.area == fix.area:
            dt = fix.stamp - old.stamp
            # Bound local acceptance even after long outages; distant moves
            # still recover by corroboration, not permanent rejection.
            allowance = max(30., min(80., 22. * dt + 12.))
            near = 0. < dt and math.hypot(fix.x-old.x, fix.z-old.z) <= allowance
        if not (self.force_pair or weak or not near):
            self.trusted, self.pending = fix, None
            self.pending_kind = None
            return True
        p = self.pending
        if p is not None and p.area == fix.area:
            dt = fix.stamp - p.stamp
            tolerance = min(28., max(8., 22. * dt + 8.))
            if 0. < dt <= 1.5 and math.hypot(fix.x-p.x, fix.z-p.z) <= tolerance:
                self.trusted, self.pending, self.force_pair = fix, None, False
                self.pending_kind = None
                return True
        self.pending = fix
        self.pending_kind = kind
        return False
