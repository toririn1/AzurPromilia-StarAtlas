"""Intent-first static POI grouping and advisory local route ordering."""
from dataclasses import dataclass
from datetime import datetime,timezone
import hashlib,math,re
from . import route_catalog as rc
from .localization_ko import kibo_source_label
MAX_TARGETS=200
GOALS={"shiny":("계열 반짝런",{"capturable_kibo","kibo_spawn"}),
       "regional":("지역 순회 (심플·리셋런)",set()),
       "daily_chest":("일일 상자",{"daily_chest"}),
       "egg":("알런",{"refresh_egg"}),
       "collect":("서리·채집",{"collect"}),
       "boss":("보스",{"boss"}),"chest":("일반 보물상자",{"chest"}),
       "manual":("직접 지점 선택",None)}
# Exact existing curated catalog IDs, not generated sweep paths.
REGIONAL_SCAN_IDS={100000:frozenset(f"scan-10000{i}" for i in range(1,6)),
                   101000:frozenset(f"scan-10100{i}" for i in range(1,5))}
def regional_scan_routes(entries,region,query=""):
    q=query.strip().casefold()
    ids=REGIONAL_SCAN_IDS.get(region,())
    return sorted(((k,e) for k,e in entries.items()
                   if e.get("source")=="vibe-curated-local" and e.get("region")==region
                   and e.get("route_id") in ids and (not q or q in str(e.get("name","")).casefold())),
                  key=lambda x:x[1]["route_id"])

# Verified local Vibe 4.8.7 evolution chains and StarAtlas native static IDs,
# not spelling inference. The final boss forms are deliberately excluded.
FAMILIES={
 "nightfall":{"names":("나이트폴","나폴","nightfall"),"label":"나이트폴 계열 · 하위 개체","region":100000,
             "species":{"小夜蝠","夜蝠","影蝠"},"evo_ids":(500573,500574,500575,500360),
             "ids":(6101271,6101281,6101282,6101286,6101287,6101294,6101295,6101297,6101299,6101300),
             "route_id":"bat-valley"},
 "phantomfly":{"names":("팬텀플라이","팬플","phantomfly","phantom fly","panfl"),"label":"팬텀플라이 계열 · 하위 개체","region":100000,
               "species":{"小浮蝶","浮蝶","幻蝶"},"evo_ids":(500043,500044,500045,500185),
               "ids":(6101174,6101201,6101238,6101280,6101590,6101591,6101607,6101608,6101626,6101627,6101628,6101629,6101630,6101631,6101632,6101633,6101678,6101681),
               "route_id":"bug-valley"}}
@dataclass(frozen=True)
class TargetGroup:
    key:str
    label:str
    ids:tuple[str,...]
    detail:str=""
    species_ids:tuple[str,...]=()

def _label(p):
    text=getattr(p,"name_ko","") or p.name
    return "미확인 명칭" if re.search(r"[\u3400-\u9fff]",text) else text

def family_key(query):
    q=query.strip().casefold()
    return next((key for key,f in FAMILIES.items() if q in f["names"]),None)

def groups_for(pois,region,goal,query=""):
    if goal not in GOALS or region not in rc.EXTENTS:raise ValueError("잘못된 지역 또는 목표입니다.")
    q=query.strip().casefold()
    allowed=GOALS[goal][1]
    valid=[p for p in pois if p.area_id==region and (allowed is None or p.category in allowed)]
    groups=[]
    if goal=="shiny":
        for key,f in FAMILIES.items():
            if region!=f["region"] or q and not any(q in name.casefold() for name in f["names"]):continue
            expected={f"worldmap_100.json:{i}" for i in f["ids"]}
            ids=tuple(sorted(p.id for p in valid if p.id in expected and p.category=="capturable_kibo" and
                             bool(set(getattr(p,"species",()))&f["species"])))
            if ids:groups.append(TargetGroup("family:"+key,f["label"],ids,"정규 출현 후보 · 보스 제외",tuple(map(str,f["evo_ids"]))))
        if q and family_key(q):return groups
    buckets={}
    for p in valid:
        if goal=="manual":
            labels=[(_label(p),p.id)]
        elif goal=="shiny" and getattr(p,"species",()):
            labels=[]
            for raw in p.species:
                name=kibo_source_label(raw)
                if re.search(r"[\u3400-\u9fff]",name):name=_label(p)
                labels.append((name,raw))
        else:labels=[(_label(p),p.category+":"+_label(p))]
        for title,key in labels:
            names=(title,p.name,_label(p),*getattr(p,"species",()))
            if q and not any(q in x.casefold() for x in names if isinstance(x,str)):continue
            if goal=="manual":title+=f" · {p.world_x:.0f}, {p.world_z:.0f}"
            k=goal+":"+key
            if k not in buckets:buckets[k]=[title,set()]
            buckets[k][1].add(p.id)
    groups.extend(TargetGroup(k,title,tuple(sorted(ids))) for k,(title,ids) in sorted(buckets.items(),key=lambda x:(x[1][0],x[0])))
    return groups

