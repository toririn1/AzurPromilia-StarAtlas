"""Local floating-map presentation preferences and read-only GPS summary."""
from dataclasses import dataclass
from math import hypot, isfinite
from time import perf_counter
from pathlib import Path
import json
import os
import tempfile

from . import app_meta

OPACITIES = (100, 85, 70, 55)
MAP_REFRESH_RATES = (4, 15, 30, 60)
NEAR_SHORTCUTS = ("", "Ctrl+Shift+1", "Ctrl+Shift+2", "Ctrl+Shift+3")

class FloatingHotkeyPoll:
    """Arbitrate one F9 edge on the existing UI clock.
    Windows message time and poll observation intervals share GetTickCount64's
    clock, not delivery time. Reconcile one observed edge with one native
    message even if Qt was busy. Never debounce two independent native presses.
    """
    HISTORY_MS=3000

    def __init__(self, read_key, eligible, request, clock):
        from collections import deque
        self.read_key=read_key;self.eligible=eligible;self.request=request
        self.clock=clock
        self.context=eligible() or None
        self.held=bool(int(read_key(0x78))&0x8000)
        self.last=int(clock())
        self.generation=0
        self.intervals=deque(maxlen=128)
        self.messages=deque(maxlen=128)

    def _prune(self, now):
        while self.intervals and now-self.intervals[0][1]>self.HISTORY_MS:
            self.intervals.popleft()
        # Native messages may arrive out of order.
        while self.messages and now-self.messages[0][0]>self.HISTORY_MS:
            self.messages.popleft()

    def poll(self):
        bits=int(self.read_key(0x78)) & 0xffff
        now=int(self.clock());self._prune(now)
        context=self.eligible() or None
        down=bool(bits&0x8000)
        edge=not self.held and (down or bool(bits&1))
        self.held=down
        valid=context if context==self.context else None
        if context!=self.context:self.generation+=1
        row=[self.last,now,valid,edge,False,self.generation]
        self.intervals.append(row)
        self.last=now;self.context=context
        if not edge:return
        match=next((m for m in self.messages if not m[1] and row[0]<=m[0]<=row[1]),None)
        if match is not None:
            match[1]=True;row[4]=True
        elif valid is not None:
            self.request(source="ui_poll:F9",context=valid,generation=self.generation)

    def native(self, message_time):
        now=int(self.clock());self._prune(now)
        # MSG.time is a 32-bit tick, including on x64. Convert across wrap.
        age=((now&0xffffffff)-(int(message_time)&0xffffffff))&0xffffffff
        if age>self.HISTORY_MS:return
        stamp=now-age
        if any(m[0]==stamp for m in self.messages):return
        message=[stamp,False];self.messages.append(message)
        candidates=[r for r in self.intervals if r[0]<=stamp<=r[1]]
        edge=next((r for r in candidates if r[3] and not r[4]),None)
        if edge is not None:
            edge[4]=message[1]=True
            return
        context=self.eligible() or None
        historical=candidates[-1][2] if candidates else self.context if stamp>=self.last else None
        generation=candidates[-1][5] if candidates else self.generation
        if context is not None and context==historical and generation==self.generation:
            self.request(source="wm_hotkey:F9",context=context,generation=generation)


@dataclass(frozen=True)
class FloatingPreferences:
    compact: bool = True
    opacity: int = 85
    geometry: tuple[int, int, int, int] | None = None
    refresh_rate: int = 4
    icons: bool = False
    compact_geometry: tuple[int,int,int,int] | None = None
    detail_geometry: tuple[int,int,int,int] | None = None
    cluster_icons: bool = False
    nearby_shortcut: str = ""
    route_line: bool = True
    route_guides: bool = False

def preference_file():
    return app_meta.state_dir() / "floating_map.json"

