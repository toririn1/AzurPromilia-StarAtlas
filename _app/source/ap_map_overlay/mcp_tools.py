"""Minimal read-only StarAtlas MCP tool surface. No game/live state or write API."""
from pathlib import Path
import re,json
from . import route_catalog as rc
from .mcp_static_catalog import StaticCatalog,REGIONS,CATEGORIES,safe_path,in_bounds
from .mcp_draft import make_draft,preview_draft
from . import build_lineage as identity

MAX_LIST=100
MAX_INDEX_ROWS=1000
def integer(minimum,maximum):return {"type":"integer","minimum":minimum,"maximum":maximum}
def string(maximum):return {"type":"string","maxLength":maximum}
REGION={"type":"integer","enum":list(REGIONS)}
def schema(props,required=()):
    return {"type":"object","properties":props,"required":list(required),"additionalProperties":False}
PAGING={"offset":integer(0,100000),"limit":integer(1,MAX_LIST)}
TOOLS=[
 ("get_fork_status","Read declared build identity for the explicitly selected manifest only; never claims installed app state.",schema({})),
 ("get_modding_guide",identity.NOTICE_KO+" Read-only guidance before modifying source.",schema({})),
 ("list_regions","List outdoor static map regions and exact POI category counts.",schema({})),
 ("search_points","Search static public POIs by region, optional category and name/species. Paginated; no progress or player data.",
  schema({"region":REGION,"category":{"type":"string","enum":sorted(CATEGORIES)},"query":string(120),**PAGING},("region",))),
 ("list_routes","Search metadata in the explicitly enabled local catalog only; no file path arguments.",
  schema({"source":string(128),"region":REGION,"query":string(120),**PAGING})),
 ("get_route","Validate and return one selected catalog route's metadata, segment counts and existing source IDs (when at most 500).",
  schema({"key":{"type":"string","pattern":"^[0-9a-f]{64}$"}},("key",))),
 ("create_route_draft","Return a local navigation-only JSON draft for manual paste into StarAtlas MCP draft preview; no save, activation, loop or completion. Existing point IDs only.",
  schema({"region":REGION,"ids":{"type":"array","minItems":1,"maxItems":200,"uniqueItems":True,"items":string(512)},
          "break_before":{"type":"array","maxItems":19,"uniqueItems":True,"items":integer(1,199)},"title":string(120)},("region","ids","title")))
]
SCHEMAS={name:sc for name,desc,sc in TOOLS}

