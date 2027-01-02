"""Bounded public static map view; no database, progress, Qt, CV or network import."""
from dataclasses import dataclass
from pathlib import Path
import base64,gzip,io,json,math,re,stat
from . import route_catalog as rc
from .localization_ko import poi_label,map_display_label

ROOT=Path(__file__).resolve().parents[1]
REGIONS={100000:("xysg","새싹 골짜기"),101000:("fls","펠리스 성방"),200000:("xll","샬루루 마을")}
CATEGORIES={"kibo_puzzle","chest","daily_chest","astraxiom","wumi","egg","refresh_egg","boss",
    "challenge","exploration_challenge","puzzle_thunder","playable","capturable_kibo","kibo_spawn",
    "viewpoint","reading","fine_book","letter","sidequest","commission","collect","teleport"}
MAX_STATIC=32*1024*1024
@dataclass(frozen=True)
class StaticPoint:
    id:str
    area_id:int
    category:str
    name:str
    name_ko:str
    world_x:float
    world_z:float
    native_px:float
    native_py:float
    group_id:str=""
    species:tuple=()

@dataclass(frozen=True)
class StaticArea:
    area_id:int
    width:int
    height:int
    boundary_z7:tuple

def safe_path(path):
    """Reject symbolic links and Windows reparse points at every path component."""
    path=Path(path).absolute()
    for p in reversed((path,*path.parents)):
        s=p.lstat()
        if stat.S_ISLNK(s.st_mode) or getattr(s,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400):
            raise ValueError("Linked/reparse path refused")
    return path

def read_bounded(path,maximum):
    path=safe_path(path)
    if not path.is_file():raise ValueError("Expected regular file")
    with path.open("rb") as stream: raw=stream.read(maximum+1)
    if len(raw)>maximum:raise ValueError("File size limit")
    return raw

def json_bytes(raw):
    return json.loads(raw,object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)

def _finite(v):
    return type(v) in (int,float) and abs(v)<=10**9 and math.isfinite(v)

def in_bounds(area,x,y):
    if not _finite(x) or not _finite(y) or not (0<=x<area.width and 0<=y<area.height):return False
    pts=area.boundary_z7
    if len(pts)<3:return False
    # Existing map boundary stored in Z7 space; village native map has 3072 offset.
    if area.area_id==200000:x+=3072;y+=3072
    inside=False
    for (ax,ay),(bx,by) in zip(pts,pts[1:]+pts[:1]):
        cross=(x-ax)*(by-ay)-(y-ay)*(bx-ax)
        if abs(cross)<=1e-7 and min(ax,bx)-1e-9<=x<=max(ax,bx)+1e-9 and min(ay,by)-1e-9<=y<=max(ay,by)+1e-9:return False
        if (ay>y)!=(by>y) and x<(bx-ax)*(y-ay)/(by-ay)+ax:inside=not inside
    return inside

def _projection(d,wx,wz):
    width,height=d["width"],d["height"]
    scale=width/float(d["scene_size"][0])
    dx,dz=wx-float(d["map_offset"][0]),wz-float(d["map_offset"][1])
    a=math.radians(float(d["map_rotation"]));c,s=math.cos(a),math.sin(a)
    return width/2.0+scale*(c*dx+s*dz),height/2.0-scale*(c*dz-s*dx)

def _official_goals(root):
    raw=read_bounded(root/"raw_apbm/maps/poi/region-exploration-data.js",2*1024*1024).decode("utf-8")
    m=re.search(r"RegionExplorationData\s*=\s*(\{.*\})\s*;?\s*$",raw,re.S)
    if not m:raise ValueError("Unsupported static exploration source")
    out={}
    for subregs in json_bytes(m.group(1)).get("maps",{}).values():
        for sr in subregs:
            for goal in sr.get("goals",[]):
                for p in goal.get("points",[]):
                    if p.get("id"):out[str(p["id"])]=str(p.get("name") or "").strip()
    return out

def _payload(root,region):
    raw=read_bounded(root/f"raw_apbm/maps/poi/tc-{region}.js",2*1024*1024).decode("utf-8")
    m=re.search(r'receive\(\s*"[^"]+"\s*,\s*"([^"]+)"\s*\)',raw)
    if not m:raise ValueError("Unsupported static POI source")
    compressed=base64.b64decode(m.group(1),validate=True)
    with gzip.GzipFile(fileobj=io.BytesIO(compressed)) as stream:raw=stream.read(MAX_STATIC+1)
    if len(raw)>MAX_STATIC:raise ValueError("Expanded static map size limit")
    return json_bytes(raw)

# Pure shared static-map rules mirrored from database.py; no runtime import.
_COLLECT_EXCLUDED_NAMES = frozenset({"树根障碍", "巨石", "焰哞哞的红果", "巨大金麦"})

def split_kibo_species(name: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(s.strip() for s in re.split(r"[、,，/+]+", name) if s.strip()))

