"""Local user-confirmed manual warp preferences, not game unlock detection."""
from pathlib import Path
import json
import re
import uuid

SCHEMA = "staratlas.manual-warp-preferences-v1"
MAX_BYTES = 262144

def _key(db, area):
    profile=getattr(db,"active_profile_id",None)
    state=getattr(db,"state_file",None)
    if not isinstance(profile,str) or not re.fullmatch(r"default|[0-9a-f]{32}",profile) or type(area) is not int or not 0<=area<=999999 or state is None:
        return None
    return Path(state).parent / "manual_warp_preferences.json",profile,str(area)

def _ids(values):
    if not isinstance(values,(list,tuple)) or len(values)>64:
        return ()
    if any(not isinstance(v,str) or not v or len(v)>256 or not v.isprintable() for v in values):
        return ()
    return tuple(dict.fromkeys(values))

def _read(path):
    try:
        if path.stat().st_size>MAX_BYTES:return {}
        doc=json.loads(path.read_text(encoding="utf-8"))
        if isinstance(doc,dict) and doc.get("schema")==SCHEMA and isinstance(doc.get("profiles"),dict):
            return doc["profiles"]
    except (OSError,ValueError,TypeError):
        pass
    return {}

def confirmed_warps(db,area,allowed=None):
    key=_key(db,area)
    if key is None:return ()
    path,profile,region=key
    data=_read(path).get(profile,{})
    if not isinstance(data,dict):return ()
    ids=_ids(data.get(region,[]))
    if allowed is None:
        by_id=getattr(db,"poi_by_id",{})
        allowed={i for i in ids if i in by_id and getattr(by_id[i],"category",None)=="teleport" and getattr(by_id[i],"area_id",None)==area}
    return tuple(i for i in ids if i in allowed)

def remember_warps(db,area,values,allowed):
    key=_key(db,area)
    if key is None:return False
    ids=_ids(values)
    if len(ids)!=len(values) or any(i not in allowed for i in ids):return False
    path,profile,region=key
    if path.exists():
        try:
            if path.stat().st_size>MAX_BYTES:return False
            doc=json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(doc,dict) or doc.get("schema")!=SCHEMA or not isinstance(doc.get("profiles"),dict):return False
            profiles=doc["profiles"]
        except (OSError,ValueError,TypeError):
            return False
    else:profiles={}
    old=profiles.get(profile,{})
    if not isinstance(old,dict):return False
    if len(profiles)>=128 and profile not in profiles:return False
    if len(old)>=128 and region not in old:return False
    doc={"schema":SCHEMA,"profiles":{**profiles,profile:{**old,region:list(ids)}}}
    data=json.dumps(doc,ensure_ascii=False,allow_nan=False).encode("utf-8")
    if len(data)>MAX_BYTES:return False
    tmp=path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data);tmp.replace(path);return True
    except OSError:return False
    finally:
        try:tmp.unlink(missing_ok=True)
        except OSError:pass

def unknown_route_warps(db,route):
    if not isinstance(route,dict):return ()
    prov=route.get("provenance")
    if not isinstance(prov,dict):return ()
    rows=prov.get("manual_warps",[])
    if not isinstance(rows,list):return ()
    known=set(confirmed_warps(db,route.get("region")))
    return tuple(dict.fromkeys(w["warp_id"] for w in rows if isinstance(w,dict) and isinstance(w.get("warp_id"),str) and w["warp_id"] not in known))