def load_preferences(path=None):
    path = Path(path) if path is not None else preference_file()
    try:
        with path.open("rb") as f:
            raw = f.read(4097)
        if len(raw) > 4096:
            return FloatingPreferences()
        data = json.loads(raw)
        if not isinstance(data, dict):
            return FloatingPreferences()
        compact = data.get("compact", True)
        opacity = data.get("opacity", 85)
        def geometry(key):
            g=data.get(key)
            if (not isinstance(g,list) or len(g)!=4 or any(type(n) is not int or abs(n)>100000 for n in g)
                    or not (200<=g[2]<=10000 and 200<=g[3]<=10000)):return None
            return tuple(g)
        g=geometry("geometry")
        return FloatingPreferences(compact if type(compact) is bool else True,
                                   opacity if type(opacity) is int and opacity in OPACITIES else 85,
                                   tuple(g) if g is not None else None,
                                   data.get("refresh_rate") if type(data.get("refresh_rate")) is int and data["refresh_rate"] in MAP_REFRESH_RATES else 4,
                                   data.get("icons") if type(data.get("icons")) is bool else False,
                                   geometry("compact_geometry"),geometry("detail_geometry"),
                                   data.get("cluster_icons") if type(data.get("cluster_icons")) is bool else False,
                                   data.get("nearby_shortcut") if data.get("nearby_shortcut") in NEAR_SHORTCUTS else "",
                                   data.get("route_line") if type(data.get("route_line")) is bool else True,
                                   data.get("route_guides") if type(data.get("route_guides")) is bool else False)
    except (OSError, ValueError, TypeError, UnicodeError):
        return FloatingPreferences()

def save_preferences(pref, path=None):
    path = Path(path) if path is not None else preference_file()
    tmp = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent,
                                         prefix=".floating-", delete=False) as f:
            tmp = Path(f.name)
            json.dump({"compact": pref.compact, "opacity": pref.opacity,
                       "geometry": pref.geometry, "refresh_rate": pref.refresh_rate, "icons": pref.icons,
                       "compact_geometry":pref.compact_geometry,"detail_geometry":pref.detail_geometry,"cluster_icons":pref.cluster_icons,"nearby_shortcut":pref.nearby_shortcut,"route_line":pref.route_line,"route_guides":pref.route_guides}, f)
        os.replace(tmp, path)
        return True
    except OSError:
        return False
    finally:
        if tmp is not None:
            try: tmp.unlink(missing_ok=True)
            except OSError: pass

def guidance_summary(state, pos, areas):
    """Do not infer walking distance, arrival, height, or collection state."""
    if state is None or not state.waypoints:
        return "안내 없음 · 지도에서 목적지를 선택하세요."
    if state.completed:
        return "경로 안내 완료"
    progress = f"{state.active_idx + 1}/{len(state.waypoints)}"
    if state.paused:
        return f"{progress} · 안내 일시정지"
    if getattr(state, "at_manual_warp", False):
        return f"{progress} · 수동 순간이동 필요"
    target = state.target
    if target is None or pos is None or pos[0] != state.active_area_id:
        return f"{progress} · 현재 위치 확인 필요"
    area = areas.get(pos[0])
    if area is None:
        return f"{progress} · 현재 위치 확인 필요"
    scale = area.projection.scale
    if not isfinite(scale) or scale <= 0:
        return f"{progress} · 거리 확인 불가"
    d = hypot(target.native_px-pos[1], target.native_py-pos[2])/scale
    if not isfinite(d):
        return f"{progress} · 거리 확인 불가"
    return f"다음 지점 {progress} · 직선 약 {d:.0f}m"

from .scene_policy import SCENE_MAX_AGE, confirmed_scene, SceneVisibility

def foreground_domain(widget,engine,overlay_hwnd=0):
    """Native read-only foreground classification, on the existing UI tick."""
    if os.name!="nt":return "unsupported"
    from PyQt6.QtWidgets import QApplication
    if QApplication.platformName()!="windows":return "unsupported"
    try:
        import win32gui as g
        import win32process
        fg=g.GetForegroundWindow()
        if not fg:return "unavailable"
        capture=getattr(engine,"capture",None)
        game=getattr(capture,"last_hwnd",0)
        if fg==game:
            return "game" if capture.binding_current() and g.IsWindow(game) and g.IsWindowVisible(game) and not g.IsIconic(game) else "unavailable"
        if fg==int(widget.winId()) or (overlay_hwnd and fg==overlay_hwnd):return "own"
        if win32process.GetWindowThreadProcessId(fg)[1]==os.getpid():return "own"
        return "external"
    except Exception:
        return "unavailable"

