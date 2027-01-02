"""Pure, conditional one-pass route time range. Never reads game/account/position."""
import math

def _number(value,lo,hi):
    return type(value) in (int,float) and lo<=value<=hi and math.isfinite(value)

def _range(value,lo,hi):
    if value is None:return None
    pair=value if isinstance(value,(tuple,list)) else (value,value)
    if len(pair)!=2 or not all(_number(x,lo,hi) for x in pair) or pair[0]>pair[1]:
        raise ValueError("invalid timing range")
    return tuple(float(x) for x in pair)

def _count(value,lo=0,hi=4096):
    if type(value) is not int or not lo<=value<=hi:raise ValueError("invalid route count")
    return value

def _unavailable(reason):
    return {"available":False,"reason":reason,"total_seconds":None}

def estimate_route_time(moving_m,goal_count,manual_warp_count=0,*,unknown_breaks=0,
                        speed_mps=None,stop_seconds=None,warp_seconds=None,repeats=1,
                        assumptions="user_selected"):
    """Conditional estimate from first goal (before interaction) to final goal.
    Effective *horizontal progress* m/s must include ordinary detours/vertical travel,
    not mount-stat units. Stop seconds count each target, including first/last.
    Warp seconds are separate manual map/open/loading/arrival delays per anchor.
    No defaults, cooldown/respawn prediction, or travel to the first goal.
    A range describes input assumptions, not a confidence interval or bound on reality.
    """
    goals=_count(goal_count);warps=_count(manual_warp_count)
    unknown=_count(unknown_breaks);repeats=_count(repeats,1,4096)
    if warps>max(0,goals-1):raise ValueError("warp count exceeds target transitions")
    if assumptions not in ("user_selected","session_measured","illustrative"):
        raise ValueError("invalid assumption source")
    speed=_range(speed_mps,.05,100)
    stop=_range(stop_seconds,0,3600)
    warp=_range(warp_seconds,0,3600)
    if moving_m is None:return _unavailable("distance_missing")
    if not _number(moving_m,0,1e8):raise ValueError("invalid moving distance")
    if not goals:return _unavailable("empty_route")
    if repeats!=1:return _unavailable("repeat_or_cooldown_unknown")
    if unknown:return _unavailable("unclassified_segment_breaks")
    if moving_m>0 and speed is None:return _unavailable("effective_speed_missing")
    if stop is None:return _unavailable("stop_duration_missing")
    if warps and warp is None:return _unavailable("warp_duration_missing")
    movement=(moving_m/speed[1],moving_m/speed[0]) if moving_m else (0.,0.)
    dwell=(goals*stop[0],goals*stop[1])
    transfers=(warps*warp[0],warps*warp[1]) if warps else (0.,0.)
    return {"available":True,"reason":"","assumptions":assumptions,
            "moving_m":float(moving_m),"goal_count":goals,"manual_warp_count":warps,
            "movement_seconds":movement,"goal_seconds":dwell,"manual_warp_seconds":transfers,
            "total_seconds":tuple(sum(v) for v in zip(movement,dwell,transfers)),
            "speed_mps":speed,"stop_seconds":stop,"warp_seconds":warp if warps else None,
            "scope":"one_pass_from_first_goal","verified_travel":False,"includes_cooldown":False,
            "distance_kind":"horizontal_geometry_proxy"}

def estimate_recommendation(rec,**parameters):
    """Adapter for trusted in-memory EasyRoute recommend/manual_warp_route.build output.
    Do not apply to arbitrary imported route metadata: use validated geometry and explicit
    unknown-break count with estimate_route_time instead.
    """
    if not isinstance(rec,dict):raise ValueError("invalid recommendation")
    if "moving_m" in rec:
        ids=rec.get("goal_ids");count=rec.get("goal_count");warps=rec.get("anchor_count")
        breaks=rec.get("breaks");manual=rec.get("manual_warps");route=rec.get("route")
        if (not isinstance(ids,list) or any(not isinstance(i,str) or not i for i in ids)
                or len(set(ids))!=len(ids) or type(count) is not int or len(ids)!=count
                or type(warps) is not int or not isinstance(breaks,list) or len(breaks)!=warps
                or not isinstance(manual,list) or len(manual)!=warps
                or not isinstance(route,dict) or not isinstance(route.get("strokes"),list)):
            raise ValueError("invalid warp recommendation metrics")
        strokes=route["strokes"]
        if len(strokes)!=warps+1:
            return _unavailable("unclassified_segment_breaks")
        for b,m in zip(breaks,manual):
            if (type(b) is not int or not isinstance(m,dict) or m.get("manual") is not True
                    or m.get("vertex_index")!=b or not m.get("warp_id")):
                raise ValueError("invalid manual transfer metric")
        return estimate_route_time(rec["moving_m"],count,warps,**parameters)
    ids=rec.get("ids")
    if not isinstance(ids,list) or any(not isinstance(i,str) or not i for i in ids) or len(set(ids))!=len(ids):
        raise ValueError("invalid recommendation goals")
    # Flight cost is a directed proxy, not meters travelled. Only distance used.
    return estimate_route_time(rec.get("distance"),len(ids),**parameters)


def _rounded_duration(seconds):
    """Deliberately coarse human display; input seconds are assumptions."""
    if seconds==0:return "0초"
    if seconds<5:return "10초 미만"
    if seconds<60:
        s=int(math.floor(seconds/10+.5))*10
        return "1분" if s>=60 else f"{s}초"
    mins=max(1,math.floor(seconds/60+.5))
    if mins>=60:
        hours,rest=divmod(mins,60)
        return f"{hours}시간 {rest}분" if rest else f"{hours}시간"
    return f"{mins}분"

def _outward_range(lo,hi):
    if math.isclose(lo,hi,abs_tol=.01):return ""
    if hi<60:return f"{math.floor(lo/10)*10}~{math.ceil(hi/10)*10}초"
    # Preserve the outward example endpoints; not an empirical confidence interval.
    low=math.floor(lo/60);high=math.ceil(hi/60)
    return f"{low}~{high}분"

def summarize_estimate(result):
    """One illustrative central time, not a measured/predicted duration.
    Midpoint in travel-time space, not a midpoint of speed (inverse units).
    No range is tightened or new assumption supplied.
    """
    if not result["available"]:return None
    names=("movement_seconds","goal_seconds","manual_warp_seconds")
    components=tuple(sum(result[n])/2 for n in names)
    total=math.fsum(components)
    lo,hi=result["total_seconds"]
    labels=[f"이동 {_rounded_duration(components[0])}",f"지점 {_rounded_duration(components[1])}"]
    if result["manual_warp_count"]:labels.append(f"순간이동 {_rounded_duration(components[2])}")
    basis={"illustrative":"예시","user_selected":"내 설정","session_measured":"기록 기반 가정"}[result["assumptions"]]
    duration=_rounded_duration(total)
    approx=duration if duration.endswith("미만") else f"약 {duration}"
    return {"representative_seconds":total,"representative_components":components,
            "primary":f"{approx} ({basis})",
            "breakdown":" · ".join(labels),"assumption_range":_outward_range(lo,hi)}
