"""Thread-safe, single-area GPS routes and viewport-local minimap geometry."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field, replace
import heapq
import json
import logging
import math
import os
from pathlib import Path
import re
import tempfile
import threading
import time
from typing import Any
from uuid import uuid4

import cv2
import numpy as np

from .database import MapDatabase, PROJECT_ROOT
from .feature_modules import is_enabled
from .modules import free_follow_compass as follow
from .lane_marker_guard import LaneMarkerGuard, LaneObservation
from .route_navigation import RouteNavigation,NavigationView


def _bounded_route_json(data):
    """Conservatively bound the actual JSON tree, not just waypoint labels.

    Unknown types, large integers, nested metadata and large text keep the
    legacy streaming encoder. This limits extra encoding memory, not route size.
    """
    pending = [data]
    nodes, key_chars, text_chars = 1, 0, 0
    for _ in range(5):
        children = []
        for value in pending:
            kind = type(value)
            if kind is dict:
                nodes += 2 * len(value)
                if nodes > 65536:
                    return False
                for key in value:
                    if type(key) is not str:
                        return False
                    key_chars += len(key)
                    if key_chars > 262144:
                        return False
                children.extend(value.values())
            elif kind is list:
                nodes += len(value)
                if nodes > 65536:
                    return False
                children.extend(value)
            elif kind is str:
                text_chars += len(value)
                if text_chars > 65536:
                    return False
            elif kind is int:
                if value.bit_length() > 64:
                    return False
            elif kind is not float and kind is not bool and value is not None:
                return False
        if not children:
            return True
        pending = children
    return False


def _write_route_json(snapshot, stream):
    """Use the C encoder for bounded single-route saves; stream otherwise."""
    data = snapshot.to_api_dict(for_storage=True)
    options = dict(ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    if (not snapshot.saved_routes and len(snapshot.waypoints) <= 2048
            and _bounded_route_json(data)):
        stream.write(json.dumps(data, **options))
    else:
        json.dump(data, stream, **options)


def _route_sort_key(route_id: str) -> tuple[int, int, str]:
    if route_id.startswith("route_"):
        tail = route_id[6:]
        if tail.isdigit():
            return (0, int(tail), route_id)
    return (1, 0, route_id)


@dataclass(frozen=True, slots=True)
class GpsWaypoint:
    uid: str
    area_id: int
    world_x: float
    world_z: float
    native_px: float
    native_py: float
    label: str = ""
    poi_id: str | None = None
    segment_id: int = 0
    warp_anchor_id: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.uid, str) or not self.uid or type(self.area_id) is not int:
            raise ValueError("Invalid waypoint identity")
        if not isinstance(self.label, str) or not isinstance(self.poi_id, (str, type(None))):
            raise ValueError("Invalid waypoint label or POI ID")
        if type(self.segment_id) is not int or self.segment_id < 0:
            raise ValueError("Invalid segment ID")
        if self.warp_anchor_id is not None and (not isinstance(self.warp_anchor_id, str)
                or not self.warp_anchor_id or self.poi_id is not None):
            raise ValueError("Invalid manual warp identity")
        if not all(math.isfinite(v) for v in (self.world_x, self.world_z, self.native_px, self.native_py)):
            raise ValueError("Waypoint coordinates must be finite")

    @property
    def wx(self) -> float:
        return self.world_x

    @property
    def wz(self) -> float:
        return self.world_z

    @property
    def npx(self) -> float:
        return self.native_px

    @property
    def npy(self) -> float:
        return self.native_py


# This is the reviewed Light accepted-fix attempt-age bound (capture_cadence.max_fix_age_s).
WARP_OBSERVATION_MAX_AGE_S = 0.250
WARP_ARRIVAL_RADIUS_M = 10.5
WARP_ARRIVAL_TARGET_M = 20.0
_WARP_LOG = logging.getLogger(__name__)


def manual_warp_arrival_radius(db, wp):
    """Expand only an exact static warp, with conservative distinct-node clearance."""
    profile=getattr(db,"active_profile_id",None)
    if (not isinstance(profile,str) or not re.fullmatch(r"default|[0-9a-f]{32}",profile)
            or type(getattr(db,"profile_revision",None)) is not int):
        return WARP_ARRIVAL_RADIUS_M
    warp_id=getattr(wp,"warp_anchor_id",None)
    if not warp_id:return WARP_ARRIVAL_RADIUS_M
    by_id=getattr(db,"poi_by_id",{})
    point=by_id.get(warp_id)
    finite=lambda v:type(v) in (int,float) and math.isfinite(v)
    if (point is None or getattr(point,"id",None)!=warp_id or getattr(point,"area_id",None)!=wp.area_id
            or getattr(point,"category",None)!="teleport"):
        return WARP_ARRIVAL_RADIUS_M
    fields=("world_x","world_z","native_px","native_py")
    left=tuple(getattr(point,k,None) for k in fields);right=tuple(getattr(wp,k,None) for k in fields)
    if not all(finite(v) for v in (*left,*right)) or any(abs(a-b)>1e-6 for a,b in zip(left,right)):
        return WARP_ARRIVAL_RADIUS_M
    peers=getattr(db,"pois_by_area",{}).get(wp.area_id)
    if not isinstance(peers,(tuple,list)):return WARP_ARRIVAL_RADIUS_M
    nearest=math.inf;seen_target=0;seen=set()
    for other in peers:
        if getattr(other,"category",None)!="teleport":continue
        if (getattr(other,"area_id",None)!=wp.area_id or not isinstance(getattr(other,"id",None),str) or not other.id
                or other.id in seen or not all(finite(getattr(other,k,None)) for k in ("world_x","world_z"))):
            return WARP_ARRIVAL_RADIUS_M
        seen.add(other.id)
        if other.id==warp_id:
            if abs(other.world_x-wp.world_x)>1e-6 or abs(other.world_z-wp.world_z)>1e-6:
                return WARP_ARRIVAL_RADIUS_M
            seen_target+=1;continue
        nearest=min(nearest,math.hypot(other.world_x-wp.world_x,other.world_z-wp.world_z))
    if seen_target!=1 or not math.isfinite(nearest):return WARP_ARRIVAL_RADIUS_M
    # Never increase the old radius if two nodes are unusually close.
    return max(WARP_ARRIVAL_RADIUS_M,min(WARP_ARRIVAL_TARGET_M,.45*nearest))


def manual_warp_waypoint(db, area_id: int, warp_id: str, *, uid: str, segment_id: int) -> GpsWaypoint:
    """Construct only an exact known static teleport destination, not a completion POI."""
    point = getattr(db, "poi_by_id", {}).get(warp_id)
    if (point is None or point.id != warp_id or point.area_id != area_id
            or point.category != "teleport"):
        raise ValueError("Unknown manual warp destination")
    return GpsWaypoint(uid, area_id, point.world_x, point.world_z,
                       point.native_px, point.native_py, point.name_ko or point.name,
                       None, segment_id, warp_id)


def _validate_manual_warps(db, points):
    for i, p in enumerate(points):
        if p.warp_anchor_id is None:
            continue
        if (p.area_id != points[0].area_id or i == 0 or i + 1 == len(points)
                or points[i-1].warp_anchor_id is not None or points[i+1].warp_anchor_id is not None
                or points[i-1].segment_id == p.segment_id or points[i+1].segment_id != p.segment_id):
            raise ValueError("Manual warp must start a local segment between goals")
        expected = manual_warp_waypoint(db, p.area_id, p.warp_anchor_id, uid=p.uid, segment_id=p.segment_id)
        if p != expected:
            raise ValueError("Manual warp does not match the static destination")


def _canonical_waypoints(points: tuple[GpsWaypoint, ...]) -> tuple[GpsWaypoint, ...]:
    """Keep existing stored run IDs contiguous, even if reversed with the UI module absent."""
    previous = None
    number = -1
    changed = None
    for i, point in enumerate(points):
        if point.segment_id != previous:
            previous = point.segment_id
            number += 1
        if point.segment_id != number:
            if changed is None:
                changed = list(points)
            changed[i] = replace(point, segment_id=number)
    return tuple(changed) if changed else points


def _waypoint_rows(points, for_storage):
    # A disabled renderer sees the original single-line schema. Keep any real
    # breaks on disk, even when a cursor update is saved with the module off.
    segments = is_enabled("route_segments")
    rows = []
    for point in points:
        row = asdict(point)
        if point.warp_anchor_id is None:
            row.pop("warp_anchor_id")
        if not segments and not (for_storage and point.segment_id):
            row.pop("segment_id")
        row.update(wx=round(point.wx, 2), wz=round(point.wz, 2), npx=round(point.npx, 2), npy=round(point.npy, 2))
        rows.append(row)
    return rows


@dataclass(frozen=True, slots=True)
class GpsSavedRoute:
    route_id: str
    name: str
    area_id: int
    active_idx: int
    waypoints: tuple[GpsWaypoint, ...]
    route_reversed: bool = False
    preset_origin: bool = False
    paused: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.route_id, str) or not self.route_id or not isinstance(self.name, str):
            raise ValueError("Invalid saved route identity")
        if type(self.area_id) is not int or type(self.active_idx) is not int:
            raise ValueError("Invalid saved route area or cursor")
        if not self.waypoints or not 0 <= self.active_idx <= len(self.waypoints):
            raise ValueError("Invalid saved route waypoints or cursor")
        if type(self.paused) is not bool or (self.paused and self.completed):
            raise ValueError("Invalid saved route pause state")
        if len({p.uid for p in self.waypoints}) != len(self.waypoints) or any(p.area_id != self.area_id for p in self.waypoints):
            raise ValueError("Inconsistent saved route waypoint identities")

    @property
    def completed(self) -> bool:
        return bool(self.waypoints) and self.active_idx == len(self.waypoints)

    def to_dict(self, *, for_storage: bool = False) -> dict[str, Any]:
        return {
            "route_id": self.route_id,
            "name": self.name,
            "paused": self.paused,
            **({"preset_origin": True} if self.preset_origin else {}),
            **({"route_reversed": True} if self.route_reversed and (for_storage or is_enabled("route_reverse")) else {}),
            "area_id": self.area_id,
            "active_idx": self.active_idx,
            "completed": self.completed,
            "total_count": len(self.waypoints),
            "waypoints": _waypoint_rows(self.waypoints, for_storage),
        }


@dataclass(frozen=True, slots=True)
class GpsSnapshot:
    gps_version: int = 0
    active_area_id: int | None = None
    active_idx: int = 0  # Zero-based, len(waypoints) after completion.
    waypoints: tuple[GpsWaypoint, ...] = ()
    route_id: str = "route_1"
    route_name: str = "路线 1"
    saved_routes: tuple[GpsSavedRoute, ...] = ()
    route_reversed: bool = False
    preset_origin: bool = False
    segment_break_pending: bool = False
    paused: bool = False
    repeat_enabled: bool = field(default=False,compare=False)  # Session-only; equality mirrors stored route data.
    lap: int = field(default=1,compare=False)
    _has_manual_warps: bool = field(init=False, repr=False)

    def __post_init__(self):
        if type(self.paused) is not bool or (self.paused and not self.active):
            raise ValueError("Invalid route pause state")
        object.__setattr__(self, "_has_manual_warps", any(p.warp_anchor_id is not None for p in self.waypoints))
        if type(self.repeat_enabled) is not bool or type(self.lap) is not int or self.lap<1:
            raise ValueError("Invalid repeat guidance state")
        if self.repeat_enabled and (not self.active or not self.repeat_available):
            raise ValueError("Invalid repeat route")
    @property
    def repeat_available(self) -> bool:
        if len(self.waypoints)<2:return False
        first=self.waypoints[0]
        return any(math.hypot(p.world_x-first.world_x,p.world_z-first.world_z)>2.0 for p in self.waypoints[1:])

    def as_saved(self) -> GpsSavedRoute:
        return GpsSavedRoute(self.route_id, self.route_name, self.active_area_id, self.active_idx,
                             self.waypoints, self.route_reversed, self.preset_origin, self.paused)

    @property
    def area_id(self) -> int | None:
        return self.active_area_id

    @property
    def active(self) -> bool:
        # Unfinished route identity, including a paused route.
        return bool(self.waypoints) and not self.completed

    @property
    def guidance_active(self) -> bool:
        return self.active and not self.paused

    @property
    def completed(self) -> bool:
        return bool(self.waypoints) and self.active_idx == len(self.waypoints)

    @property
    def target(self) -> GpsWaypoint | None:
        return self.waypoints[self.active_idx] if self.active_idx < len(self.waypoints) else None

    @property
    def segmented(self) -> bool:
        return bool(self.waypoints and self.waypoints[-1].segment_id and is_enabled("route_segments"))

    def connected(self, index: int) -> bool:
        """Is there a drawable edge from station index to its successor?"""
        return (0 <= index < len(self.waypoints) - 1 and
                self.waypoints[index + 1].warp_anchor_id is None and
                (self.waypoints[index].segment_id == self.waypoints[index + 1].segment_id
                 or not is_enabled("route_segments")))

    @property
    def has_manual_warps(self) -> bool:
        return self._has_manual_warps

    @property
    def at_manual_warp(self) -> bool:
        return self.target is not None and self.target.warp_anchor_id is not None

    @property
    def manual_warp_name(self) -> str:
        return self.target.label if self.at_manual_warp else ""

    def can_jump_to(self, index: int) -> bool:
        return index <= self.active_idx or not any(
            p.warp_anchor_id is not None for p in self.waypoints[self.active_idx:index])

    @property
    def at_transfer(self) -> bool:
        return 0 < self.active_idx < len(self.waypoints) and not self.connected(self.active_idx - 1)

    def waiting_for_transfer(self, wx: float, wz: float) -> bool:
        # Resume local guidance within approximately one outdoor radar radius.
        return self.at_manual_warp or (self.at_transfer and math.hypot(self.target.wx - wx, self.target.wz - wz) > 50)

    @property
    def remaining_m(self) -> float:
        if self.completed or len(self.waypoints) <= 1:
            return 0.0
        start = max(0, min(self.active_idx, len(self.waypoints) - 1))
        return sum(
            math.hypot(
                self.waypoints[i + 1].world_x - self.waypoints[i].world_x,
                self.waypoints[i + 1].world_z - self.waypoints[i].world_z,
            )
            for i in range(start, len(self.waypoints) - 1) if self.connected(i)
        )

    def to_api_dict(self, *, for_storage: bool = False) -> dict[str, Any]:
        sections = {}
        if is_enabled("route_segments"):
            from .modules.route_segments import segment_summaries
            sections = {"segments": segment_summaries(self.waypoints), "at_transfer": self.at_transfer,
                        "segment_break_pending": self.segment_break_pending}
        if self.has_manual_warps:
            sections.update(at_transfer=self.at_transfer, at_manual_warp=self.at_manual_warp,
                            manual_warp_name=self.manual_warp_name,
                            warp_anchor_id=self.target.warp_anchor_id if self.at_manual_warp else None)
        all_routes_summary: list[dict[str, Any]] = []
        if self.waypoints and self.active_area_id is not None:
            all_routes_summary.append({
                "route_id": self.route_id,
                "name": self.route_name,
                "area_id": self.active_area_id,
                "active_idx": self.active_idx,
                "completed": self.completed,
                "total_count": len(self.waypoints),
                "is_current": True,
                "paused": self.paused,
            })
        for sr in self.saved_routes:
            all_routes_summary.append({
                "route_id": sr.route_id,
                "name": sr.name,
                "area_id": sr.area_id,
                "active_idx": sr.active_idx,
                "completed": sr.completed,
                "total_count": len(sr.waypoints),
                "is_current": False,
                "paused": sr.paused,
            })
        all_routes_summary.sort(key=lambda r: _route_sort_key(r["route_id"]))
        cur_slot = next((i + 1 for i, r in enumerate(all_routes_summary) if r["is_current"]), len(all_routes_summary) + 1)

        return {
            "gps_version": self.gps_version,
            "active_area_id": self.active_area_id,
            "area_id": self.active_area_id,
            "active": self.active,
            "paused": self.paused,
            "guidance_active": self.guidance_active,
            "active_idx": self.active_idx,
            "completed": self.completed,
            "remaining_m": round(self.remaining_m, 1),
            "total_count": len(self.waypoints),
            "waypoints": _waypoint_rows(self.waypoints, for_storage),
            **sections,
            **({"repeat_enabled":self.repeat_enabled,"lap":self.lap} if not for_storage and self.repeat_enabled else {}),
            "route_id": self.route_id,
            "route_name": self.route_name,
            **({"preset_origin": True} if self.preset_origin else {}),
            **({"route_reversed": True} if self.route_reversed and (for_storage or is_enabled("route_reverse")) else {}),
            "route_slot_index": cur_slot if (self.waypoints or all_routes_summary) else 1,
            "route_slot_count": len(all_routes_summary) + (1 if (not self.waypoints and all_routes_summary) else 0),
            "saved_routes": [sr.to_dict(for_storage=for_storage) for sr in self.saved_routes],
            "routes": all_routes_summary,
        }


def native_point_in_bounds(area, x, y) -> bool:
    """Strict interior check in the same native/Z7 spaces used by preset repair."""
    if not (type(x) in (int, float) and type(y) in (int, float)
            and 0 <= x < area.projection.width and 0 <= y < area.projection.height):
        return False
    boundary = getattr(area, "boundary_z7", None)
    if not boundary:
        return True
    offset = 3072 if area.area_id == 200000 else 0
    return cv2.pointPolygonTest(np.asarray(boundary, dtype=np.float32), (x + offset, y + offset), False) > 0


def safe_native_points(area, points):
    """Project exterior vertices to the closest safe interior near the boundary, in Z7 pixels."""
    boundary = getattr(area, "boundary_z7", None)
    if not boundary or not points:
        return points
    polygon = np.asarray(boundary, dtype=np.float32)
    offset = 3072 if area.area_id == 200000 else 0
    coords = [(x + offset, y + offset) for x, y in points]
    result = []
    for i, pt in enumerate(coords):
        if cv2.pointPolygonTest(polygon, pt, False) > 0:
            result.append(pt)
            continue
        # Project onto finite edges, including the closing edge. At a concave corner
        # the segment normal alone can point outside, so check an entire ring.
        edges = np.roll(polygon, -1, axis=0) - polygon
        denom = (edges * edges).sum(axis=1)
        along = ((pt - polygon) * edges).sum(axis=1) / np.maximum(denom, 1e-12)
        feet = polygon + np.clip(along, 0, 1)[:, None] * edges
        fx, fy = feet[np.argmin(((feet - pt) ** 2).sum(axis=1))]
        neighbors = result[-1:] + coords[i+1:i+2]
        fallback = []
        for radius in (20, 24, 32, 48, 72, 108, 162, 243, 12, 6, 2, 0.5):
            options = []
            for j in range(48):
                angle = math.tau * j / 48
                p = (float(fx + radius * math.cos(angle)), float(fy + radius * math.sin(angle)))
                depth = cv2.pointPolygonTest(polygon, p, True)
                if depth <= 0:
                    continue
                gap = min((math.dist(p, n) for n in neighbors), default=math.inf)
                if depth >= 18 and gap >= 24:
                    options.append(p)
                fallback.append((min(depth, gap), p))
            if options:
                result.append(min(options, key=lambda p: math.dist(p, pt)))
                break
        else:
            if not fallback:
                raise ValueError("找不到位于地图边界内的检查点")
            result.append(max(fallback)[1])
    return [(x - offset, y - offset) for x, y in result]


def _daily_order(chests):
    """Start at the northernmost chest, then improve the open nearest-neighbor path with 2-opt."""
    points = sorted(chests, key=lambda p: (p.z7_py, p.z7_px, p.id))
    if not points:
        return []
    def distance(a, b):
        return math.hypot(a.z7_px - b.z7_px, a.z7_py - b.z7_py)
    path = [points.pop(0)]
    while points:
        nxt = min(points, key=lambda p: distance(path[-1], p))
        points.remove(nxt)
        path.append(nxt)
    changed = True
    while changed:
        changed = False
        for i in range(len(path) - 1):
            for j in range(i + 1, len(path)):
                # Only the two edges flanking a reversal change length. Ends are free.
                delta = 0.0
                if i:
                    delta += distance(path[i-1], path[j]) - distance(path[i-1], path[i])
                if j + 1 < len(path):
                    delta += distance(path[i], path[j+1]) - distance(path[j], path[j+1])
                if delta < -1e-7:
                    path[i:j+1] = reversed(path[i:j+1])
                    changed = True
    return path


def daily_route(area, chests) -> dict:
    path = _daily_order(chests)
    points = safe_native_points(area, [(p.native_px, p.native_py) for p in path])
    offset = 3072 if area.area_id == 200000 else 0
    return {
        "id": f"daily_chest_{area.area_id}", "name": "每日宝箱 · 扫图路线",
        "author": "星图", "description": "按每日宝箱真实坐标规划，北京时间 04:00 刷新",
        "strokes": [{"id": "daily_chest", "label": area.name, "color": "#F7D174",
                     "points_native": points, "points_z7": [[x + offset, y + offset] for x, y in points],
                     "poi_ids": [p.id for p in path]}],
    }


def _preset_vertices(route: dict, limit: int) -> list[tuple[float, float, str, int]]:
    """Budgeted Douglas-Peucker. Never interpolate across a stroke boundary."""
    vertices: list[tuple[float, float, str, int]] = []
    spans: list[tuple[int, int]] = []
    segmented = is_enabled("route_segments")
    sid = 0
    for stroke in route["strokes"]:
        start = len(vertices)
        label = stroke.get("label") or route.get("name", "")
        for local_idx, (x, y) in enumerate(stroke["points_native"]):
            x, y = float(x), float(y)
            if not (math.isfinite(x) and math.isfinite(y)):
                raise ValueError("Preset coordinates must be finite")
            if vertices and (x, y) == vertices[-1][:2]:
                if local_idx == 0:
                    start -= 1  # Both strokes share this checkpoint.
            else:
                if segmented and vertices and local_idx == 0:
                    sid += 1
                vertices.append((x, y, label, sid))
        if len(vertices) > start:
            spans.append((start, len(vertices) - 1))
    if len(vertices) <= limit:
        return vertices
    endpoints = sorted({i for span in spans for i in span})
    if len(endpoints) > limit:
        if limit == 1:
            return [vertices[0]]
        return [vertices[endpoints[round(i * (len(endpoints) - 1) / (limit - 1))]] for i in range(limit)]

    selected = set(endpoints)
    splits: list[tuple[float, int, int, int]] = []

    def queue_split(lo: int, hi: int) -> None:
        if hi - lo < 2:
            return
        ax, ay = vertices[lo][:2]
        bx, by = vertices[hi][:2]
        dx, dy = bx - ax, by - ay
        length_sq = dx * dx + dy * dy
        best_error, pivot = -1.0, lo
        for i in range(lo + 1, hi):
            px, py = vertices[i][0] - ax, vertices[i][1] - ay
            t = min(1.0, max(0.0, (px * dx + py * dy) / length_sq)) if length_sq else 0.0
            error = math.hypot(px - t * dx, py - t * dy)
            if error > best_error:
                best_error, pivot = error, i
        if best_error > 1e-8:
            heapq.heappush(splits, (-best_error, lo, hi, pivot))

    for start, end in spans:
        queue_split(start, end)
    while len(selected) < limit and splits:
        _, lo, hi, pivot = heapq.heappop(splits)
        selected.add(pivot)
        queue_split(lo, pivot)
        queue_split(pivot, hi)
    return [vertices[i] for i in sorted(selected)]


def _clip_segment(
    ax: float, ay: float, bx: float, by: float, radius: float
) -> tuple[float, float, float, float] | None:
    """Intersect a directed finite segment with a disc centered at the origin."""
    inside_a = math.hypot(ax, ay) <= radius
    inside_b = math.hypot(bx, by) <= radius
    if inside_a and inside_b:
        return ax, ay, bx, by
    dx, dy = bx - ax, by - ay
    length = math.hypot(dx, dy)
    if length == 0.0:
        return None
    ux, uy = dx / length, dy / length
    foot = -(ax * ux + ay * uy)  # signed distance along the line to its closest point
    normal_dist = abs(ax * uy - ay * ux)
    if normal_dist > radius + 4 * math.ulp(radius):
        return None
    half_chord = math.sqrt(max(0.0, (radius - normal_dist) * (radius + normal_dist)))
    enter = 0.0 if inside_a else max(0.0, foot - half_chord)
    leave = length if inside_b else min(length, foot + half_chord)
    if enter > leave:
        return None
    return ax + enter * ux, ay + enter * uy, ax + leave * ux, ay + leave * uy


_Point = tuple[float, float]
_LANE_HALF_M = 20.0
_LANE_LEAD_M = 100.0
_LANE_MITER_LIMIT = 1.6


def _offset_border(points: list[_Point], half: float):
    """Offset in native pixels. Bevel sharp/short joins and split a near U-turn into two runs."""
    directions, lengths, starts, ends = [], [], [], []
    for (ax, ay), (bx, by) in zip(points, points[1:]):
        length = math.hypot(bx - ax, by - ay)
        dx, dy = (bx - ax) / length, (by - ay) / length
        directions.append((dx, dy))
        lengths.append(length)
        starts.append((ax - dy * half, ay + dx * half))
        ends.append((bx - dy * half, by + dx * half))

    bevels = set()
    for i in range(1, len(directions)):
        ux, uy = directions[i - 1]
        vx, vy = directions[i]
        dot = max(-1.0, min(1.0, ux * vx + uy * vy))
        if dot <= -1.0 + 1e-12:
            continue  # At a reversal the two sides exchange places. Never connect across the axis.
        miter = math.sqrt(2.0 / (1.0 + dot))
        shift = abs(half) * math.sqrt((1.0 - dot) / (1.0 + dot))
        short_leg = min(lengths[i - 1], lengths[i])
        if miter > _LANE_MITER_LIMIT or shift > short_leg * 0.5:
            if half * (ux * vy - uy * vx) <= 0:
                if dot >= -0.90:
                    bevels.add(i)
                continue
            # Trim intersecting inner edges where they meet. A bevel here would
            # join across the leg and draw a loop inside a tight switchback.
            if shift >= short_leg:
                continue
        x, y = points[i]
        factor = half / (1.0 + dot)
        ends[i - 1] = starts[i] = (x - (uy + vy) * factor, y + (ux + vx) * factor)

    along = 0.0
    for i, (start, end) in enumerate(zip(starts, ends)):
        if i in bevels:
            yield (*ends[i - 1], *start, along)
            along += math.dist(ends[i - 1], start)
        ux, uy = directions[i]
        if (end[0] - start[0]) * ux + (end[1] - start[1]) * uy > 0:
            yield (*start, *end, along)
            along += math.dist(start, end)


@dataclass(frozen=True, slots=True)
class _MinimapLane:
    axis: tuple[_Point, ...]  # World metres, also used for the return marker.
    borders: tuple[tuple[float, float, float, float, float], ...]  # Native pixels + dash phase.

    @classmethod
    def build(cls, state: GpsSnapshot, player: _Point, proj, heading_deg: float = 0.0) -> _MinimapLane:
        points = []
        start, end = 0, state.active_idx + 3
        if state.has_manual_warps:
            start = state.active_idx
            while start and state.connected(start - 1):
                start -= 1
            end = state.active_idx + 1
            while end < min(state.active_idx + 3, len(state.waypoints)) and state.connected(end - 1):
                end += 1
        elif state.segmented:
            from .modules.route_segments import lane_range
            start, end = lane_range(state)
        for wp in state.waypoints[start:end]:
            point = (wp.world_x, wp.world_z)
            if not points or math.dist(points[-1], point) > 1e-6:
                points.append(point)
        x, z = points[0]
        if len(points) == 1:
            # Lock the first approach bearing. Re-aiming at the player on every fix
            # would make it impossible to leave a one-stop lane.
            dx, dz = x - player[0], z - player[1]
            distance = math.hypot(dx, dz)
            if distance:
                ux, uz = dx / distance, dz / distance
            else:
                # The HUD bearing is clockwise from native map north, including rotated areas.
                heading = heading_deg if math.isfinite(heading_deg) else 0.0
                bearing = math.radians(heading - proj.rotation_deg)
                ux, uz = math.sin(bearing), math.cos(bearing)
            lead = max(_LANE_LEAD_M, distance + _LANE_HALF_M)
            points = [(x - lead * ux, z - lead * uz), (x + _LANE_LEAD_M * ux, z + _LANE_LEAD_M * uz)]
        elif state.active_idx == start:
            bx, bz = points[1]
            factor = _LANE_LEAD_M / math.hypot(bx - x, bz - z)
            points.insert(0, (x - (bx - x) * factor, z - (bz - z) * factor))
        native = [proj.world_to_pixel(*point) for point in points]
        half = _LANE_HALF_M * proj.scale
        return cls(tuple(points), tuple(edge for width in (half, -half) for edge in _offset_border(native, width)))

    def distance(self, point: _Point) -> float:
        x, z = point
        best = math.inf
        for (ax, az), (bx, bz) in zip(self.axis, self.axis[1:]):
            dx, dz = bx - ax, bz - az
            t = max(0.0, min(1.0, ((x - ax) * dx + (z - az) * dz) / (dx * dx + dz * dz)))
            best = min(best, (x - ax - t * dx) ** 2 + (z - az - t * dz) ** 2)
        return math.sqrt(best)

    def crossing(self, inside: _Point, outside: _Point) -> _Point:
        # A bracketed crossing also works at a corner or the round end of a finite segment.
        for _ in range(32):
            mid = ((inside[0] + outside[0]) * 0.5, (inside[1] + outside[1]) * 0.5)
            if self.distance(mid) <= _LANE_HALF_M:
                inside = mid
            else:
                outside = mid
        return inside

    def dashes(self, px, py, scale, cx, cy, radius, unit):
        dash, period = 6.5 * unit, 11.0 * unit
        # Leave room for the SDF capsule's dark stroke and antialias fringe at both ends.
        ink_radius = radius - (1.18 * unit + 0.65)
        result = []
        for ax, ay, bx, by, along in self.borders:
            sx, sy = (ax - px) * scale, (ay - py) * scale
            ex, ey = (bx - px) * scale, (by - py) * scale
            clipped = _clip_segment(sx, sy, ex, ey, ink_radius) if ink_radius > 0 else None
            if clipped is None:
                continue
            x0, y0, x1, y1 = clipped
            length = math.hypot(x1 - x0, y1 - y0)
            if length < 1e-7:
                continue
            ux, uy = (x1 - x0) / length, (y1 - y0) / length
            # Anchor the pattern to the route, including invisible portions before the disc.
            start = -((along * scale + math.hypot(x0 - sx, y0 - sy)) % period)
            while start < length:
                lo, hi = max(0.0, start), min(length, start + dash)
                if hi > lo:
                    result.append((cx + x0 + ux * lo, cy + y0 + uy * lo,
                                   cx + x0 + ux * hi, cy + y0 + uy * hi))
                start += period
        return result


class GpsNavigator:
    """Publish immutable revisions. Only a successful route change increments gps_version."""

    def __init__(self, db: MapDatabase, gps_state_file: Path | None = PROJECT_ROOT / "state" / "gps_route.json",
                 *, guard_lane_marker: bool | None = None):
        self._db = db
        self.lane_guard_enabled = (os.getenv("AP_LANE_MARKER_CONFIDENCE_GUARD") == "1"
                                   if guard_lane_marker is None else guard_lane_marker is True)
        self._lane_guard = LaneMarkerGuard() if self.lane_guard_enabled else None
        if isinstance(db, MapDatabase):
            db.register_navigation_routes()
        self._path = Path(gps_state_file) if gps_state_file is not None else None
        self._lock = threading.RLock()
        self._state = self._load()
        self._manual_queue_token = None
        self._navigation=RouteNavigation(self._state,self._navigation_profile())
        self._local_height_cues = None
        self._explicit_height_cue = None
        self._warp_active_since = time.perf_counter() if self._state.at_manual_warp else None
        self._warp_last_observation = None
        self._resume_after_mono = None
        self._resume_last_observation = None
        self._repeat_last_observation = None
        self._repeat_origin = None
        self._repeat_profile_revision = None
        self._min_seen_dist_m = math.inf
        self._last_player: tuple[float, float] | None = None
        self._lane_context = None
        self._drawing = None
        self._reset_lane()

    def _drawing_session(self):
        if self._drawing is None:
            from .modules.route_editing import DrawingSession
            self._drawing = DrawingSession()
        return self._drawing

    def set_editing_mode(self, enabled: bool, *, source: str = "local") -> None:
        with self._lock:
            if is_enabled("route_editing"):
                drawing = self._drawing_session()
                before = drawing.active()
                drawing.set(source, enabled)
                if before != drawing.active():
                    self._navigation.invalidate()
                    self._reset_approach()
                    self._reset_lane()

    @property
    def editing_mode(self) -> bool:
        with self._lock:
            return self._drawing is not None and is_enabled("route_editing") and self._drawing.active()

    def _reset_lane(self) -> None:
        self._lane: _MinimapLane | None = None
        self._lane_inside: _Point | None = None
        self._lane_crossing: _Point | None = None
        self._lane_exit_marker: tuple[int, float, float] | None = None
        self._lane_exit_far = False
        if getattr(self,"_lane_guard",None) is not None:
            self._lane_guard.reset()

    def invalidate_lane_guard(self) -> None:
        """Only a display guard, never route state, is invalidated by focus loss."""
        if self._lane_guard is not None:
            with self._lock:
                self._lane_guard.reset()

    def _sync_lane_settings(self) -> bool:
        context = getattr(self._db, "minimap_lane_context", None)
        if context is None:
            # Data-only GPS clients predating the lane option keep the legacy target-only contract.
            context = (getattr(self._db, "minimap_lane_enabled", False), 0)
        if follow.follow_mode(self._db) == "free":
            context = (False, context[1])
        context = (context[0], context[1], self._state.segmented)
        if context != self._lane_context:
            self._reset_lane()
            self._lane_context = context
        return context[0]

    @property
    def lane_exit_marker(self) -> tuple[int, float, float] | None:
        with self._lock:
            self._sync_lane_settings()
            return self._present_lane_marker()

    def _present_lane_marker(self):
        guard = self._lane_guard
        if guard is None:
            return self._lane_exit_marker
        if guard.context is not None and guard.context[-1] != getattr(self._db,"profile_revision",0):
            guard.reset()
        return guard.visible(time.perf_counter())

    def _current_lane(self, state: GpsSnapshot, player: _Point, heading_deg: float = 0.0) -> _MinimapLane:
        if self._lane is None:
            self._lane = _MinimapLane.build(state, player, self._db.areas[state.active_area_id].projection, heading_deg)
        return self._lane

    def _observe_lane(self, state: GpsSnapshot, player: _Point, observation: LaneObservation | None = None) -> None:
        if not self._sync_lane_settings():
            return
        lane = self._current_lane(state, player)
        distance = lane.distance(player)
        if self._lane_guard is not None:
            if state.paused or state.at_manual_warp or state.waiting_for_transfer(*player):
                self._lane_guard.reset()
            else:
                self._lane_guard.observe((state.active_area_id,state.route_id,state.active_idx),
                                         player,distance,lane.crossing,observation,time.perf_counter())
            return
        inside = distance <= _LANE_HALF_M
        if inside:
            self._lane_inside, self._lane_crossing = player, None
        elif self._lane_inside is not None:
            if self._lane_crossing is None:
                self._lane_crossing = lane.crossing(self._lane_inside, player)
            if distance > _LANE_HALF_M + 4.0:
                self._lane_exit_marker = (state.active_area_id, *self._lane_crossing)
                self._lane_exit_far = False
                self._lane_inside = self._lane_crossing = None

        if self._lane_exit_marker is not None:
            gap = math.dist(player, self._lane_exit_marker[1:])
            # Count the departure fix too: a single fix can jump well past the boundary.
            if gap >= 14.0:
                self._lane_exit_far = True
            if (inside and (gap <= 10.0 or gap > 28.0)) or (self._lane_exit_far and gap <= 9.0):
                self._lane_exit_marker = None
                self._lane_exit_far = False

    def _load(self) -> GpsSnapshot:
        if self._path is None:
            return GpsSnapshot()
        try:
            raw = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return GpsSnapshot()
        try:
            data = json.loads(raw)
            area, idx, version = data["active_area_id"], data["active_idx"], data["gps_version"]
            if not isinstance(data["waypoints"], list):
                raise ValueError("Expected a list of waypoints")
            allowed_keys = {"uid", "area_id", "world_x", "world_z", "native_px", "native_py", "label", "poi_id", "segment_id", "warp_anchor_id"}
            points = tuple(
                GpsWaypoint(**{k: v for k, v in row.items() if k in allowed_keys})
                if isinstance(row, dict)
                else GpsWaypoint(**row)
                for row in data["waypoints"]
            )
            if type(idx) is not int or not 0 <= idx <= len(points) or type(version) is not int or version < 0:
                raise ValueError("Invalid route cursor or version")
            if (points and (type(area) is not int or area not in self._db.areas)) or (not points and area is not None):
                raise ValueError("Invalid route area")
            if len({p.uid for p in points}) != len(points) or any(p.area_id != area for p in points):
                raise ValueError("Inconsistent waypoint identities")
            route_id = data.get("route_id", "route_1")
            route_name = data.get("route_name", "路线 1")
            if not isinstance(route_id, str) or not route_id or not isinstance(route_name, str):
                raise ValueError("Invalid route metadata")
            raw_saved = data.get("saved_routes", [])
            if not isinstance(raw_saved, list):
                raise ValueError("Invalid saved_routes list")
            saved_list: list[GpsSavedRoute] = []
            seen_rids = {route_id}
            for sr_raw in raw_saved:
                if not isinstance(sr_raw, dict):
                    raise ValueError("Invalid saved route entry")
                sr_id = sr_raw["route_id"]
                sr_name = sr_raw.get("name", sr_id)
                sr_area = sr_raw["area_id"]
                sr_idx = sr_raw["active_idx"]
                if sr_id in seen_rids or sr_area not in self._db.areas:
                    raise ValueError("Duplicate or invalid saved route")
                seen_rids.add(sr_id)
                sr_pts = tuple(
                    GpsWaypoint(**{k: v for k, v in row.items() if k in allowed_keys})
                    for row in sr_raw["waypoints"]
                )
                saved_list.append(GpsSavedRoute(sr_id, sr_name, sr_area, sr_idx, sr_pts,
                                                sr_raw.get("route_reversed") is True, sr_raw.get("preset_origin") is True,
                                                 sr_raw.get("paused", False)))
            # Repair saved v1.0.1 presets too. Never relocate a hand-drawn route.
            points = _canonical_waypoints(self._repair_preset(route_name, points))
            saved_list = [replace(r, waypoints=_canonical_waypoints(self._repair_preset(r.name, r.waypoints)))
                          for r in saved_list]
            _validate_manual_warps(self._db, points)
            for sr in saved_list:
                _validate_manual_warps(self._db, sr.waypoints)
            return GpsSnapshot(version, area, idx, points, route_id, route_name, tuple(saved_list),
                               data.get("route_reversed") is True, data.get("preset_origin") is True,
                               bool(points) and data.get("segment_break_pending") is True and is_enabled("route_segments"),
                                data.get("paused", False))
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise ValueError(f"Invalid GPS state file {self._path}: {exc}") from exc

    def _repair_preset(self, name, points):
        if not points or not name.startswith("预设·"):
            return points
        area = self._db.areas[points[0].area_id]
        fixed = safe_native_points(area, [(p.npx, p.npy) for p in points])
        if all((p.npx, p.npy) == xy for p, xy in zip(points, fixed)):
            return points
        out = []
        for point, (x, y) in zip(points, fixed):
            wx, wz = area.projection.pixel_to_world(x, y)
            out.append(replace(point, world_x=wx, world_z=wz, native_px=x, native_py=y))
        return tuple(out)

    def _next_route_identity(self, state: GpsSnapshot, custom_name: str = "") -> tuple[str, str]:
        used_ids = {sr.route_id for sr in state.saved_routes}
        if state.waypoints:
            used_ids.add(state.route_id)
        used_names = {sr.name for sr in state.saved_routes}
        if state.waypoints:
            used_names.add(state.route_name)
        n = 1
        while f"route_{n:02d}" in used_ids or f"route_{n}" in used_ids or (not custom_name and f"路线 {n}" in used_names):
            n += 1
        rid = f"route_{n:02d}"
        rname = custom_name.strip() if custom_name.strip() else f"路线 {n}"
        return rid, rname

    def _publish(
        self,
        points: tuple[GpsWaypoint, ...],
        idx: int,
        *,
        route_id: str | None = None,
        route_name: str | None = None,
        saved_routes: tuple[GpsSavedRoute, ...] | None = None,
        route_reversed: bool | None = None,
        preset_origin: bool | None = None,
        segment_break_pending: bool | None = None,
        paused: bool | None = None,
        repeat_enabled: bool | None = None,
        lap: int | None = None,
    ) -> GpsSnapshot:
        # Caller holds the lock. A failed write leaves both the published revision and cursor intact.
        old = self._state
        same_route = bool(points) and route_id is None and old.area_id == points[0].area_id
        if route_reversed is None:
            route_reversed = same_route and old.route_reversed
        if preset_origin is None:
            preset_origin = same_route and old.preset_origin
        if segment_break_pending is None:
            segment_break_pending = same_route and points is old.waypoints and old.segment_break_pending
        if paused is None:
            paused = same_route and old.paused
        if type(paused) is not bool:
            raise ValueError("Invalid route pause state")
        paused = paused and bool(points) and idx < len(points)
        same_shape=same_route and points is old.waypoints and idx<len(points)
        if repeat_enabled is None:repeat_enabled=same_shape and old.repeat_enabled
        if lap is None:lap=old.lap if repeat_enabled and same_shape else 1
        if not repeat_enabled:lap=1
        if points is not old.waypoints:
            points = _canonical_waypoints(points)
            _validate_manual_warps(self._db, points)
        new = GpsSnapshot(
            old.gps_version + 1,
            points[0].area_id if points else None,
            idx,
            points,
            old.route_id if route_id is None else route_id,
            old.route_name if route_name is None else route_name,
            old.saved_routes if saved_routes is None else saved_routes,
            route_reversed,
            preset_origin,
            segment_break_pending,
            paused,
            repeat_enabled,lap,
        )
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp = tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self._path.parent,
                prefix=self._path.name + ".", suffix=".tmp", delete=False,
            )
            try:
                with tmp:
                    _write_route_json(new, tmp)
                os.replace(tmp.name, self._path)
            finally:
                Path(tmp.name).unlink(missing_ok=True)
        self._state = new
        if (new.route_id != old.route_id or new.area_id != old.area_id
                or new.route_name != old.route_name or new.preset_origin != old.preset_origin
                or new.active_idx < old.active_idx or new.route_reversed != old.route_reversed
                or (new.waypoints is not old.waypoints and new.waypoints != old.waypoints)):
            self._manual_queue_token = None
        self._navigation.sync(new,self._navigation_profile())
        if not new.repeat_enabled:
            self._repeat_last_observation=self._repeat_origin=self._repeat_profile_revision=None
        if new.waypoints is not old.waypoints or new.route_id!=old.route_id:
            self._local_height_cues=None
            self._explicit_height_cue=None
        changed_route = (new.route_id, new.area_id) != (old.route_id, old.area_id)
        if changed_route or not new.active:
            self._resume_after_mono = self._resume_last_observation = None
        if new.paused != old.paused:
            if old.paused and not new.paused and new.active and not changed_route:
                self._resume_after_mono = time.perf_counter()
                self._resume_last_observation = None
            else:
                self._resume_after_mono = self._resume_last_observation = None
            self._reset_approach()
            self._reset_lane()
        if (new.route_id, new.active_idx, new.target, new.paused) != (old.route_id, old.active_idx, old.target, old.paused):
            self._warp_active_since = time.perf_counter() if new.at_manual_warp else None
            self._warp_last_observation = None
        if new.route_id != old.route_id or new.active_idx != old.active_idx or new.target != old.target:
            self._reset_lane()
        elif new.waypoints is not old.waypoints and new.waypoints[:idx + 3] != old.waypoints[:idx + 3]:
            # Editing the preview invalidates its geometry and pending crossing, but a
            # recorded departure still identifies the place left on this same route.
            self._lane = self._lane_inside = self._lane_crossing = None
        if old.target != new.target:
            self._reset_approach()
        return new

    def _reset_approach(self) -> None:
        self._min_seen_dist_m = math.inf
        self._last_player = None

    def _navigation_profile(self):
        return (getattr(self._db,'active_profile_id',None),getattr(self._db,'profile_revision',None))

    def invalidate_navigation(self):
        with self._lock:self._navigation.invalidate()

    def navigation_view(self,state=None,*,now=None):
        with self._lock:
            if state is not None and state is not self._state:return NavigationView()
            return self._navigation.view(self._state,self._navigation_profile(),time.perf_counter() if now is None else now)

    def get_snapshot(self) -> GpsSnapshot:
        with self._lock:
            return self._state

    def restart_ready(self) -> bool:
        """Read-only verification of the existing atomic route persistence.
        No special archive, pause, cursor change, or additional progress write.
        """
        with self._lock:
            if self.editing_mode:return False
            if not self._state.waypoints and not self._state.saved_routes:return True
            if self._path is None:return False
            try:return self._load()==self._state
            except (OSError,ValueError,TypeError):return False

    def update_resume_session(self):
        """Only session-only repeat state needs a one-shot update handoff."""
        with self._lock:
            s=self._state
            profile=getattr(self._db,"active_profile_id",None)
            revision=getattr(self._db,"profile_revision",None)
            if (not s.repeat_enabled or not s.active or self._repeat_profile_revision!=revision
                    or not isinstance(profile,str) or not profile or type(revision) is not int):
                return None
            return {"route_id":s.route_id,"gps_version":s.gps_version,"lap":s.lap,
                    "profile_id":profile,"origin":self._repeat_origin}

    def restore_update_session(self,token):
        with self._lock:
            s=self._state
            legacy={"route_id","gps_version","lap"}
            current=legacy|{"profile_id","origin"}
            profile=getattr(self._db,"active_profile_id",None)
            revision=getattr(self._db,"profile_revision",None)
            if (not isinstance(token,dict) or set(token) not in (legacy,current)
                    or token.get("route_id")!=s.route_id or type(token.get("gps_version")) is not int
                    or token["gps_version"]!=s.gps_version or type(token.get("lap")) is not int
                    or not 1<=token["lap"]<=10**9 or not s.active or not s.repeat_available
                    or not isinstance(profile,str) or not profile or type(revision) is not int):
                return False
            origin=token.get("origin")
            if set(token)==current:
                if token["profile_id"]!=profile:return False
                if origin is not None and (not isinstance(origin,(list,tuple)) or len(origin)!=2
                        or any(type(v) not in (int,float) or not -1e100<=v<=1e100 for v in origin)):
                    return False
            # Revisions are process-local. Bind the validated session to the
            # newly loaded profile revision and require a post-restore fix.
            # Legacy updater tokens lack profile/origin; retain exact route
            # version validation and use the newly loaded profile.
            self._state=replace(s,repeat_enabled=True,lap=token["lap"])
            self._repeat_profile_revision=revision
            self._repeat_last_observation=time.perf_counter()
            self._repeat_origin=tuple(origin) if origin is not None else None
            self._reset_approach();self._reset_lane()
            return True

    def remember_local_height_cues(self, route, snapshot):
        from .target_height_cue import local_route_cues
        cues=local_route_cues(route,snapshot,getattr(self._db,'poi_by_id',{}))
        with self._lock:
            if cues is not None and self._state.route_id==snapshot.route_id and self._state.waypoints is snapshot.waypoints:
                self._local_height_cues=(snapshot.route_id,snapshot.waypoints,cues)
                return True
        return False

    def height_cue(self, snapshot):
        # No polling or per-frame map sampling: local routes precompute once;
        # directly associated POI routes cache at each immutable target change.
        if not snapshot.active:return None
        cached=self._local_height_cues
        if cached is not None and cached[0]==snapshot.route_id and cached[1] is snapshot.waypoints:
            return cached[2][snapshot.active_idx]
        cached=self._explicit_height_cue
        if cached is not None and cached[0]==snapshot.route_id and cached[1] is snapshot.waypoints and cached[2]==snapshot.active_idx:
            return cached[3]
        from .target_height_cue import exact_snapshot_cue
        cue=exact_snapshot_cue(snapshot,getattr(self._db,'poi_by_id',{}))
        self._explicit_height_cue=(snapshot.route_id,snapshot.waypoints,snapshot.active_idx,cue)
        return cue

    @property
    def gps_version(self) -> int:
        return self.get_snapshot().gps_version

    def to_api_dict(self) -> dict[str, Any]:
        return self.get_snapshot().to_api_dict()

    def _append(self, waypoint: GpsWaypoint, *, fork_if_completed: bool = False, new_segment: bool = False) -> GpsWaypoint:
        with self._lock:
            state = self._state
            editing = self.editing_mode
            split = (new_segment or state.segment_break_pending) and is_enabled("route_segments")
            if fork_if_completed and state.completed and not (editing or split) and state.active_area_id is not None:
                # Automatically archive the finished route cleanly and start an independent route at #1!
                archived = state.as_saved()
                kept = tuple(sr for sr in state.saved_routes if sr.route_id != state.route_id) + (archived,)
                new_id, new_name = self._next_route_identity(
                    GpsSnapshot(state.gps_version, None, 0, (), state.route_id, state.route_name, kept)
                )
                self._publish((waypoint,), 0, route_id=new_id, route_name=new_name, saved_routes=kept)
            elif state.active_area_id == waypoint.area_id:
                sid = state.waypoints[-1].segment_id + int(split)
                if sid:
                    waypoint = replace(waypoint, segment_id=sid)
                idx = 0 if editing and state.completed and len(state.waypoints) == 1 else state.active_idx
                self._publish((*state.waypoints, waypoint), idx)
            else:
                self._publish((waypoint,), 0)
            if fork_if_completed and len(self._state.waypoints) == 1 and not editing and is_enabled("route_editing"):
                self._drawing_session().first_added(waypoint.uid)
            return waypoint

    def add_waypoint_native(
        self,
        area_id: int,
        native_px: float,
        native_py: float,
        *,
        snap_poi_radius_px: float = 26.0,
        label: str = "",
        visible_only: bool = False,
        fork_if_completed: bool = False,
        new_segment: bool = False,
    ) -> GpsWaypoint:
        point = self._native_waypoint(area_id, native_px, native_py, snap_poi_radius_px=snap_poi_radius_px,
                                      label=label, visible_only=visible_only)
        return self._append(point, fork_if_completed=fork_if_completed, new_segment=new_segment)

    def _native_waypoint(
        self, area_id: int, native_px: float, native_py: float, *,
        snap_poi_radius_px: float, label: str = "", visible_only: bool = False,
    ) -> GpsWaypoint:
        proj = self._db.areas[area_id].projection
        poi_id = None
        if not math.isfinite(snap_poi_radius_px):
            raise ValueError("Snap radius must be finite")
        if snap_poi_radius_px > 0:
            nearest = None
            best = snap_poi_radius_px
            act_groups = getattr(self._db, "active_groups", None) if visible_only else None
            selected = set(getattr(self._db, "selected_kibo_species", ())) if visible_only else set()
            selected_collect = set(getattr(self._db, "selected_collect_items", ())) if visible_only else set()
            for poi in self._db.pois_by_area.get(area_id, ()):
                if act_groups is not None and hasattr(poi, "group_id") and poi.group_id not in act_groups:
                    continue
                if visible_only and getattr(poi, "species", ()) and (not selected or poi.habitat_species(selected) is None):
                    continue
                if visible_only and getattr(poi, "group_id", "") == "collect" and (not selected_collect or poi.name not in selected_collect):
                    continue
                distance = math.hypot(poi.native_px - native_px, poi.native_py - native_py)
                if distance <= best and (nearest is None or distance < best) and not self._db.is_done(poi.id):
                    nearest, best = poi, distance
            if nearest is not None:
                native_px, native_py, label, poi_id = nearest.native_px, nearest.native_py, nearest.name, nearest.id
        wx, wz = proj.pixel_to_world(native_px, native_py)
        return GpsWaypoint(uuid4().hex, area_id, wx, wz, native_px, native_py, label, poi_id)

    def add_waypoint_world(
        self,
        area_id: int,
        world_x: float,
        world_z: float,
        *,
        label: str = "",
        poi_id: str | None = None,
        fork_if_completed: bool = False,
        new_segment: bool = False,
    ) -> GpsWaypoint:
        px, py = self._db.areas[area_id].projection.world_to_pixel(world_x, world_z)
        return self._append(
            GpsWaypoint(uuid4().hex, area_id, world_x, world_z, px, py, label, poi_id),
            fork_if_completed=fork_if_completed, new_segment=new_segment,
        )

    def pop_last_waypoint(self) -> GpsWaypoint | None:
        with self._lock:
            return self.remove_waypoint(len(self._state.waypoints) - 1)

    def remove_waypoint(self, uid_or_idx: str | int) -> GpsWaypoint | None:
        with self._lock:
            state = self._state
            points = state.waypoints
            index = uid_or_idx
            if isinstance(index, str):
                index = next((i for i, p in enumerate(points) if p.uid == uid_or_idx), -1)
            if type(index) is not int or not 0 <= index < len(points):
                return None
            if state.has_manual_warps:
                return None  # Rebuild the confirmed warp plan instead of editing its topology.
            self._publish(points[:index] + points[index + 1:], state.active_idx - int(index < state.active_idx))
            return points[index]

    def clear_route(self) -> None:
        with self._lock:
            if self._state.waypoints:
                self._publish((), 0)

    def clear(self) -> None:
        self.clear_route()

    def set_paused(self, paused: bool, *, gps_version: int | None = None,
                   route_id: str | None = None) -> GpsSnapshot:
        """Explicitly pause/resume only route guidance, retaining every point and cursor."""
        with self._lock:
            state = self._state
            if type(paused) is not bool:
                raise ValueError("Invalid pause request")
            if gps_version is not None and (type(gps_version) is not int or gps_version != state.gps_version):
                raise ValueError("Route changed; choose its pause state again")
            if route_id is not None and route_id != state.route_id:
                raise ValueError("Route changed; choose its pause state again")
            if not state.active:
                raise ValueError("No unfinished route to pause or resume")
            if state.paused == paused:
                return state
            return self._publish(state.waypoints, state.active_idx, paused=paused)

    def set_repeat_guidance(self, enabled: bool, *, gps_version: int | None = None,
                            route_id: str | None = None) -> GpsSnapshot:
        """Explicit session-only repeat of the current route; no gameplay actions."""
        with self._lock:
            state=self._state
            if type(enabled) is not bool or (gps_version is not None and gps_version!=state.gps_version) or (route_id is not None and route_id!=state.route_id):
                raise ValueError("경로가 변경되었습니다. 반복 안내를 다시 선택하세요.")
            if enabled and (not state.active or not state.repeat_available):
                raise ValueError("서로 다른 지점이 있는 진행 중인 경로에서만 반복 안내할 수 있습니다.")
            if enabled==state.repeat_enabled:return state
            new=self._publish(state.waypoints,state.active_idx,repeat_enabled=enabled,lap=1)
            if enabled:
                self._repeat_profile_revision=getattr(self._db,"profile_revision",None)
                self._repeat_last_observation=time.perf_counter()
                self._repeat_origin=None
                self._reset_approach();self._reset_lane()
            return new

    def stop_guidance(self, *, gps_version: int | None = None,
                      route_id: str | None = None) -> GpsSnapshot:
        """Close current guide without changing any saved waypoint or progress.
        Archive atomically and leave an empty slot, never select a different route.
        """
        with self._lock:
            state = self._state
            if gps_version is not None and (type(gps_version) is not int or gps_version != state.gps_version):
                raise ValueError("Route changed; choose stop again")
            if route_id is not None and route_id != state.route_id:
                raise ValueError("Route changed; choose stop again")
            return self.start_new_route() if state.waypoints else state

    def resume_saved_guidance(self, route_id: str, *, gps_version: int | None = None) -> GpsSnapshot:
        """Explicitly resume an unfinished archived route from its exact cursor."""
        with self._lock:
            state = self._state
            if gps_version is not None and (type(gps_version) is not int or gps_version != state.gps_version):
                raise ValueError("Route changed; choose resume again")
            if state.waypoints:
                raise ValueError("Stop the current guide before resuming a saved route")
            chosen = next((r for r in state.saved_routes if r.route_id == route_id), None)
            if chosen is None or chosen.completed:
                raise ValueError("No unfinished saved route")
            new = self._publish(chosen.waypoints, chosen.active_idx, route_id=chosen.route_id,
                                route_name=chosen.name, route_reversed=chosen.route_reversed,
                                preset_origin=chosen.preset_origin, paused=False,
                                saved_routes=tuple(r for r in state.saved_routes if r.route_id != route_id))
            self._resume_after_mono = time.perf_counter()
            self._resume_last_observation = None
            self._reset_approach()
            self._reset_lane()
            return new

    def replay_completed_guidance(self, route_id: str, *, gps_version: int | None = None) -> GpsSnapshot:
        """Start a new run only by explicit choice; keep the completed record intact."""
        with self._lock:
            state=self._state
            if gps_version is not None and (type(gps_version) is not int or gps_version!=state.gps_version):
                raise ValueError("안내 경로가 변경되었습니다. 다시 선택해 주세요.")
            kept=state.saved_routes
            if state.waypoints:
                if not state.completed or route_id!=state.route_id:
                    raise ValueError("현재 안내를 종료한 뒤 다시 선택해 주세요.")
                chosen=state.as_saved()
                kept=tuple(r for r in kept if r.route_id!=chosen.route_id)+(chosen,)
            else:
                chosen=next((r for r in kept if r.route_id==route_id),None)
                if chosen is None or not chosen.completed:
                    raise ValueError("완료한 경로를 다시 선택해 주세요.")
            new_id,new_name=self._next_route_identity(state,chosen.name)
            new=self._publish(chosen.waypoints,0,route_id=new_id,route_name=new_name,
                              route_reversed=chosen.route_reversed,preset_origin=chosen.preset_origin,
                              paused=False,saved_routes=kept,repeat_enabled=False,lap=1)
            self._resume_after_mono=time.perf_counter()
            self._resume_last_observation=None
            self._reset_approach()
            self._reset_lane()
            return new

    def skip_current_waypoint(self) -> GpsSnapshot | None:
        with self._lock:
            state = self._state
            if not state.guidance_active or state.at_manual_warp:
                return None
            return self._publish(state.waypoints, state.active_idx + 1)

    def restart_route(self, *, resume: bool = False, gps_version: int | None = None,
                      route_id: str | None = None) -> bool:
        """Reset to #1. Explicit user-facing restart may also resume guidance."""
        with self._lock:
            state = self._state
            if type(resume) is not bool:
                raise ValueError("Invalid restart request")
            if gps_version is not None and (type(gps_version) is not int or gps_version != state.gps_version):
                raise ValueError("Route changed; choose restart again")
            if route_id is not None and route_id != state.route_id:
                raise ValueError("Route changed; choose restart again")
            if not state.waypoints:
                return False
            self._manual_queue_token = None
            if state.active_idx != 0 or (resume and state.paused):
                self._publish(state.waypoints, 0, paused=False if resume else None,lap=1)
                if state.repeat_enabled:
                    self._repeat_origin=None;self._repeat_last_observation=time.perf_counter()
            else:
                self._reset_approach()
                self._reset_lane()
            self._navigation.reset(self._state,self._navigation_profile())
            if self._drawing is not None:
                self._drawing.first_uid = None
            return True

    def start_new_route(self, name: str = "") -> GpsSnapshot:
        """Archive current non-empty route as an independent slot and open a fresh empty route slot."""
        with self._lock:
            state = self._state
            kept = state.saved_routes
            if state.waypoints and state.active_area_id is not None:
                archived = state.as_saved()
                kept = tuple(sr for sr in kept if sr.route_id != state.route_id) + (archived,)
            elif not name.strip():
                return state
            temp_state = GpsSnapshot(state.gps_version, None, 0, (), state.route_id, state.route_name, kept)
            new_id, new_name = self._next_route_identity(temp_state, name)
            return self._publish((), 0, route_id=new_id, route_name=new_name, saved_routes=kept)

    def switch_route(self, target_id_or_step: str | int = 1, *, restart_if_completed: bool = False) -> bool:
        """Switch between independent saved routes (by exact `route_id` string or integer cycle offset like `+1`)."""
        with self._lock:
            state = self._state
            if not state.saved_routes:
                return False

            pool: list[GpsSavedRoute] = list(state.saved_routes)
            if state.waypoints and state.active_area_id is not None:
                pool.append(state.as_saved())
            pool.sort(key=lambda r: _route_sort_key(r.route_id))

            chosen: GpsSavedRoute | None = None
            if isinstance(target_id_or_step, str):
                if target_id_or_step == state.route_id and state.waypoints:
                    return True
                chosen = next((r for r in pool if r.route_id == target_id_or_step), None)
            elif type(target_id_or_step) is int:
                cur_pos = next((i for i, r in enumerate(pool) if r.route_id == state.route_id), -1)
                nxt_pos = (0 if cur_pos < 0 else (cur_pos + target_id_or_step)) % len(pool)
                cand = pool[nxt_pos]
                if cand.route_id == state.route_id and len(pool) > 1:
                    cand = pool[(nxt_pos + 1) % len(pool)]
                chosen = cand

            if chosen is None:
                return False

            others = tuple(r for r in pool if r.route_id != chosen.route_id)
            next_idx = 0 if (restart_if_completed and chosen.completed) else chosen.active_idx
            self._publish(
                chosen.waypoints,
                next_idx,
                route_id=chosen.route_id,
                route_name=chosen.name,
                route_reversed=chosen.route_reversed,
                preset_origin=chosen.preset_origin,
                paused=chosen.paused,
                saved_routes=others,
            )
            return True

    def delete_current_route(self) -> GpsSnapshot:
        """Delete the active route slot; if other independent routes exist, switch cleanly to the most recent one."""
        with self._lock:
            state = self._state
            if not state.saved_routes:
                if state.waypoints:
                    return self._publish((), 0, route_id="route_1", route_name="路线 1", saved_routes=())
                return state
            ordered = sorted(state.saved_routes, key=lambda r: _route_sort_key(r.route_id))
            nxt = ordered[-1]
            rem = tuple(r for r in ordered[:-1])
            return self._publish(
                nxt.waypoints,
                nxt.active_idx,
                route_id=nxt.route_id,
                route_name=nxt.name,
                route_reversed=nxt.route_reversed,
                preset_origin=nxt.preset_origin,
                paused=nxt.paused,
                saved_routes=rem,
            )

    def rename_current_route(self, new_name: str) -> bool:
        if is_enabled("route_editing"):
            from .modules.route_editing import checked_name
            try:
                clean = checked_name(new_name)
            except ValueError:
                return False
        else:
            clean = new_name.strip()
        if not clean:
            return False
        with self._lock:
            state = self._state
            if clean == state.route_name:
                return True
            # Renaming must not bypass the workshop restriction on preset uploads.
            preset = state.preset_origin or (is_enabled("route_editing") and state.route_name.startswith("预设·"))
            self._publish(state.waypoints, state.active_idx, route_name=clean, preset_origin=preset)
            return True

    def set_active_index(self, idx: int) -> bool:
        """Select a zero-based waypoint, including a previously reached waypoint."""
        with self._lock:
            state = self._state
            if type(idx) is not int or not 0 <= idx < len(state.waypoints) or not state.can_jump_to(idx):
                return False
            if idx != state.active_idx:
                self._publish(state.waypoints, idx)
            return True

    def _preset_request(self, area_id: int, route_index: int):
        routes = self._db.routes_by_area.get(area_id, [])
        if type(route_index) is not int or not 0 <= route_index < len(routes):
            raise IndexError("预设路线编号超出范围")
        return routes[route_index]

    @staticmethod
    def _preset_identity(route_dict: dict, stroke_index: int | None):
        title = str(route_dict.get("name") or "").strip()
        name = f"预设·{title}" if title else ""
        if stroke_index is not None:
            strokes = route_dict["strokes"]
            if type(stroke_index) is not int or not 0 <= stroke_index < len(strokes):
                raise IndexError("预设路径编号超出范围")
            stroke = strokes[stroke_index]
            label = str(stroke.get("label") or stroke_index + 1).strip() or str(stroke_index + 1)
            short_title = re.sub(r"[（(]\s*\d+\s*条(?:短线)?\s*[）)]$", "", title).strip()
            short_title = re.sub(r"\s*·\s*", "·", short_title).removesuffix("定向路线").removesuffix("路线").strip()
            suffix = f"第 {label} 条" if label.isdecimal() else label
            name = f"预设·{short_title or '扫图'} · {suffix}"
            route_dict = {**route_dict, "strokes": [{**stroke, "label": label}]}

        return name, route_dict

    def _find_existing_preset(self, area_id: int, name: str):
        state = self._state
        if name and state.waypoints and state.area_id == area_id and state.route_name == name:
            return state
        return next((r for r in state.saved_routes if name and r.area_id == area_id and r.name == name), None)

    def find_preset_progress(self, area_id: int, route_index: int, stroke_index: int | None = None):
        """Read-only immutable current/saved match for the explicit browse choice."""
        name, _ = self._preset_identity(self._preset_request(area_id, route_index), stroke_index)
        with self._lock:
            return self._find_existing_preset(area_id, name)

    def load_preset_route(self, area_id: int, route_index: int, stroke_index: int | None = None,
                          *, replay_completed: bool = False) -> GpsSnapshot:
        # Public preset start continues an unfinished route. A completed route
        # is replayed only after an explicitly labelled restart/replay action.
        return self.load_from_preset_route(area_id, self._preset_request(area_id, route_index),
                                           stroke_index=stroke_index, continue_existing=True,
                                           replay_completed=replay_completed)

    def load_from_preset_route(
        self, area_id: int, route_dict: dict, max_points: int = 60, *, stroke_index: int | None = None,
        continue_existing: bool = False, replay_completed: bool = False,
    ) -> GpsSnapshot:
        if type(max_points) is not int or max_points < 1:
            raise ValueError("max_points must be a positive integer")
        name, route_dict = self._preset_identity(route_dict, stroke_index)

        proj = self._db.areas[area_id].projection
        with self._lock:
            state = self._state
            existing = self._find_existing_preset(area_id, name)
            if continue_existing and existing is not None:
                # Preserve the selected route's exact waypoints, editing,
                # direction, progress and identity. Only explicit replay of a
                # completed path restarts its cursor; pausing is cleared.
                next_idx = 0 if existing.completed and replay_completed else existing.active_idx
                if existing is state:
                    if state.active_idx == next_idx and not state.paused:
                        return state
                    return self._publish(state.waypoints, next_idx, paused=False)
                kept = state.saved_routes
                if state.waypoints and state.active_area_id is not None:
                    kept = tuple(sr for sr in kept if sr.route_id != state.route_id) + (state.as_saved(),)
                return self._publish(existing.waypoints, next_idx, route_id=existing.route_id,
                                     route_name=existing.name, route_reversed=existing.route_reversed,
                                     preset_origin=existing.preset_origin, paused=False,
                                     saved_routes=tuple(r for r in kept if r.route_id != existing.route_id))
            points = existing.waypoints if existing else ()
            # Legacy whole-route callers can explicitly request a different sampling budget.
            if existing is None or existing.route_reversed or (stroke_index is None and max_points != 60):
                vertices = _preset_vertices(route_dict, max_points)
                ids = {tuple(xy): pid for st in route_dict["strokes"]
                       for xy, pid in zip(st["points_native"], st.get("poi_ids", ()))}
                fixed = safe_native_points(self._db.areas[area_id], [v[:2] for v in vertices])
                resolved = [(x, y, label, ids.get((ox, oy)), sid)
                            for (ox, oy, label, sid), (x, y) in zip(vertices, fixed)]
                if resolved != [(p.npx, p.npy, p.label, p.poi_id, p.segment_id) for p in points]:
                    points = tuple(GpsWaypoint(uuid4().hex, area_id, *proj.pixel_to_world(x, y), x, y, label, pid, sid)
                                   for x, y, label, pid, sid in resolved)
            if existing is state:
                if points is not state.waypoints or state.route_reversed:
                    return self._publish(points, 0, route_reversed=False)
                self.restart_route()
                return self._state
            if not points and not state.waypoints:
                return state
            kept = state.saved_routes
            if state.waypoints and state.active_area_id is not None:
                archived = state.as_saved()
                kept = tuple(sr for sr in kept if sr.route_id != state.route_id) + (archived,)
            if existing:
                return self._publish(points, 0, route_id=existing.route_id, route_name=name,
                                     paused=existing.paused,
                                     saved_routes=tuple(r for r in kept if r.route_id != existing.route_id))
            temp_state = GpsSnapshot(state.gps_version, None, 0, (), state.route_id, state.route_name, kept)
            new_id, new_name = self._next_route_identity(temp_state, name)
            return self._publish(points, 0, route_id=new_id, route_name=new_name, saved_routes=kept)

    def _warp_radius(self,state,wp):
        key=(self._warp_active_since,state.route_id,wp.warp_anchor_id,
             getattr(self._db,"active_profile_id",None),getattr(self._db,"profile_revision",None))
        previous=getattr(self,"_warp_radius_cache",None)
        if previous is None or previous[0]!=key:
            previous=(key,manual_warp_arrival_radius(self._db,wp))
            self._warp_radius_cache=previous
        return previous[1]

    def _warp_diagnostic(self,reason,now,age=None,distance=None,radius=None):
        """Scalar only, at most once/second plus actual arrival; existing debug log."""
        if not _WARP_LOG.isEnabledFor(logging.DEBUG):return
        if reason!="arrived" and now-getattr(self,"_warp_diag_at",-math.inf)<1.:return
        self._warp_diag_at=now
        scalar=lambda value:round(value,2) if type(value) in (int,float) and math.isfinite(value) else None
        _WARP_LOG.debug("manual_warp_check reason=%s distance_m=%s radius_m=%s age_ms=%s",
                        reason,scalar(distance),scalar(radius),scalar(age*1000 if age is not None else None))

    def update_player_position(
        self, area_id: int, player_wx: float, player_wz: float, *,
        done_poi_ids: set[str] | None = None, arrive_radius_m: float | None = None,
        observation_mono: float | None = None,
        lane_observation: LaneObservation | None = None,
        navigation_context=None,
    ) -> dict | None:
        with self._lock:
            state = self._state
            if state.repeat_enabled and self._repeat_profile_revision!=getattr(self._db,"profile_revision",None):
                self._publish(state.waypoints,state.active_idx,repeat_enabled=False)
                return None
            if state.paused:
                self._navigation.invalidate()
                return None
            wp = state.target
            if wp is None or area_id != state.active_area_id:
                self._navigation.invalidate()
                self._reset_approach()
                self._reset_lane()
                return None
            if not (math.isfinite(player_wx) and math.isfinite(player_wz)):
                self._navigation.invalidate()
                self._reset_approach()
                self._lane_inside = self._lane_crossing = None
                return None
            mode = follow.follow_mode(self._db)
            if arrive_radius_m is None:
                arrive_radius_m = 32. if mode == "relaxed" else 10.5
            if not math.isfinite(arrive_radius_m) or arrive_radius_m < 0:
                raise ValueError("Arrival radius must be finite and non-negative")
            if self._drawing is not None and is_enabled("route_editing") and self._drawing.pause_arrival(state):
                self._navigation.invalidate()
                return None
            if self._resume_after_mono is not None:
                # Reuse the reviewed .250 s accepted-fix age envelope; never
                # carry a sample captured before explicit resumption.
                if (type(observation_mono) not in (int, float) or not math.isfinite(observation_mono)
                        or observation_mono <= self._resume_after_mono
                        or (self._resume_last_observation is not None and observation_mono <= self._resume_last_observation)
                        or not 0.0 <= time.perf_counter() - observation_mono <= WARP_OBSERVATION_MAX_AGE_S):
                    self._navigation.invalidate()
                    self._reset_approach()
                    return None
                if (self._resume_last_observation is not None
                        and observation_mono - self._resume_last_observation > WARP_OBSERVATION_MAX_AGE_S):
                    self._reset_approach()
                self._resume_last_observation = observation_mono
            if state.repeat_enabled:
                # Old collection checks cannot stand in for a new lap. Require a
                # new accepted fix, not a reused capture or stale frame.
                if (type(observation_mono) not in (int,float) or not math.isfinite(observation_mono)
                        or not 0<=time.perf_counter()-observation_mono<=WARP_OBSERVATION_MAX_AGE_S
                        or (self._repeat_last_observation is not None and observation_mono<=self._repeat_last_observation)):
                    self._navigation.invalidate()
                    self._reset_approach();return None
                self._repeat_last_observation=observation_mono
                done_poi_ids=None
                if self._repeat_origin is not None:
                    if math.hypot(player_wx-self._repeat_origin[0],player_wz-self._repeat_origin[1])<2.0:return None
                    self._repeat_origin=None
            self._navigation.observe(state,self._navigation_profile(),area_id,player_wx,player_wz,observation_mono,time.perf_counter(),navigation_context)
            idx = state.active_idx
            if state.at_manual_warp:
                # A warp anchor is a mandatory barrier even in free/relaxed mode.
                # Only a genuine accepted caller observation after activation can satisfy proximity.
                self._reset_approach()
                self._reset_lane()
                now=time.perf_counter()
                if type(observation_mono) not in (int, float) or not math.isfinite(observation_mono):
                    self._warp_diagnostic("missing_observation",now)
                    return None
                age=now-observation_mono
                if (self._warp_active_since is None or observation_mono <= self._warp_active_since
                        or (self._warp_last_observation is not None and observation_mono <= self._warp_last_observation)
                        or not 0.0 <= age <= WARP_OBSERVATION_MAX_AGE_S):
                    self._warp_diagnostic("stale_observation",now,age=age)
                    return None
                self._warp_last_observation = observation_mono
                radius=self._warp_radius(state,wp)
                distance=math.hypot(player_wx-wp.world_x,player_wz-wp.world_z)
                if distance>radius:
                    self._warp_diagnostic("outside",now,age=age,distance=distance,radius=radius)
                    return None
                self._warp_diagnostic("arrived",now,age=age,distance=distance,radius=radius)
                # Continue through ordinary exactly-one-event path, still direct proximity.
                arrive_radius_m=radius
            elif mode == "free" and not (state.repeat_enabled and state.active_idx==0):
                idx = follow.free_checkpoint(state, player_wx, player_wz, arrive_radius_m)
                self._reset_approach()
                self._reset_lane()
                if idx is None:
                    return None
                wp = state.waypoints[idx]
            dx, dz = player_wx - wp.world_x, player_wz - wp.world_z
            distance = math.hypot(dx, dz)
            reached = distance <= arrive_radius_m or (
                distance <= 48.0 and wp.poi_id is not None and done_poi_ids is not None and wp.poi_id in done_poi_ids
            )
            if (not reached and self._last_player is not None and state.connected(idx)
                    and self._min_seen_dist_m <= 18.0 and distance > self._min_seen_dist_m + 3.5):
                nxt = state.waypoints[idx + 1]
                sx, sz = nxt.world_x - wp.world_x, nxt.world_z - wp.world_z
                last_x, last_z = self._last_player
                along = dx * sx + dz * sz
                previous_distance = math.hypot(last_x - wp.world_x, last_z - wp.world_z)
                next_distance = math.hypot(player_wx - nxt.world_x, player_wz - nxt.world_z)
                previous_next_distance = math.hypot(last_x - nxt.world_x, last_z - nxt.world_z)
                reached = (
                    0 < along <= sx * sx + sz * sz
                    and (player_wx - last_x) * sx + (player_wz - last_z) * sz > 0
                    and distance > previous_distance and next_distance < previous_next_distance
                )
            if not reached:
                if state.waiting_for_transfer(player_wx, player_wz):
                    self._reset_approach()
                    self._reset_lane()
                    return None
                self._observe_lane(state, (player_wx, player_wz), lane_observation)
                self._min_seen_dist_m = min(distance, self._min_seen_dist_m)
                self._last_player = player_wx, player_wz
                return None
            lap_done=state.repeat_enabled and idx+1==len(state.waypoints)
            if lap_done:
                # One atomic cursor reset, no intermediate archive or permanent
                # collection mutation. Next lap requires a fresh moving fix.
                new=self._publish(state.waypoints,0,lap=state.lap+1)
                self._repeat_last_observation=time.perf_counter()
                self._resume_after_mono=self._repeat_last_observation
                self._resume_last_observation=None
                self._repeat_origin=(player_wx,player_wz)
                self._reset_approach();self._reset_lane()
            else:
                new = self._publish(state.waypoints, idx + 1)
            if not lap_done and new.target is not None and not new.at_transfer:
                self._observe_lane(new, (player_wx, player_wz), lane_observation)
                # Closely spaced checkpoints can share an approach sample. Emit just one event per fix.
                self._min_seen_dist_m = math.hypot(player_wx - new.target.world_x, player_wz - new.target.world_z)
                self._last_player = player_wx, player_wz
            event_point = asdict(wp)
            if wp.warp_anchor_id is None:
                event_point.pop("warp_anchor_id")
            if not is_enabled("route_segments"):
                event_point.pop("segment_id")
            queue_receipt = {}
            if new.completed and not lap_done:
                token = getattr(self, "_manual_queue_token", None)
                self._manual_queue_token = None
                if (token is not None and token[1] == getattr(self._db, "active_profile_id", None)
                        and token[2] == getattr(self._db, "profile_revision", None)):
                    queue_receipt = {"manual_queue_token": token[0], "manual_queue_profile": token[1],
                                     "route_id": new.route_id, "area_id": new.area_id}
            return {
                "event": "route_lap_completed" if lap_done else "route_completed" if new.completed else "waypoint_reached",
                **queue_receipt,
                "reached_index": idx,
                "next_index": None if new.completed else new.active_idx,
                **({"lap":new.lap} if new.repeat_enabled else {}),
                "total_waypoints": len(new.waypoints),
                "next_label": ((new.target.label or "첫 지점") if lap_done else f"传送至下段起点 #{idx + 2}" if new.at_transfer else
                               (new.target.label or f"检查点 {idx + 2}") if new.target is not None else ""),
                "next_dist_m": (
                    math.hypot(player_wx - new.target.world_x, player_wz - new.target.world_z)
                    if new.target is not None and not new.at_transfer
                    else None
                ),
                "waypoint": event_point,
                "gps_version": new.gps_version,
            }

    def compute_minimap_overlay(
        self, area_id: int, player_wx: float, player_wz: float, vw: int, vh: int, *,
        mm_px_per_native: float | None = None,
        minimap_center: tuple[float, float] | None = None,
        minimap_scale: float | None = None,
        player_heading_deg: float = 0.0,
    ) -> dict | None:
        """Raw target is center-relative. All drawable points and dashes use viewport coordinates.

        Completed and stopped guides have no passive route geometry.
        """
        if vw <= 0 or vh <= 0 or not all(math.isfinite(v) for v in (vw, vh, player_wx, player_wz)):
            return None
        with self._lock:
            state = self._state
            if not state.guidance_active or state.active_area_id != area_id:
                self._reset_lane()
                return None
            enabled = self._sync_lane_settings()
            free = follow.follow_mode(self._db) == "free"
            ghost_enabled = hasattr(self._db, "minimap_lane_enabled") or hasattr(self._db, "minimap_lane_context")
            wp = state.target
            if wp is None and not ghost_enabled and not free:
                return None
            transferring = state.waiting_for_transfer(player_wx, player_wz)
            if transferring:
                enabled = False
            lane = self._current_lane(state, (player_wx, player_wz), player_heading_deg) if enabled and wp is not None else None
            marker = self._present_lane_marker()
        proj = self._db.areas[area_id].projection
        height_scale = float(minimap_scale) if (minimap_scale is not None and minimap_scale > 0) else (vh / 1080.0)
        scale = (height_scale / (0.58 * proj.scale)) if mm_px_per_native is None else mm_px_per_native
        if not math.isfinite(scale) or scale <= 0:
            raise ValueError("mm_px_per_native must be finite and positive")
        if minimap_center is not None and minimap_center[0] > 0 and minimap_center[1] > 0:
            cx, cy = float(minimap_center[0]), float(minimap_center[1])
        else:
            cx, cy = 145.5 * vw / 1920.0, 123.5 * height_scale
        radius = 85.0 * height_scale
        px, py = proj.world_to_pixel(player_wx, player_wz)
        ghosts, upcoming = [], []
        exit_xy = exit_rim = None
        if ghost_enabled:
            for i, point in enumerate(state.waypoints[:state.active_idx]):
                dx, dy = (point.native_px - px) * scale, (point.native_py - py) * scale
                if math.hypot(dx, dy) <= radius:
                    ghosts.append((i + 1, cx + dx, cy + dy))
        if enabled:
            for i, point in enumerate(state.waypoints[state.active_idx + 1:state.active_idx + 3], state.active_idx + 1):
                if not state.connected(i - 1):
                    break
                dx, dy = (point.native_px - px) * scale, (point.native_py - py) * scale
                if math.hypot(dx, dy) <= radius:
                    upcoming.append((i + 1, cx + dx, cy + dy))
            if marker is not None and marker[0] == area_id:
                mx, my = proj.world_to_pixel(*marker[1:])
                dx, dy = (mx - px) * scale, (my - py) * scale
                gap_px = math.hypot(dx, dy)
                if gap_px <= radius:
                    exit_xy = (cx + dx, cy + dy)
                elif math.dist((player_wx, player_wz), marker[1:]) <= 220.0:
                    exit_rim = (cx + dx * radius / gap_px, cy + dy * radius / gap_px)
        if state.at_manual_warp:
            prev = state.waypoints[state.active_idx - 1]
            ax, ay = (prev.native_px - px) * scale, (prev.native_py - py) * scale
            bx, by = (wp.native_px - px) * scale, (wp.native_py - py) * scale
            warp_segment = (cx + ax, cy + ay, cx + bx, cy + by) if (
                math.hypot(ax, ay) <= radius and math.hypot(bx, by) <= radius) else None
            return {"cx": cx, "cy": cy, "r_clip": radius, "at_manual_warp": True,
                    "transferring": True, "warp_anchor_id": wp.warp_anchor_id,
                    "warp_name": wp.label, "warp_segment": warp_segment,
                    "has_target": False, "active_index": state.active_idx + 1,
                    "total_count": len(state.waypoints), "next_segment": None,
                    "lane_dashes": [], "minimap_ghost": [], "minimap_upcoming": [],
                    "lane_exit_marker": None, "lane_exit_rim": None}
        reference = (follow.reference_segments(state.waypoints, px, py, scale, cx, cy, radius - 3 * height_scale,
                                               _clip_segment) if free else [])
        if wp is None and not ghosts and not reference:
            return None
        tx, ty = ((wp.native_px - px) * scale, (wp.native_py - py) * scale) if wp is not None else (0.0, 0.0)
        length = math.hypot(tx, ty)
        ux, uy = (tx / length, ty / length) if length else (0.0, 0.0)
        segment = None
        if not free and state.connected(state.active_idx) and not transferring:
            nxt = state.waypoints[state.active_idx + 1]
            clipped = _clip_segment(tx, ty, (nxt.native_px - px) * scale, (nxt.native_py - py) * scale, radius)
            if clipped is not None:
                ax, ay, bx, by = clipped
                segment = cx + ax, cy + ay, cx + bx, cy + by
        return {
            **({"segment_id": wp.segment_id, "transferring": transferring}
               if state.segmented and wp is not None else {}),
            "cx": cx, "cy": cy, "r_clip": radius, "tx_raw": tx, "ty_raw": ty,
            "tx_clip": cx + ux * min(length, radius), "ty_clip": cy + uy * min(length, radius),
            "in_disc": wp is not None and length <= radius, "dir_x": ux, "dir_y": uy,
            "dist_m": math.hypot(wp.world_x - player_wx, wp.world_z - player_wz) if wp is not None else 0.0,
            "active_index": state.active_idx + 1 if wp is not None else None, "total_count": len(state.waypoints),
            "label": wp.label if wp is not None else "", "next_segment": segment, "has_target": wp is not None,
            **({"free_segments": reference} if free else {}),
            "lane_half_width_px": _LANE_HALF_M * proj.scale * scale,
            "lane_dashes": lane.dashes(px, py, scale, cx, cy, radius, height_scale) if lane else [],
            "minimap_ghost": ghosts, "minimap_upcoming": upcoming,
            "lane_exit_marker": exit_xy, "lane_exit_rim": exit_rim,
        }
