"""Bounded local last-recommendation recovery, not permanent route save."""
from pathlib import Path
import json,math,re,uuid
from .easy_route_core import TargetGroup,union_ids,selected_points,local_route,MAX_TARGETS,GOALS
from .manual_warp_route import build,has_manual_warp_metadata
from .manual_warp_preferences import confirmed_warps
from . import route_catalog as rc

SCHEMA="staratlas.recent-route-drafts-v1"
MAX_BYTES=1024*1024
MAX_PROFILES=16
REGIONS=(100000,101000,200000)

def _key(db):
    profile=getattr(db,"active_profile_id",None)
    state=getattr(db,"state_file",None)
    if not isinstance(profile,str) or not re.fullmatch(r"default|[0-9a-f]{32}",profile) or state is None:
        raise ValueError("프로필 저장 위치를 확인할 수 없습니다.")
    return Path(state).parent/"recent_route_drafts.json",profile

def _pairs(pairs):
    out={}
    for key,value in pairs:
        if key in out:raise ValueError("중복 초안 항목")
        out[key]=value
    return out

def _load(path):
    if not path.exists():return {}
    if path.is_symlink() or not path.is_file() or path.stat().st_size>MAX_BYTES:
        raise ValueError("최근 추천 파일 형식 또는 크기 오류")
    with path.open("rb") as file:raw=file.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError("최근 추천 파일 크기 오류")
    doc=json.loads(raw.decode("utf-8"),object_pairs_hook=_pairs)
    if not isinstance(doc,dict) or set(doc)!={"schema","profiles"} or doc["schema"]!=SCHEMA:
        raise ValueError("최근 추천 파일 버전 오류")
    profiles=doc["profiles"]
    if not isinstance(profiles,dict) or len(profiles)>MAX_PROFILES or any(not re.fullmatch(r"default|[0-9a-f]{32}",k) for k in profiles):
        raise ValueError("최근 추천 프로필 오류")
    return profiles

def _text(x,maxlen,empty=False):
    if not isinstance(x,str) or len(x)>maxlen or (not empty and not x.strip()) or (x and not x.isprintable()):
        raise ValueError("초안 이름 또는 항목 오류")
    return x

def _ids(x,cap=MAX_TARGETS):
    if not isinstance(x,list) or len(x)>cap:raise ValueError("최근 추천 지점 수 오류")
    vals=tuple(_text(i,256) for i in x)
    if len(set(vals))!=len(vals):raise ValueError("중복 최근 추천 지점")
    return vals

def _integer(x,lo,hi):
    if type(x) is not int or not lo<=x<=hi:raise ValueError("최근 추천 설정 오류")
    return x

def _number(x,hi):
    if type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=hi:raise ValueError("최근 추천 거리 오류")
    return float(x)

def group_row(g):
    return {"key":g.key,"label":g.label,"ids":list(g.ids),"detail":g.detail,"species_ids":list(g.species_ids)}

