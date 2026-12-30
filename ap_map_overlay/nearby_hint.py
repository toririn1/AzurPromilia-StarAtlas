"""Read-only display hint from the existing minimap auto-verifier.

This is a coarse static map candidate, not a verified 3-D destination, route,
or collectible guarantee. No capture, scan, progress or input side effects.
"""
from __future__ import annotations
from dataclasses import dataclass, replace
import math

from .star_compass import map_bearing
from .ui_text_ko import point_category_label

MAX_HINT_AGE_S = .5
MIN_HINT_FIX = .43  # existing auto-verifier threshold
MIN_DIRECTION_FIX = .54  # existing strong accepted fix threshold


@dataclass(frozen=True, slots=True)
class NearbyHint:
    text: str
    poi_id: str = ""
    map_octant: int | None = None  # 0 = north/up, independent of camera and character.
    distance_m: int | None = None


def _finite(value):
    return type(value) in (int, float) and math.isfinite(value)


def _map_octant(snap, row, poi):
    """Only unique, strong, static-point associations yield a north-up octant."""
    if (poi is None or poi.area_id != snap.active_area_id or row is None or row.get("state") != "active_icon_undone"
            or row.get("alert_hits", 0) < 2 or row.get("direction_candidate") is not True
            or not _finite(row.get("dist_m")) or not 8.5 <= row["dist_m"] <= 48.5
            or not _finite(snap.minimap_confidence) or snap.minimap_confidence < MIN_DIRECTION_FIX
            or not all(_finite(x) for x in (poi.native_px, poi.native_py, snap.player_npx, snap.player_npy))):
        return None
    dx, dy = poi.native_px-snap.player_npx, poi.native_py-snap.player_npy
    if dx == 0 and dy == 0:
        return None
    return math.floor((map_bearing(dx,dy)+22.5)/45) % 8


def derive_nearby_hint(snap, db, camera_heading, now: float) -> NearbyHint | None:
    """Nearest current reported verified candidate, or nothing on stale/unknown.

    The north-up map octant requires a unique current blob assignment and
    finite static native-map coordinates. camera_heading is intentionally
    ignored: no actor/camera proxy or screen-relative direction is asserted.
    """
    if (not getattr(db, "nearby_hint_enabled", False) or not db.overlay_enabled
            or snap.mode != "overworld" or not snap.window_found or not snap.player_known
            or not _finite(snap.capture_mono) or not _finite(now)
            or not 0 <= now - snap.capture_mono <= MAX_HINT_AGE_S
            or not _finite(snap.minimap_confidence) or snap.minimap_confidence < MIN_HINT_FIX):
        return None
    best = None
    for row in snap.nearby_candidates[:8]:
        if row.get("state") != "active_icon_undone" or row.get("alert_hits", 0) < 2:
            continue
        pid = row.get("id")
        if not isinstance(pid, str) or pid not in db.verified_undone or db.is_done(pid):
            continue
        poi = db.poi_by_id.get(pid)
        if poi is None or poi.area_id != snap.active_area_id:
            continue
        category = poi.category
        if category == "astraxiom":
            enabled = db.auto_verify_astraxiom
        elif category in ("chest", "wumi"):
            enabled = db.auto_verify_chest_wumi
        else:
            enabled = db.auto_verify_kibo_puzzle
        if not enabled:
            continue
        d = row.get("dist_m")
        if not _finite(d) or not 8.5 <= d <= 48.5:
            continue
        if best is None or d < best[0]:
            best = (d, row, poi)
    if best is None:
        return None
    distance, row, poi = best
    category = point_category_label(poi)
    approx_distance = 5 * round(distance / 5)
    octant = _map_octant(snap,row,poi)
    return NearbyHint(f"최근 발견 · {category} 후보 · 약 {approx_distance}m", poi.id, octant, approx_distance)

@dataclass(frozen=True, slots=True)
class NearbyPresentation:
    hint: NearbyHint
    opacity: float


