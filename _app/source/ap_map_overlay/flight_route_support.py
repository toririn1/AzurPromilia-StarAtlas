"""Advisory integration of flying route cost with the existing local alias workflow."""
import json,os,tempfile
from pathlib import Path
from .ai_flight_cost import plan,compact_export,compact_terrain_export,MAX_GOALS
from .ai_route_prompt import MAX_PROMPT_CHARS
from .app_meta import resource_root,state_dir

def preference_file():
    return state_dir()/"flight_terrain_preferences.json"

def remembered_terrain():
    try:
        with preference_file().open("rb") as f:raw=f.read(32769)
        if len(raw)>32768:return ""
        d=json.loads(raw.decode("utf-8-sig"))
        value=d.get("folder") if isinstance(d,dict) else None
        return value if isinstance(value,str) and len(value)<=32767 and Path(value).is_absolute() else ""
    except (OSError,ValueError,UnicodeError):return ""

def remember_terrain(folder):
    target=preference_file();temp=None
    try:
        target.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=target.parent,delete=False) as f:
            temp=Path(f.name);json.dump({"folder":str(folder)},f,ensure_ascii=False)
        os.replace(temp,target)
    except OSError:pass
    finally:
        if temp is not None:
            try:temp.unlink(missing_ok=True)
            except OSError:pass

def load_terrain(folder,region):
    if not folder:return None,"endpoint-only: no local height raster selected"
    try:
        # Import numpy/Pillow only for explicitly selected terrain, not MCP/normal route.
        from .guide_terrain import GuideTerrain
        terrain=GuideTerrain(folder,resource_root()/"native_atlas")
        terrain.load(region)
    except (ImportError,OSError,ValueError,KeyError,TypeError):
        return None,"endpoint-only: pinned height raster missing or invalid"
    remember_terrain(folder)
    return terrain,"raster corridor proxy"

def static_rows(pois):
    if not 1<=len(pois)<=MAX_GOALS:raise ValueError("Flying mode supports 1–30 selected points")
    rows={}
    for p in sorted(pois,key=lambda p:p.id):
        if p.id in rows:raise ValueError("Duplicate static point")
        rows[p.id]={"id":p.id,"area_id":p.area_id,"world_x":p.world_x,"world_z":p.world_z,
                    "world_y":getattr(p,"world_y",None),"name_ko":p.name_ko or p.name,"name":p.name}
    return rows

def extra_prompt(base,pois,*,terrain,weight,clearance):
    rows=static_rows(pois);ids=list(rows)
    # Sparse summaries for the whole candidate set; not a declaration that
    # unlisted edges are traversable, and not an inferred segment assignment.
    if terrain is None:
        data=compact_export(rows,[ids],ascent_penalty=weight,neighbors=3)
    else:
        data=compact_terrain_export(rows,[ids],terrain_sampler=terrain,clearance=clearance,ascent_penalty=weight,neighbors=3)
    doc=json.loads(data["prompt_json"]);aliases={pid:f"A{i:03d}" for i,pid in enumerate(ids,1)}
    map_alias={a:aliases[pid] for a,pid in data["aliases"].items()}
    heights=[[map_alias[p[0]],p[-1]] for p in doc["points"]]
    costs=[[map_alias[e[0]],map_alias[e[1]],e[2]] for e in doc["neighbor_costs"]]
    header="\n비행 비용 참고 (가정치, ETA/충돌 안전 증명 아님). 앵커 y는 지면과 다름. 희소 비용에 없는 연결은 미확인. "
    extension=header+"[별칭,앵커 높이]: "+json.dumps(heights,separators=(",",":"))+"\n[출발,도착,비용]: "
    while costs and len(base+extension+json.dumps(costs,separators=(",",":")))>MAX_PROMPT_CHARS:costs.pop()
    result=base+extension+json.dumps(costs,separators=(",",":"))
    if len(result)>MAX_PROMPT_CHARS:raise ValueError("Flight prompt too long; narrow selection")
    return result

def compare_order(pois,ids,breaks,*,terrain,weight,clearance):
    rows=static_rows(pois)
    bounds=[0]+list(breaks)+[len(ids)]
    segments=[ids[a:b] for a,b in zip(bounds,bounds[1:])]
    kwargs={"terrain_sampler":terrain,"clearance":clearance} if terrain is not None else {}
    r=plan(rows,segments,ascent_penalty=weight,ai_order=segments,**kwargs)
    best=None
    if all(s["order"] is not None for s in r["segments"]):
        best=[i for s in r["segments"] for i in s["order"]]
    ai=[s["candidate_costs"].get("ai") for s in r["segments"]]
    local=[s.get("cost") for s in r["segments"]]
    return {"order":best,"breaks":list(breaks),
            "ai_cost":sum(ai) if all(x is not None for x in ai) else None,
            "local_cost":sum(local) if all(x is not None for x in local) else None,
            "terrain_status":r["terrain_status"],"legs":[leg for s in r["segments"] for leg in s["legs"]]}