def validate(db,draft,in_bounds):
    """Rebuild exact local payload against today's map. Does not mutate DB/UI."""
    keys={"route","groups","excluded","start","goal","query","warp","warps","penalty","flight","eta","rec"}
    if not isinstance(draft,dict) or set(draft)!=keys:raise ValueError("최근 추천 형식 오류")
    route=draft["route"];rc.validate(route)
    if route["source"]!="local-route-draft" or route["provenance"].get("source_kind")!="local recommendation" or route["provenance"].get("url")!="local://staratlas/easy-route":
        raise ValueError("로컬 추천 경로만 복원할 수 있습니다.")
    region=route["region"]
    if region not in REGIONS or region not in db.areas:raise ValueError("최근 추천 지역을 확인할 수 없습니다.")
    rows=draft["groups"]
    if not isinstance(rows,list) or not 1<=len(rows)<=MAX_TARGETS:raise ValueError("최근 추천 목표 오류")
    groups={}
    for r in rows:
        if not isinstance(r,dict) or set(r)!={"key","label","ids","detail","species_ids"}:raise ValueError("최근 추천 목표 형식 오류")
        key=_text(r["key"],256);ids=_ids(r["ids"])
        if key in groups or not ids:raise ValueError("최근 추천 목표 중복")
        groups[key]=TargetGroup(key,_text(r["label"],240),ids,_text(r["detail"],1024,True),_ids(r["species_ids"],128))
    all_ids=union_ids(groups.values())
    selected_points(all_ids,region,db.poi_by_id,db.areas[region],in_bounds)
    excluded=_ids(draft["excluded"])
    if not set(excluded)<=set(all_ids):raise ValueError("최근 추천 제외 지점 오류")
    included=[i for i in all_ids if i not in excluded]
    rec=draft["rec"]
    if not isinstance(rec,dict) or set(rec)!={"ids","distance","cost","method","flight"}:raise ValueError("최근 추천 순서 오류")
    order=_ids(rec["ids"])
    if len(order)<2 or set(order)!=set(included) or order[0]!=draft["start"]:raise ValueError("최근 추천 순서 또는 시작점 오류")
    if type(draft["warp"]) is not bool or type(draft["flight"]) is not bool or type(rec["flight"]) is not bool:
        raise ValueError("최근 추천 옵션 오류")
    penalty=_integer(draft["penalty"],1,10000);warps=_ids(draft["warps"],64)
    if draft["warp"] and warps and not draft["flight"] and set(warps)!=set(confirmed_warps(db,region)):
        raise ValueError("해금 이동점 선택이 변경되었습니다. 다시 추천해 주세요.")
    if draft["goal"] not in GOALS:raise ValueError("최근 추천 검색 목표 오류")
    _text(draft["query"],256,True);method=_text(rec["method"],120)
    _number(rec["distance"],1e8)
    if rec["cost"] is not None:_number(rec["cost"],1e9)
    eta=draft["eta"]
    if not isinstance(eta,list) or len(eta)!=4 or eta[0] not in ("off","fast","slow","custom"):raise ValueError("최근 추천 시간 설정 오류")
    _integer(eta[1],15,3600);_integer(eta[2],0,600);_integer(eta[3],0,600)
    now=route["provenance"]["retrieved_at"]
    plan=None
    if has_manual_warp_metadata(route):
        if not draft["warp"] or draft["flight"] or not warps:raise ValueError("최근 추천 순간이동 옵션 오류")
        plan=build(included,region,draft["start"],route["name"],db.poi_by_id,db.areas[region],in_bounds,
                   confirmed_warp_ids=warps,manual_warp_from_current=True,penalty=penalty,now=now)
        verified=plan["route"]
        if tuple(plan["goal_ids"])!=order:raise ValueError("최근 추천 순간이동 순서 변경")
        rec={"ids":list(order),"distance":plan["moving_m"],"cost":plan["cost_proxy"],"method":method,"flight":False}
    else:
        verified=local_route(list(order),region,route["name"],db.poi_by_id,db.areas[region],in_bounds,method=method,now=now)
        pts=[db.poi_by_id[i] for i in order]
        rec={"ids":list(order),"distance":sum(math.hypot(b.world_x-a.world_x,b.world_z-a.world_z) for a,b in zip(pts,pts[1:])),
             "cost":None,"method":method,"flight":rec["flight"]}
    if verified!=route:raise ValueError("지도 또는 경로 자료가 변경되었습니다. 다시 추천해 주세요.")
    return {"groups":groups,"excluded":set(excluded),"rec":rec,"plan":plan,"raw":draft}

def load_recent(db,in_bounds):
    path,profile=_key(db);raw=_load(path).get(profile)
    return validate(db,raw,in_bounds) if raw is not None else None

def save_recent(db,draft,in_bounds):
    validate(db,draft,in_bounds);path,profile=_key(db)
    profiles=_load(path)
    if profile not in profiles and len(profiles)>=MAX_PROFILES:raise ValueError("최근 추천 프로필 보관 한도")
    data=json.dumps({"schema":SCHEMA,"profiles":{**profiles,profile:draft}},ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")
    if len(data)>MAX_BYTES:raise ValueError("최근 추천 보관 용량 초과")
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_name("."+path.name+"."+uuid.uuid4().hex+".tmp")
    try:
        with tmp.open("xb") as f:f.write(data)
        tmp.replace(path)
    finally:tmp.unlink(missing_ok=True)
