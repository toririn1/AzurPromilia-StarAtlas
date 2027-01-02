"""Explicit manual warp preview; no game input, network or unlock inference."""
from datetime import datetime,timezone
import hashlib,math
from . import route_catalog as rc
from .easy_route_core import selected_points,recommend,local_route


SCHEMA="staratlas-manual-warp-v1"

def _optimize(points,start,warps=(),penalty=None,passes=12):
    if not 2<=len(points)<=200 or start not in points:raise ValueError("invalid goal count or start")
    # points/warps are ID->(area,x,z) static coordinates
    area=points[start][0]
    w=dict(warps)
    if any(p[0]!=area or not all(map(math.isfinite,p[1:])) for p in [*points.values(),*w.values()]): raise ValueError("invalid or mixed area")
    if set(points)&set(w):raise ValueError("warp anchors cannot overlap target IDs")
    if w and (penalty is None or not math.isfinite(penalty) or not 0<penalty<=1_000_000):raise ValueError("explicit positive penalty required")
    def dist(a,b):return math.hypot(a[1]-b[1],a[2]-b[2])
    # Warp accessible from each origin is a conditional model, never inferred from map.
    warp_best={j:min(((penalty+dist(p,v),k) for k,v in w.items()),default=(math.inf,None)) for j,p in points.items()}
    edge={}
    for a,p in points.items():
        for b,q in points.items():
            direct=dist(p,q)
            c,k=warp_best[b]
            edge[a,b]=(c,k,c-penalty) if c<direct-1e-9 else (direct,None,direct)
    def score(order):return sum(edge[a,b][0] for a,b in zip(order,order[1:]))
    path=[start];rest=set(points)-{start}
    while rest:
        b=min(rest,key=lambda k:(edge[path[-1],k][0],k));path.append(b);rest.remove(b)
    initial=score(path)
    # Fixed-start open directed 2-opt. Reversal uses prefix of directed internal delta,
    # not symmetric approximation. Bound 12 passes and O(n²) per pass.
    for _ in range(passes):
        n=len(path);delta=[0.0]*n
        for i in range(1,n):
            a,b=path[i-1],path[i]
            delta[i]=delta[i-1]+edge[b,a][0]-edge[a,b][0]
        best=(0.0,0,0)
        for i in range(1,n-1):
            for j in range(i+1,n):
                d=delta[j]-delta[i]+edge[path[i-1],path[j]][0]-edge[path[i-1],path[i]][0]
                if j+1<n:d+=edge[path[i],path[j+1]][0]-edge[path[j],path[j+1]][0]
                if d<best[0]-1e-9:best=(d,i,j)
        if best[0]>=-1e-9:break
        old=score(path);_,i,j=best
        path[i:j+1]=reversed(path[i:j+1])
        assert score(path)<old+1e-7
    legs=[];strokes=[[path[0]]]
    for a,b in zip(path,path[1:]):
        c,k,d=edge[a,b];legs.append({"from":a,"to":b,"warp":k,"proxy":c,"moving_m":d})
        if k is not None:strokes.append([k,b])
        else:strokes[-1].append(b)
    assert [i for s in strokes for i in s if i in points]==path
    return dict(order=path,strokes=strokes,legs=legs,cost=score(path),moving_m=sum(l["moving_m"] for l in legs),warp_count=len(strokes)-1,nearest_cost=initial)

