"""Manual farming notes. No game input, capture, tracking or route mutation."""
from dataclasses import dataclass, asdict
import json
import math
import os
from pathlib import Path
import tempfile
import time

MAX_ROWS=2048
MAX_BYTES=4*1024*1024
ACTIONS=("kill","capture")
SOURCES=("manual","community","unknown")

def _text(value, limit=180):
    return isinstance(value,str) and 0<len(value)<=limit and not any(ord(c)<32 for c in value)

def _num(value):
    return type(value) in (int,float) and math.isfinite(value)

@dataclass(frozen=True,slots=True)
class Target:
    profile: str
    area: int
    kind: str
    id: str
    species: str
    def __post_init__(self):
        if (not _text(self.profile) or type(self.area) is not int or self.area<=0
                or self.kind not in ("habitat","special","boss","waypoint") or not _text(self.id,500)
                or not _text(self.species)):
            raise ValueError("Invalid timer target")
    def key(self):
        return json.dumps([self.profile,self.area,self.kind,self.id,self.species],
                          ensure_ascii=False,separators=(",",":"))

@dataclass(frozen=True,slots=True)
class Record:
    action: str
    at: float
    seconds: int|None
    source: str
    def __post_init__(self):
        if self.action not in ACTIONS or not _num(self.at) or not 0<=self.at<=1e11:
            raise ValueError("Invalid timer action or time")
        if self.source not in SOURCES:
            raise ValueError("Invalid timing source")
        if self.seconds is None:
            if self.source!="unknown":raise ValueError("Missing duration")
        elif type(self.seconds) is not int or not 60<=self.seconds<=86400 or self.source=="unknown":
            raise ValueError("Invalid timer duration")
        if self.source=="community" and (self.action!="kill" or self.seconds!=600):
            raise ValueError("Community option only means ordinary kill check after 10 min")

def _record(value):
    if value is None:return None
    if not isinstance(value,dict) or set(value)!={"action","at","seconds","source"}:
        raise ValueError("Invalid record")
    return Record(**value)

def _pref(value,action):
    if not isinstance(value,dict) or set(value)!={"seconds","source"}:
        raise ValueError("Invalid duration preference")
    r=Record(action,0,value["seconds"],value["source"])
    return {"seconds":r.seconds,"source":r.source}

def _read(path):
    path=Path(path)
    if not path.exists():return {}
    with path.open("rb") as f:raw=f.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError("Timer file too large")
    obj=json.loads(raw)
    if not isinstance(obj,dict) or set(obj)!={"schema","rows"} or type(obj["schema"]) is not int or obj["schema"]!=1:
        raise ValueError("Unknown timer schema")
    rows=obj["rows"]
    if not isinstance(rows,dict) or len(rows)>MAX_ROWS:raise ValueError("Invalid timer rows")
    for key,row in rows.items():
        target=Target(*json.loads(key))
        if target.key()!=key or not isinstance(row,dict) or set(row)!={"current","previous","prefs","undo"}:
            raise ValueError("Invalid timer row")
        if type(row["undo"]) is not bool or not isinstance(row["prefs"],dict) or not set(row["prefs"])<=set(ACTIONS):
            raise ValueError("Invalid timer history")
        for item in ("current","previous"):
            rec=_record(row[item])
            if rec and rec.source=="community" and target.kind!="habitat":
                raise ValueError("Community timing belongs only to ordinary habitat")
        for action,value in row["prefs"].items():
            p=_pref(value,action)
            if p["source"]=="community" and target.kind!="habitat":
                raise ValueError("Invalid community timing target")
    return rows

