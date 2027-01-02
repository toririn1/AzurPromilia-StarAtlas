"""User-supplied Vibe public route cards only; never contacts Vibe or game state."""
from datetime import datetime, timezone
import hashlib
import json
import math
from . import route_catalog as rc

SOURCE = "vibe-user-supplied"
FRAME = "azur-vibe-cn-pc-3217420-8192-px-v1"
REGIONS = {"valley": 100000, "felis": 101000}
MAX_ROUTES = 200
MAX_TOTAL_POINTS = rc.MAX_POINTS
FIELDS = {"id","region","title","kind","memo","by","at","stops","parts"}
STOP_FIELDS = {"x","y","p","n","c"}

def _string(value, name, *, optional=False, maximum=2048):
    if not isinstance(value,str) or len(value)>maximum or (not optional and not value.strip()):
        raise ValueError("Invalid " + name)
    return value

def _keys(obj, allowed, required):
    if not isinstance(obj,dict) or set(obj)-allowed or required-set(obj):
        raise ValueError("Unrecognized or missing route fields")

def _parse(raw):
    if not isinstance(raw,bytes) or len(raw)>rc.MAX_BYTES:
        raise ValueError("Route JSON exceeds size limit")
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=rc._unique,
                      parse_constant=rc._parse_constant)

def load_vibe_shared_routes(raw, *, retrieved_at=None):
    """Input is a public-card JSON object/list selected by user, not a localStorage dump.
    Coordinate identity validated against Vibe 4.8.7 card and static map evidence.
    Public origin/user identity is not verified; author attribution is supplied only.
    """
    source_hash=hashlib.sha256(raw).hexdigest() if isinstance(raw,bytes) else ""
    doc=_parse(raw)
    rows=doc if isinstance(doc,list) else [doc]
    if not 1<=len(rows)<=MAX_ROUTES:
        raise ValueError("Invalid route count")
    stamp=retrieved_at or datetime.now(timezone.utc).isoformat()
    result=[]; seen=set(); total=0
    for row in rows:
        _keys(row,FIELDS,{"id","region","title","kind","stops"})
        rid=_string(row["id"],"id")
        title=_string(row["title"],"title")
        region=_string(row["region"],"region")
        if region not in REGIONS:
            raise ValueError("Unsupported Vibe region")
        kind=_string(row["kind"],"kind",maximum=128)
        author=_string(row.get("by",""),"author",optional=True)
        memo=_string(row.get("memo",""),"memo",optional=True)
        publication=row.get("at")
        if publication is not None and not (isinstance(publication,str) and len(publication)<=128 or type(publication) is int and 0<=publication<=10**15):
            raise ValueError("Invalid publication time")
        if rid in seen:
            raise ValueError("Duplicate route ID")
        seen.add(rid)
        stops=row["stops"]
        if not isinstance(stops,list) or not 1<=len(stops)<=rc.MAX_POINTS:
            raise ValueError("Invalid stops")
        total+=len(stops)
        if total>MAX_TOTAL_POINTS:
            raise ValueError("Combined point limit")
        breaks={0}; part_ranges=row.get("parts",[])
        # The public shared card projection does not expose parts. Accept only
        # explicit local composite boundaries in this narrow, documented form.
        if not isinstance(part_ranges,list) or len(part_ranges)>len(stops):
            raise ValueError("Invalid parts")
        for part in part_ranges:
            _keys(part,{"from"},{"from"})
            i=part["from"]
            if type(i) is not int or not 0<=i<len(stops) or i in breaks and i!=0:
                raise ValueError("Invalid part boundary")
            breaks.add(i)
        points=[]; ids=[]; labels=[]; categories=[]
        for i,stop in enumerate(stops):
            _keys(stop,STOP_FIELDS,{"x","y"})
            x,y=stop["x"],stop["y"]
            if any(type(v) not in (int,float) or not 0<=v<8192 or not math.isfinite(v) for v in (x,y)):
                raise ValueError("Invalid native pixel coordinates")
            pid=stop.get("p")
            if pid is not None: _string(pid,"source marker ID")
            label=_string(stop.get("n",""),"stop label",optional=True)
            cat=_string(stop.get("c",""),"stop category",optional=True,maximum=128)
            if i and cat.startswith("tp"):breaks.add(i)
            points.append([x,y]); ids.append(pid); labels.append(label); categories.append(cat)
        bounds=sorted(breaks)+[len(points)]
        strokes=[{"id":str(i+1),"closed":None,"points":points[a:b],
                  "points_map":points[a:b],"map_frame":FRAME,"poi_ids":ids[a:b]}
                 for i,(a,b) in enumerate(zip(bounds,bounds[1:]))]
        record_hash=hashlib.sha256(rc._encode(row)).hexdigest()
        prov={"url":"https://azur.vibeattic.com/","revision":"Vibe public-card 4.8.7 / "+record_hash,
              "retrieved_at":stamp,"author":author,"rights":"Private local reference only; no redistribution permission asserted.",
              "source_kind":"user-supplied public card","source_region":region,"category":kind,
              "source_route_id":rid,"source_record_sha256":record_hash,"source_file_sha256":source_hash,
              "source_url_note":"Generic Vibe source page only; no route-specific URL verified.",
              "source_attribution_note":"Original author and ID supplied in selected file, not independently verified.",
              "description":memo,"publication_at":publication,"source_stop_labels":labels,"source_stop_categories":categories,
              "source_poi_note":"Source IDs only; no native POI association or completion import.",
              "geometry_status":"verified_exact","source_warnings":[],
              "native_transform":{"algorithm":"axis-affine-exact-v1","source_frame":FRAME,"scale":[1,1],"offset":[0,0],
                                  "evidence":"User-selected Vibe 4.8.7 public-card format; valley/felis 8192 native pixels. Static card projection BC and exact local curated frame evidence."}}
        route={"schema":rc.SCHEMA,"source":SOURCE,"route_id":rid,"version":"card4.8.7:"+record_hash,
               "name":title,"region":REGIONS[region],"coord_frame":rc.NATIVE,"strokes":strokes,"provenance":prov}
        rc.validate(route)
        result.append(route)
    return result
