"""Display-only semantic alert fields and bounded fitting; no Qt/DB writes."""
from math import isfinite

STATES = {"verified_undone":"지도 후보","existing_done":"이전 완료 확인",
          "estimated_done":"완료 추정","auto_done":"직접 체크","undo":"체크 취소"}

def distance_text(value, approximate=False):
    if type(value) not in (int,float) or not isfinite(value) or not 0<=value<=100000:
        return ""
    return ("약 " if approximate else "")+f"{value:.0f}m"

def undo_matches(event, db):
    """Only show shortcut for exact latest still-reversible recorded event."""
    if event.get("kind") not in ("existing_done","estimated_done","auto_done"):
        return False
    pid, ts = event.get("poi_id"), event.get("record_ts")
    if not isinstance(pid,str) or type(ts) not in (float,int):
        return False
    history = getattr(db,"auto_history",())
    try:
        last = history[-1]
        current = getattr(db,"done_map",{}).get(pid)
    except (IndexError, TypeError):
        return False
    return bool(current and last.get("poi_id")==pid and last.get("ts")==ts
                and current.get("ts")==ts)

def semantic_event(event, db, mode):
    kind = event.get("kind")
    name = event.get("item_name")
    if kind not in STATES or not isinstance(name,str) or not name.strip():
        return None
    undo = getattr(db,"hotkey_undo_mark","") if undo_matches(event,db) else ""
    return (name[:96], STATES[kind], str(event.get("category",""))[:32],
            str(event.get("icon_rel",""))[:100],
            distance_text(event.get("distance_m"),kind=="verified_undone") if mode=="detail" or kind=="verified_undone" else "",
            str(undo)[:64])

def fit_parts(total, gap, measure, title, state, distance, key, title_measure=None):
    """Keep whole semantic state; omit complete optional fields before title elision."""
    state_w=measure(state)+12
    dw=measure(distance)+gap if distance else 0
    kw=measure(key)+12+gap if key else 0
    room=total-state_w-gap
    wanted=max(48,(title_measure or measure)(title))
    # Keep the whole name and state; prefer the exact reversible action over distance.
    if room-dw-kw>=wanted:
        return max(1,room-dw-kw),state_w,distance,dw,key,kw
    if key and room-kw>=wanted:
        return max(1,room-kw),state_w,"",0,key,kw
    if distance and room-dw>=wanted:
        return max(1,room-dw),state_w,distance,dw,"",0
    return max(1,room),state_w,"",0,"",0


# Only static singleton groups have an unambiguous map-point denominator.
_PROGRESS_GROUPS=frozenset(("chest","wumi","astraxiom","kibo_puzzle","daily_chest"))

def alert_progress(host, poi):
    """Local recorded checks, not pickups. Cached once per area/group/revision."""
    db=host.db
    group=getattr(poi,"group_id",None)
    area=getattr(poi,"area_id",None)
    if group not in _PROGRESS_GROUPS or getattr(poi,"category",None)!=group:
        return ""
    if area not in getattr(db,"pois_by_area",{}):
        return ""
    stats=getattr(db,"stats_summary",None)
    rev=getattr(db,"state_version",None)
    if not callable(stats) or type(rev) is not int:
        return ""
    epoch=(rev,getattr(db,"profile_revision",None))
    cached_epoch,cache=getattr(host,"_alert_progress_cache",(None,{}))
    if cached_epoch!=epoch:
        cache={}
        host._alert_progress_cache=(epoch,cache)
    key=(area,group)
    if key in cache:
        return cache[key]
    row=stats(area).get("group_counts",{}).get(group,{})
    done,total=row.get("done"),row.get("total")
    if epoch!=(getattr(db,"state_version",None),getattr(db,"profile_revision",None)):
        return ""
    label=""
    if type(done) is int and type(total) is int and 0<=done<=total and total>0:
        # The daily total means spawn candidates, not a quota.
        label=f"오늘 체크 {done}" if group=="daily_chest" else f"체크 {done}/{total}"
    cache[key]=label
    return label

def fit_progress(total,gap,measure,title,state,distance,key,progress,title_measure=None):
    pw=measure(progress)+12+gap if progress else 0
    fitted=fit_parts(total-pw,gap,measure,title,state,distance,key,title_measure)
    if pw and (fitted[0]<max(48,(title_measure or measure)(title)) or (key and not fitted[4])):
        without_progress=fit_parts(total,gap,measure,title,state,distance,key,title_measure)
        if fitted[0]<max(48,(title_measure or measure)(title)) or without_progress[4]:
            progress,pw="",0
            fitted=without_progress
    return (*fitted,progress,pw)
