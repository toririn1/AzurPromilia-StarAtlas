"""Explicit completion of the ring PID that actually reached a display surface.

A displayed map estimate is not acquisition evidence. Only the existing
manual completion command can commit this token; no detector calls it.
"""
from dataclasses import dataclass
from math import hypot,isfinite
from time import perf_counter
from .collectible_compass import RingTarget,_group,_visible_group,_map_groups,_enabled
from .profiles import daily_reset_key
from .overlay_visibility import display_hidden, read_display

MAX_DISTANCE=30.
AMBIGUITY=2.
MAX_DRIFT=3.
CATEGORIES=frozenset(("chest","daily_chest","egg","wumi","astraxiom","kibo_puzzle",
    "challenge","exploration_challenge","puzzle_thunder","playable","viewpoint","reading","fine_book","letter"))

@dataclass(frozen=True,slots=True)
class DisplayedTarget:
    pid:str
    point:object
    context:tuple
    frame:int
    player:tuple
    map_only:bool

def _finite(*xs):
    return all(type(x) in (float,int) and isfinite(x) for x in xs)

def _pose(db,snap,now):
    return bool(snap is not None and db.overlay_enabled and not display_hidden(db) and snap.mode=="overworld"
        and snap.window_found and snap.window_hwnd and snap.player_known
        and snap.capture_method not in ("","none","unknown",None)
        and _finite(now,snap.capture_mono,snap.minimap_confidence,snap.player_wx,snap.player_wz,
                    snap.player_npx,snap.player_npy,snap.camera_heading_deg)
        and type(snap.frame_id) is int and snap.frame_id>0
        and 0<=now-snap.capture_mono<=.5 and snap.minimap_confidence>=.54)

def _context(db,snap):
    return (db.capture_binding(),db.state_version,snap.window_hwnd,snap.active_area_id,
            snap.capture_method,snap.viewport_screen_rect,db.daily_chest_reset_key,
            db.collectible_compass_options,read_display(db).epoch)

def _allowed(db,p,marker):
    opt=db.collectible_compass_options
    if (not opt.enabled or not db.star_compass_enabled or not _visible_group(db,p)
            or p.category not in CATEGORIES or db.is_done(p.id)):return False
    group=_group(p.category)
    return group in _map_groups(opt) if marker.map_only else group in opt.groups and _enabled(db,group) and p.id in db.verified_undone

def display_token(db,snap,marker,now=None):
    """Called only for a successfully drawn ring, never by a search for nearest."""
    if not isinstance(marker,RingTarget) or marker.recent or not _pose(db,snap,perf_counter() if now is None else now):return None
    with db.profile_access():
        p=db.poi_by_id.get(marker.pid)
        if p is None or p.area_id!=snap.active_area_id or not _allowed(db,p,marker):return None
        return DisplayedTarget(p.id,p,_context(db,snap),snap.frame_id,(snap.player_wx,snap.player_wz),marker.map_only)

def commit_displayed(db,engine,*,clock=perf_counter):
    """One deliberate hotkey. Reject ambiguity instead of choosing another PID."""
    token=getattr(engine,"displayed_acquisition",None)
    if not isinstance(token,DisplayedTarget):return None,"표시 중인 수집 지점이 없습니다."
    snap=engine.get_snapshot()
    now=clock()
    if not _pose(db,snap,now):return None,"현재 위치가 불확실합니다."
    capture=getattr(engine,"capture",None)
    if capture is None or capture.last_hwnd!=snap.window_hwnd or not capture.binding_current():
        return None,"게임 창 연결이 변경되었습니다."
    with db.profile_access():
        # Never take the engine/GPS lock while holding the profile lock.
        if (getattr(engine,"displayed_acquisition",None) is not token
                or token.context!=_context(db,snap) or snap.frame_id<token.frame
                or hypot(snap.player_wx-token.player[0],snap.player_wz-token.player[1])>MAX_DRIFT):
            return None,"표시된 지점 또는 위치가 변경되었습니다."
        p=db.poi_by_id.get(token.pid)
        if p is not token.point or p.area_id!=snap.active_area_id or not _allowed(db,p,token):
            return None,"표시된 지점이 더 이상 완료 대상이 아닙니다."
        if p.category=="daily_chest" and db.daily_chest_reset_key!=daily_reset_key():
            return None,"일일 초기화 확인 후 다시 시도하세요."
        d=hypot(p.world_x-snap.player_wx,p.world_z-snap.player_wz)
        if not isfinite(d) or d>MAX_DISTANCE:return None,"표시 지점의 실제 거리가 30m를 넘습니다."
        # Hidden/done candidates still compete; visibility is not identity.
        for other in db.pois_by_area.get(p.area_id,()):
            if other.id==p.id or other.category not in CATEGORIES:continue
            od=hypot(other.world_x-snap.player_wx,other.world_z-snap.player_wz)
            if isfinite(od) and od<=d+AMBIGUITY:
                return None,"가까운 후보가 겹칩니다. 주변 지점 목록에서 직접 확인하세요."
        if getattr(engine,"displayed_acquisition",None) is not token:return None,"표시된 지점이 변경되었습니다."
        rec=db.mark_done(p.id,source="manual_hotkey",distance_m=d)
        return rec,"" if rec is not None else "이미 완료 상태가 변경되었습니다."
