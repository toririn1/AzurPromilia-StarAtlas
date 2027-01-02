"""Private opt-in scalar anomaly ring; no capture, game writes or route changes."""
from collections import deque
import json
import logging
import math
import os
from pathlib import Path, PureWindowsPath
import threading
import tempfile
import time

log=logging.getLogger(__name__)
INTERVAL=.1
PRE_S=2.0
POST_S=2.0
COOLDOWN=20.
MAX_ROWS=60
SLOTS=8
MAX_BYTES=64*1024
MODES=frozenset(("overworld","idle","big_map"))
STATUSES=frozenset(("live","hold","search","off"))
REASONS=frozenset(("fix","holding","holding_idle","holding_capture","searching","capture_stale","context","scene","warp","crop","area","inactive","paused","disabled","no_route","no_window","expired","no_cache","initial","external"))
GUARDS=frozenset(("initial","raw","raw_pending","raw_missing","proxy","proxy_pending"))

def scalar(v):
    if v is None:return None
    try:v=float(v)
    except (ValueError,TypeError,OverflowError):return None
    return round(v,3) if math.isfinite(v) else None

def allowed(v,values):
    return v if isinstance(v,str) and v in values else None

def angle_delta(a,b):return abs((a-b+180.)%360.-180.)

def gps_key(state):return getattr(state,"gps_target_key",None)

def gps_angle(state):return scalar(getattr(getattr(state,"gps",None),"angle_deg",None))

def gps_index(state):
    v=getattr(getattr(state,"gps",None),"waypoint_index",None)
    return v if type(v) is int and 0<=v<=1000000 else None