def tool_list(version):
    out=[]
    for name,desc,sc in TOOLS:
        item={"name":name,"description":desc,"inputSchema":sc}
        if version=="2025-11-25":item["annotations"]={"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False}
        out.append(item)
    return out

def _validate(v,sc):
    typ=sc["type"]
    if typ=="object":
        if not isinstance(v,dict) or set(v)-set(sc["properties"]) or set(sc["required"])-set(v):raise ValueError("Unexpected or missing arguments")
        for k,x in v.items():_validate(x,sc["properties"][k])
    elif typ=="integer":
        if type(v) is not int or v<sc.get("minimum",v) or v>sc.get("maximum",v):raise ValueError("Invalid integer")
    elif typ=="string":
        if not isinstance(v,str) or len(v)>sc.get("maxLength",1024) or "pattern" in sc and not re.fullmatch(sc["pattern"],v):raise ValueError("Invalid string")
    elif typ=="array":
        if not isinstance(v,list) or not sc.get("minItems",0)<=len(v)<=sc.get("maxItems",200):raise ValueError("Invalid array length")
        for x in v:_validate(x,sc["items"])
        if sc.get("uniqueItems") and len(set(v))!=len(v):raise ValueError("Duplicate array entries")
    if "enum" in sc and v not in sc["enum"]:raise ValueError("Unsupported value")

class CatalogView:
    def __init__(self,index_path=None):
        self.root=None
        if index_path:
            p=safe_path(Path(index_path))
            if p.name!="index.json" or not p.is_file():raise ValueError("Select catalog index.json at startup")
            self.root=p.parent
            self._index()
    def _index(self):
        if self.root is None:raise ValueError("No local catalog enabled; restart with --catalog-index")
        safe_path(self.root/"index.json")
        idx=rc.read_index(self.root)
        if len(idx["entries"])>MAX_INDEX_ROWS:raise ValueError("Catalog entry limit")
        for key,e in idx["entries"].items():
            if not isinstance(key,str) or not rc.HEX.fullmatch(key) or not isinstance(e,dict) or e.get("key")!=key:raise ValueError("Invalid catalog entry")
            if type(e.get("region")) is not int or e["region"] not in REGIONS:raise ValueError("Invalid catalog region")
            for f in ("source","name","route_id","version"):
                if not isinstance(e.get(f),str) or len(e[f])>2048:raise ValueError("Invalid catalog metadata")
            if not isinstance(e.get("provenance"),dict):raise ValueError("Invalid provenance")
            for f in ("vertices","strokes"):
                if type(e.get(f)) is not int or not 1<=e[f]<=rc.MAX_POINTS:raise ValueError("Invalid counts")
        return idx
    @staticmethod
    def metadata(e):
        author=e["provenance"].get("author","")
        return {k:e[k] for k in ("key","source","route_id","version","name","region","vertices","strokes")}|{
            "author":author[:256] if isinstance(author,str) else "",
            "review_required":bool(e.get("warnings")) or e["provenance"].get("geometry_status")!="verified_exact"}
    def list(self,args):
        idx=self._index(); q=args.get("query","").casefold();source=args.get("source");region=args.get("region")
        rows=[self.metadata(e) for e in idx["entries"].values()]
        rows=[e for e in rows if (source is None or e["source"]==source) and (region is None or e["region"]==region)
              and (not q or q in " ".join((e["name"],e["author"],e["route_id"])).casefold())]
        return page(sorted(rows,key=lambda e:(e["source"],e["name"],e["key"])),args)
    def get(self,key):
        idx=self._index()
        if key not in idx["entries"]:raise ValueError("Unknown catalog key")
        safe_path(self.root/"routes");safe_path(self.root/"routes"/(key+".json"))
        route,e=rc.load_selected(self.root,idx,key)
        out=self.metadata(e)
        out["segment_lengths"]=[len(s["points"]) for s in route["strokes"]]
        # No full third-party route bodies or free geometry transferred.
        out["source_ids"]=[s.get("poi_ids",[]) for s in route["strokes"]] if e["vertices"]<=500 else None
        selected=route["provenance"].get("selected_poi_ids")
        if route["source"]=="ai-user-draft" and isinstance(selected,list) and len(selected)<=500 and all(isinstance(x,str) and len(x)<=512 for x in selected):out["selected_poi_ids"]=selected
        out["ids_note"]="IDs omitted above 500 vertices; no full geometry shared."
        return out

def page(rows,args):
    start=args.get("offset",0);limit=args.get("limit",50);end=min(start+limit,len(rows))
    return {"items":rows[start:end],"total":len(rows),"next_offset":end if end<len(rows) else None}

class ToolCore:
    def __init__(self,catalog_index=None,static=None,build_manifest=None):
        self.static=static or StaticCatalog()
        self.catalog=CatalogView(catalog_index)
        self.manifest_selected=build_manifest is not None
        self.declared_lineage=None
        if build_manifest is not None:
            # A startup-selected metadata file, not a tool-provided path.
            from . import portable_delta as delta
            p=safe_path(Path(build_manifest))
            if p.name!=delta.BUILD:raise ValueError("Select BUILD_PROVENANCE.json only")
            m=delta._read(p);delta.provenance(m)
            self.declared_lineage=identity.manifest_lineage(m,legacy=True)
    def call(self,name,args):
        if name not in SCHEMAS:raise ValueError("Unknown tool")
        _validate(args,SCHEMAS[name])
        if name=="get_fork_status":
            line=self.declared_lineage
            return {"schema_version":1,"scope":"host_selected_manifest" if self.manifest_selected else "source_host",
                    "build_kind":line.kind if line else "unknown",
                    "lineage":line.as_dict() if line else None,"official_auto_update":False,
                    "installed_status":"not_checked","declared_update_policy":line.update_policy if line else "unknown",
                    "upstream":identity.OFFICIAL_REPO,"user_notice_ko":identity.NOTICE_KO,"guide":"FORKING.md"}
        if name=="get_modding_guide":
            return {"schema_version":1,"user_notice_ko":identity.NOTICE_KO,"guide":"FORKING.md","agent_contract":"AGENTS.md",
                    "steps_ko":["별도 소스 작업 폴더를 만들고 기존 변경과 기록을 백업합니다.",
                       "공식 유지보수 옵션 없이 개발·개조판을 빌드합니다.",
                       "원본 SHA와 변경 내역을 비교해 필요한 변경만 병합하고 격리 테스트합니다.",
                       "공식판 복귀는 별도 설치와 사용자 확인을 거칩니다."],
                    "automatic_fork_channel_supported":False,"manual_upstream_merge_supported":True,
                    "writes":False,"installed_status":"not_checked"}
        if name=="list_regions":
            regions=[]
            for rid,(_,label) in REGIONS.items():
                _,points=self.static.get(rid);cats={}
                for p in points:cats[p.category]=cats.get(p.category,0)+1
                regions.append({"id":rid,"name":label,"point_count":len(points),"categories":cats})
            return {"regions":regions,"static_only":True}
        if name=="search_points":
            rid=args["region"];_,points=self.static.get(rid);q=args.get("query","").casefold();cat=args.get("category")
            rows=[{"id":p.id,"region":rid,"category":p.category,"name":p.name_ko,"x":p.world_x,"z":p.world_z,
                   "native_x":p.native_px,"native_y":p.native_py}
                  for p in points if (cat is None or p.category==cat) and (not q or any(q in x.casefold() for x in (p.name,p.name_ko,*p.species)))]
            return page(sorted(rows,key=lambda p:(p["name"],p["id"])),args)
        if name=="list_routes":return self.catalog.list(args)
        if name=="get_route":return self.catalog.get(args["key"])
        if name=="create_route_draft":
            rid=args["region"];area,points=self.static.get(rid);by={p.id:p for p in points}
            artifact=make_draft(rid,args["ids"],args.get("break_before",[]),args["title"],by,area,in_bounds)
            text=json.dumps(artifact,ensure_ascii=False,separators=(",",":"))
            p=preview_draft(text,by,{rid:area},in_bounds)
            return {"draft_json":text,"points":len(p["ids"]),"strokes":p["strokes"],"straight_line_distance_m":p["distance"],
                    "note":"Paste draft JSON into StarAtlas MCP draft preview, then explicitly save. No walkability proof, no activation or completion."}
        raise ValueError("Unknown tool")
