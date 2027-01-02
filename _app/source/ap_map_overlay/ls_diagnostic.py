"""Explicit local LS A/B probe. Scalars only; no capture, identity lookup or writes.

Uses the existing bounded runtime log writer. Off unless the explicit
--ls-diagnostic startup option is selected. Qt visibility and HWND order are not screen proof.
"""
import json
import logging
import math
import threading
import time

log=logging.getLogger(__name__)
MAX_SAMPLES=600
INTERVAL=1.0

def _enum(value,allowed):
    return value if isinstance(value,str) and value in allowed else "unknown"

def _ms(value):
    return round(min(60000.,max(0.,float(value))),2) if type(value) in (int,float) and math.isfinite(value) else None

def _bool(value):
    return value if type(value) is bool else None

def _age(stamp,now):
    return _ms((now-stamp)*1000) if type(stamp) in (int,float) and 0<stamp<=now else None

def z_relation(g,own,other):
    """Bounded read-only HWND traversal; never emit HWND or identify process."""
    if not own or not other:return "unknown"
    if own==other:return "same"
    try:
        if not g.IsWindow(own) or not g.IsWindow(other):return "unknown"
        for start,needle,result in ((other,own,"above"),(own,other,"below")):
            seen={start};cur=start
            for _ in range(128):
                cur=g.GetWindow(cur,3)  # GW_HWNDPREV
                if not cur or cur in seen:break
                if cur==needle:return result
                seen.add(cur)
    except Exception:pass
    return "unknown"

def foreground_relation(fg,target,own):
    if not fg:return "none"
    if target and fg==target:return "game"
    if own and fg==own:return "overlay"
    return "other"

def covers_client(g,fg,rect):
    if not fg or not rect:return None
    try:
        l,t,r,b=g.GetWindowRect(fg);x,y,w,h=rect
        return bool(l<=x+2 and t<=y+2 and r>=x+w-2 and b>=y+h-2)
    except Exception:return None

def gpu_fields(ctrl,g,target,backend,attempt,elapsed,snap,now,stage):
    fg=0
    try:fg=g.GetForegroundWindow()
    except Exception:pass
    own=ctrl._hwnd
    native_vis=None;top=None
    try:
        if own and g.IsWindow(own):
            native_vis=bool(g.IsWindowVisible(own))
            top=bool(g.GetWindowLong(own,-20)&8)
    except Exception:pass
    rect=getattr(ctrl.engine.capture,"client_rect",None)
    mode=_enum(getattr(snap,"mode",None),("idle","overworld","big_map"))
    info=ctrl.wgc_info
    hr=info.get("present_hr")
    last=getattr(ctrl,"_last_present_inst",0)
    return dict(bound=bool(target),foreground=foreground_relation(fg,target,own),
        foreground_covers_client=covers_client(g,fg,rect) if target else None,
        client_aligned=bool(target and rect==ctrl._cur_rect),
        snapshot_matches_binding=bool(target and getattr(snap,"window_hwnd",0)==target and getattr(snap,"viewport_screen_rect",None)==rect),
        overlay_requested=bool(ctrl.db.overlay_enabled),bigmap_enabled=bool(ctrl.db.overlay_bigmap_enabled),
        logical_visible=bool(ctrl._visible),native_visible=native_vis,topmost=top,
        z_game=z_relation(g,own,target),z_foreground=z_relation(g,own,fg),
        backend=_enum(backend,("idle","window_printwindow","dxgi_dupl_borderless","dxgi_recovering","wgc_window","wgc_vram_borderless")),
        attempt=_enum(attempt,("new_frame","timeout","unavailable","stale","unbound","render_only")),
        stage=_enum(stage,("processed","timeout","unavailable","discarded","unbound")),
        placement=_enum(info.get("place_mode"),("bg_sameband","bg_suppressed","capture_discarded","fg_topmost","fg_topmost_fallback","fg_sameband","fg_unaligned")),
        attempt_ms=_ms(elapsed),scene=mode,map_pose=getattr(snap,"big_map_view",None) is not None,
        map_hold=bool(getattr(snap,"big_map_hold_frame",False)),frame_age_ms=_age(getattr(snap,"capture_mono",None),now),
        capture_allowed=bool(ctrl.allow_capture),wda_excluded=bool(ctrl._wda_excluded),
        present_age_ms=_age(getattr(ctrl,"_last_present_mono",None),now),
        present_ms=_ms(getattr(ctrl,"gpu_present_ms",None)),
        present_hr=hr&0xffffffff if type(hr) is int else None,
        last_instances=max(0,min(1000000,last)) if type(last) is int else None,
        last_locked_blit=bool(ctrl._last_present_blit))

