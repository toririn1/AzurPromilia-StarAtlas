"""Local, explicit route sequencing. No game actions or background work."""
from dataclasses import asdict, dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

MAX_ITEMS = 8
MAX_BYTES = 16384


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def _invalid_constant(value):
    raise ValueError("invalid number")


@dataclass(frozen=True)
class RouteRef:
    route_id: str
    area: int
    digest: str

    def __post_init__(self):
        if (not isinstance(self.route_id, str) or not 0 < len(self.route_id) <= 128
                or not self.route_id.isprintable() or type(self.area) is not int or self.area <= 0
                or not isinstance(self.digest, str) or not re.fullmatch(r"[0-9a-f]{64}", self.digest)):
            raise ValueError("경로 식별 정보가 올바르지 않습니다.")


def reference(route):
    """Exclude mutable cursor/pause; include all waypoint identity and geometry."""
    payload = [route.route_id, route.name, route.area_id, route.route_reversed,
               route.preset_origin, [asdict(p) for p in route.waypoints]]
    raw = json.dumps(payload, ensure_ascii=False, sort_keys=True, allow_nan=False,
                     separators=(",", ":")).encode("utf-8")
    return RouteRef(route.route_id, route.area_id, hashlib.sha256(raw).hexdigest())


def resolve(snapshot, ref):
    routes = list(snapshot.saved_routes)
    if snapshot.waypoints:
        routes.append(snapshot.as_saved())
    matches = [r for r in routes if r.route_id == ref.route_id]
    if len(matches) != 1 or reference(matches[0]) != ref:
        raise ValueError("경로가 없거나 변경되었습니다. 목록에서 다시 선택하세요.")
    return matches[0]


@dataclass(frozen=True)
class QueueState:
    items: tuple[RouteRef, ...] = ()
    index: int = 0
    phase: str = "idle"

    def __post_init__(self):
        if (type(self.items) is not tuple or len(self.items) > MAX_ITEMS
                or any(type(r) is not RouteRef for r in self.items)
                or len({r.route_id for r in self.items}) != len(self.items)
                or type(self.index) is not int or not 0 <= self.index <= len(self.items)
                or self.phase not in ("idle", "ready", "running", "rearm", "done")
                or (self.phase == "idle" and self.index != 0)
                or (self.phase in ("ready", "running", "rearm") and self.index >= len(self.items))
                or (self.phase == "done" and (not self.items or self.index != len(self.items)))):
            raise ValueError("경로 대기열 상태가 올바르지 않습니다.")

    def edit(self, items):
        if self.phase not in ("idle", "ready", "rearm"):
            raise ValueError("진행 중인 대기열을 먼저 종료하세요.")
        items = tuple(items)
        if items[:self.index] != self.items[:self.index]:
            raise ValueError("완료된 항목은 변경할 수 없습니다.")
        phase = "idle" if self.index == 0 else "ready" if self.index < len(items) else "done"
        return QueueState(items, self.index, phase)

    def starting(self):
        if self.phase not in ("idle", "ready", "rearm") or self.index >= len(self.items):
            raise ValueError("시작할 경로가 없습니다.")
        return replace(self, phase="running")

    def completed(self):
        if self.phase != "running":
            raise ValueError("진행 중인 대기열이 아닙니다.")
        index = self.index + 1
        return QueueState(self.items, index, "done" if index == len(self.items) else "ready")

    def reset(self):
        return QueueState(self.items)