def can_start_map_interaction(widget, engine):
    """Only an explicit Alt-hover over our map while its bound game is foreground."""
    if os.name!="nt":return False
    from PyQt6.QtWidgets import QApplication
    if QApplication.platformName()!="windows":return False
    try:
        import win32gui
        capture=getattr(engine,"capture",None)
        game=getattr(capture,"last_hwnd",0)
        return bool(game and game!=int(widget.winId()) and capture.binding_current()
                    and win32gui.IsWindow(game) and win32gui.GetForegroundWindow()==game)
    except Exception:
        return False

def restore_game_focus(widget, engine, was_active):
    """Best effort only after a user closes or locks their active map."""
    if not was_active or os.name != "nt":
        return False
    from PyQt6.QtWidgets import QApplication
    if QApplication.platformName() != "windows":
        return False
    try:
        import win32gui
        capture=getattr(engine,"capture",None)
        hwnd=getattr(capture,"last_hwnd",0)
        if (not hwnd or hwnd==int(widget.winId()) or not capture.binding_current()
                or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd)
                or win32gui.IsIconic(hwnd)):
            return False
        fg=win32gui.GetForegroundWindow()
        # Do not pull focus away from an unrelated foreground app.
        if fg not in (hwnd,int(widget.winId())):
            return False
        if fg!=hwnd:win32gui.SetForegroundWindow(hwnd)
        return win32gui.GetForegroundWindow()==hwnd
    except (OSError, RuntimeError, AttributeError):
        return False
    except Exception:
        # pywintypes.error varies with the pywin32 version.
        return False

def keep_above_game(widget, engine, overlay_hwnd):
    """Repair only our floating HWND's Z-order when the bound game has focus.
    No desktop-wide topmost changes or foreground activation.
    """
    if os.name != "nt":
        return False
    from PyQt6.QtWidgets import QApplication
    if QApplication.platformName() != "windows":
        return False
    try:
        import win32gui as g
        import win32con as c
        capture=getattr(engine,"capture",None)
        game=getattr(capture,"last_hwnd",0)
        own=int(widget.winId())
        if not game or not capture.binding_current() or not g.IsWindow(game):
            return False
        if g.GetForegroundWindow() not in (game,own,overlay_hwnd):
            return False
        # The full-screen overlay may raise itself after the map's first show.
        # Only repair when it (or the game) actually lies above this map.
        cur=g.GetWindow(own,c.GW_HWNDPREV)
        blocked=False
        for _ in range(256):
            if not cur:break
            if cur in (game,overlay_hwnd):
                blocked=True;break
            cur=g.GetWindow(cur,c.GW_HWNDPREV)
        if blocked or not (g.GetWindowLong(own,c.GWL_EXSTYLE)&c.WS_EX_TOPMOST):
            g.SetWindowPos(own,c.HWND_TOPMOST,0,0,0,0,
                          c.SWP_NOMOVE|c.SWP_NOSIZE|c.SWP_NOACTIVATE|c.SWP_NOOWNERZORDER)
            return True
    except Exception:
        return False
    return False

def apply_capture_policy(widget, allow_capture):
    """Match the existing startup capture visibility setting on our own HWND."""
    if os.name != "nt":
        return True
    from PyQt6.QtWidgets import QApplication
    if QApplication.platformName() != "windows":
        return True
    if widget.windowHandle() is None:
        return False
    import ctypes
    from ctypes import wintypes
    try:
        fn = ctypes.WinDLL("user32", use_last_error=True).SetWindowDisplayAffinity
        fn.argtypes = [wintypes.HWND, wintypes.DWORD]
        fn.restype = wintypes.BOOL
        return bool(fn(wintypes.HWND(int(widget.winId())), 0 if allow_capture else 0x11))
    except (OSError, AttributeError, RuntimeError):
        return False