def qt_surface(widget,g,target,fg,affinity_reader):
    # Do not force HWND creation for an absent/hidden widget.
    if widget is None:return dict(exists=False,qt_visible=False)
    visible=bool(widget.isVisible())
    out=dict(exists=True,qt_visible=visible)
    if not visible or widget.windowHandle() is None:return out
    try:
        own=int(widget.winId())
        out.update(native_visible=bool(g.IsWindowVisible(own)),
            z_game=z_relation(g,own,target),z_foreground=z_relation(g,own,fg),
            topmost=bool(g.GetWindowLong(own,-20)&8),
            layered=bool(g.GetWindowLong(own,-20)&0x80000),
            affinity=_enum(affinity_reader(own),("none","monitor","exclude")))
    except Exception:pass
    return out

def read_affinity(hwnd):
    # Existing owned HWND only, read-only; failure is unknown, never a policy change.
    try:
        import ctypes
        from ctypes import wintypes
        fn=ctypes.WinDLL("user32",use_last_error=True).GetWindowDisplayAffinity
        fn.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
        fn.restype=wintypes.BOOL
        value=wintypes.DWORD()
        if fn(hwnd,ctypes.byref(value)):
            return {0:"none",1:"monitor",0x11:"exclude"}.get(value.value,"unknown")
    except Exception:pass
    return "unknown"

def qt_fields(hub,snap,g,affinity_reader=read_affinity):
    target=getattr(snap,"window_hwnd",0) if getattr(snap,"window_found",False) else 0
    fg=g.GetForegroundWindow()
    quick=getattr(hub,"_map_quick_tools",None)
    dialog=getattr(hub,"_native_map_dialog",None)
    floating=dialog if dialog is not None and getattr(dialog,"_floating",False) else None
    return dict(bound=bool(target),foreground=foreground_relation(fg,target,hub.floating_overlay_hwnd()),
        capture_allowed=bool(getattr(getattr(hub,"capture_preference",None),"allow_capture",False)),
        quick_reason=_enum(getattr(quick,"_ls_visibility_reason",None),("workspace-pending","launcher-hidden","overlay-disabled","drag-editor","no-bound-window","confirmed-map","binding-changed","not-big-map","no-map-view","map-hold","stale-frame","foreground-unavailable","foreground-mismatch","viewport-unavailable","viewport-mismatch","eligible","viewport-changed","capture-policy-failed","insufficient-geometry","qt-visible","qt-not-visible","context-changed")),
        quick_capture_ready=_bool(getattr(quick,"_capture_ready",None)),
        quick_button=qt_surface(getattr(quick,"button",None),g,target,fg,affinity_reader),
        quick_panel=qt_surface(getattr(quick,"panel",None),g,target,fg,affinity_reader),
        f9_requested=bool(getattr(floating,"floating_requested",False)),
        f9_suppressed=bool(getattr(floating,"_float_suppressed",False)),
        f9=qt_surface(floating,g,target,fg,affinity_reader))

class Probe:
    def __init__(self,enabled=False,clock=time.perf_counter,emit=None):
        self.enabled=bool(enabled);self.clock=clock;self.emit=emit or self._emit
        self._lock=threading.Lock();self._last={};self._count={};self._start=None
    @staticmethod
    def _emit(record):
        log.info("LS_DIAG %s",json.dumps(record,separators=(",",":"),ensure_ascii=True,allow_nan=False))
    def sample(self,channel,fields):
        if not self.enabled or channel not in ("gpu","qt"):return False
        now=self.clock()
        with self._lock:
            count=self._count.get(channel,0)
            if count>=MAX_SAMPLES or now-self._last.get(channel,-1e9)<INTERVAL:return False
            if self._start is None:self._start=now
            elapsed=now-self._start
            self._last[channel]=now;self._count[channel]=count+1
        try:
            self.emit(dict(schema=1,channel=channel,seq=count+1,elapsed_ms=round(max(0.,elapsed)*1000,2),**fields(now)))
        except Exception:
            # Never change capture/UI behavior or emit exception text.
            return False
        return True

trace=Probe()