class TimerStore:
    """One atomic replacement on explicit click; never autosave or poll a file."""
    def __init__(self,path):
        self.path=Path(path)
        self.rows=_read(path)
    def _row(self,target):
        return self.rows.get(target.key(),{"current":None,"previous":None,"prefs":{},"undo":False})
    def current(self,target):return _record(self._row(target)["current"])
    def can_undo(self,target):return self._row(target)["undo"]
    def preference(self,target,action):
        return self._row(target)["prefs"].get(action,{"seconds":None,"source":"unknown"}).copy()
    def _commit(self,target,row):
        # Re-read on the explicit mutation to avoid overwriting externally edited records.
        # Concurrent overlay instances are unsupported (existing app single instance).
        actual=_read(self.path)
        if actual!=self.rows:
            raise ValueError("Timer records changed. Close and reopen this window.")
        candidate={**self.rows,target.key():row}
        if len(candidate)>MAX_ROWS:raise ValueError("Timer limit reached")
        data=json.dumps({"schema":1,"rows":candidate},ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf8")
        if len(data)>MAX_BYTES:raise ValueError("Timer file too large")
        self.path.parent.mkdir(parents=True,exist_ok=True)
        tmp=None
        try:
            with tempfile.NamedTemporaryFile("wb",dir=self.path.parent,prefix="farm-timers-",delete=False) as f:
                tmp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
        finally:
            if tmp is not None:tmp.unlink(missing_ok=True)
        self.rows=candidate
    def record(self,target,action,seconds=None,source="unknown",now=None):
        rec=Record(action,time.time() if now is None else now,seconds,source)
        if source=="community" and target.kind!="habitat":
            raise ValueError("Community duration unavailable for this target")
        row=self._row(target)
        self._commit(target,{"current":asdict(rec),"previous":row["current"],
            "prefs":{**row["prefs"],action:{"seconds":seconds,"source":source}},"undo":True})
        return rec
    def reset(self,target):
        row=self._row(target)
        if row["current"] is None:return False
        self._commit(target,{"current":None,"previous":row["current"],
                              "prefs":row["prefs"],"undo":True})
        return True
    def undo(self,target):
        row=self._row(target)
        if not row["undo"]:return False
        self._commit(target,{"current":row["previous"],"previous":None,
                              "prefs":row["prefs"],"undo":False})
        return True

def timer_status(rec,now=None):
    if rec is None:return ("none",0,None)
    elapsed=(time.time() if now is None else now)-rec.at
    if not _num(elapsed) or elapsed<0:return ("clock",0,None)
    elapsed=int(elapsed)
    if rec.seconds is None:return ("elapsed",elapsed,None)
    remaining=max(0,rec.seconds-elapsed)
    return ("waiting" if remaining else "check",elapsed,remaining)

def choices(db,snapshot):
    """Freeze explicit route waypoint options. A coordinate-only target is local-only."""
    profile=getattr(db,"active_profile_id",None)
    route=getattr(snapshot,"route_id",None)
    if not _text(profile) or not _text(route):return ()
    out=[]
    for i,wp in enumerate(getattr(snapshot,"waypoints",())):
        if getattr(wp,"warp_anchor_id",None) is not None:continue
        area=getattr(wp,"area_id",None)
        pid=getattr(wp,"poi_id",None)
        uid=getattr(wp,"uid",None)
        if type(area) is not int or area<=0 or not _text(uid):continue
        p=getattr(db,"poi_by_id",{}).get(pid)
        if pid is not None:
            # Known non-kibo or missing/mismatched POI cannot become farming record.
            if p is None or getattr(p,"area_id",None)!=area:continue
            category=getattr(p,"category",None)
            if category not in ("boss","capturable_kibo","kibo_spawn"):continue
            kind="boss" if category=="boss" else "habitat"
            species=getattr(p,"species",()) or (getattr(p,"name",None),)
            for name in species:
                if not _text(name) or not _text(pid,500):continue
                display=(getattr(db,"kibo_display_label",lambda n:n)(name) if kind=="habitat"
                         else (getattr(p,"name_ko","") or name))
                # Fail closed for rare/unknown catalog presentation. The 10-minute
                # estimate remains a manual opt-in even for ordinary locations.
                if not _text(display):display="키보 지점"
                actual_kind=kind
                if kind=="habitat" and (getattr(p,"tier",None)!="normal" or display in ("네뷸라 이온","보송 브리니","크리샤","아마르티아") or any("\u3400"<=c<="\u9fff" for c in display)):
                    actual_kind="special"
                t=Target(profile,area,actual_kind,pid,name)
                if any("\u3400"<=c<="\u9fff" for c in display):display="키보 지점 (이름 미확인)"
                out.append((t,f"#{i+1} {display[:80]}",i))
        elif _num(getattr(wp,"world_x",None)) and _num(getattr(wp,"world_z",None)):
            # Include exact geometry so moving an existing uid cannot inherit false timing.
            local=json.dumps([route,uid,float(wp.world_x).hex(),float(wp.world_z).hex()],
                             separators=(",",":"))
            if not _text(local,500):continue
            t=Target(profile,area,"waypoint",local,"unknown")
            # Imported labels can include arbitrary text; Qt caller uses plain text.
            label=getattr(wp,"label","")
            label=label if _text(label) and not any("\u3400"<=c<="\u9fff" for c in label) else "이름 없는 지점"
            out.append((t,f"#{i+1} {label} (지점 기록)",i))
    return tuple(out)
