"""Owner-only scalar direction trace. Existing frame observations only."""
from __future__ import annotations
from collections import deque
import json
import logging
import math
import os
from pathlib import Path, PureWindowsPath
import threading
import time
import uuid

log=logging.getLogger(__name__)
INTERVAL=.1
DURATION=120.
MAX_ROWS=900
MAX_BYTES=512*1024
COMPASS_REASONS=frozenset(("disabled","scene","location","initial","context","gap","position_jump","target","none"))
STABLE_REASONS=frozenset(("disabled","unconfigured","raw_missing","no_disk","accepted","reset","mid","large","very_large"))
MINIMAP_REASONS=frozenset(("initial","external","disabled","no_route","no_window","scene","paused","area","crop","context","capture_stale","fix","inactive","warp","no_cache","expired","holding","holding_idle","holding_capture","searching"))
def enum(value, allowed):
    return value if isinstance(value,str) and value in allowed else None

def finite(value):
    if value is None: return None
    try: value=float(value)
    except (ValueError,TypeError,OverflowError): return None
    return round(value,3) if math.isfinite(value) else None

class CameraScalarTrace:
    def __init__(self, folder, clock=time.perf_counter):
        self.folder=Path(folder)
        self.clock=clock
        self.lock=threading.Lock()
        self.start=None
        self.last=None
        self.last_frame=None
        self.rows=deque(maxlen=MAX_ROWS)
        self.state="waiting"
        self.last_target_key=None
        self.stop_reason=None
    @property
    def needs_frame(self):
        return self.state in ("waiting","collecting")
    def record(self, *, now, frame, mode, confidence, accepted_fix, actor, raw, filtered, held, age, visible, disk, experimental=None, stable_filtered=None, stable_held=None, stable_accepted=None, compass_reset=None, stable_reason=None, candidate_age=None, gps_mode=None, original_angle=None, original_guard=None):
        if self.state not in ("waiting","collecting") or not math.isfinite(now): return
        with self.lock:
            if self.state not in ("waiting","collecting"): return
            if self.start is None:
                self.start=now
                self.state="collecting"
            if now-self.start>=DURATION or len(self.rows)>=MAX_ROWS:
                self.stop_reason="row_cap" if len(self.rows)>=MAX_ROWS else "duration"
                self.state="ready"; return
            if frame==self.last_frame or (self.last is not None and now-self.last<INTERVAL): return
            self.last,self.last_frame=now,frame
            self.rows.append(dict(t=round(now-self.start,3),frame=int(frame),mode=mode if mode in ("overworld","big_map","map","idle") else "other",
                                  confidence=finite(confidence),fix=bool(accepted_fix),actor=finite(actor),raw=finite(raw),
                                  filtered=finite(filtered),held=finite(held),age=finite(age),visible=bool(visible),disk=bool(disk),experimental=finite(experimental), stable_filtered=finite(stable_filtered), stable_held=finite(stable_held), stable_accepted=None if stable_accepted is None else bool(stable_accepted),compass_reset=enum(compass_reset,COMPASS_REASONS),stable_reason=enum(stable_reason,STABLE_REASONS),candidate_age=finite(candidate_age),gps_mode=enum(gps_mode,("raw","stable","original")),original_angle=finite(original_angle)))
            if original_guard in ("initial","raw","raw_pending","raw_missing","proxy","proxy_pending"):
                self.rows[-1]["original_guard"]=original_guard
    def annotate_hud(self, frame, desired, rendered, *, manual_warp=False, slew_recovering=False):
        # Update only the current sampled frame, and never block rendering.
        # Target identity stays transient in memory; only boolean/index serialized.
        if not self.needs_frame or frame != self.last_frame or not self.lock.acquire(False):
            return
        try:
            if not self.needs_frame or not self.rows or self.rows[-1]["frame"] != frame:
                return
            row = self.rows[-1]
            key = getattr(desired, "gps_target_key", None)
            gps = getattr(desired, "gps", None)
            shown = None if manual_warp else getattr(rendered, "gps", None)
            changed = key != self.last_target_key
            self.last_target_key = key
            row.update(target_changed=bool(row.get("target_changed", False) or changed),
                       target_index=getattr(gps, "waypoint_index", None),
                       map_bearing=finite(getattr(desired, "gps_map_bearing", None)),
                       desired_relative=finite(getattr(gps, "angle_deg", None)),
                       smoother_relative=finite(getattr(shown, "angle_deg", None)),
                       manual_warp=bool(manual_warp),
                       pending=bool(getattr(desired, "camera_heading_pending", False)), slew_recovering=bool(slew_recovering),actor_proxy=bool(getattr(desired,"actor_proxy_heading",False)),actor_proxy_rendered=bool(getattr(rendered,"actor_proxy_heading",False)))
        finally:
            self.lock.release()
    def annotate_minimap(self, frame, status, reason, hold_ready):
        # The same exact sampled frame only; this is controller eligibility,
        # not proof the compositor presented a pixel. Never block rendering.
        if not self.needs_frame or frame != self.last_frame or not self.lock.acquire(False):
            return
        try:
            if not self.needs_frame or not self.rows or self.rows[-1]["frame"] != frame:
                return
            self.rows[-1].update(minimap_status=enum(status,("off","live","hold","search")),
                                minimap_reason=enum(reason,MINIMAP_REASONS),
                                minimap_hold_ready=bool(hold_ready))
        finally:
            self.lock.release()
    def annotate_capture(self, frame, acquisition_ms, readback_ms, capture_ms, track_ms):
        # Same sampled frame and existing monotonic timings only. This is not
        # an extra capture, driver query or a measurement of actual GPU time.
        if not self.needs_frame or frame != self.last_frame or not self.lock.acquire(False):
            return
        try:
            if not self.needs_frame or not self.rows or self.rows[-1]["frame"] != frame:
                return
            self.rows[-1].update(acquisition_ms=finite(acquisition_ms), readback_ms=finite(readback_ms),
                                 capture_ms=finite(capture_ms), track_ms=finite(track_ms))
        finally:
            self.lock.release()
    def service(self):
        # Called from existing UI refresh; one write, never inside vision lock.
        if self.state not in ("collecting","ready"): return False
        with self.lock:
            if self.state=="collecting" and self.clock()-self.start<DURATION: return False
            if self.state not in ("collecting","ready"): return False
            self.state="saving"
            rows=list(self.rows)
            stop_reason=self.stop_reason or "duration"
        try:
            original_count=len(rows)
            def encode(count):
                return json.dumps(dict(schema="staratlas-camera-scalar-trace-v3",interval_s=INTERVAL,max_duration_s=DURATION,
                                       max_rows=MAX_ROWS,stop_reason=stop_reason,rows_dropped=original_count-count,
                                       samples=rows[:count]),allow_nan=False,separators=(",",":")).encode("utf8")
            data=encode(original_count)
            if len(data)>MAX_BYTES:
                # Exact byte cap, largest prefix that fits. Explicit dropped
                # count prevents interpreting truncation as missing observations.
                lo,hi=0,original_count
                while lo<hi:
                    mid=(lo+hi+1)//2
                    if len(encode(mid))<=MAX_BYTES:lo=mid
                    else:hi=mid-1
                data=encode(lo)
            path=self.folder/("StarAtlas-camera-trace-"+time.strftime("%Y%m%d-%H%M%S")+"-"+uuid.uuid4().hex[:8]+".json")
            with path.open("xb") as stream: stream.write(data)
        except (OSError,ValueError,TypeError) as error:
            self.state="save_failed"
            log.warning("Camera scalar trace save failed (%s)",type(error).__name__)
            return False
        self.state="saved"
        log.info("Camera scalar trace saved: %s (%s samples)",path.name,len(rows))
        return True

def scalar_trace_from_environment(environ=None):
    env=os.environ if environ is None else environ
    if env.get("AP_CAMERA_TRACE")!="1" or env.get("AP_DIAGNOSTIC_DRIVE","").upper()!="F:": return None
    requested=PureWindowsPath("F:/Temp")
    try:
        if requested.drive.upper()=="F:" and Path(requested).is_dir():
            return CameraScalarTrace(Path(requested))
    except (OSError,TypeError,ValueError): pass
    return None
