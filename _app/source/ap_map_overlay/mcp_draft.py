"""Exact local MCP route draft artifact; no I/O or authoritative AI coordinates."""
import hashlib,json,math
from . import route_catalog as rc
from .ai_route_prompt import preview_response,_context,MAX_CANDIDATES
SCHEMA="staratlas-mcp-draft-v1"
TASK="MCP local navigation-only draft"
MAX_TEXT=65536

def _validate_fields(region,ids,breaks,title):
    if type(region) is not int or region not in rc.EXTENTS:raise ValueError("Unknown region")
    if not isinstance(ids,list) or not 1<=len(ids)<=MAX_CANDIDATES or any(not isinstance(i,str) or not i or len(i)>512 for i in ids) or len(set(ids))!=len(ids):raise ValueError("Invalid or duplicate point IDs")
    if not isinstance(breaks,list) or any(type(i) is not int or not 1<=i<len(ids) for i in breaks) or sorted(set(breaks))!=breaks:raise ValueError("Invalid segment boundaries")
    if not isinstance(title,str) or not title.strip() or len(title)>120:raise ValueError("Invalid title")

def make_draft(region,ids,breaks,title,points,area,in_bounds):
    _validate_fields(region,ids,breaks,title)
    selected=[]; geometry=[]
    for pid in ids:
        p=points.get(pid)
        if p is None or p.area_id!=region or p.id!=pid:raise ValueError("Unknown or cross-region point ID: "+pid)
        nums=[p.world_x,p.world_z,p.native_px,p.native_py]
        if any(type(v) not in (int,float) or abs(v)>10**9 or not math.isfinite(v) for v in nums):raise ValueError("Invalid point coordinates")
        if not getattr(area,"boundary_z7",None) or area.area_id!=region or not in_bounds(area,p.native_px,p.native_py):raise ValueError("Point outside verified map boundary")
        selected.append(p);geometry.append([pid,*nums])
    digest=hashlib.sha256(rc._encode([SCHEMA,region,geometry,breaks,title])).hexdigest()
    return {"schema":SCHEMA,"region":region,"ids":list(ids),"break_before":list(breaks),"title":title,"geometry_sha256":digest}

def preview_draft(text,points,areas,in_bounds,*,now=None):
    if not isinstance(text,str) or len(text.encode("utf-8"))>MAX_TEXT:raise ValueError("Draft exceeds size limit")
    doc=json.loads(text,object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
    if not isinstance(doc,dict) or set(doc)!={"schema","region","ids","break_before","title","geometry_sha256"} or doc["schema"]!=SCHEMA:raise ValueError("Invalid draft schema")
    region,ids,breaks,title=doc["region"],doc["ids"],doc["break_before"],doc["title"]
    _validate_fields(region,ids,breaks,title)
    if region not in areas:raise ValueError("Unknown map")
    actual=make_draft(region,ids,breaks,title,points,areas[region],in_bounds)
    if actual!=doc:raise ValueError("Draft geometry/version changed")
    selected=[points[i] for i in ids]
    aliases,ctx=_context(selected,region,TASK,False,bool(breaks))
    inverse={p.id:a for a,p in aliases.items()}
    seq=[]
    for i,pid in enumerate(ids):
        if i in breaks:seq.append("|")
        seq.append(inverse[pid])
    return preview_response("CTX: "+ctx[:16]+"\nROUTE: "+" ".join(seq),
         pois=selected,region=region,expected_context=ctx,poi_by_id=points,area=areas[region],
         in_bounds=in_bounds,title=title,task=TASK,allow_breaks=bool(breaks),now=now)