def build(ids,region,start,title,by_id,area,in_bounds,*,confirmed_warp_ids=(),manual_warp_from_current=False,penalty=None,now=None):
    """Warps legal only by explicit selection and access model acknowledgment.
    Never reads a player's unlocks, never treats completion as unlock evidence.
    Cost is horizontal meters + caller's meter-equivalent warp penalty, not ETA."""
    pts=selected_points(ids,region,by_id,area,in_bounds)
    if len(ids)<2 or start not in ids:raise ValueError("invalid start/goal count")
    if not isinstance(confirmed_warp_ids,(tuple,list)):raise ValueError("explicit warp ID list required")
    confirmed=tuple(confirmed_warp_ids)
    if any(not isinstance(i,str) or not i for i in confirmed):raise ValueError("invalid warp ID")
    if len(confirmed)>64 or len(set(confirmed))!=len(confirmed):raise ValueError("warp IDs limit or duplicate")
    if set(confirmed)&set(ids):raise ValueError("warp anchors must not be selected goals")
    if confirmed:
        if manual_warp_from_current is not True:raise ValueError("explicit manual access acknowledgment required")
        if type(penalty) not in (int,float) or not math.isfinite(penalty) or not 0<penalty<=1_000_000:raise ValueError("positive explicit penalty required")
        anchors=selected_points(confirmed,region,by_id,area,in_bounds)
        if any(p.category!="teleport" for p in anchors):raise ValueError("warp ID must be exact teleport marker")
    else:
        anchors=[]
    baseline=recommend(ids,region,start,by_id,area,in_bounds)
    p={a.id:(region,a.world_x,a.world_z) for a in pts}
    w={a.id:(region,a.world_x,a.world_z) for a in anchors}
    plan=_optimize(p,start,w,penalty) if w else {"warp_count":0}
    # Against shipped direct recommendation, not just our nearest heuristic.
    if not plan["warp_count"] or plan["cost"]>=baseline["distance"]-1e-9:
        return {"route":local_route(baseline["ids"],region,title,by_id,area,in_bounds,method=baseline["method"],now=now),
                "goal_ids":baseline["ids"],"goal_count":len(ids),"anchor_count":0,"manual_warps":[],"breaks":[],
                "moving_m":baseline["distance"],"cost_proxy":baseline["distance"],"baseline_m":baseline["distance"],"legs":[]}
    # Add anchors only as exact start vertices in separate open strokes. No POI associations.
    title=title.strip()
    if not 1<=len(title)<=120:raise ValueError("invalid title")
    strokes=[];manual=[];breaks=[];flat=[];roles=[]
    for sidx,s in enumerate(plan["strokes"]):
        if sidx:
            assert s[0] in w and s[1] in p
            breaks.append(len(flat))
            anchor=by_id[s[0]]
            # Preserve exact catalog label (no guessed region/portal type).
            display_name=anchor.name_ko or anchor.name
            if not isinstance(display_name,str) or not display_name.strip() or len(display_name)>120:
                raise ValueError("missing verified warp label")
            manual.append({"from_goal_id":flat[-1],"warp_id":s[0],"warp_name":display_name,
                           "warp_source_name":anchor.name,"to_goal_id":s[1],
                           "stroke_index":sidx,"vertex_index":len(flat),"manual":True})
        strokes.append({"id":str(sidx+1),"closed":False,"points":[[by_id[i].native_px,by_id[i].native_py] for i in s]})
        for j,i in enumerate(s):
            roles.append({"point_id":i,"role":"manual_warp_anchor" if sidx and j==0 else "goal","stroke":sidx,"vertex":j})
        flat.extend(s)
    assert [i for i in flat if i in p]==plan["order"]
    digest=hashlib.sha256(rc._encode([region,title,plan["order"],strokes,manual,penalty,sorted(confirmed)])).hexdigest()
    route={"schema":rc.SCHEMA,"source":"local-route-draft","route_id":digest,"version":"1","name":title,"region":region,
           "coord_frame":rc.NATIVE,"strokes":strokes,
           "provenance":{"url":"local://staratlas/easy-route","revision":"local-warp-v1:"+digest,
                         "retrieved_at":now or datetime.now(timezone.utc).isoformat(),"author":"","rights":"Local navigation-only route.",
                         "geometry_status":"verified_exact","source_warnings":[],"source_kind":"local recommendation",
                         "selected_poi_ids":list(plan["order"]),"source_record_sha256":digest,"method":"manual-warp-distance-proxy",
                         "navigation_note":"Explicit manual warp anchors; no estimated time, collision, unlock or completion guarantee.",
                         "goal_count":len(ids),"anchor_count":len(manual),"point_roles":roles,"manual_warps":manual,
                         "confirmed_warp_ids":sorted(confirmed),"warp_access_assumption":"user confirmed manual warp from current position",
                         "warp_penalty_equivalent_m":penalty,"moving_m":plan["moving_m"],"cost_proxy":plan["cost"],
                         "baseline_m":baseline["distance"],"manual_warp_schema":SCHEMA}}
    entry=rc.validate(route)
    assert not entry["warnings"] and entry["vertices"]==len(ids)+len(manual)
    validate_manual_warp_payload(route,by_id,area,in_bounds)
    return {"route":route,"goal_ids":plan["order"],"goal_count":len(ids),"anchor_count":len(manual),
            "manual_warps":manual,"breaks":breaks,"moving_m":plan["moving_m"],"cost_proxy":plan["cost"],
            "baseline_m":baseline["distance"],"legs":plan["legs"]}

_MANUAL_FIELDS=frozenset(("manual_warp_schema","manual_warps","point_roles","confirmed_warp_ids",
                         "warp_access_assumption","warp_penalty_equivalent_m","anchor_count"))
def has_manual_warp_metadata(route):
    prov=route.get("provenance",{})
    return bool(_MANUAL_FIELDS.intersection(prov) or str(prov.get("revision","")).startswith("local-warp-v1:"))

