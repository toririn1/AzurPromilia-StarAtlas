"""Bounded, display-only minimap geometry hold, independent of CV and GPS progress."""
from math import isfinite
from .tracking_status import classify_tracking

class MinimapVisualHold:
    HOLD_S = .8
    CAPTURE_S = .25
    PERSIST_S = 3.

    def __init__(self, *, trace_enabled=False, persistence=False):
        self.trace_enabled = trace_enabled
        self.persistence = persistence
        self.reason = None
        self.reset("initial")

    def reset(self, reason="external"):
        if self.trace_enabled:
            self.reason = reason
        self.status = "off"
        self.capture_expired = reason == "capture_stale"
        self.context = None
        self.crop = None
        self.last_fix = 0.
        self.last_frame = 0.
        self.geometry = None

    def sample(self, snap, route, now, *, enabled, new_frame, acquired_mono=None):
        if self.persistence:
            return self._sample_persistent(snap, route, now, enabled=enabled,
                                           new_frame=new_frame, acquired_mono=acquired_mono)
        # 'idle' includes loading/menu and arrow absence; it is not evidence
        # of a visible minimap. Never keep old geometry in that condition.
        weak = snap.mode == "idle" and getattr(snap, "minimap_weak_present", False)
        if (not enabled or route is None or not snap.window_found
                or (snap.mode != "overworld" and not weak) or snap.big_map_view is not None
                or route.paused or not route.active or route.area_id != snap.active_area_id):
            reason = ("disabled" if not enabled else "no_route" if route is None else "no_window" if not snap.window_found
                      else "scene" if snap.mode != "overworld" or snap.big_map_view is not None
                      else "paused" if route.paused else "inactive" if not route.active else "area")
            self.reset(reason)
            return self.status
        ctx = (snap.window_hwnd, snap.viewport_screen_rect, snap.capture_method,
               snap.active_area_id, route.route_id, route.gps_version, route.active_idx)
        crop = (snap.minimap_cx, snap.minimap_cy, snap.minimap_ui_scale)
        if not all(isfinite(x) and x > 0 for x in crop):
            self.reset("crop")
            return self.status
        if self.context != ctx or (self.crop is not None and
                (abs(self.crop[0]-crop[0]) > 2. or abs(self.crop[1]-crop[1]) > 2.
                 or abs(self.crop[2]-crop[2]) > .03)):
            self.reset("context" if self.context != ctx else "crop")
        if new_frame:
            self.last_frame = snap.capture_mono if acquired_mono is None else acquired_mono
        age = now-self.last_frame
        if not 0. <= age <= self.CAPTURE_S:
            if (0. <= age <= .5 and self.context == ctx and self.geometry is not None
                    and route.active and not route.at_manual_warp and 0. <= now-self.last_fix <= self.HOLD_S):
                self.status = "hold"
                if self.trace_enabled:
                    self.reason = "holding"
                return self.status
            self.reset("capture_stale")
            return self.status
        fix = classify_tracking(snap, enabled=True) == "fix"
        if fix and new_frame:
            self.context, self.crop = ctx, crop
            self.last_fix = self.last_frame
            self.capture_expired = False
            self.status = "live"
            if self.trace_enabled:
                self.reason = "fix"
            return self.status
        if fix and self.status == "live" and self.context == ctx:
            return self.status
        if (not route.active or route.at_manual_warp or self.geometry is None
                or self.context != ctx or not 0. <= now-self.last_fix <= self.HOLD_S):
            if self.trace_enabled:
                reason = ("inactive" if not route.active else "warp" if route.at_manual_warp
                          else "context" if self.context != ctx else "no_cache" if self.geometry is None else "expired")
                # Keep the first reason for the current loss streak; later calls
                # may have no cache only because the previous call cleared it.
                if self.status == "off" and self.reason in ("expired","capture_stale","crop","context"):
                    reason = self.reason
                self.reset(reason)
            else:
                self.reset()
        else:
            self.status = "hold"
            if self.trace_enabled:
                self.reason = "holding"
        return self.status

    def _sample_persistent(self, snap, route, now, *, enabled, new_frame, acquired_mono):
        # Idle is unclassified, not affirmative menu or overworld evidence.
        # Retain only old draw geometry, never a fresh pose or route progress.
        if (not enabled or route is None or not snap.window_found
                or snap.mode not in ("overworld","idle") or snap.big_map_view is not None
                or route.paused or not route.active or route.area_id != snap.active_area_id):
            reason = ("disabled" if not enabled else "no_route" if route is None else
                      "no_window" if not snap.window_found else "scene" if snap.mode not in ("overworld","idle") or snap.big_map_view is not None else
                      "paused" if route.paused else "inactive" if not route.active else "area")
            self.reset(reason)
            return self.status
        ctx = (snap.window_hwnd,snap.viewport_screen_rect,snap.capture_method,
               snap.active_area_id,route.route_id,route.gps_version,route.active_idx)
        crop = (snap.minimap_cx,snap.minimap_cy,snap.minimap_ui_scale)
        if not all(isfinite(x) and x>0 for x in crop):
            self.reset("crop")
            return self.status
        if self.context != ctx or (self.crop is not None and
                (abs(self.crop[0]-crop[0])>2. or abs(self.crop[1]-crop[1])>2.
                 or abs(self.crop[2]-crop[2])>.03)):
            self.reset("context" if self.context != ctx else "crop")
        if new_frame:
            self.last_frame = snap.capture_mono if acquired_mono is None else acquired_mono
        age = now-self.last_frame
        fix = snap.mode=="overworld" and classify_tracking(snap,enabled=True)=="fix"
        if fix and new_frame and 0.<=age<=self.CAPTURE_S:
            # Fresh portal prompts remain renderable; never hold old geometry
            # across the portal target, even if vision later loses tracking.
            if route.at_manual_warp:
                self.geometry = None
            self.context,self.crop = ctx,crop
            self.last_fix = self.last_frame
            self.capture_expired = False
            self.status = "live"
            if self.trace_enabled:self.reason="fix"
            return self.status
        if route.at_manual_warp:
            self.reset("warp")
            return self.status
        if fix and self.status=="live" and self.context==ctx and 0.<=age<=self.CAPTURE_S:
            return self.status
        if self.context != ctx or age<0.:
            # A new route or first localization attempt can lack a cache.
            # On an actual overworld observation, retain the route's search
            # status without inheriting any earlier target's geometry.
            self.reset("context")
            if snap.mode=="overworld" and new_frame and 0.<=age<=self.CAPTURE_S:
                self.context,self.crop=ctx,crop
                self.last_frame=snap.capture_mono if acquired_mono is None else acquired_mono
                self.status="search"
                if self.trace_enabled:self.reason="searching"
            return self.status
        self.capture_expired = not 0.<=age<=self.CAPTURE_S
        if self.geometry is not None and 0.<=now-self.last_fix<=self.PERSIST_S:
            self.status = "hold"
            if self.trace_enabled:self.reason="holding_idle" if snap.mode=="idle" else "holding_capture" if self.capture_expired else "holding"
        else:
            self.status = "search"
            self.geometry = None
            if self.trace_enabled:self.reason="searching"
        return self.status

    def remember(self, geometry):
        # Cache world-independent draw commands, not UVs or mutable GPS state.
        # Transfer labels/geometry must never be held across portal activity.
        if self.status == "live":
            self.geometry = (geometry if geometry is not None
                             and not geometry.get("at_manual_warp")
                             and not geometry.get("transferring") else None)