def union_ids(selected):
    out=[];seen=set()
    for group in selected:
        for pid in group.ids:
            if pid not in seen:seen.add(pid);out.append(pid)
    return out

def whole_category_groups(pois,region,goal,area,in_bounds,limit=MAX_TARGETS):
    """Disjoint spatial batches, no silent truncation. Each stays within planner cap."""
    if goal not in ("shiny","collect") or not 1<=limit<=MAX_TARGETS:raise ValueError("Invalid bulk goal")
    pts=[p for p in pois if p.area_id==region and p.category in GOALS[goal][1] and in_bounds(area,p.native_px,p.native_py)]
    if not pts:return []
    parts=[]
    def split(rows):
        if len(rows)<=limit:
            parts.append(rows);return
        axis=max(("native_px","native_py"),key=lambda a:max(getattr(p,a) for p in rows)-min(getattr(p,a) for p in rows))
        rows=sorted(rows,key=lambda p:(getattr(p,axis),p.id))
        # Balanced spatial partition; every valid candidate appears exactly once.
        n=(len(rows)+1)//2
        split(rows[:n]);split(rows[n:])
    split(pts)
    name="전체 키보" if goal=="shiny" else "전체 채집물"
    return [TargetGroup(f"bulk:{goal}:{region}:{i}",name+(f" · {i+1}/{len(parts)}구역" if len(parts)>1 else ""),
                        tuple(p.id for p in rows),f"지역 전체 {len(pts)}곳 중 {len(rows)}곳 · 분할은 방문 경로가 아니라 목표 묶음")
            for i,rows in enumerate(parts)]

def selected_points(ids,region,by_id,area,in_bounds):
    if not 1<=len(ids)<=MAX_TARGETS or len(set(ids))!=len(ids):raise ValueError(f"한 경로는 최대 {MAX_TARGETS}곳입니다. 현재 {len(ids)}곳 · 목표를 줄이거나 구역을 나눠 주세요.")
    out=[]
    for pid in ids:
        p=by_id.get(pid)
        if p is None or p.id!=pid or p.area_id!=region:raise ValueError("같은 지역의 실제 지도 지점만 선택해 주세요.")
        nums=(p.world_x,p.world_z,p.native_px,p.native_py)
        if any(type(x) not in (int,float) or not math.isfinite(x) for x in nums) or not getattr(area,"boundary_z7",None) or not in_bounds(area,p.native_px,p.native_py):
            raise ValueError("지도 경계 또는 좌표 검증에 실패한 지점이 포함되어 있습니다.")
        out.append(p)
    return out

