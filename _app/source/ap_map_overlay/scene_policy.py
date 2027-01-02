"""Shared positive scene policy. Never infer menu from loss of tracking."""
from math import isfinite
from time import perf_counter

SCENE_MAX_AGE=.65
MENU_SCENES=frozenset(("settings","housing_hq","housing_shop"))
def menu_evidence(snap):
    # A last captured menu must not become a drawable frame merely by aging.
    return (getattr(snap,"window_found",False) and getattr(snap,"window_hwnd",0)
            and getattr(snap,"scene_evidence",None) in MENU_SCENES)

def confirmed_scene(snap, now=None):
    now=perf_counter() if now is None else now
    captured=getattr(snap,"capture_mono",0.)
    if not getattr(snap,"window_found",False) or not getattr(snap,"window_hwnd",0):
        return "unknown"
    if type(captured) not in (int,float) or not isfinite(captured) or not 0<captured or not 0<=now-captured<=SCENE_MAX_AGE:
        return "unknown"
    if menu_evidence(snap):return snap.scene_evidence
    mode=getattr(snap,"mode",None)
    if mode=="big_map" and getattr(snap,"big_map_view",None) is not None and not getattr(snap,"big_map_hold_frame",False):
        return "map"
    score=getattr(snap,"minimap_confidence",0)
    if mode=="overworld" and getattr(snap,"player_known",False) and type(score) in (int,float) and isfinite(score) and score>0:
        return "play"
    return "unknown"

class SceneVisibility:
    """Suppress independent F9/navigation after positive non-play evidence.
    Bounded hold on unknown transition, immediate release on positive play.
    Same stale menu frame cannot resurrect previous overlays.
    """
    def __init__(self):
        self.map_until=0.
        self.hwnd=0
        self.native_map_until=0.
    def sample(self,snap,now=None,*,fresh_menu_only=False):
        now=perf_counter() if now is None else now
        hwnd=getattr(snap,"window_hwnd",0) if getattr(snap,"window_found",False) else 0
        if hwnd!=self.hwnd:self.hwnd=hwnd;self.map_until=0.;self.native_map_until=0.
        scene=confirmed_scene(snap,now)
        # F9 expires stale menu evidence; native M retains its existing policy.
        menu=(scene in MENU_SCENES) if fresh_menu_only else menu_evidence(snap)
        if scene=="map":self.native_map_until=getattr(snap,"capture_mono",now)+1.
        elif scene=="play" or menu:self.native_map_until=0.
        if scene=="map" or scene in MENU_SCENES:
            self.map_until=getattr(snap,"capture_mono",now)+1.0
        elif scene=="play":
            self.map_until=0.
        return bool(scene=="map" or menu or (hwnd!=0 and now<self.map_until))
