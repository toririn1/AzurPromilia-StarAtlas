"""Bounded, display-only minimap geometry hold, independent of CV and GPS progress."""
from math import isfinite,dist
from .tracking_status import classify_tracking
from .scene_policy import menu_evidence

class MinimapVisualHold:
    HOLD_S = .8
    CAPTURE_S = .25

    def __init__(self, *, trace_enabled=False, persistence=False):
        self.trace_enabled = trace_enabled
        self.persistence = persistence
        self.reason = None
        self.reset("initial")

    def reset(self, reason="external"):
        # Repeated off/no-route samples must not reset the independent radar
        # renderer on every frame. A lost route context is a real boundary.
        changed=getattr(self,"context",None) is not None
        if self.trace_enabled:
            self.reason = reason
        self.status = "off"
        self.capture_expired = reason == "capture_stale"
        self.context = None
        self.crop = None
        self.last_fix = 0.
        self.last_frame = 0.
        self.geometry = None
        self.status_anchor = None
        self.frozen_compass = None
        self.last_position = None
        self.generation = getattr(self,"generation",0)+int(changed)
        self.target_key=None
        self.allow_direction_hold=False

    def sample(self, snap, route, now, *, enabled, new_frame, acquired_mono=None, display_epoch=None):
        if menu_evidence(snap):
            self.reset("scene")
            return self.status
        if self.persistence:
            return self._sample_persistent(snap, route, now, enabled=enabled,
                                           new_frame=new_frame, acquired_mono=acquired_mono, display_epoch=display_epoch)
        # Unknown idle is not positive evidence that a minimap is present.
        # Keep a neutral, bounded recovery status, not old route geometry.
        unknown_idle = snap.mode == "idle" and not getattr(snap, "minimap_weak_present", False)
        if (not enabled or route is None or not snap.window_found or not snap.window_hwnd
                or snap.mode not in ("overworld", "idle") or snap.big_map_view is not None
                or route.paused or not route.active or route.area_id != snap.active_area_id):
            reason = ("disabled" if not enabled else "no_route" if route is None else "no_window" if not snap.window_found or not snap.window_hwnd
                      else "scene" if snap.mode not in ("overworld","idle") or snap.big_map_view is not None
                      else "paused" if route.paused else "inactive" if not route.active else "area")
            self.reset(reason)
            return self.status
        ctx = (snap.window_hwnd, snap.viewport_screen_rect, snap.capture_method,
               snap.active_area_id, route.route_id, route.gps_version, route.active_idx,
               getattr(route,"lap",1),getattr(route,"target",None),display_epoch)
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
        fix = classify_tracking(snap, enabled=True) == "fix"
        if fix and new_frame and 0. <= age <= self.CAPTURE_S:
            self.context, self.crop = ctx, crop
            self.last_fix = self.last_frame
            self.capture_expired = False
            self.status = "live"
            pos=(getattr(snap,"player_wx",0.),getattr(snap,"player_wz",0.))
            transfer=getattr(route,"waiting_for_transfer",None)
            self.allow_direction_hold=not (route.at_manual_warp or (callable(transfer) and transfer(*pos)))
            if self.trace_enabled:
                self.reason = "fix"
            return self.status
        if fix and self.status == "live" and self.context == ctx and 0. <= age <= self.CAPTURE_S:
            return self.status
        can_recover=(self.context == ctx and self.allow_direction_hold and not route.at_manual_warp
                     and self.last_fix > 0 and 0. <= now-self.last_fix <= self.HOLD_S
                     and 0. <= age <= .5)
        if can_recover and (unknown_idle or self.status == "search"):
            # Do not alternate stale geometry/search on a flickering weak
            # match. Only a new accepted fix can leave this neutral state.
            self.geometry = self.frozen_compass = None
            self.status = "search"
            self.capture_expired = age > self.CAPTURE_S
            if self.trace_enabled:self.reason = "searching"
            return self.status
        if can_recover and self.geometry is not None:
            self.status = "hold"
            self.capture_expired = age > self.CAPTURE_S
            if self.trace_enabled:self.reason = "holding"
            return self.status
        reason = ("capture_stale" if not 0. <= age <= .5 else "warp" if route.at_manual_warp
                  else "context" if self.context != ctx else "expired" if not 0. <= now-self.last_fix <= self.HOLD_S
                  else "no_cache")
        if self.status == "off" and self.reason in ("expired","capture_stale","crop","context"):
            reason = self.reason
        self.reset(reason)
        return self.status

    def _sample_persistent(self, snap, route, now, *, enabled, new_frame, acquired_mono, display_epoch):
        # Idle is unclassified, not proof of menu/housing. Never infer a pose.
        if (not enabled or route is None or not snap.window_found or not snap.window_hwnd
                or snap.mode not in ("overworld","idle") or snap.big_map_view is not None
                or route.paused or not route.active or route.area_id != snap.active_area_id):
            self.reset("context")
            return self.status
        ctx = (snap.window_hwnd,snap.viewport_screen_rect,snap.capture_method,
               snap.active_area_id,route.route_id,route.gps_version,route.active_idx,
               getattr(route,"lap",1),getattr(route,"target",None),display_epoch)
        crop = (snap.minimap_cx,snap.minimap_cy,snap.minimap_ui_scale)
        valid_crop=all(isfinite(x) and x>0 for x in crop)
        changed=self.context!=ctx
        moved_crop=valid_crop and self.crop is not None and (
            abs(self.crop[0]-crop[0])>2. or abs(self.crop[1]-crop[1])>2. or abs(self.crop[2]-crop[2])>.03)
        if changed:
            self.reset("context")
        elif moved_crop or not valid_crop:
            # Pixel geometry cannot be reused at a different/unknown crop.
            # The screen-relative central bearing is independent of the crop.
            self.geometry=None
        if new_frame:
            self.last_frame=snap.capture_mono if acquired_mono is None else acquired_mono
        age=now-self.last_frame
        fix=snap.mode=="overworld" and classify_tracking(snap,enabled=True)=="fix" and valid_crop
        if fix and new_frame and 0<=age<=self.CAPTURE_S:
            wp=getattr(route,"target",None)
            self.target_key=((route.route_id,wp.uid,wp.area_id,wp.native_px,wp.native_py,route.active_idx+1)
                             if wp is not None else None)
            pos=(getattr(snap,"player_wx",0.),getattr(snap,"player_wz",0.))
            if self.last_position is not None and dist(self.last_position,pos)>70:
                self.geometry=self.frozen_compass=None
                self.generation+=1
            self.last_position=pos
            self.context,self.crop=ctx,crop
            self.last_fix=self.last_frame
            self.capture_expired=False
            self.status="live"
            transfer=getattr(route,"waiting_for_transfer",None)
            self.allow_direction_hold=not (route.at_manual_warp or (callable(transfer) and transfer(*pos)))
            if not self.allow_direction_hold:
                self.geometry=self.frozen_compass=None
            if self.trace_enabled:self.reason="fix"
            return self.status
        if route.at_manual_warp:
            self.reset("warp")
            return self.status
        if fix and self.status=="live" and not changed and 0<=age<=self.CAPTURE_S:
            return self.status
        if not isfinite(age) or age<0:
            self.reset("capture_stale")
            return self.status
        # A fresh bound, unclassified frame can show neutral search even
        # without a previous fix; it must not fabricate a bearing.
        if changed:
            if not new_frame or not 0<=age<=self.CAPTURE_S:return self.status
            self.context=ctx
            self.crop=crop if valid_crop else None
        self.capture_expired=not 0<=age<=self.CAPTURE_S
        self.status="hold" if self.geometry is not None or self.frozen_compass is not None else "search"
        if self.trace_enabled:self.reason=("holding_idle" if snap.mode=="idle" else "holding_capture" if self.capture_expired else "holding") if self.status=="hold" else "searching"
        return self.status

    def remember(self, geometry):
        # Cache world-independent draw commands, not UVs or mutable GPS state.
        # Transfer labels/geometry must never be held across portal activity.
        if self.status == "live":
            self.geometry = (geometry if geometry is not None
                             and not geometry.get("at_manual_warp")
                             and not geometry.get("transferring") else None)
            # A few scalar display coordinates only, used for the neutral
            # status label if geometry must be dropped. No new position.
            anchor = tuple(self.geometry.get(k,0.) for k in ("cx","cy","r_clip")) if self.geometry is not None else ()
            self.status_anchor = anchor if len(anchor)==3 and all(isfinite(x) and x>0 for x in anchor) else None
