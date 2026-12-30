"""Display-only classification of already published vision snapshots.
No new polling, capture, state changes, or conclusions from wall clock/frame time.
"""
from math import isfinite


STATUS_LABELS = {
    "paused": "오버레이 일시정지",
    "target_missing": "대상 창 대기 중",
    "map_hold": "큰 지도 마지막 위치",
    "map": "큰 지도 인식됨",
    "map_mismatch": "안내 지역과 지도 불일치",
    "coast": "추정 위치 · 실제 위치 미확인",
    "fix": "위치 인식됨",
    "route_mismatch": "안내 지역 불일치",
    "lost": "위치 미확인 · 인식 중",
}


def classify_tracking(snapshot, *, enabled: bool, route_active=False, route_area=None):
    """Positive overworld confidence identifies accepted fixes in this branch.

    Capture timestamp is not the timestamp of a genuine pose, so no age is
    invented. A previous positive snapshot can be retained by the caller;
    temporal freshness is explicitly outside the observable contract here.
    """
    if not enabled:
        return "paused"
    if snapshot is None or not snapshot.window_found:
        return "target_missing"
    mismatch = bool(route_active and route_area is not None and route_area != snapshot.active_area_id)
    if snapshot.mode == "big_map" and snapshot.big_map_view is not None:
        if getattr(snapshot, "big_map_hold_frame", False):
            return "map_hold"
        return "map_mismatch" if mismatch else "map"
    if snapshot.mode == "overworld" and snapshot.player_known:
        score = snapshot.minimap_confidence
        if type(score) in (int, float) and isfinite(score) and score > 0:
            return "route_mismatch" if mismatch else "fix"
        return "coast"
    return "lost"


def route_tracking_note(status):
    return {
        "paused": "일시정지 · 경로 유지",
        "target_missing": "게임 창 대기 · 경로 유지",
        "map_hold": "큰 지도 마지막 위치 · 경로 유지",
        "map": "큰 지도 인식됨 · 플레이어 위치 미확인",
        "map_mismatch": "안내 지역과 지도 불일치 · 경로 유지",
        "coast": "추정 위치 · 경로 유지",
        "route_mismatch": "안내 지역 불일치 · 경로 유지",
        "lost": "위치 미확인 · 경로 유지",
        "fix": "위치 인식됨",
    }[status]
