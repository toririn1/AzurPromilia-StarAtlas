"""Optional private audited family index. No bundled data, no account state reads."""
from collections import Counter,defaultdict
from dataclasses import dataclass
from pathlib import Path
import hashlib,json,os,re,tempfile,base64,gzip,io
from . import route_catalog as rc
from .app_meta import resource_root,state_dir
from .mcp_static_catalog import read_bounded,MAX_STATIC
from .easy_route_core import TargetGroup,FAMILIES

INDEX_SHA="1153eec9d6ae9be0427fd439cb7809f51127bf1b4bd57841c8721e2cb888eafb"
MAX_INDEX_BYTES=256*1024
REGIONS=(100000,101000,200000)
SCOPE="private local evaluation only; no redistribution or bundled source"
HEX=re.compile("[0-9a-f]{64}")
PET=re.compile("[0-9]{1,12}")

@dataclass(frozen=True)
class Family:
    id:str
    name:str
    member_names:tuple[str,...]
    ordinary:tuple[str,...]
    lower:tuple[str,...]
    boss:tuple[str,...]
    areas:tuple[tuple[str,int],...]
    member_ids:tuple[str,...]=()

def _digest(raw):return hashlib.sha256(raw).hexdigest()
def _source_matches(raw,wanted):
    # Git autocrlf changes only CRLF in checked-out text assets; accept exact
    # audited bytes or the same audited LF representation, nothing else.
    return _digest(raw)==wanted or _digest(raw.replace(b"\r\n",b"\n"))==wanted
def _obj(raw):
    return json.loads(raw.decode("utf-8-sig"),object_pairs_hook=rc._unique,parse_constant=rc._parse_constant)
def _keys(d,keys):
    if not isinstance(d,dict) or set(d)!=set(keys):raise ValueError("계열 목록 형식이 다릅니다.")
def _ids(value,limit=2000):
    if not isinstance(value,list) or len(value)>limit or any(not isinstance(i,str) or not i or len(i)>256 for i in value) or len(set(value))!=len(value):
        raise ValueError("계열 지점 ID 형식이 올바르지 않습니다.")
    return tuple(value)
def _names(value):
    if not isinstance(value,list) or not 2<=len(value)<=8 or any(not isinstance(x,str) or not x.strip() or len(x)>120 or not x.isprintable() for x in value):
        raise ValueError("계열 이름 형식이 올바르지 않습니다.")
    return tuple(value)

def _raw_capture_join(by_id,root,source):
    ordinary=defaultdict(set);boss=defaultdict(set);areas={}
    for region in REGIONS:
        p=root/f"raw_apbm/maps/poi/tc-{region}.js"
        raw=read_bounded(p,2*1024*1024)
        if not _source_matches(raw,source["star_map_sha256"][str(region)]):
            raise ValueError("현재 지도 자료와 계열 목록의 원본 버전이 다릅니다.")
        text=raw.decode("utf-8")
        encoded=re.search(r'receive\(\s*"[^"]+"\s*,\s*"([^"]+)"\s*\)',text)
        if not encoded:raise ValueError("지도 개체 자료 형식이 다릅니다.")
        with gzip.GzipFile(fileobj=io.BytesIO(base64.b64decode(encoded.group(1),validate=True))) as stream:
            decoded=stream.read(MAX_STATIC+1)
        if len(decoded)>MAX_STATIC:raise ValueError("지도 개체 자료 크기 제한을 초과했습니다.")
        for row in _obj(decoded)["points"]:
            cat=row.get("category");pid=str(row.get("id",""))
            if cat not in ("capturable_kibo","boss"):continue
            p=by_id.get(pid)
            if p is None or p.id!=pid or p.area_id!=region or p.category!=cat:continue
            cap=row.get("capture");es=cap.get("entries",[]) if isinstance(cap,dict) else []
            if not isinstance(es,list):raise ValueError("지도 개체 자료 형식이 다릅니다.")
            for e in es:
                pet=str(e.get("petId","")) if isinstance(e,dict) else ""
                if PET.fullmatch(pet):
                    (ordinary if cat=="capturable_kibo" else boss)[pet].add(pid)
                    areas[pid]=region
    return ordinary,boss,areas