class NearbyHintLatch:
    """One discovery card per encounter; renderer clock only, no new polling."""
    HOLD_S = 3.
    FADE_S = .3
    REARM_TRAVEL_M = 60.
    MAX_SEEN = 64

    def __init__(self):
        self.reset()

    def reset(self):
        self.context = None
        self.current = None
        self.state = None
        self.started = 0.
        self.last_player = None
        self.seen = {}
        self.last_frame = None

    def sample(self, snap, db, now, *, blocked=False, route_context=None):
        enabled = (getattr(db, "nearby_hint_enabled", False) and db.overlay_enabled
                   and any((db.auto_verify_chest_wumi, db.auto_verify_astraxiom,
                            db.auto_verify_kibo_puzzle)))
        if (blocked or not enabled or snap.mode == "big_map" or not snap.window_found):
            if self.context is not None:
                self.reset()
            return None
        profile = getattr(db, "profile_revision", 0)
        context = (profile, snap.window_hwnd, snap.active_area_id, snap.viewport_screen_rect[2:], route_context)
        player = (snap.player_wx, snap.player_wz)
        # "idle" can be a one-frame minimap miss with stale coordinates.
        # Preserve the existing discovery encounter during this transient gap,
        # but never accept a new candidate, bearing or location from it.
        located = snap.mode == "overworld" and snap.player_known and all(_finite(v) for v in player)
        fresh = (located and _finite(snap.capture_mono) and 0 <= now-snap.capture_mono <= MAX_HINT_AGE_S
                 and _finite(snap.minimap_confidence) and snap.minimap_confidence >= MIN_HINT_FIX)
        if self.context is not None and not fresh:
            old = self.context
            if old[0] != profile or old[1] != snap.window_hwnd or old[3:] != context[3:]:
                self.reset()
            else:
                context = old
        jumped = fresh and self.last_player is not None and math.dist(player, self.last_player) > 70
        if self.context != context or jumped:
            self.reset()
            self.context = context
        if fresh:
            self.last_player = player
        candidate = snap.nearby_hint if fresh else None
        # Re-arm only after travelling outside the encounter and seeing the
        # point absent from a new accepted observation, not a transient miss.
        new_fix = fresh and self.last_frame != snap.frame_id
        if new_fix:
            self.last_frame = snap.frame_id
            present = {row.get("id") for row in snap.nearby_candidates[:8]}
            for pid, origin in tuple(self.seen.items()):
                if pid not in present and math.dist(origin, player) >= self.REARM_TRAVEL_M:
                    self.seen.pop(pid, None)
        if self.current is not None:
            poi = db.poi_by_id.get(self.current.poi_id)
            category = getattr(poi, "category", None)
            cat_enabled = (db.auto_verify_astraxiom if category == "astraxiom" else
                           db.auto_verify_chest_wumi if category in ("chest", "wumi") else db.auto_verify_kibo_puzzle)
            if (db.is_done(self.current.poi_id) or not cat_enabled
                    or now-self.started >= self.HOLD_S+self.FADE_S):
                self.current = None
            elif self.current.map_octant is not None:
                # Bearing belongs to the discovery snapshot. Hide it permanently
                # if the fix/association goes stale, weak, or changes sector;
                # keep the distance card steady through its original fade.
                if not fresh:
                    self.current = replace(self.current,map_octant=None)
                elif new_fix:
                    row = next((r for r in snap.nearby_candidates[:8] if r.get("id")==self.current.poi_id), None)
                    if _map_octant(snap,row,poi) != self.current.map_octant:
                        self.current = replace(self.current,map_octant=None)
        # Never replace a visible candidate with another just because nearest
        # changed; after the hold/fade, allow a distinct current observation.
        if (self.current is None and candidate is not None and candidate.poi_id
                and candidate.poi_id not in self.seen and not db.is_done(candidate.poi_id)):
            self.current = candidate
            self.started = now
            self.seen[candidate.poi_id] = player
            if len(self.seen) > self.MAX_SEEN:
                self.seen.pop(next(iter(self.seen)))
        if self.current is None:
            self.state = None
        else:
            t = max(0., min(1., (self.HOLD_S+self.FADE_S-(now-self.started))/self.FADE_S))
            # Quantize just the short fade to avoid repeated identical uploads.
            opacity = round(t*t*(3-2*t)*16)/16
            self.state = NearbyPresentation(self.current, opacity) if opacity > 0 else None
        return self.state