def _clean_poi_name(category: str, raw_name: str, cat_label: str) -> str:
    """Strip unpacker internal IDs ('玩法 10231', '观景点 · GJ11028', '采集物 2200088', '1') for pure native labels."""
    name = raw_name.strip()
    if not name or name.isdigit():
        return cat_label if (cat_label and not cat_label.isdigit()) else "探索点"
    if category == "refresh_egg" or name == "奇波蛋刷新候选":
        return "奇波蛋"
    if category == "daily_chest" or name == "宝箱刷新候选":
        return "宝箱（刷新点）"
    name = name.replace("-测试玩法", "")
    # Strip trailing '· GJ11028' or numeric IDs like '玩法 10136' / '采集物 1300314'
    name = re.sub(r"\s*[·\-]\s*[A-Za-z]{1,4}\d{3,}$", "", name).strip()
    if re.match(r"^([^\d]+?)\s*\d{2,}$", name):
        prefix = re.sub(r"\s*\d{2,}$", "", name).strip()
        if prefix in ("玩法", "实体", "点位", "机关", "交互点"):
            return cat_label if (cat_label and not cat_label.isdigit()) else "机关挑战"
        return prefix
    return name

def _keep_sidequest_starts(pois: list[StaticPoint]) -> list[StaticPoint]:
    steps_by_task: dict[tuple[int, str], list[tuple[str, int]]] = {}
    for index, poi in enumerate(pois):
        if poi.group_id != "sidequest":
            continue
        parts = poi.id.split(":", 2)
        if len(parts) == 3 and parts[0] == "task" and parts[1]:
            steps_by_task.setdefault((poi.area_id, parts[1]), []).append((parts[2], index))

    discard = set()
    for steps in steps_by_task.values():
        try:
            _, start = min(steps, key=lambda step: int(step[0]))
        except ValueError:
            _, start = min(steps)  # Textual step labels use lexical order within this task.
        discard.update(index for _, index in steps if index != start)
    return [poi for index, poi in enumerate(pois) if index not in discard]

class StaticCatalog:
    def __init__(self,root=ROOT):
        self.root=Path(root)
        self._cache={}
        self._goals=None
        self._boundaries=None
    def get(self,region):
        if type(region) is not int or region not in REGIONS:raise ValueError("Unknown outdoor region")
        if region not in self._cache:self._cache[region]=self._load(region)
        return self._cache[region]
    def _load(self,region):
        if self._goals is None:self._goals=_official_goals(self.root)
        if self._boundaries is None:
            self._boundaries=json_bytes(read_bounded(self.root/"raw_apbm/assets/game_boundary.json",1024*1024))["regions"]
        d=json_bytes(read_bounded(self.root/f"native_atlas/{region}/map.json",1024*1024))
        if d["area_id"]!=region or d["width"]!=rc.EXTENTS[region] or d["height"]!=rc.EXTENTS[region]:
            raise ValueError("Unsupported map projection")
        key,_=REGIONS[region]
        boundary=tuple(tuple(map(float,p)) for p in self._boundaries[key])
        area=StaticArea(region,d["width"],d["height"],boundary)
        result=[]
        for pt in _payload(self.root,region)["points"]:
            raw=pt.get("raw") if isinstance(pt.get("raw"),dict) else {}
            cat=str(pt.get("category") or "");name=str(pt.get("displayName") or "").strip()
            pid=str(pt["id"])
            if raw.get("isstory")==1:continue
            if cat=="collect" and name=="金质宝箱":cat="chest"
            if cat not in CATEGORIES or "-测试玩法" in name:continue
            if cat=="playable" and pid not in self._goals and re.fullmatch(r"玩法\s*\d+",name):continue
            if cat=="teleport" and (raw.get("initStatus")==1 or name=="传送点" and pid not in self._goals):continue
            if cat=="collect" and (raw.get("initStatus")==1 or name in _COLLECT_EXCLUDED_NAMES or re.fullmatch(r"采集物\s*\d+",name)):continue
            xyz=pt.get("xyz")
            if not isinstance(xyz,list) or len(xyz)<3 or any(not _finite(v) for v in xyz[:3]):continue
            wx,wz=float(xyz[0]),float(xyz[2]);x,y=_projection(d,wx,wz)
            goal=self._goals.get(pid,"")
            raw_name=goal if cat=="playable" and goal and not re.fullmatch(r"玩法\s*\d+",goal) else name or str(pt.get("categoryLabel") or cat).strip()
            cat_label="宝箱" if cat=="chest" else str(pt.get("categoryLabel") or cat).strip()
            name=_clean_poi_name(cat,raw_name,cat_label)
            display=poi_label(region,pid,cat,name,pt)
            if display==name:display=map_display_label(cat,name)
            group="sidequest" if cat in ("sidequest","commission") else "capturable_kibo" if cat in ("capturable_kibo","kibo_spawn") else cat
            species=split_kibo_species(name) if group=="capturable_kibo" else ()
            result.append(StaticPoint(pid,region,cat,name,display,wx,wz,x,y,group,species))
        result=_keep_sidequest_starts(result)
        if len({p.id for p in result})!=len(result):raise ValueError("Duplicate static POI IDs")
        return area,tuple(result)
