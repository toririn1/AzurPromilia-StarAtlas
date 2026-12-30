"""Local notification display preference and bounded transient event selection."""
from __future__ import annotations

import math
import os
from pathlib import Path
import tempfile

MODES = ("brief", "detail", "off")
DEFAULT_MODE = "brief"
_COMPLETION = {"auto_done", "estimated_done", "existing_done"}
_HIGH_VALUE = {"auto_done", "estimated_done", "undo"}
_DISCOVERY = "verified_undone"


def display_mode(db):
    mode = getattr(db, "toast_display_mode", DEFAULT_MODE)
    return mode if mode in MODES else DEFAULT_MODE


def load_mode(path):
    try:
        with Path(path).open("rb") as stream:
            value = stream.read(17)
        mode = value.decode("ascii").strip()
        if len(value) <= 16 and mode in MODES:
            return mode
    except (OSError, UnicodeError):
        pass
    return DEFAULT_MODE


def save_mode(path, mode):
    if mode not in MODES:
        raise ValueError("알림 표시 방식을 선택하세요.")
    path = Path(path)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile("wb", dir=path.parent, prefix="toast-mode.", delete=False) as stream:
            tmp = Path(stream.name)
            stream.write(mode.encode("ascii"))
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


def event_age(event, mono_now, wall_now):
    """Original event lifetime, monotonic for new events; no replay on wall-clock changes."""
    made = event.get("created_mono")
    return mono_now-made if type(made) in (int,float) and math.isfinite(made) else wall_now-float(event.get("ts",wall_now))


def next_manual_warp_toast(event, snapshot):
    """Only actual reached event leading to the exact next manual warp."""
    if (event.get("event")!="waypoint_reached" or snapshot is None
            or event.get("gps_version")!=getattr(snapshot,"gps_version",None)
            or event.get("next_index")!=getattr(snapshot,"active_idx",None)
            or not getattr(snapshot,"at_manual_warp",False)):
        return None
    reached=event.get("reached_index")
    total=event.get("total_waypoints")
    target=getattr(snapshot,"target",None)
    warp_id=getattr(target,"warp_anchor_id",None)
    name=getattr(snapshot,"manual_warp_name","")
    if type(reached) is not int or type(total) is not int or not 0<=reached<total-1 or not isinstance(warp_id,str) or not warp_id or not isinstance(name,str) or not name.strip():
        return None
    return f"{reached+1}번 도착 · {reached+1}/{total}",f"다음: 순간이동 · {name.strip()[:120]}",warp_id

def offer_event(events, new, mode, *, mono_now, wall_now, ttl, hide_discoveries=False):
    """One ordinary presentation slot, not a backlog. Actual records are separate."""
    if mode=="off":
        return []
    old=next((e for e in reversed(events) if 0<=event_age(e,mono_now,wall_now)<ttl),None)
    kind=new.get("kind","info")
    explicit_step=kind=="gps_step" and new.get("explicit_action") is True
    old_route=old is not None and (old.get("kind") in ("gps_warp_next","gps_done") or
        (old.get("kind")=="gps_step" and old.get("explicit_action") is True))
    if old_route and kind in ("existing_done",_DISCOVERY):
        # A current route transition or completion is more useful than unrelated
        # nearby discovery/past checks. Explicit new progress, manual checks and
        # undo may replace it. Original lifetime is never restarted.
        return [old]
    if kind==_DISCOVERY and hide_discoveries:
        return [old] if old is not None else []
    # Current manual/estimated/undo confirmation beats distant existing marks.
    # Suppressed events are discarded, never shown later.
    if old is not None and old.get("kind") in _HIGH_VALUE and (kind in ("existing_done",_DISCOVERY) or (kind=="gps_step" and not explicit_step)):
        return [old]
    return [new]


def select_events(events, mode, *, hide_discoveries=False):
    """Prioritize meaningful recent events; hold only one low-priority discovery.

    Existing expiry timestamps drive every card. Never change progress, create
    additional timers, or restart a card's life on the arrival of a duplicate.
    """
    if mode == "off":
        return ()
    main = []
    discovery = None
    seen = set()
    for event in reversed(events[-24:]):
        kind = event.get("kind", "info")
        if kind == _DISCOVERY:
            # Keep the earliest still-live discovery stable across a burst.
            if not hide_discoveries:
                discovery = event
            continue
        sig = (kind, event.get("title", ""), event.get("detail", ""))
        if sig not in seen:
            seen.add(sig)
            main.append(event)
    if mode == "brief":
        actual = next((e for e in main if e.get("kind") in _HIGH_VALUE),None)
        if actual is not None:return (actual,)
        route = next((e for e in main if e.get("kind") in ("gps_warp_next","gps_done","gps_step")),None)
        if route is not None and (route.get("kind")!="gps_step" or any(e.get("kind")=="gps_done" for e in main)):
            return (route,)
        important = next((e for e in main if e.get("kind") in _COMPLETION | {"undo"}), None)
        return (important or main[0],) if main else (discovery,) if discovery is not None else ()
    chosen = main[:2]
    if len(chosen) < 2 and discovery is not None:
        chosen.append(discovery)
    return tuple(reversed(chosen))


def card_lines(event, mode, undo_key=""):
    kind = event.get("kind", "info")
    prefix = ("✓ " if kind in {"auto_done", "gps_done", "existing_done"} else "? " if kind == "estimated_done"
              else "◇ " if kind == _DISCOVERY else "↺ " if kind == "undo"
              else "➤ " if kind == "gps_step" else "· ")
    title = str(event.get("title", ""))[:150]
    detail = str(event.get("detail", ""))[:180]
    if kind == _DISCOVERY:
        title = title.replace("미니맵 미완료 감지:", "근처 후보:")
    if kind=="gps_warp_next":
        return ("✓ "+title,detail) if detail else ("✓ "+title,)
    if mode == "brief":
        title = title.replace("미니맵 완료 표시:", "완료 표시:")
        return (prefix + title,)
    if kind in _COMPLETION and undo_key and undo_key not in detail:
        detail = f"{detail} · 취소: {undo_key}" if detail else f"취소: {undo_key}"
    # Detail retains the event's own reason/caveat, but bounded to one line.
    return (prefix + title, detail) if detail else (prefix + title,)


def alert_metrics(w, h, scale, size=100):
    """Shared compact cards; bounded geometry, no actual screen reads."""
    scale = max(.85, min(1.55, float(scale))) * size/100
    width = max(140, min(round(420 * scale), round(w * .60)))
    font = max(10 if size != 100 else 13, min(30 if size != 100 else 22, round(15 * scale)))
    pad = max(8, round(10 * scale))
    gap = max(6, round(8 * scale))
    icon = max(18, min(32, round(22 * scale)))
    brief_h = max(32, round(36 * scale))
    detail_h = max(40, round(44 * scale))
    candidate_y = round(h * .29)
    toast_y = candidate_y + detail_h + gap
    return width, font, pad, gap, icon, brief_h, detail_h, candidate_y, toast_y


def northup_wedge(octant):
    """Triangle in north-up unit-circle coordinates; 0 points to the top."""
    if type(octant) is not int or not 0 <= octant < 8:
        return ()
    a = math.radians(octant*45)
    dx,dy = math.sin(a),-math.cos(a)
    px,py = -dy,dx
    return ((dx*.88,dy*.88),(-dx*.47+px*.38,-dy*.47+py*.38),
            (-dx*.47-px*.38,-dy*.47-py*.38))
