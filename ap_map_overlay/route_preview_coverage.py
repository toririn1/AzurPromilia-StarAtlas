"""Local, horizontal route-distance estimate for static map candidates."""
import math
import numpy as np
from . import route_catalog as rc

GROUPS={
    "collect":("채집물",frozenset(("collect",))),
    "kibo":("키보",frozenset(("capturable_kibo","kibo_spawn"))),
    "chest":("보물상자",frozenset(("chest","daily_chest"))),
    "egg":("알",frozenset(("egg","refresh_egg"))),
    "boss":("필드 보스",frozenset(("boss",))),
}
def default_group(tags):
    tags={str(t).strip().casefold() for t in tags}
    matches=[]
    for key,labels in (
        ("collect",("채집","채집물","gather","collect","采集","광석","농작물")),
        ("kibo",("키보","키보 파밍","반짝 키보","스페셜 탐색","주간 희귀","리셋런","shiny","kibo","闪光奇波")),
        ("chest",("상자","상자 파밍","일일 보물상자","보물상자","chest")),
        ("egg",("알","알 파밍","egg")),
        ("boss",("보스","boss")),
    ):
        if tags.intersection(labels):matches.append(key)
    return matches[0] if len(matches)==1 else ""

def candidates(db,route,entry,group,radius_m):
    """Return candidates within each explicit stroke's horizontal distance.
    No cross-stroke joins, no implicit closing edges, no live detection."""
    if (group not in GROUPS or db is None or route.get("coord_frame")!=rc.NATIVE
        or entry.get("coord_frame")!=rc.NATIVE or entry.get("warnings")
        or entry.get("provenance",{}).get("geometry_status")!="verified_exact"):
        return (),0.
    aid=route["region"]
    area=getattr(db,"areas",{}).get(aid)
    scale=getattr(getattr(area,"projection",None),"scale",0.)
    if not math.isfinite(scale) or scale<=0 or radius_m not in (50,80,100):
        return (),0.
    radius=scale*radius_m
    cats=GROUPS[group][1]
    pts=[p for p in getattr(db,"pois_by_area",{}).get(aid,())
         if p.category in cats and p.area_id==aid and math.isfinite(p.native_px) and math.isfinite(p.native_py)]
    segments=[]
    for st in route["strokes"]:
        points=st["points"]
        segments.extend(zip(points,points[1:]) if len(points)>1 else ((points[0],points[0]),))
    # Explicit bounded work. Never silently approximate by sampling segments.
    if len(segments)*len(pts)>12_000_000:raise ValueError("경로와 대상이 너무 많아요. 더 작은 경로를 선택해 주세요.")
    if not pts:return (),radius
    xy=np.asarray([(p.native_px,p.native_py) for p in pts],dtype=np.float64)
    hit=np.zeros(len(pts),dtype=bool);r2=radius*radius
    for a,b in segments:
        a=np.asarray(a,dtype=np.float64);b=np.asarray(b,dtype=np.float64);v=b-a
        ix=np.flatnonzero(~hit & np.all(xy>=np.minimum(a,b)-radius,axis=1) & np.all(xy<=np.maximum(a,b)+radius,axis=1))
        if not len(ix):continue
        diff=xy[ix]-a;den=float(v@v)
        if den>0:diff=diff-np.clip((diff@v)/den,0.,1.)[:,None]*v
        hit[ix]=np.einsum("ij,ij->i",diff,diff)<=r2
    return tuple(p for p,h in zip(pts,hit) if h),radius
