"""Local, user-reviewed *estimates*. Never a collection or navigation record."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import json
import math
from numbers import Real
import os
from pathlib import Path
import re
import tempfile
import time
import uuid

MAX_RECORDS = 100
MAX_BYTES = 64 * 1024
MERGE_SECONDS = 120
MERGE_METERS = 20
STATUSES = ("unknown", "true", "false")


def profile_key(db):
    identity, profile = db.install_id, db.active_profile_id
    if (not isinstance(identity, str) or not re.fullmatch(r"[0-9a-f]{32}", identity)
            or not isinstance(profile, str) or not re.fullmatch(r"default|[0-9a-f]{32}", profile)):
        raise ValueError("프로필 식별 정보가 올바르지 않습니다.")
    return identity, profile


def store_path(db, key):
    if key != profile_key(db):
        raise ValueError("프로필이 변경되었습니다.")
    return Path(db.state_file).with_name(f"rare_estimates-{key[0]}-{key[1]}.json")


@dataclass(frozen=True)
class Estimate:
    id: str
    area: int
    x: float
    y: float
    timestamp: float
    status: str = "unknown"


def _valid_number(value):
    try:
        return isinstance(value, Real) and not isinstance(value, bool) and math.isfinite(value)
    except OverflowError:
        return False


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def validate(record, areas):
    if (not isinstance(record.id, str) or not re.fullmatch(r"[0-9a-f]{32}", record.id)
            or type(record.area) is not int or record.area not in areas
            or record.status not in STATUSES
            or not all(_valid_number(v) for v in (record.x, record.y, record.timestamp))
            or not 0 < record.timestamp <= 4102444800):
        raise ValueError("이로치 추정 기록이 올바르지 않습니다.")
    projection = areas[record.area].projection
    if not (0 <= record.x < projection.width and 0 <= record.y < projection.height):
        raise ValueError("지도 범위를 벗어난 추정 위치입니다.")
    return record


def current_candidate(snap, *, area_id, fix_mono, now, frame, atlas_fix, wx, wz, areas,
                      hit, distance_multiplier):
    """Require a current registration, not a coast or last-known position."""
    if (snap.mode != "overworld" or not snap.player_known or not snap.window_found
            or snap.active_area_id != area_id or fix_mono != now
            or frame != snap.frame_id or not atlas_fix or area_id not in areas
            or hit is None or len(hit) != 2
            or not all(_valid_number(v) for v in (wx, wz, *hit, snap.mm_1080_px_per_native, distance_multiplier))
            or snap.mm_1080_px_per_native <= 0 or distance_multiplier <= 0
            or math.hypot(hit[0] - 123, hit[1] - 123) > 123):
        return None
    x, y = areas[area_id].projection.world_to_pixel(wx, wz)
    # The minimap is north-up. Match the radar's 246 -> 184 reference
    # conversion and its calibrated native-pixel scale, without camera yaw.
    factor = (184 / 246) / snap.mm_1080_px_per_native * distance_multiplier
    x += (hit[0] - 123) * factor
    y += (hit[1] - 123) * factor
    try:
        return validate(Estimate(uuid.uuid4().hex, area_id, float(x), float(y), time.time()), areas)
    except ValueError:
        return None


def merge(records, candidate, areas):
    """Nearby recent reacquisitions share a marker; preserve the user's verdict."""
    validate(candidate, areas)
    scale = areas[candidate.area].projection.scale
    if not _valid_number(scale) or scale <= 0:
        raise ValueError("지도 축척이 올바르지 않습니다.")
    for old in reversed(records):
        if (old.area == candidate.area and 0 <= candidate.timestamp - old.timestamp <= MERGE_SECONDS
                and math.hypot(old.x - candidate.x, old.y - candidate.y) / scale <= MERGE_METERS):
            return records, False
    if len(records) >= MAX_RECORDS:
        raise ValueError("추정 기록이 100개입니다. 기록을 정리한 뒤 다시 기록할 수 있습니다.")
    return (*records, candidate), True


def load(path, areas):
    try:
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return (), True
    if len(raw) > MAX_BYTES:
        raise ValueError("추정 기록 파일이 너무 큽니다. 원본을 보존했습니다.")
    try:
        data = json.loads(raw, object_pairs_hook=_unique)
        if (type(data) is not dict or set(data) != {"version", "visible", "records"}
                or type(data["version"]) is not int or data["version"] != 1
                or type(data["visible"]) is not bool or type(data["records"]) is not list
                or len(data["records"]) > MAX_RECORDS):
            raise ValueError("schema")
        records = tuple(validate(Estimate(**r), areas) for r in data["records"])
        if len({r.id for r in records}) != len(records):
            raise ValueError("duplicate")
        return records, data["visible"]
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError) as error:
        raise ValueError("추정 기록을 읽을 수 없습니다. 원본을 보존했습니다.") from error


def save(path, records, visible):
    raw = json.dumps({"version": 1, "visible": bool(visible), "records": [asdict(r) for r in records]},
                     ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(raw) > MAX_BYTES:
        raise ValueError("추정 기록 파일이 너무 큽니다.")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(raw)
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