def _distance_order(seq,by_id):
    """Fixed-start nearest + bounded deterministic open-path 2-opt, no warp/terrain."""
    # Pairwise distances built once on demand. The route cap bounds memory/time;
    # symmetric distance permits constant-time reversal deltas (unlike altitude costs).
    coords={i:(by_id[i].world_x,by_id[i].world_z) for i in seq}
    distances={(a,b):math.hypot(coords[a][0]-coords[b][0],coords[a][1]-coords[b][1])
               for a in seq for b in seq}
    order=[seq[0]];remaining=set(seq[1:])
    while remaining:
        best=min(remaining,key=lambda x:(distances[order[-1],x],x))
        order.append(best);remaining.remove(best)
    def score(path):
        return sum(distances[a,b] for a,b in zip(path,path[1:]))
    baseline=order.copy();current=score(order);n=len(order)
    for _ in range(12):
        best_delta=-1e-9;best_pair=None
        for i in range(1,n-1):
            prev=order[i-1];first=order[i]
            for j in range(i+1,n):
                last=order[j]
                delta=distances[prev,last]-distances[prev,first]
                if j+1<n:
                    end=order[j+1]
                    delta+=distances[first,end]-distances[last,end]
                if delta<best_delta:
                    best_delta=delta;best_pair=(i,j)
        if best_pair is None:break
        i,j=best_pair
        candidate=order[:i]+order[i:j+1][::-1]+order[j+1:]
        cost=score(candidate)
        if cost>=current:break
        order=candidate;current=cost
    return order if current<=score(baseline) else baseline

def recommend(ids,region,start,by_id,area,in_bounds,*,flight=False,terrain=None):
    if len(ids)<2:raise ValueError("경로에는 최소 2곳의 지점이 필요합니다.")
    pts=selected_points(ids,region,by_id,area,in_bounds)
    if start not in ids:raise ValueError("유효한 시작 지점을 선택해 주세요.")
    seq=[start]+[i for i in ids if i!=start]
    if flight and len(seq)>30:raise ValueError("비행 비용은 최대 30 지점입니다.")
    if len(seq)<=30:
        from .ai_flight_cost import plan
        rows={p.id:{"id":p.id,"area_id":region,"world_x":p.world_x,"world_z":p.world_z,
                    "world_y":getattr(p,"world_y",None),"name_ko":_label(p)} for p in pts}
        opts={"terrain_sampler":terrain,"clearance":5} if flight and terrain is not None else {}
        r=plan(rows,[seq],ascent_penalty=1 if flight else 0,**opts)["segments"][0]
        if r["order"] is None:raise ValueError("높이맵 범위에서 모든 지점을 연결하지 못했습니다. 지형 참고를 끄거나 지점을 좁혀 주세요.")
        order=r["order"];cost=r["cost"]
        method="높이맵 비용 참고" if opts else "지점 고도 비용 참고" if flight else "직선거리 추천"
    else:
        order=_distance_order(seq,by_id)
        cost=None;method="직선거리 개선 추천 (근사)"
    distance=sum(math.hypot(by_id[a].world_x-by_id[b].world_x,by_id[a].world_z-by_id[b].world_z) for a,b in zip(order,order[1:]))
    return {"ids":order,"distance":distance,"cost":cost,"method":method,"flight":flight}

def local_route(order,region,title,by_id,area,in_bounds,*,method="",now=None):
    if len(order)<2:raise ValueError("최소 2곳이 필요합니다.")
    pts=selected_points(order,region,by_id,area,in_bounds)
    title=title.strip()
    if not 1<=len(title)<=120:raise ValueError("경로 이름을 입력해 주세요.")
    coords=[[p.native_px,p.native_py] for p in pts]
    digest=hashlib.sha256(rc._encode([region,order,coords,title])).hexdigest()
    r={"schema":rc.SCHEMA,"source":"local-route-draft","route_id":digest,"version":"1","name":title,
       "region":region,"coord_frame":rc.NATIVE,"strokes":[{"id":"1","closed":False,"points":coords}],
       "provenance":{"url":"local://staratlas/easy-route","revision":"local-route-v1:"+digest,
          "retrieved_at":now or datetime.now(timezone.utc).isoformat(),"author":"","rights":"Local navigation-only route.",
          "geometry_status":"verified_exact","source_warnings":[],"source_kind":"local recommendation",
          "selected_poi_ids":list(order),"source_record_sha256":digest,"method":method,
          "navigation_note":"Proposed order, not verified walkability, flight or ETA. No completion association."}}
    rc.validate(r);return r

def public_family_route(query,entries,region):
    key=family_key(query)
    if key and FAMILIES[key]["region"]==region:
        rid=FAMILIES[key]["route_id"]
        return [(k,e) for k,e in entries.items() if e.get("source")=="vibe-curated-local" and e.get("route_id")==rid and e.get("region")==region]
    return []