class CameraAnomalyTrace:
    def __init__(self,folder,clock=time.perf_counter):
        self.folder=Path(folder);self.clock=clock
        self.lock=threading.Lock()
        self.ring=deque(maxlen=30)
        self.ready=deque(maxlen=2)
        self.pending=None;self.last_sample=-math.inf;self.last_trigger=-math.inf
        self.last_key=None;self.last_context=None;self.last_row=None
        self.dropped=0;self.disabled=False;self.slot=None
    def due(self,now):
        return not self.disabled and math.isfinite(now) and now-self.last_sample>=INTERVAL
    def sample(self,snap,rendered,hold,vision,now,*,slew_reason=None):
        if not self.due(now) or not self.lock.acquire(False):return
        try:
            if not self.due(now):return
            self.last_sample=now
            mode=allowed(getattr(snap,"mode",None),MODES)
            status=allowed(getattr(hold,"status",None),STATUSES)
            reason=allowed(getattr(hold,"reason",None),REASONS)
            desired=getattr(snap,"star_compass",None)
            frame=getattr(snap,"frame_id",None)
            if type(frame) is not int:return
            key=gps_key(desired) or gps_key(rendered)
            # Route context is transient comparison only; never serialized.
            context=getattr(hold,"context",None)
            if context is None and key is not None:
                context=(getattr(snap,"window_hwnd",None),getattr(snap,"viewport_screen_rect",None),
                         getattr(snap,"active_area_id",None),key)
            same_key=(key is not None and key==self.last_key)
            same_context=(context is not None and context==self.last_context)
            same=same_key and same_context
            if context!=self.last_context:
                if self.pending is not None:self._finish_locked()
                self.ring.clear()
                self.last_row=None
            heading=getattr(vision,"heading",None)
            original=getattr(vision,"original_gps",None)
            valid=getattr(vision,"frame",None)==frame
            raw=scalar(getattr(heading,"last_sector_measurement",None)) if valid else None
            held=scalar(getattr(heading,"angle",None)) if valid else None
            original_angle=scalar(getattr(original,"angle",None)) if valid else None
            guard=allowed(getattr(original,"guard_reason",None),GUARDS) if valid else None
            row=dict(t=now,frame=frame,mode=mode,raw=raw,held=held,actor=scalar(getattr(snap,"player_heading_deg",None)),
                     original=original_angle,guard=guard,proxy=bool(getattr(rendered,"actor_proxy_heading",False)),
                     desired=gps_angle(desired),rendered=gps_angle(rendered),target_index=gps_index(rendered),
                     same_target=same,pending=bool(getattr(desired,"camera_heading_pending",False)),
                     minimap=status,reason=reason,confidence=scalar(getattr(snap,"minimap_confidence",None)),
                     capture_ms=scalar(getattr(snap,"capture_ms",None)),track_ms=scalar(getattr(snap,"track_ms",None)),
                     slew=allowed(slew_reason,("source_switch","camera_reacquire")))
            previous=self.last_row
            event=None
            if previous is not None and 0.<now-previous["t"]<=.5:
                if (same and mode=="overworld" and previous["mode"]=="overworld" and row["rendered"] is not None
                        and previous["rendered"] is not None and angle_delta(row["rendered"],previous["rendered"])>=50.):
                    event="same_target_jump"
                elif ((same or same_context) and mode in ("overworld","idle")
                        and previous["minimap"] in ("live","hold") and status in ("search","off")
                        and reason in ("capture_stale","searching","expired")):
                    event="guidance_loss"
                elif ((same or same_context) and mode in ("overworld","idle")
                        and previous["minimap"]=="live" and status=="hold"
                        and reason in ("holding_capture","holding_idle")):
                    event="guidance_hold"
            if self.pending is not None:
                if now<=self.pending["until"] and len(self.pending["rows"])<MAX_ROWS:
                    self.pending["rows"].append(row)
                if now>=self.pending["until"] or len(self.pending["rows"])>=MAX_ROWS:
                    self._finish_locked()
            if event and self.pending is None and now-self.last_trigger>=COOLDOWN:
                self.last_trigger=now
                pre=[r for r in self.ring if 0.<now-r["t"]<=PRE_S]
                self.pending={"event":event,"trigger":now,"until":now+POST_S,"rows":pre+[row]}
            self.ring.append(row)
            self.last_row=row;self.last_key=key;self.last_context=context
        finally:
            self.lock.release()
    def _finish_locked(self):
        if self.pending is None:return
        if len(self.ready)==self.ready.maxlen:self.dropped+=1
        self.ready.append(self.pending);self.pending=None
    def _slot_available(self,path):
        if path.is_symlink() or path.is_junction():return False
        if not path.exists():return True
        try:
            if not path.is_file() or path.stat().st_size>MAX_BYTES:return False
            with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
            record=json.loads(raw)
            return len(raw)<=MAX_BYTES and isinstance(record,dict) and record.get("schema")=="staratlas-camera-anomaly-v1"
        except (OSError,ValueError,TypeError):return False
    def service(self):
        # UI refresh only. No disk access or blocking lock on render path.
        if self.disabled or not self.lock.acquire(False):return False
        try:
            if self.pending is not None and self.clock()>=self.pending["until"]:
                self._finish_locked()
            if not self.ready:return False
            packet=self.ready.popleft()
        finally:
            self.lock.release()
        tmp=None
        try:
            rows=[dict(r,t=round(r["t"]-packet["trigger"],3)) for r in packet["rows"]]
            data=json.dumps(dict(schema="staratlas-camera-anomaly-v1",event=packet["event"],
                                 dropped=self.dropped,samples=rows),allow_nan=False,separators=(",",":")).encode("utf8")
            if len(data)>MAX_BYTES:raise ValueError("anomaly size cap")
            slots=[self.folder/f"StarAtlas-camera-anomaly-{i:02d}.json" for i in range(SLOTS)]
            allowed=[i for i,p in enumerate(slots) if self._slot_available(p)]
            if not allowed:raise OSError("no owned trace slot")
            if self.slot not in allowed:
                self.slot=next((i for i in allowed if not slots[i].exists()),None)
                if self.slot is None:self.slot=min(allowed,key=lambda i:slots[i].stat().st_mtime)
            out=slots[self.slot]
            with tempfile.NamedTemporaryFile(dir=self.folder,prefix=".camera-anomaly-",suffix=".tmp",delete=False) as f:
                tmp=Path(f.name);f.write(data)
            if not self._slot_available(out):raise OSError("trace slot changed")
            os.replace(tmp,out);tmp=None
            self.slot=(self.slot+1)%SLOTS
            log.info("Camera anomaly saved: %s (%s)",out.name,packet["event"])
            return True
        except (OSError,ValueError,TypeError) as error:
            self.disabled=True
            log.warning("Camera anomaly save stopped (%s)",type(error).__name__)
            return False
        finally:
            if tmp is not None:
                try:tmp.unlink(missing_ok=True)
                except OSError:pass

def camera_anomaly_from_environment():
    if os.environ.get("AP_CAMERA_ANOMALY_TRACE")!="1" or os.environ.get("AP_DIAGNOSTIC_DRIVE","").upper()!="F:":return None
    path=Path(PureWindowsPath("F:/Temp"))
    return CameraAnomalyTrace(path) if path.is_dir() else None