class QueueStore:
    def __init__(self, path):
        self.path = Path(path)

    def load(self):
        try:
            with self.path.open("rb") as f:
                raw = f.read(MAX_BYTES + 1)
        except FileNotFoundError:
            return QueueState()
        if len(raw) > MAX_BYTES:
            raise ValueError("대기열 파일이 너무 큽니다. 원본을 보존했습니다.")
        try:
            data = json.loads(raw, object_pairs_hook=_unique, parse_constant=_invalid_constant)
            if (type(data) is not dict or set(data) != {"version", "items", "index", "phase"}
                    or type(data["version"]) is not int or data["version"] != 1):
                raise ValueError("schema")
            if type(data["items"]) is not list or len(data["items"]) > MAX_ITEMS:
                raise ValueError("items")
            items = tuple(RouteRef(**r) for r in data["items"])
            # A previous process cannot prove a completion event in this session.
            phase = "rearm" if data["phase"] == "running" else data["phase"]
            return QueueState(items, data["index"], phase)
        except (ValueError, TypeError, KeyError, UnicodeError, RecursionError) as error:
            raise ValueError("대기열 파일이 손상되었습니다. 원본을 보존했습니다.") from error

    def save(self, state):
        raw = json.dumps({"version": 1, "items": [asdict(r) for r in state.items],
                          "index": state.index, "phase": state.phase},
                         ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
        if len(raw) > MAX_BYTES:
            raise ValueError("대기열 파일이 너무 큽니다.")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                tmp = Path(f.name)
                f.write(raw)
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)


def store_for(db):
    profile = db.active_profile_id
    identity = db.install_id
    if (not isinstance(identity,str) or not re.fullmatch(r"[0-9a-f]{32}",identity)
            or not isinstance(profile,str) or not re.fullmatch(r"default|[0-9a-f]{32}",profile)):
        raise ValueError("프로필 식별 정보가 올바르지 않습니다.")
    return QueueStore(Path(db.state_file).with_name(f"manual_route_queue-{identity}-{profile}.json"))


def start_guidance(gps, db, ref, *, version, profile, revision, area, token):
    """Explicit user action only. Validate and arm under the navigator lock."""
    if not isinstance(token, str) or not re.fullmatch(r"[0-9a-f]{32}", token):
        raise ValueError("대기열 세션이 올바르지 않습니다.")
    with db.profile_access(), gps._lock:
        state = gps.get_snapshot()
        if (db.active_profile_id != profile or db.profile_revision != revision
                or state.gps_version != version or area != ref.area):
            raise ValueError("프로필·경로·지역이 변경되었거나 현재 위치가 확인되지 않았습니다.")
        route = resolve(state, ref)
        if route.completed:
            raise ValueError("이미 완료한 경로입니다. 다른 미완료 경로를 선택하세요.")
        if state.active and state.route_id != ref.route_id:
            raise ValueError("현재 안내를 먼저 종료해 주세요. 진행 기록은 보관됩니다.")
        if state.route_id == ref.route_id and state.waypoints:
            if state.paused:
                gps.set_paused(False, gps_version=state.gps_version, route_id=state.route_id)
        elif state.waypoints:
            if not state.completed or not gps.switch_route(ref.route_id):
                raise ValueError("현재 안내를 먼저 종료해 주세요.")
        else:
            gps.resume_saved_guidance(ref.route_id, gps_version=state.gps_version)
        current = gps.get_snapshot()
        if current.route_id != ref.route_id or reference(current.as_saved()) != ref or not current.active:
            raise ValueError("경로가 변경되었습니다. 대기열을 다시 확인하세요.")
        if current.paused:
            gps.set_paused(False, gps_version=current.gps_version, route_id=current.route_id)
        # An in-flight observation from before the explicit start is not a receipt.
        gps._resume_after_mono = time.perf_counter()
        gps._resume_last_observation = None
        gps._reset_approach()
        gps._reset_lane()
        gps._manual_queue_token = (token, profile, revision)


def accepts_completion(state, event, token, profile, snapshot):
    """Only a matching navigator completion receipt can advance the queue."""
    if (state.phase != "running" or not token or not isinstance(event, dict)
            or event.get("event") != "route_completed" or event.get("manual_queue_token") != token
            or event.get("manual_queue_profile") != profile or not snapshot.completed
            or event.get("gps_version") != snapshot.gps_version):
        return False
    ref = state.items[state.index]
    try:
        return (event.get("route_id") == ref.route_id == snapshot.route_id
                and event.get("area_id") == ref.area == snapshot.area_id
                and reference(snapshot.as_saved()) == ref)
    except (ValueError, TypeError):
        return False
