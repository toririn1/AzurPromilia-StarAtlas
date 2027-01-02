"""Offline reset-run recommendations: exact source routes, no live game state.
Distance and coverage are horizontal proxies, not detection or acquisition.
"""
from dataclasses import dataclass
import math
from pathlib import Path
from . import route_catalog as rc, route_preview_coverage as cov

# Explicit, reviewed community candidates. Roles are editorial, not author claims.
# Prefer complete runs; no multipart route is presented as the whole region.
PRESETS={
 100000:(
 ("quick","빠르게 돌기","promilia-guide","197"),
 ("normal","일반 순회","promilia-guide","22"),
 ("wide","넓게 탐색","staratlas-workshop","c30cbc50-b727-421d-95a5-5b1ad469f236"),
 ("egg","키보 + 알","promilia-guide","25"),
 ("chest","키보 + 일일 상자","staratlas-workshop","689d42b2-6edd-4e20-98c1-7b5c3fb004ab")),
 101000:(
 ("quick","빠르게 돌기","promilia-guide","198"),
 ("normal","일반 순회","promilia-guide","23"),
 ("wide","넓게 탐색","staratlas-workshop","68b870c0-97e5-41ef-a72e-1a9858cf0491"),
 ("egg","키보 + 알","promilia-guide","26"),
 ("chest","키보 + 일일 상자","staratlas-workshop","54674d70-5010-4425-93fd-3aebbb7e66ff")),
}
@dataclass(frozen=True)
class Recommendation:
    role:str
    label:str
    index_path:Path
    key:str
    route:dict
    entry:dict
    distance_m:float
    kibo:int
    kibo_total:int
    egg:int
    egg_total:int
    daily:int
    daily_total:int
    kibo_ids:frozenset
    egg_ids:frozenset
    daily_ids:frozenset

    def moving_minutes(self,speed_mps):
        if not math.isfinite(speed_mps) or not .05<=speed_mps<=100:raise ValueError("Invalid speed")
        return self.distance_m/speed_mps/60

def measure(db,route,entry,radius=50):
    """Reusable analysis for verified native geometry. Separate repeatable POIs."""
    if rc.validate(route)!=entry or entry["warnings"] or entry["provenance"].get("geometry_status")!="verified_exact":
        raise ValueError("Unverified route")
    area=db.areas[route["region"]];scale=area.projection.scale
    if not math.isfinite(scale) or scale<=0:raise ValueError("Invalid map scale")
    moving=sum(math.dist(a,b) for s in route["strokes"] for a,b in zip(s["points"],s["points"][1:]))/scale
    if moving<=0:raise ValueError("Empty moving distance")
    groups={}
    for name in ("kibo","egg","chest"):
        points,reach=cov.candidates(db,route,entry,name,radius)
        if reach<=0:raise ValueError("Coverage unavailable")
        groups[name]=points
    ids=lambda points,cats:frozenset(p.id for p in points if p.category in cats)
    allp=db.pois_by_area[route["region"]]
    k=ids(groups["kibo"],cov.GROUPS["kibo"][1]);e=ids(groups["egg"],{"refresh_egg"});d=ids(groups["chest"],{"daily_chest"})
    return moving,k,len(ids(allp,cov.GROUPS["kibo"][1])),e,len(ids(allp,{"refresh_egg"})),d,len(ids(allp,{"daily_chest"}))

def load_recommendations(db,region,index_paths):
    """Only explicitly configured catalogs; never scan user folders or use network."""
    available={}
    for path in dict.fromkeys(Path(p) for p in index_paths if p):
        try:
            if path.name!="index.json":continue
            idx=rc.read_index(path.parent)
        except (OSError,ValueError,TypeError,KeyError,RecursionError):continue
        for key,entry in idx["entries"].items():
            if isinstance(entry,dict) and entry.get("region")==region:
                source=entry.get("source");rid=entry.get("route_id")
                if isinstance(source,str) and isinstance(rid,str):
                    available.setdefault((source,rid),[]).append((path,key,idx))
    result=[]
    for role,label,source,rid in PRESETS.get(region,()):
        for path,key,index in available.get((source,rid),()):
            try:
                route,entry=rc.load_selected(path.parent,index,key)
                moving,k,kt,e,et,d,dt=measure(db,route,entry)
                result.append(Recommendation(role,label,path,key,route,entry,moving,len(k),kt,len(e),et,len(d),dt,k,e,d))
                break
            except (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):continue
    return result

def overlap(a,b):
    """Static candidate overlap, not actual visited or collected progress."""
    if a.route["region"]!=b.route["region"]:raise ValueError("Different regions")
    return {name:{"shared":len(x&y),"additional":len(y-x),"union":len(x|y)}
            for name,x,y in (("kibo",a.kibo_ids,b.kibo_ids),("egg",a.egg_ids,b.egg_ids),("daily",a.daily_ids,b.daily_ids))}