def validate_manual_warp_payload(route,by_id,area,in_bounds):
    """Validate every declared role/coordinate against the static catalog.
    Return (segment, vertex)->warp ID. No authorization or user progress mutation."""
    prov=route["provenance"]
    if not has_manual_warp_metadata(route):return {}
    def fail():raise ValueError("invalid or mismatched explicit manual warp metadata")
    if (route["source"]!="local-route-draft" or prov.get("manual_warp_schema")!=SCHEMA
            or prov.get("warp_access_assumption")!="user confirmed manual warp from current position"
            or not isinstance(by_id,dict)):fail()
    ids=prov.get("selected_poi_ids");confirmed=prov.get("confirmed_warp_ids")
    roles=prov.get("point_roles");manual=prov.get("manual_warps");penalty=prov.get("warp_penalty_equivalent_m")
    if (not isinstance(ids,list) or not 2<=len(ids)<=200 or not isinstance(confirmed,list) or not 1<=len(confirmed)<=64
            or any(not isinstance(i,str) or not i for i in ids+confirmed)
            or len(set(ids))!=len(ids) or len(set(confirmed))!=len(confirmed) or set(ids)&set(confirmed)
            or not isinstance(roles,list) or not isinstance(manual,list)
            or type(penalty) not in (int,float) or not math.isfinite(penalty) or not 0<penalty<=1_000_000):fail()
    region=route["region"];strokes=route["strokes"]
    selected_points(ids,region,by_id,area,in_bounds)
    anchors=selected_points(confirmed,region,by_id,area,in_bounds)
    if any(p.category!="teleport" for p in anchors):fail()
    expected_count=len(strokes)-1
    if (expected_count<1 or len(manual)!=expected_count or type(prov.get("goal_count")) is not int
            or prov["goal_count"]!=len(ids) or type(prov.get("anchor_count")) is not int
            or prov["anchor_count"]!=expected_count or len(roles)!=len(ids)+expected_count):fail()
    mapped={};flat=[];goals=[];moving=0.0;expected_manual=[];offset=0
    for sid,st in enumerate(strokes):
        if st.get("closed") is not False or "poi_ids" in st or "points_map" in st or (sid and len(st["points"])<2):fail()
        prior=None
        for j,xy in enumerate(st["points"]):
            if offset>=len(roles):fail()
            row=roles[offset]
            is_anchor=bool(sid and j==0)
            want="manual_warp_anchor" if is_anchor else "goal"
            if (not isinstance(row,dict) or set(row)!={"point_id","role","stroke","vertex"}
                    or type(row.get("stroke")) is not int or type(row.get("vertex")) is not int
                    or row["stroke"]!=sid or row["vertex"]!=j or row["role"]!=want):fail()
            pid=row["point_id"]
            if not isinstance(pid,str) or pid not in (confirmed if is_anchor else ids):fail()
            p=by_id[pid]
            if xy!=[p.native_px,p.native_py]:fail()
            if prior is not None:moving+=math.hypot(p.world_x-prior.world_x,p.world_z-prior.world_z)
            prior=p
            if is_anchor:
                if not flat or offset+1>=len(roles) or not isinstance(roles[offset+1],dict) or roles[offset+1].get("role")!="goal":fail()
                label=p.name_ko or p.name
                expected_manual.append({"from_goal_id":flat[-1],"warp_id":pid,"warp_name":label,
                   "warp_source_name":p.name,"to_goal_id":roles[offset+1].get("point_id"),
                   "stroke_index":sid,"vertex_index":offset,"manual":True})
                mapped[sid,j]=pid
            else:goals.append(pid)
            flat.append(pid);offset+=1
    if offset!=len(roles) or goals!=ids or manual!=expected_manual:fail()
    for item in manual:
        if type(item.get("stroke_index")) is not int or type(item.get("vertex_index")) is not int or item.get("manual") is not True:fail()
    expected_cost=moving+penalty*expected_count
    for key in ("moving_m","cost_proxy","baseline_m"):
        v=prov.get(key)
        if type(v) not in (int,float) or not math.isfinite(v) or v<0:fail()
    if (not math.isclose(prov["moving_m"],moving,abs_tol=1e-7,rel_tol=1e-12)
            or not math.isclose(prov["cost_proxy"],expected_cost,abs_tol=1e-7,rel_tol=1e-12)
            or expected_cost>=prov["baseline_m"]-1e-9):fail()
    digest=hashlib.sha256(rc._encode([region,route["name"],ids,strokes,manual,penalty,sorted(confirmed)])).hexdigest()
    if route["route_id"]!=digest or prov.get("source_record_sha256")!=digest or prov["revision"]!="local-warp-v1:"+digest:fail()
    return mapped
