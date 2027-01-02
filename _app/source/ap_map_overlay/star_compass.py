"""Camera-relative navigation from a north-up, normalized 246 px minimap."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import logging
import math
import os
from typing import TYPE_CHECKING

import cv2
import numpy as np

from .app_meta import STATIC_DIR
from .proxy_continuity import ProxyContinuity
from . import rare_live_diag
from .rare_rim_proposal import rim_rejection_reason

if TYPE_CHECKING:
    from .gps_router import GpsWaypoint
    from .vision_engine import VisionSnapshot

ICON_PATH = STATIC_DIR / "assets/special_kibo_compass.png"
EGG_TEMPLATE_PATH = STATIC_DIR / "assets/rare_kibo_egg_template.png"
DISK_SIZE = 246
CENTER = DISK_SIZE / 2
_STRONG_ATLAS_FIX = .55
log = logging.getLogger(__name__)


def map_bearing(dx: float, dy: float) -> float:
    """Bearing of a native map pixel displacement; screen Y increases south."""
    return math.degrees(math.atan2(dx, -dy)) % 360.0


def relative_bearing(bearing: float, view_heading: float) -> float:
    return (bearing - view_heading + 180.0) % 360.0 - 180.0


@dataclass(frozen=True, slots=True)
class CompassTarget:
    angle_deg: float
    distance_m: float
    label: str = ""
    opacity: float = 1.0
    waypoint_index: int | None = None


@dataclass(frozen=True, slots=True)
class StarCompassState:
    active: bool = False
    gps: CompassTarget | None = None
    kibo: CompassTarget | None = None
    sound_edge: bool = False
    radar_locked: bool = True
    kibo_acquired_frame: int | None = None
    camera_heading_pending: bool = False
    rare_heading_pending: bool = False
    gps_target_key: tuple | None = None
    experimental_heading: bool = False
    gps_map_bearing: float | None = None
    actor_proxy_heading: bool = False
    proxy_hold_pending: bool = False
    direct_gps: bool = False

    @property
    def is_empty(self) -> bool:
        return not self.active or (self.gps is None and self.kibo is None)


@dataclass(frozen=True, slots=True)
class RadarCalibration:
    """Distances and geometry are in the 246 px disk, HSV uses OpenCV units."""
    # A weaker registration needs measured HUD geometry to open the same gate.
    min_lock_confidence: float = 0.45
    usable_radius_px: float = .98 * CENTER + 1  # One pixel for HUD resampling/registration.
    body_hsv_min: tuple[int, int, int] = (99, 40, 105)
    body_hsv_max: tuple[int, int, int] = (165, 255, 255)
    gold_hsv_min: tuple[int, int, int] = (4, 72, 132)
    gold_hsv_max: tuple[int, int, int] = (33, 255, 255)
    icon_height_range_px: tuple[int, int] = (14, 49)
    min_shape_iou: float = 0.65
    min_gold_recall: float = 0.46
    min_color_correlation: float = 0.70
    confirm_frames: int = 3
    atlas_hold_s: float = 2.5
    target_hold_s: float = 1.0
    fade_out_s: float = .35
    position_tolerance_px: float = 9.0
    max_gap_s: float = 0.75
    sound_cooldown_s: float = 15.0
    distance_multiplier: float = 1.0
    static_artifact_travel_m: float = 18.0
    static_artifact_shift_px: float = 5.0

    def __post_init__(self):
        thresholds = (self.min_lock_confidence, self.min_shape_iou, self.min_gold_recall,
                      self.min_color_correlation)
        if not all(0 < value <= 1 for value in thresholds):
            raise ValueError("Confidence and match thresholds must be in (0, 1].")
        if not (0 < self.usable_radius_px <= CENTER
                and 0 < self.icon_height_range_px[0] <= self.icon_height_range_px[1] < DISK_SIZE
                and self.confirm_frames >= 2 and self.atlas_hold_s > 0
                and self.target_hold_s > 0 and self.fade_out_s > 0
                and self.position_tolerance_px > 0 and self.max_gap_s > 0
                and self.sound_cooldown_s >= 0 and self.distance_multiplier > 0):
            raise ValueError("Invalid minimap geometry, calibration or frame counts.")


# Sample independent annuli so a white POI, label or the central arrow cannot
# masquerade as a wide translucent sector extending out from the player.
_ANGLES = np.deg2rad(np.arange(360, dtype=np.float32))
_RADII = np.linspace(15, 76, 24, dtype=np.float32)[:, None]
_FAN_X = CENTER + _RADII * np.sin(_ANGLES)
_FAN_Y = CENTER - _RADII * np.cos(_ANGLES)
_FADE_RADII = np.arange(28, 64, dtype=np.float32)[:, None]
_FADE_X = CENTER + _FADE_RADII * np.sin(_ANGLES)
_FADE_Y = CENTER - _FADE_RADII * np.cos(_ANGLES)


def _angular_runs(lit: np.ndarray):
    for start in np.flatnonzero(lit & ~np.roll(lit, 1)):
        length = 1
        while length < len(lit) and lit[(start + length) % len(lit)]:
            length += 1
        yield start, length


def _faded_sector_heading(disk: np.ndarray) -> float | None:
    # A translucent cone can cross a coastline. On uninterrupted terrain its
    # white contribution decays smoothly with radius in *all three* channels.
    # Start beyond the central player/ore stack and stop short of rim icons.
    samples = cv2.remap(disk[:, :, :3], _FADE_X, _FADE_Y, cv2.INTER_LINEAR).astype(np.float32)
    bands = np.median(samples.reshape(6, 6, len(_ANGLES), 3), axis=1)
    radius = np.arange(6, dtype=np.float32) - 2.5
    slope = np.einsum("r,rac->ac", radius, bands) / np.dot(radius, radius)
    fit = bands.mean(axis=0) + radius[:, None, None] * slope
    error = np.sqrt(np.mean((bands - fit) ** 2, axis=(0, 2)))
    drop = -5 * slope
    lit = (drop.min(axis=1) > 8) & (drop.mean(axis=1) > 14) & (error < 5)
    light = bands.mean(axis=2)
    headings = []
    for start, length in _angular_runs(lit):
        if not 12 <= length <= 120:
            continue
        end = start + length - 1
        # At least one flank must expose unlit terrain. A hillside can have
        # the same radial slope on both sides and provides no camera bearing.
        for inside, outside in ((start + 3, start - 6), (end - 3, end + 6)):
            flank = light[:, outside % len(lit)]
            contrast = light[:, inside % len(lit)] - flank
            if (np.count_nonzero(contrast > 12) >= 4 and np.ptp(flank) < 15
                    and contrast[:2].mean() - contrast[-2:].mean() > 8):
                # Interpolate the two transitions in the limiting radial drop.
                # Indices stay unwrapped, including for a cone crossing north.
                margin = np.minimum.reduce((drop.min(axis=1) - 8, drop.mean(axis=1) - 14, 5 - error))
                lo = _edge_crossing(margin, start, -1)
                hi = _edge_crossing(margin, end, 1)
                headings.append(((lo + hi) * .5) % 360)
                break
    return float(headings[0]) if len(headings) == 1 else None


def _edge_crossing(margin, inside, direction):
    a = margin[inside % len(margin)]
    b = margin[(inside + direction) % len(margin)]
    return inside + direction * float(np.clip(a / max(1e-6, a - b), 0, 1))


def sector_heading(disk: np.ndarray) -> float | None:
    samples = cv2.remap(disk[:, :, :3], _FAN_X, _FAN_Y, cv2.INTER_LINEAR).astype(np.float32)
    b, g, r = samples.transpose(2, 0, 1)
    # White and pale cyan both lift blue and green above the terrain baseline.
    if disk.dtype == np.uint8:
        # Avoid strided channel reductions for the normal byte capture.
        light = np.minimum(b, g) - 0.42 * (np.maximum(np.maximum(b, g), r) - np.minimum(np.minimum(b, g), r))
    else:
        # Preserve reduction behavior for atypical floating-point inputs.
        light = np.minimum(b, g) - 0.42 * (samples.max(axis=2) - samples.min(axis=2))
    bands = np.median(light.reshape(4, 6, -1), axis=1)
    bands -= np.median(bands, axis=1, keepdims=True)
    bands = (np.roll(bands, 1, axis=1) + 2 * bands + np.roll(bands, -1, axis=1)) * 0.25
    threshold = np.maximum(11.0, 0.47 * np.percentile(bands, 94, axis=1, keepdims=True))
    evidence = bands > threshold
    # Allow an icon to occlude two annuli over part of an otherwise continuous fan.
    lit = evidence.sum(axis=0) >= 2
    candidates = []
    for start, length in _angular_runs(lit):
        if 24 <= length <= 120:
            indices = (start + np.arange(length)) % len(lit)
            # Both flanks must step back down. Coastlines and roads often have
            # one sharp flank with a broad bright plateau beyond the other.
            before = bands[:, (start + np.arange(-12, -3)) % len(lit)].mean(axis=1)
            after = bands[:, (start + length + np.arange(3, 12)) % len(lit)].mean(axis=1)
            left = bands[:, indices[:9]].mean(axis=1) - before
            right = bands[:, indices[-9:]].mean(axis=1) - after
            if np.count_nonzero(left > 8) < 3 or np.count_nonzero(right > 8) < 3:
                continue
            runs = evidence[:, indices]
            supported = np.flatnonzero(runs.mean(axis=1) >= 0.73)
            if len(supported) >= 3:
                # Locate each half-height crossing in the continuous intensity
                # profile. Independent annuli suppress a POI on a single flank.
                centers = []
                for row in supported:
                    plateau = np.median(bands[row, indices])
                    flanks = []
                    for edge, direction, base in ((start, 1, before[row]), (start+length-1, -1, after[row])):
                        margin = bands[row] - (base + plateau) * .5
                        span = edge + direction * np.arange(-6, 10)
                        hits = np.flatnonzero(margin[span % len(lit)] > 0)
                        if len(hits) and hits[0] > 0:
                            flanks.append(_edge_crossing(margin, span[hits[0]], -direction))
                    if len(flanks) == 2:
                        centers.append(sum(flanks) * .5)
                if not centers:
                    continue
                strength = float(np.median(bands[:, indices])) * math.sqrt(length)
                candidates.append((strength, float(np.median(centers)) % 360))
    candidates.sort(reverse=True)
    if not candidates:
        return _faded_sector_heading(disk)
    if len(candidates) > 1 and candidates[1][0] >= 0.78 * candidates[0][0]:
        return None
    return candidates[0][1]



# On a normalized 246 px disk the translucent view cone spans ~100 degrees.
# Sample outside the chevron and inside the rim. Alpha fades with radius.
_EDGE_R = np.arange(16, 74, 2, dtype=np.float32)
# Sample the same perpendicular distance either side of each ray.
# A fixed angular span would straddle much more terrain near the rim.
_EDGE_SIN = np.sin(_ANGLES)[:, None]
_EDGE_COS = np.cos(_ANGLES)[:, None]
_EDGE_X = np.hstack([CENTER - .5 + _EDGE_R * _EDGE_SIN + dx * _EDGE_COS for dx in (-2.5, 2.5)])
_EDGE_Y = np.hstack([CENTER - .5 - _EDGE_R * _EDGE_COS + dx * _EDGE_SIN for dx in (-2.5, 2.5)])
_EDGE_ALPHA = (.26 - .0029 * _EDGE_R)[:, None]
_PEAK_OFFSETS = np.arange(-4, 5)


def paired_sector_heading(disk: np.ndarray | None) -> float | None:
    """Fit the two flanks of the translucent cone in one frame."""
    if disk is None or disk.shape[:2] != (DISK_SIZE, DISK_SIZE):
        return None
    samples = cv2.remap(disk[:, :, :3], _EDGE_X, _EDGE_Y, cv2.INTER_LINEAR).astype(np.float32)
    before, after = np.split(samples, 2, axis=1)
    delta = (after - before) / np.maximum(55, 255 - np.minimum(after, before))
    usable = np.abs(delta) < .35
    ratio = delta / _EDGE_ALPHA

    def fit(v):
        # Normalized reduction in L1 error for a white overlay vs no overlay.
        return ((2 * np.clip(v, 0, 1) - 1) * usable).mean(axis=(1, 2))

    left, right = np.roll(fit(ratio), 50), np.roll(fit(-ratio), -50)
    scores = left + right
    peak = int(scores.argmax())
    best = scores[peak]
    if min(left[peak], right[peak]) <= 0 or best <= .4:
        return None
    # Sub-degree center of the winning lobe. No prior frames or actor yaw.
    weights = np.maximum(scores[(peak + _PEAK_OFFSETS) % 360], 0)
    scores[np.arange(peak - 12, peak + 13) % 360] = -np.inf
    if best - scores.max() <= .15:
        return None
    return float((peak + np.dot(_PEAK_OFFSETS, weights) / weights.sum()) % 360)


class ViewHeading:
    # Bridge brief image misses only. The character chevron is NOT the camera
    # heading (e.g. strafing/backpedalling with a stationary camera).
    CAMERA_HOLD_S = .25
    # Temporal confirmation only for abrupt measurement jumps. Normal camera
    # sweeps remain immediate; one coherent fresh successor can confirm a snap
    # turn even at the observed ~350 ms slow-frame cadence.
    JUMP_CONFIRM_DEG = 50.
    JUMP_MATCH_DEG = 30.
    JUMP_MAX_GAP_S = .45

    def __init__(self):
        self.angle: float | None = None
        self.last_update: float | None = None
        self.last_sector = -math.inf
        self.sector_visible = False
        self.last_sector_measurement: float | None = None
        self.last_accepted_measurement: float | None = None
        self.pending_measurement: float | None = None
        self.pending_at: float | None = None

    def clear_pending(self):
        self.pending_measurement = self.pending_at = None

    def _accept(self, measurement, now):
        if measurement is None or not math.isfinite(measurement) or not math.isfinite(now):
            self.clear_pending()
            return False
        measurement %= 360.
        last = self.last_accepted_measurement
        normal = last is None or abs(relative_bearing(measurement, last)) < self.JUMP_CONFIRM_DEG
        consecutive = (self.pending_measurement is not None and self.pending_at is not None
                       and 0 < now - self.pending_at <= self.JUMP_MAX_GAP_S
                       and abs(relative_bearing(measurement, self.pending_measurement)) <= self.JUMP_MATCH_DEG)
        if normal or consecutive:
            self.last_accepted_measurement = measurement
            self.clear_pending()
            return True
        self.pending_measurement, self.pending_at = measurement, now
        return False

    def angle_at(self, now: float) -> float | None:
        if self.angle is None or not 0 <= now - self.last_sector <= self.CAMERA_HOLD_S:
            return None
        return self.angle

    def update(self, disk: np.ndarray | None, arrow_deg: float | None, now: float) -> float | None:
        # Keep the existing call signature; deliberately never substitute the
        # independently detected character arrow for a missing camera sector.
        measurement = sector_heading(disk) if disk is not None else None
        return self.update_measurement(measurement, now)

    def update_measurement(self, measurement, now):
        self.last_sector_measurement = measurement
        # Raw diagnostic retains rejected estimates. Only an accepted current
        # measurement may refresh camera/nearby direction freshness.
        self.sector_visible = self._accept(measurement, now)
        dt = 0.0 if self.last_update is None else max(0.0, now - self.last_update)
        self.last_update = now
        if not self.sector_visible:
            return self.angle_at(now)
        if self.angle_at(now) is None:
            # After an expired observation, the new camera measurement starts
            # a fresh track rather than animating from a stale direction.
            self.angle = measurement % 360
        else:
            delta = relative_bearing(measurement, self.angle)
            self.angle = (self.angle + delta * (-math.expm1(-dt / .045))) % 360
        self.last_sector = now
        return self.angle


class OriginalGpsHeading:
    """Upstream 08e5f5e GPS heading only, reusing the already measured sector."""
    def __init__(self):
        self.angle = self.last_update = None
        self.last_sector = -math.inf
        self.actor_proxy = False

    def update(self, measurement, arrow_deg, now):
        sector_visible = measurement is not None
        if sector_visible:
            self.last_sector = now
            self.actor_proxy = False
        elif now - self.last_sector >= .12:
            measurement = arrow_deg
            self.actor_proxy = measurement is not None and math.isfinite(measurement)
        dt = 0.0 if self.last_update is None else max(0.0, now - self.last_update)
        if not sector_visible:
            dt = min(dt, max(0., now - self.last_sector - .12))
        self.last_update = now
        if measurement is None or not math.isfinite(measurement):
            return self.angle
        if self.angle is None:
            self.angle = measurement % 360
        else:
            delta = relative_bearing(measurement, self.angle)
            tau = .045 if sector_visible else .08
            self.angle = (self.angle + delta * (-math.expm1(-dt / tau))) % 360
        return self.angle


class GuardedOriginalGpsHeading(OriginalGpsHeading):
    """Opt-in actor proxy with raw and source-switch hysteresis. GPS only."""
    guard_enabled = True

    def __init__(self):
        super().__init__()
        self.lastraw = self.pending = self.actor_pending = self.prev_actor = None
        self.guard_reason = "initial"
        self.opposite_guard = os.environ.get("AP_ORIGINAL_OPPOSITE_GUARD") == "1"
        self.actor_anchor = self.actor_anchor_at = None

    def clear_pending(self):
        self.pending = self.actor_pending = None

    def update(self, raw, actor, now):
        raw = raw if raw is not None and math.isfinite(raw) else None
        actor = actor if actor is not None and math.isfinite(actor) else None
        old_actor = self.prev_actor
        self.prev_actor = actor
        if self.opposite_guard:
            if actor is None:
                self.actor_anchor = self.actor_anchor_at = None
            elif (self.actor_anchor is None or self.last_update is None or not 0. <= now-self.last_update <= .3
                  or abs(relative_bearing(actor,self.actor_anchor)) > 25.):
                self.actor_anchor,self.actor_anchor_at = actor,now
        dt = 0. if self.last_update is None else max(0., now - self.last_update)
        self.last_update = now
        accepted = False
        measurement = None
        if raw is not None:
            anchor = self.angle if self.actor_proxy or self.lastraw is None else self.lastraw
            jump = 0. if anchor is None else abs(relative_bearing(raw, anchor))
            if jump < 25.:
                accepted = True
            else:
                p = self.pending
                # Actor motion can shorten persistence but never validates a raw
                # sector on its own (camera can rotate independently of actor).
                corroboration = (old_actor is not None and actor is not None
                                 and abs(relative_bearing(actor, old_actor)) >= 20.
                                 and abs(relative_bearing(actor, raw)) <= 35.)
                width = 12. if jump < 50. else 20.
                if p is None or not 0. < now-p[2] <= .3 or abs(relative_bearing(raw,p[0])) > width:
                    self.pending = (raw,now,now,1,corroboration)
                else:
                    coherent = p[4] or corroboration
                    count = p[3]+1
                    self.pending = (p[0],p[1],now,count,coherent)
                    wait = .12 if jump < 50. or coherent else .25 if jump < 90. else .35
                    # An almost antipodal raw reacquisition while the actor proxy
                    # has been stable is ambiguous, not proof of a false sector.
                    # Require sustained raw evidence; genuine look-behind still
                    # wins after the extra delay. Never affect same-source turns.
                    opposite = (self.opposite_guard and self.actor_proxy and actor is not None
                                and jump >= 90. and abs(relative_bearing(raw,actor)) >= 150.
                                and self.actor_anchor_at is not None and now-self.actor_anchor_at >= .20)
                    if opposite:
                        wait = max(wait,.65)
                    accepted = count >= (5 if opposite else 3 if jump >= 90. and not coherent else 2) and now-p[1] >= wait
            if accepted:
                self.lastraw,self.last_sector = raw,now
                self.clear_pending()
                measurement = raw
                self.actor_proxy = False
                self.guard_reason = "raw"
            else:
                self.guard_reason = "raw_pending"
        else:
            self.pending = None
            self.guard_reason = "raw_missing"
        if not accepted and now-self.last_sector >= .12 and actor is not None:
            jump = 0. if self.angle is None else abs(relative_bearing(actor,self.angle))
            if self.actor_proxy or jump < 25.:
                measurement = actor
                self.actor_proxy = True
                self.actor_pending = None
                self.guard_reason = "proxy"
            else:
                p = self.actor_pending
                if p is None or not 0. < now-p[2] <= .3 or abs(relative_bearing(actor,p[0])) > 18.:
                    self.actor_pending = (actor,now,now,1)
                else:
                    self.actor_pending = (p[0],p[1],now,p[3]+1)
                    if now-p[1] >= .10 and p[3]+1 >= 2:
                        measurement = actor
                        self.actor_proxy = True
                        self.actor_pending = None
                        self.guard_reason = "proxy"
                if measurement is None:
                    self.guard_reason = "proxy_pending"
        if measurement is None:
            return self.angle
        if self.angle is None:
            self.angle = measurement % 360.
        else:
            if self.actor_proxy:
                dt = min(dt,max(0.,now-self.last_sector-.12))
            tau = .08 if self.actor_proxy else .045
            self.angle = (self.angle + relative_bearing(measurement,self.angle)*(-math.expm1(-dt/tau))) % 360.
        return self.angle


def new_original_gps_heading(guard_enabled=None):
    if guard_enabled is None:
        guard_enabled = os.environ.get("AP_ORIGINAL_GPS_GUARD") == "1"
    return GuardedOriginalGpsHeading() if guard_enabled else OriginalGpsHeading()


def original_gps_enabled():
    return os.environ.get("AP_ORIGINAL_GPS_HEADING") == "1"

class StableGpsHeading(ViewHeading):
    """Owner-only time-persistent GPS heading; never affects radar/raw heading."""
    def __init__(self):
        super().__init__()
        self.pending_start = None
        self.pending_count = 0
        self.mid_guard = os.environ.get("AP_STABLE_GPS_MID_GUARD") == "1"

    def clear_pending(self):
        super().clear_pending()
        self.pending_start = None
        self.pending_count = 0

    def _accept(self, measurement, now):
        if measurement is None or not math.isfinite(measurement) or not math.isfinite(now):
            self.clear_pending()
            return False
        measurement %= 360.
        last = self.last_accepted_measurement
        jump = 0. if last is None else abs(relative_bearing(measurement, last))
        if jump < (25. if self.mid_guard else 50.):
            self.last_accepted_measurement = measurement
            self.clear_pending()
            return True
        mid = self.mid_guard and jump < 50.
        max_gap, cluster = (.25, 12.) if mid else (.45, 20.)
        if (self.pending_measurement is None or self.pending_at is None
                or not 0 < now - self.pending_at <= max_gap
                or abs(relative_bearing(measurement, self.pending_measurement)) > cluster):
            self.pending_measurement = measurement
            self.pending_at = self.pending_start = now
            self.pending_count = 1
            return False
        self.pending_at = now
        self.pending_count += 1
        minimum = .15 if mid else (.75 if jump >= 90. else .25)
        if self.pending_count >= (2 if mid else 3) and now - self.pending_start >= minimum:
            self.last_accepted_measurement = measurement
            self.clear_pending()
            return True
        return False


def stable_gps_enabled():
    return os.environ.get("AP_STABLE_GPS_HEADING") == "1"


@dataclass(frozen=True)
class _EggStructure:
    shell_sectors: np.ndarray
    landmarks: tuple[np.ndarray, ...]
    ear_band: slice
    ear_columns: tuple[np.ndarray, ...]
    gold_top: np.ndarray
    interior: np.ndarray
    gray: np.ndarray
    gradient: np.ndarray


def _gradient(gray):
    return np.dstack((cv2.Sobel(gray, cv2.CV_32F, 1, 0), cv2.Sobel(gray, cv2.CV_32F, 0, 1)))


def _top_edge(mask):
    return np.where(mask.any(axis=0), mask.argmax(axis=0), mask.shape[0])


def _egg_structure(body, detail, opaque, colors):
    h, w = body.shape
    y, x = np.mgrid[:h, :w]
    x, y = (x + .5) / w, (y + .5) / h
    octant = (np.arctan2(y - .55, x - .5) * (4 / np.pi) + 8).astype(int) % 8
    shell = np.where((detail != 0) & (body == 0), octant + 1, 0).astype(np.uint8)
    ears = (y >= .29) & (y < .39)
    left = ears & (x < .50) & (body != 0)
    right = ears & (x >= .57) & (body != 0)
    notch = ears & (x >= .46) & (x < .62) & (shell != 0)
    band = slice(round(.23*h), round(.49*h))
    columns = tuple((x[0] >= lo) & (x[0] < hi) for lo, hi in ((.32, .46), (.60, .73), (.49, .59)))
    gray = cv2.cvtColor(colors, cv2.COLOR_BGR2GRAY)
    return _EggStructure(shell, (left, right, notch), band, columns, _top_edge(body[band]),
                         cv2.erode(opaque, np.ones((3, 3), np.uint8)),
                         gray, _gradient(gray))


@dataclass(frozen=True)
class _Template:
    body: np.ndarray
    detail: np.ndarray
    colors: np.ndarray
    bounds: tuple[int, int, int, int]
    body_area: int
    detail_area: int
    egg: _EggStructure | None


@dataclass(frozen=True)
class _IconMatch:
    """Normalized disk coordinates and mean shape IoU, detail recall and foreground colour correlation."""
    center: tuple[float, float]
    box: tuple[int, int, int, int]
    score: float
    metrics: tuple | None = None
    clipped: bool = False


def _color_ranges(config: RadarCalibration, egg: bool):
    if egg:  # Gold silhouette and its low-saturation, pale shell.
        return ((12, 48, 124), (38, 255, 255)), ((0, 0, 160), (179, 62, 255))
    return (config.body_hsv_min, config.body_hsv_max), (config.gold_hsv_min, config.gold_hsv_max)


@lru_cache(maxsize=8)
def _templates(config: RadarCalibration, egg: bool) -> tuple[_Template, ...]:
    path = EGG_TEMPLATE_PATH if egg else ICON_PATH
    try:
        sprite = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_UNCHANGED)
    except (OSError, cv2.error):
        sprite = None
    if sprite is None or sprite.ndim != 3 or sprite.shape[2] != 4:
        log.warning("特殊奇波模板缺失或损坏：%s", path.name)
        return ()
    body_range, detail_range = _color_ranges(config, egg)
    low, high = config.icon_height_range_px
    result = []
    for h in sorted({*range(low, high + 1, 2), high}):
        w = max(1, round(h * sprite.shape[1] / sprite.shape[0]))
        interp = cv2.INTER_AREA if h < sprite.shape[0] else cv2.INTER_LINEAR
        image = cv2.resize(sprite, (w, h), interpolation=interp)
        colors = image[:, :, :3]
        hsv = cv2.cvtColor(colors, cv2.COLOR_BGR2HSV)
        opaque = np.uint8(image[:, :, 3] >= 195)
        body = cv2.inRange(hsv, *body_range) & opaque
        detail = cv2.inRange(hsv, *detail_range) & opaque
        if body.any() and detail.any():
            structure = _egg_structure(body, detail, opaque, colors) if egg else None
            result.append(_Template(body, detail, colors, cv2.boundingRect(body),
                                    cv2.countNonZero(body), cv2.countNonZero(detail), structure))
    return tuple(result)


def _matches_egg(egg, bgr, valid, body, detail):
    # The pale shell must surround the gold figure on every observable side.
    # Outside the minimap genuinely missing sectors and ears cast no votes.
    sectors = egg.shell_sectors[valid != 0]
    expected = np.bincount(sectors, minlength=9)[1:]
    actual = np.bincount(sectors[detail[valid != 0] != 0], minlength=9)[1:]
    if np.any((expected >= 3) & (actual < .61 * expected)):
        return False
    for region, observed in zip(egg.landmarks, (body, body, detail)):
        visible = region & (valid != 0)
        n = np.count_nonzero(visible)
        if n >= 2 and np.count_nonzero(observed[visible]) < .55 * n:
            return False
    # A bright oval can overlap each colour mask separately. Its upper
    # contour has a single crown. Both visible ears must rise above the notch.
    visible_cols = valid[egg.ear_band].all(axis=0)
    left, right, notch = (cols & visible_cols for cols in egg.ear_columns)
    if notch.any():
        tops = _top_edge(body[egg.ear_band])
        expected_notch, actual_notch = np.median(egg.gold_top[notch]), np.median(tops[notch])
        for ear in (left, right):
            if ear.any():
                depth = expected_notch - np.median(egg.gold_top[ear])
                if depth >= 1 and actual_notch - np.median(tops[ear]) < .35 * depth:
                    return False
    inside = (egg.interior & cv2.erode(valid, np.ones((3, 3), np.uint8))) != 0
    n = np.count_nonzero(inside)
    if n < 12 or np.count_nonzero(bgr[inside].min(axis=1) >= 249) > .55 * n:
        return False
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    a, b = gray[inside].astype(np.float32), egg.gray[inside].astype(np.float32)
    a -= a.mean()
    b -= b.mean()
    if np.vdot(a, b) < .70 * max(1., np.linalg.norm(a) * np.linalg.norm(b)):
        return False
    a, b = _gradient(gray)[inside], egg.gradient[inside]
    return np.vdot(a, b) >= .52 * max(1., np.linalg.norm(a) * np.linalg.norm(b))


def _match_score(stamp: _Template, bgr, valid, body, detail, cfg: RadarCalibration, metrics=None) -> float:
    visible_body = stamp.body & valid
    union = cv2.countNonZero(visible_body | body)
    iou = cv2.countNonZero(visible_body & body) / max(1, union)
    visible_count = cv2.countNonZero(visible_body)
    if iou < cfg.min_shape_iou or visible_count < max(7, .25 * stamp.body_area):
        return 0.0
    visible_detail = stamp.detail & valid
    count = cv2.countNonZero(visible_detail)
    if count < max(3, .08 * stamp.detail_area):
        return 0.0
    recall = cv2.countNonZero(visible_detail & detail) / count
    if recall < cfg.min_gold_recall:
        return 0.0
    ink = (visible_body | visible_detail) != 0
    actual = bgr[ink].astype(np.float32)
    expected = stamp.colors[ink].astype(np.float32)
    actual -= actual.mean(axis=0)
    expected -= expected.mean(axis=0)
    corr = float(np.vdot(actual, expected)) / max(1.0, np.linalg.norm(actual) * np.linalg.norm(expected))
    if corr < cfg.min_color_correlation or (stamp.egg and not _matches_egg(stamp.egg, bgr, valid, body, detail)):
        return 0.0
    if metrics is not None:
        metrics.extend((float(iou), float(recall), corr,
                        visible_count / max(1, stamp.body_area)))
    return float((iou + recall + min(1., corr)) / 3)


class SpecialKiboRadar:
    def __init__(self, calibration: RadarCalibration = RadarCalibration()):
        self.config = calibration
        y, x = np.ogrid[:DISK_SIZE, :DISK_SIZE]
        self.disk_mask = np.uint8((x - CENTER)**2 + (y - CENTER)**2 <= calibration.usable_radius_px**2)
        self.pad = calibration.icon_height_range_px[1] + 2
        self._valid = np.pad(self.disk_mask, self.pad)
        self.last_sound = -math.inf
        self._diag_episode = 0
        self._diag_audio_frame = None
        self._rare_samples = None
        self.clear()

    def clear(self, reason='reset', snap=None):
        if getattr(self,'position',None) is not None or getattr(self,'_suppressed_hit',None) is not None:
            self._diagnose('reset',reason,snap)
        self._diag_audio_frame=None
        self._rim_rejected_reason=None
        if self._rare_samples is not None:self._rare_samples.clear()
        if rare_live_diag.enabled():rare_live_diag.clear_missed()
        self.pending: tuple[float, float] | None = None
        self.position: tuple[float, float] | None = None
        self.hits = 0
        self.last_frame: int | None = None
        self.last_observation = self.last_hit = self.last_atlas_fix = -math.inf
        self._anchor_hit: tuple[float, float] | None = None
        self._anchor_player: tuple[float, float] | None = None
        self._suppressed_hit: tuple[float, float] | None = None
        self._suppressed_last = -math.inf
        self.acquired_frame = None

    def _diagnose(self,event,reason,snap=None,match=None,**extra):
        # Only transition callers enter here. No raw frame, world coords, HWND,
        # area/profile/route identity or free-form exception text is retained.
        try:
            from .diagnostics import special_event
            def number(value):
                value=float(value)
                return round(value,4) if math.isfinite(value) else None
            cfg=self.config
            row=dict(v=1,event=event,reason=reason,episode=self._diag_episode,
                     frame=int(snap.frame_id) if snap is not None else self.last_frame,
                     hits=self.hits,required_hits=cfg.confirm_frames,
                     confidence=number(snap.minimap_confidence) if snap is not None else None,
                     min_confidence=cfg.min_lock_confidence,
                     strong_confidence=_STRONG_ATLAS_FIX,
                     min_shape_iou=cfg.min_shape_iou,min_gold_recall=cfg.min_gold_recall,
                     min_color_correlation=cfg.min_color_correlation,
                     tolerance_px=cfg.position_tolerance_px,
                     static_travel_m=cfg.static_artifact_travel_m,
                     static_shift_px=cfg.static_artifact_shift_px)
            if match is not None:
                row.update(score=number(match.score),dx_px=number(match.center[0]-CENTER),
                           dy_px=number(match.center[1]-CENTER))
                if match.metrics is not None:
                    variant, tw, th, clipped, iou, recall, corr, visible = match.metrics
                    row.update(template_variant=variant, template_size=[tw, th], clipped=clipped,
                               shape_iou=number(iou), gold_recall=number(recall),
                               color_correlation=number(corr), visible_fraction=number(visible))
            row.update(extra)
            special_event(row)
        except Exception:
            pass

    def diagnose_audio(self,snap,result):
        # A callback result is not proof of audible playback. Consume once.
        if self._diag_audio_frame!=snap.frame_id:return
        self._diag_audio_frame=None
        self._diagnose('audio',result,snap)

    def has_atlas_fix(self, snap: VisionSnapshot) -> bool:
        if not snap.minimap_confidence >= self.config.min_lock_confidence:
            return False
        if snap.minimap_confidence >= _STRONG_ATLAS_FIX:
            return True
        # Only an accepted, current overworld registration supplies both the
        # measured player-chevron geometry and scale. A coast has zero confidence.
        radius = 92 * snap.minimap_ui_scale
        w, h = snap.viewport_screen_rect[2:]
        return (snap.window_found and snap.mm_1080_px_per_native > 0 and radius > 0
                and radius <= snap.minimap_cx <= w - radius and radius <= snap.minimap_cy <= h - radius)

    def lock_alive(self, now: float) -> bool:
        return 0 <= now - self.last_atlas_fix <= self.config.atlas_hold_s

    def has_recent_fix(self, snap: VisionSnapshot, now: float) -> bool:
        return (snap.mode == "overworld" and snap.player_known and
                (self.has_atlas_fix(snap) or self.lock_alive(now)))

    def opacity(self, now: float) -> float:
        if self.position is None or not self.lock_alive(now):
            return 0.0
        elapsed = max(0.0, now - self.last_hit - self.config.target_hold_s)
        return max(0.0, 1.0 - elapsed / self.config.fade_out_s)

    def _fit_component(self, component, templates, bgr, body, detail) -> _IconMatch | None:
        x, y, w, h, area = component
        cx = cy = CENTER + self.pad
        far_x = max(abs(x - cx), abs(x + w - 1 - cx))
        far_y = max(abs(y - cy), abs(y + h - 1 - cy))
        clipped = math.hypot(far_x, far_y) >= self.config.usable_radius_px - 2
        best = None
        for variant, stamp in enumerate(templates):
            bx, by, bw, bh = stamp.bounds
            if w > bw + 3 or h > bh + 3 or (not clipped and (w < bw - 3 or h < bh - 3)):
                continue
            if area < (.18 if clipped else .48) * stamp.body_area or area > 1.65 * stamp.body_area:
                continue
            th, tw = stamp.body.shape
            # Align the observed component with the expected coloured body.
            # At the rim its missing half may extend beyond any side of the ROI.
            left, right = sorted((x - bx, x + w - bx - bw))
            top, bottom = sorted((y - by, y + h - by - bh))
            search = np.s_[top-1:bottom+th+1, left-1:right+tw+1]
            if cv2.countNonZero(detail[search]) < 3:
                continue
            agreement = cv2.matchTemplate(body[search], stamp.body, cv2.TM_CCORR)
            if clipped:
                visible = cv2.matchTemplate(self._valid[search], stamp.body, cv2.TM_CCORR)
                agreement -= .5 * visible  # Minimise mismatches using only in-disk pixels.
            ox, oy = cv2.minMaxLoc(agreement)[3]
            x0, y0 = left - 1 + ox, top - 1 + oy
            region = np.s_[y0:y0+th, x0:x0+tw]
            # A clipped candidate must carry raw quality even with diagnosis off.
            details = [] if clipped or rare_live_diag.enabled() else None
            score = _match_score(stamp, bgr[region], self._valid[region], body[region], detail[region], self.config, details)
            if score > 0 and (best is None or score > best.score):
                px, py = x0 - self.pad, y0 - self.pad
                metrics = (variant, tw, th, clipped, *details) if details else None
                best = _IconMatch((px + (tw-1)/2, py + (th-1)/2), (px, py, tw, th), score, metrics, clipped)
        # Fit first, then gate the inferred centre. Clamping candidates to the
        # circle could pull an icon whose centre is outside into the radar.
        if best is not None and math.dist(best.center, (CENTER, CENTER)) <= self.config.usable_radius_px:
            return best
        return None

    def _find_icon(self, disk: np.ndarray) -> _IconMatch | None:
        p = self.pad
        hsv = cv2.cvtColor(disk[:, :, :3], cv2.COLOR_BGR2HSV)
        bgr = None
        best = None
        for egg in (False,):
            body_range, detail_range = _color_ranges(self.config, egg)
            body = cv2.inRange(hsv, *body_range) & self.disk_mask
            if cv2.countNonZero(body) < 7:
                continue
            detail = cv2.inRange(hsv, *detail_range) & self.disk_mask
            if cv2.countNonZero(detail) < 3:
                continue
            _, _, stats, _ = cv2.connectedComponentsWithStats(body)
            if bgr is None:
                bgr = cv2.copyMakeBorder(disk[:, :, :3], p, p, p, p, cv2.BORDER_CONSTANT)
            body = cv2.copyMakeBorder(body, p, p, p, p, cv2.BORDER_CONSTANT)
            detail = cv2.copyMakeBorder(detail, p, p, p, p, cv2.BORDER_CONSTANT)
            templates = _templates(self.config, egg)
            for x, y, w, h, area in stats[1:].tolist():
                if area < 7 or min(w, h) < 2 or max(w, h) > self.config.icon_height_range_px[1]:
                    continue
                match = self._fit_component((x+p, y+p, w, h, area), templates, bgr, body, detail)
                if match is not None and (best is None or match.score > best.score):
                    best = match
        return best

    def observe(self, snap: VisionSnapshot, disk: np.ndarray | None, now: float) -> bool:
        cfg = self.config
        if not self.has_recent_fix(snap, now):
            self.clear('no_recent_fix',snap)
            return False
        if self.last_frame == snap.frame_id:
            return False
        if not 0 <= now - self.last_observation <= cfg.max_gap_s:
            self.pending, self.hits = None, 0
        current_atlas_fix=self.has_atlas_fix(snap)
        if current_atlas_fix:
            self.last_atlas_fix = now
        if now < self.last_observation or self.opacity(now) <= 0:
            if self.position is not None:
                self._diagnose('loss','clock_reversed' if now < self.last_observation else 'hold_expired',snap,
                               disk_available=disk is not None)
            self.position = None
        self.last_frame, self.last_observation = snap.frame_id, now
        if rare_live_diag.enabled():
            try:rare_live_diag.observe_missed(snap,disk,now,atlas_fix=current_atlas_fix)
            except Exception:rare_live_diag.clear_missed()
            if self._rare_samples is None:self._rare_samples = rare_live_diag.Samples()
        elif self._rare_samples is not None:
            self._rare_samples.clear()
            self._rare_samples = None
        match = self._find_icon(disk) if disk is not None and disk.shape[:2] == (DISK_SIZE, DISK_SIZE) else None
        # Apply the narrow precision guard to the same best fitted candidate
        # as before. Do not promote a weaker runner-up when the best is suspect.
        # This is before confirmation, HUD position and the sound edge.
        rejection = rim_rejection_reason(match.metrics) if match is not None and match.clipped else None
        if rejection is not None:
            had_target=self.position is not None
            if rejection != self._rim_rejected_reason or had_target:
                self._diagnose("rejected", "clipped_"+rejection, snap, match,
                               would_reject=True, rim_guard_enforced=True, had_target=had_target)
            self._rim_rejected_reason=rejection
            self.pending = self.position = None
            self.hits = 0
            self.last_hit = -math.inf
            self.acquired_frame = self._diag_audio_frame = None
            self._anchor_hit = self._anchor_player = None
            if self._rare_samples is not None:self._rare_samples.clear()
            # No automatic ZIP for a rejected match. The already consented
            # explicit missed recorder may annotate its sampled frame.
            if rare_live_diag.enabled():
                try:rare_live_diag.note_missed_rejection(snap.frame_id,rejection)
                except Exception:pass
            return False
        self._rim_rejected_reason=None
        hit = match.center if match is not None else None
        if hit is None:
            self._anchor_hit = self._anchor_player = None
            if self._suppressed_hit is not None and now - self._suppressed_last > cfg.target_hold_s:
                self._diagnose('suppression_end','match_absent',snap)
                self._suppressed_hit = None
        else:
            if self._suppressed_hit is not None:
                if math.dist(hit, self._suppressed_hit) <= cfg.position_tolerance_px:
                    self._suppressed_last = now
                    self.pending = self.position = None
                    self.hits = 0
                    return False
                self._diagnose('suppression_end','match_shifted',snap,match)
                self._suppressed_hit = None
            if self.has_atlas_fix(snap) and math.isfinite(snap.player_wx) and math.isfinite(snap.player_wz):
                ppos = (snap.player_wx, snap.player_wz)
                if self._anchor_hit is None or math.dist(hit, self._anchor_hit) > cfg.static_artifact_shift_px:
                    self._anchor_hit, self._anchor_player = hit, ppos
                elif self._anchor_player is not None and math.dist(ppos, self._anchor_player) >= cfg.static_artifact_travel_m:
                    # A genuine wild kibo is stationary in world space and must shift on the minimap
                    # when the player travels >= 18m; a screen-locked mount/HUD icon stays fixed here.
                    self._diagnose('suppressed','screen_locked',snap,match,had_target=self.position is not None)
                    self._suppressed_hit = hit
                    self._suppressed_last = now
                    self._anchor_hit = self._anchor_player = None
                    self.pending = self.position = None
                    self.hits = 0
                    return False
        if hit is None:
            self.pending, self.hits = None, 0
        elif self.pending is None or math.dist(self.pending, hit) > cfg.position_tolerance_px:
            self.pending, self.hits = hit, 1
        else:
            self.pending = hit
            self.hits += 1
        if self._rare_samples is not None:
            try:
                self._rare_samples.observe(disk, match, snap.frame_id, now, self.hits)
            except Exception:
                self._rare_samples.clear()
        steady = hit is not None and self.position is not None and math.dist(self.position, hit) <= cfg.position_tolerance_px
        if hit is not None and (steady or self.hits >= cfg.confirm_frames):
            if steady:
                self.position = tuple((old + new) * 0.5 for old, new in zip(self.position, hit))
            else:
                replaced_target=self.position is not None
                self.position = hit
                # A new confirmed detection is independent of the audio cooldown.
                self.acquired_frame = snap.frame_id
                self._diag_episode += 1
                dwell = None
                if self._rare_samples is not None:
                    try:
                        dwell = self._rare_samples.trigger(self._diag_episode, snap.frame_id, now, self.hits,
                                                           cfg.confirm_frames, current_atlas_fix,
                                                           match_metrics=match.metrics)
                    except Exception:
                        self._rare_samples.clear()
                cooldown_ready=now-self.last_sound>=cfg.sound_cooldown_s
                self._diag_audio_frame=snap.frame_id if cooldown_ready else None
                self._diagnose('acquired','confirmed_match',snap,match,
                               atlas_fix=current_atlas_fix,replaced_target=replaced_target,
                               audio_gate='eligible' if cooldown_ready else 'cooldown',
                               cooldown_s=cfg.sound_cooldown_s,
                               **({"dwell_s": dwell} if dwell is not None else {}))
            self.last_hit = now
            if not steady and now - self.last_sound >= cfg.sound_cooldown_s:
                self.last_sound = now
                return True
        return False


class StarCompass:
    """Advance vision once per captured frame. Snapshot reads only project targets."""
    def __init__(self, calibration: RadarCalibration = RadarCalibration()):
        self.radar = SpecialKiboRadar(calibration)
        self._original_gps_enabled = original_gps_enabled()
        self._original_gps_guard_enabled = self._original_gps_enabled and os.environ.get("AP_ORIGINAL_GPS_GUARD") == "1"
        self._stable_gps_enabled = stable_gps_enabled() and not self._original_gps_enabled
        self.paired_sector = (os.environ.get("AP_PAIRED_SECTOR") == "1"
                              and not self._original_gps_enabled and not self._stable_gps_enabled)
        self._proxy_hold_enabled = self._original_gps_guard_enabled and os.environ.get("AP_GPS_PROXY_HOLD")=="1"
        self.reset()

    def reset(self,reason='reset',snap=None):
        self.context = None
        self.radar_settings = None
        self.heading = ViewHeading()
        self.experimental_view = None
        self.proxy_continuity=ProxyContinuity() if self._proxy_hold_enabled else None
        self.original_gps = new_original_gps_heading(self._original_gps_guard_enabled) if self._original_gps_enabled else None
        self.stable_gps = StableGpsHeading() if self._stable_gps_enabled else None
        self.radar.clear(reason,snap)
        self.frame = self.sound_frame = -1
        self.last_observation = -math.inf
        self.heading_target_key = None
        self.heading_player = None

    def configure(self, snap: VisionSnapshot, enabled: bool, radar_enabled: bool,
                  profile_revision: int, radar_revision: int) -> bool:
        if not enabled or snap.mode != "overworld" or not snap.player_known:
            if self.context is not None:
                self.reset('disabled' if not enabled else 'scene' if snap.mode!='overworld' else 'location',snap)
            return False
        context = (profile_revision, snap.window_hwnd, snap.active_area_id, snap.viewport_screen_rect[2:])
        if context != self.context:
            self.reset('context',snap)
            self.context = context
        settings = (radar_revision, radar_enabled)
        if settings != self.radar_settings:
            self.radar.clear('settings',snap)
            self.sound_frame = -1
        self.radar_settings = settings
        return True

    def observe(self, snap: VisionSnapshot, disk: np.ndarray | None, now: float, *, radar_enabled: bool,
                target_key=None) -> bool:
        if self.context is None or snap.mode != "overworld" or not snap.player_known:
            self.reset('unconfigured',snap)
            return False
        if snap.frame_id == self.frame:
            return False
        if now - self.last_observation > self.radar.config.max_gap_s:
            self.heading = ViewHeading()
            if self.proxy_continuity is not None:self.proxy_continuity.reset()
            if self.original_gps is not None:
                self.original_gps = new_original_gps_heading(self._original_gps_guard_enabled)
            if self.stable_gps is not None:
                self.stable_gps = StableGpsHeading()
        pos = (snap.player_wx, snap.player_wz)
        jumped = self.heading_player is not None and math.dist(pos, self.heading_player) > 70
        if target_key != self.heading_target_key or jumped:
            self.heading.clear_pending()
            if self.proxy_continuity is not None:self.proxy_continuity.reset()
            if isinstance(self.original_gps, GuardedOriginalGpsHeading):
                if jumped:
                    self.original_gps = new_original_gps_heading(self._original_gps_guard_enabled)
                else:
                    self.original_gps.clear_pending()
            if self.stable_gps is not None:
                if jumped:
                    self.stable_gps = StableGpsHeading()
                else:
                    self.stable_gps.clear_pending()
        self.heading_target_key = target_key
        self.heading_player = pos
        self.frame, self.last_observation = snap.frame_id, now
        if self.paired_sector:
            # One observation serves the map-relative GPS, nearby hints and radar.
            # An occlusion must not turn the actor into the camera.
            measurement = paired_sector_heading(disk)
            self.heading.last_sector_measurement = measurement
            self.heading.sector_visible = measurement is not None
            if measurement is not None:
                self.heading.angle = self.heading.last_accepted_measurement = measurement
                self.heading.last_sector = now
        else:
            self.heading.update(disk, snap.player_heading_deg, now)
        if self.original_gps is not None:
            self.original_gps.update(self.heading.last_sector_measurement, snap.player_heading_deg, now)
            if self.proxy_continuity is not None:
                self.proxy_continuity.observe(target_key,snap.frame_id,self.original_gps.angle,
                    self.original_gps.actor_proxy,self.original_gps.guard_reason=="raw",now)
        if self.stable_gps is not None:
            self.stable_gps.update_measurement(self.heading.last_sector_measurement, now)
        if not radar_enabled and self.radar.has_atlas_fix(snap):
            self.radar.last_atlas_fix = now
        if radar_enabled and self.radar.observe(snap, disk, now):
            self.sound_frame = self.frame
            return True
        return False

    def snapshot(self, snap: VisionSnapshot, target: GpsWaypoint | None, projection_scale: float,
                 *, now: float | None = None, waypoint_index: int | None = None,
                 route_id: str | None = None) -> StarCompassState:
        now = self.last_observation if now is None else now
        view = self.heading.angle_at(now)
        if (self.context is None or snap.mode != "overworld" or not snap.player_known
                or self.frame != snap.frame_id):
            return StarCompassState()
        valid_target = target is not None and target.area_id == snap.active_area_id
        gps_key = ((route_id, target.uid, target.area_id, target.native_px, target.native_py, waypoint_index)
                   if valid_target else None)
        experimental=(valid_target and not self.heading.sector_visible and self.experimental_view is not None and 0<=now-self.experimental_view[1]<=.25)
        gps_view=self.experimental_view[0] if experimental else view
        actor_proxy = False
        proxy_hold_pending=False
        if valid_target and self.original_gps is not None:
            gps_view = self.original_gps.angle
            actor_proxy = self.original_gps.actor_proxy and gps_view is not None
            experimental = False
            observed_key=(*gps_key[:5],waypoint_index-1 if type(waypoint_index) is int else None)
            proxy_hold_pending=bool(self.proxy_continuity is not None and self.proxy_continuity.key==observed_key
                                    and self.proxy_continuity.holding)
            camera_pending = gps_view is None or proxy_hold_pending
        elif valid_target and self.stable_gps is not None:
            gps_view = self.stable_gps.angle_at(now)
            experimental = False
            camera_pending = gps_view is None or not self.stable_gps.sector_visible
        else:
            camera_pending = valid_target and not experimental and (view is None or not self.heading.sector_visible)
        radar_locked = bool(self.radar_settings[1] and self.radar.lock_alive(now))
        opacity = self.radar.opacity(now)
        confirmed = radar_locked and self.radar.position is not None and opacity > 0
        acquired_frame = self.radar.acquired_frame if confirmed else None
        if gps_view is None and view is None:
            # Only report known state, never manufacture a bearing. The rare
            # lock is independent of camera heading and retains its audio edge.
            return StarCompassState(active=confirmed, radar_locked=radar_locked,
                                    kibo_acquired_frame=acquired_frame,
                                    camera_heading_pending=camera_pending, rare_heading_pending=confirmed, gps_target_key=gps_key,
                                    direct_gps=self.paired_sector)
        gps = kibo = bearing = None
        if gps_view is not None and target is not None and target.area_id == snap.active_area_id:
            bearing = map_bearing(target.native_px - snap.player_npx, target.native_py - snap.player_npy)
            distance = math.hypot(target.world_x - snap.player_wx, target.world_z - snap.player_wz)
            gps = CompassTarget(relative_bearing(bearing, gps_view), distance, target.label,
                                waypoint_index=waypoint_index)
        scale = snap.mm_1080_px_per_native * projection_scale
        if view is not None and confirmed and scale > 0 and math.isfinite(scale):
            dx, dy = (v - CENTER for v in self.radar.position)
            cfg = self.radar.config
            distance = math.hypot(dx, dy) * (184 / DISK_SIZE) / scale * cfg.distance_multiplier
            kibo = CompassTarget(relative_bearing(map_bearing(dx, dy), view), distance,
                                 opacity=opacity)
        return StarCompassState(True, gps, kibo, kibo is not None and self.sound_frame == self.frame,
                                radar_locked, acquired_frame,
                                camera_heading_pending=camera_pending, rare_heading_pending=bool(confirmed and kibo is None), gps_target_key=gps_key, experimental_heading=experimental, gps_map_bearing=bearing, actor_proxy_heading=actor_proxy,proxy_hold_pending=proxy_hold_pending,
                                direct_gps=self.paired_sector)