def validate_index(doc,by_id,ordinary,boss,areas):
    """Pure exact join validation, used only after audited file/source hashes."""
    _keys(doc,("schema","scope","source","families"))
    if doc["schema"]!="local-family-index-v1" or doc["scope"]!=SCOPE:raise ValueError("지원하지 않는 계열 목록입니다.")
    if not isinstance(doc["families"],list) or not 1<=len(doc["families"])<=100:raise ValueError("계열 수가 범위를 벗어났습니다.")
    result=[];seen=set()
    for f in doc["families"]:
        _keys(f,("family_id","name_ko","member_ids","names_ko","ordinary_ids","lower_ids","boss_ids","area_counts"))
        members=_ids(f["member_ids"],8);names=_names(f["names_ko"])
        if len(members)!=len(names) or not all(PET.fullmatch(i) for i in members) or f["family_id"]!=members[-1] or f["name_ko"]!=names[-1] or f["family_id"] in seen:
            raise ValueError("계열 구성 정보가 올바르지 않습니다.")
        seen.add(f["family_id"])
        all_ids=_ids(f["ordinary_ids"]);lower_ids=_ids(f["lower_ids"]);boss_ids=_ids(f["boss_ids"])
        expected=set().union(*(ordinary.get(i,set()) for i in members))
        expected_lower=set().union(*(ordinary.get(i,set()) for i in members[:-1]))
        expected_boss=boss.get(members[-1],set())
        if not all_ids or set(all_ids)!=expected or set(lower_ids)!=expected_lower or set(boss_ids)!=expected_boss:
            raise ValueError("현재 지도 지점과 계열 구성 정보가 일치하지 않습니다.")
        counts=Counter()
        for pid in all_ids:
            p=by_id.get(pid)
            if p is None or p.id!=pid or p.area_id not in REGIONS or p.area_id!=areas.get(pid) or p.category!="capturable_kibo":
                raise ValueError("일반 출현 지점 검증에 실패했습니다.")
            counts[str(p.area_id)]+=1
        for pid in boss_ids:
            p=by_id.get(pid)
            if p is None or p.id!=pid or p.area_id!=areas.get(pid) or p.category!="boss":
                raise ValueError("보스 지점 검증에 실패했습니다.")
        if not isinstance(f["area_counts"],dict) or any(type(n) is not int or n<1 for n in f["area_counts"].values()) or dict(counts)!=f["area_counts"]:
            raise ValueError("지역별 지점 수가 일치하지 않습니다.")
        result.append(Family(f["family_id"],f["name_ko"],names,all_ids,lower_ids,boss_ids,tuple(sorted(counts.items())),members))
    return tuple(sorted(result,key=lambda f:(f.name,f.id)))

def load_family_index(path,by_id,*,root=None):
    raw=read_bounded(path,MAX_INDEX_BYTES)
    if _digest(raw)!=INDEX_SHA:raise ValueError("감사로 확인한 로컬 계열 목록과 파일이 다릅니다.")
    doc=_obj(raw);_keys(doc,("schema","scope","source","families"))
    source=doc["source"]
    _keys(source,("local_vibe_sha256","crosswalk_sha256","star_manifest_sha256","star_map_sha256"))
    if any(not isinstance(source[k],str) or not HEX.fullmatch(source[k]) for k in ("local_vibe_sha256","crosswalk_sha256","star_manifest_sha256")):
        raise ValueError("계열 원본 검증 정보가 잘못되었습니다.")
    _keys(source["star_map_sha256"],[str(i) for i in REGIONS])
    if any(not isinstance(v,str) or not HEX.fullmatch(v) for v in source["star_map_sha256"].values()):raise ValueError("지도 해시가 잘못되었습니다.")
    root=Path(root) if root is not None else resource_root()
    manifest=read_bounded(root/"ap_map_overlay/static/assets/kibo_pixels/manifest.json",1024*1024)
    if not _source_matches(manifest,source["star_manifest_sha256"]):raise ValueError("현재 키보 자료와 계열 목록의 원본 버전이 다릅니다.")
    ordinary,boss,areas=_raw_capture_join(by_id,root,source)
    return validate_index(doc,by_id,ordinary,boss,areas)

def family_groups(index,region,query,by_id,*,skip_final=()):
    """All ordinary verified candidates; separate lower-only choice when different."""
    q=query.strip().casefold();out=[]
    for f in index:
        if f.id in skip_final:continue
        if q and not any(q in name.casefold() for name in f.member_names):continue
        ids=tuple(i for i in f.ordinary if i in by_id and by_id[i].id==i and by_id[i].area_id==region and by_id[i].category=="capturable_kibo")
        lower=tuple(i for i in f.lower if i in by_id and by_id[i].id==i and by_id[i].area_id==region and by_id[i].category=="capturable_kibo")
        if not ids:continue
        detail="계열: "+" → ".join(f.member_names)+f" · 일반 {len(ids)}곳 · 하위 {len(lower)}곳 · 보스 제외"
        out.append(TargetGroup("local-family:"+f.id+":all",f.name+" 계열 · 일반 출현",ids,detail,f.member_ids))
        if lower and set(lower)!=set(ids):
            out.append(TargetGroup("local-family:"+f.id+":lower",f.name+" 계열 · 하위 개체만",lower,detail,f.member_ids[:-1]))
    return out

def preference_file():return state_dir()/"family_index_preferences.json"
def remembered_index():
    try:
        with preference_file().open("rb") as f:raw=f.read(32769)
        if len(raw)>32768:return ""
        doc=_obj(raw);path=doc.get("path") if isinstance(doc,dict) else None
        return path if isinstance(path,str) and 1<=len(path)<=32767 and Path(path).is_absolute() else ""
    except (OSError,ValueError,UnicodeError):return ""
def remember_index(path):
    pref=preference_file();tmp=None
    try:
        pref.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=pref.parent,delete=False) as f:
            tmp=Path(f.name);json.dump({"path":str(path)},f,ensure_ascii=False)
        os.replace(tmp,pref)
    except OSError:pass
    finally:
        if tmp is not None:
            try:tmp.unlink(missing_ok=True)
            except OSError:pass
