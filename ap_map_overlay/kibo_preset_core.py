"""Opt-in, versioned Korean Kibo farming suggestions. Pure, local, no ranks.

A candidate is a conditional recommendation, not guaranteed individual stats,
spawn, route availability, kill or acquisition. Resolve only official capture
identities; never infer from icons, display names, nearby points or eggs.
"""
from dataclasses import dataclass
import json,re
from .easy_route_core import TargetGroup
from .localization_ko import kibo_source_id

VERSION="kr-1.0-post-20261217-reviewed-20261229-v1"
REVIEWED_AT="2026-12-29"
HOUSING_URLS=("https://metahub.wiki/azurpromilia/guides/kibo-jobs/",
              "https://promiliadex.com/ko/guides/homestead-kibo-jobs/",
              "https://gall.dcinside.com/mgallery/board/view/?id=azurpromilia&no=90648")
USER_SCHEMA="kibo-user-presets-v1"
MAX_CUSTOM_BYTES=65536
MAX_CUSTOM=32
MAX_CANDIDATES=12
KEY=re.compile(r"[a-z0-9_-]{1,64}")
ID=re.compile(r"[0-9]{1,12}")
REGIONS=frozenset((100000,101000,200000))

@dataclass(frozen=True)
class Candidate:
    key:str
    name:str
    species_ids:tuple[str,...]
    acquisition:str
    note:str

@dataclass(frozen=True)
class Preset:
    key:str
    kind:str
    title:str
    condition:str
    candidates:tuple[Candidate,...]
    sources:tuple[str,...]
    version:str=VERSION
    reviewed_at:str=REVIEWED_AT

@dataclass(frozen=True)
class Preview:
    candidate:Candidate
    group:TargetGroup|None
    status:str

def C(key,name,ids=(),note="",acquisition="ordinary"):
    return Candidate(key,name,tuple(str(i) for i in ids),acquisition,note)

def H(key,title,condition,*candidates):
    return Preset(key,"housing",title,condition,candidates,HOUSING_URLS)

def B(key,title,condition,sources,*candidates):
    return Preset(key,"combat",title,condition,candidates,sources)

# Exact locally cross-checked official-capture IDs only. Each source condition is
# deliberately short; no claimed ranking or work score per individual.
BUILTIN_PRESETS=(
 B("chiyo-crit","미나모토 치요","치명타 확률이 부족한 경우",
   ("https://www.gametoc.co.kr/news/articleView.html?idxno=114145",
    "https://promiliadex.com/ko/guides/minamoto-chiyo-teams/"),
   C("nightfall","나이트폴 계열",(500573,500574,500575,500360),"치명타 확률 보완; 야생 후보는 진화 전 개체도 포함."),
   C("nebula","네뷸라 이온",(), "치확이 충분하면 파티 피해 지원 후보; 진귀/알 획득 별도 확인.","information")),
 B("sharl-signs","샬레","물·빛 각인이 이미 충분한 경우",
   ("https://promiliadex.com/ko/guides/sharl-build/","https://promiliadex.com/ko/guides/team-building-guide/"),
   C("golden-ruby","골든 아루비 계열",(500932,500933),"빛 피해·치명타 피해 지원 후보. 일반 야생 지점만."),
   C("brini","보송 브리니",(),"빛 각인이 부족하면 별도 후보; 진귀 획득 조건 확인.","information")),
 B("lan-dark","난향자","치요 어둠 파티, 치명타 지원이 필요한 경우",
   ("https://promiliadex.com/ko/guides/lan-xiangzi-teams/",
    "https://gall.dcinside.com/mgallery/board/view/?id=azurpromilia&no=100256"),
   C("muan","흑백무안 계열",(500557,500558),"치명타·어둠 각인 지원 후보. 전용 대흑대백과 별개; 패치 전 수치 미사용.")),
 B("saya-wind","도산소옥","바람 각인 또는 회복 지원이 필요한 경우",
   ("https://www.gametoc.co.kr/news/articleView.html?idxno=113546","https://www.gamevu.co.kr/news/articleView.html?idxno=63024"),
   C("phantom","팬텀플라이 계열",(500043,500044,500045,500185),"바람 각인·초월 보조 후보."),
   C("sound","사운드킹개굴 계열",(500368,500369,500370),"회복·바람 각인 후보.")),
 B("luruka-water","루루카","물·빛 파티에 각인 또는 회복이 필요한 경우",
   ("https://promiliadex.com/ko/guides/team-building-guide/","https://m.gamechosun.co.kr/news/view.php?from=focus&no=228793"),
   C("water","워터킹 계열",(500002,500003,500004),"물 각인·회복 후보."),
   C("amartia","아마르티아",(),"신수 획득은 일반 야생 루프로 처리하지 않음.","information")),
 H("grow","경작","재배 선도자·실제 작업 점수를 확인하세요.",
   C("pon","폰그랑드 계열",(500516,500517,500518),"경작 후보.")),
 H("water","물주기","물주기 선도자·작업 점수를 확인하세요.",
   C("aqua","아쿠아 록·가드",(500097,500098),"물주기 후보.")),
 H("element","원소","필요한 원소와 시설별 작업 특성을 확인하세요.",
   C("aqua","아쿠아 록·가드",(500097,500098),"물 원소 후보."),
   C("muan","소흑소백·흑백무안",(500557,500558),"별도 원소 요구에 따른 후보."),
   C("fang","배냇호치·송곳호치·칼날호치",(500254,500255,500256),"일반 야생 후보.")),
 H("wood","벌목","벌목 관련 특성과 작업 점수를 확인하세요.",
   C("wood","쿠룽·천둥이",(500135,500576),"일반 야생 대안."),
   C("yak","썬더야크",(500082,),"보스 지점. 일반 파밍 루프와 분리.","boss")),
 H("mine","채굴","채굴 선도자·직감 및 필요한 시설 수를 확인하세요.",
   C("sapphire","사파인·사파호른·사파이널",(500713,500714,500715),"일반 야생 후보."),
   C("yak","썬더야크",(500082,),"보스 지점. 일반 파밍 루프와 분리.","boss")),
 H("sitter","시터","부화·급식·목장 용도에 따라 작업 점수와 특성을 확인하세요.",
   C("cat","스타냥·루나냥",(500117,500118),"시터 후보."),
   C("airball","에어볼",(500371,),"초기 대안."),
   C("griffon","부리폰 계열",(),"획득 경로 상충; 현재 지도 ID 확인 불가.","information")),
 H("ignite","점화","제련 재능과 실제 작업 점수를 확인하세요.",
   C("flame","아키·일랑·염표",(500214,500215,500216),"일반 야생 후보."),
   C("power","파자돈·파워돈",(500812,500813),"일반 야생 후보."),
   C("powerboss","파워킹",(500814,),"보스 지점. 일반 파밍 루프와 분리.","boss")),
 H("craft","수작업","방직·가죽·연마 재능과 필요한 가공품을 확인하세요.",
   C("roll","슈리·롤리·롤리온",(500247,500248,500249),"수작업 후보."),
   C("monkey","훔훔숭이·꼬리숭이",(500129,500130),"일반 야생 후보."),
   C("bat","쫑긋뱃·힙합뱃·스마일뱃",(500179,500180,500181),"수작업·단조 후보.")),
 H("forge","단조","개별 작업 점수 우선; 최고점 파밍이 필수는 아닙니다.",
   C("bat","쫑긋뱃·힙합뱃·스마일뱃",(500179,500180,500181),"단조 후보.")),
)

def preview(preset,region,pois,*,acquisition="ordinary",identity=kibo_source_id):
    """Build preview on explicit UI action; no timer/capture/network.

    Only one acquisition class is routeable in a preview. Information and
    opposite-class candidates remain visible but cannot add a route.
    """
    if region not in REGIONS or acquisition not in ("ordinary","boss"):
        raise ValueError("지원하지 않는 지역 또는 획득 방식입니다.")
    wanted={s for c in preset.candidates if c.acquisition==acquisition for s in c.species_ids}
    hits={s:set() for s in wanted}
    category="capturable_kibo" if acquisition=="ordinary" else "boss"
    for p in pois:
        if getattr(p,"area_id",None)!=region or getattr(p,"category",None)!=category:
            continue
        pid=getattr(p,"id",None)
        if not isinstance(pid,str) or not pid:continue
        names=getattr(p,"species",()) if category=="capturable_kibo" else (getattr(p,"name",""),)
        for name in names:
            species=identity(name) if isinstance(name,str) else None
            if species in wanted:hits[species].add(pid)
    out=[]
    for c in preset.candidates:
        group=None
        if c.acquisition=="information":
            status="안내만 · 지도 지점 확인 불가"
        elif c.acquisition!=acquisition:
            status="별도 보스 선택에서 확인" if c.acquisition=="boss" else "일반 야생 선택에서 확인"
        else:
            pids=tuple(sorted(set().union(*(hits[s] for s in c.species_ids)))) if c.species_ids else ()
            status=f"지도 후보 {len(pids)}곳" if pids else "선택 지역에 확인된 지점 없음"
            if pids:
                group=TargetGroup(f"preset:{preset.key}:{c.key}:{acquisition}",c.name,pids,
                                  c.note+" · "+status+" (확정 출현·획득 아님)",c.species_ids)
        out.append(Preview(c,group,status))
    return tuple(out)

def _text(value,limit):
    if not isinstance(value,str) or not 1<=len(value.strip())<=limit or not value.isprintable():
        raise ValueError("사용자 추천 이름 또는 설명이 올바르지 않습니다.")
    return value.strip()

def _key(value):
    if not isinstance(value,str) or KEY.fullmatch(value) is None:raise ValueError("사용자 추천 ID 오류")
    return value

def _unique_json(pairs):
    obj={}
    for k,v in pairs:
        if k in obj:raise ValueError("중복 사용자 추천 항목")
        obj[k]=v
    return obj

def decode_custom(raw):
    """Standalone user document. Not merged into or overwritten by built-ins."""
    if not isinstance(raw,bytes) or len(raw)>MAX_CUSTOM_BYTES:raise ValueError("사용자 추천 파일 크기 오류")
    obj=json.loads(raw.decode("utf-8-sig"),object_pairs_hook=_unique_json)
    if not isinstance(obj,dict) or set(obj)!={"schema","presets"} or obj["schema"]!=USER_SCHEMA:
        raise ValueError("사용자 추천 파일 형식 오류")
    rows=obj["presets"]
    if not isinstance(rows,list) or len(rows)>MAX_CUSTOM:raise ValueError("사용자 추천 개수 오류")
    out=[];seen=set()
    for row in rows:
        if not isinstance(row,dict) or set(row)!={"key","title","condition","candidates"}:
            raise ValueError("사용자 추천 항목 오류")
        key=_key(row["key"])
        if key in seen or not key.startswith("user-"):raise ValueError("사용자 추천 ID 중복 또는 접두사 오류")
        seen.add(key);cs=[];cseen=set()
        candidates=row["candidates"]
        if not isinstance(candidates,list) or not 1<=len(candidates)<=MAX_CANDIDATES:raise ValueError("사용자 후보 개수 오류")
        for c in candidates:
            if not isinstance(c,dict) or set(c)!={"key","name","species_ids","acquisition","note"}:raise ValueError("사용자 후보 형식 오류")
            ck=_key(c["key"]);ids=c["species_ids"];acq=c["acquisition"]
            if ck in cseen or acq not in ("ordinary","boss") or not isinstance(ids,list) or not 1<=len(ids)<=12 or any(not isinstance(x,str) or ID.fullmatch(x) is None for x in ids) or len(set(ids))!=len(ids):
                raise ValueError("사용자 후보 ID 또는 획득 방식 오류")
            cseen.add(ck);cs.append(Candidate(ck,_text(c["name"],100),tuple(ids),acq,_text(c["note"],240)))
        out.append(Preset(key,"custom",_text(row["title"],100),_text(row["condition"],240),tuple(cs),(),"user-v1","사용자 지정"))
    return tuple(out)

def encode_custom(items):
    """Serialize only user presets. UI may save atomically on explicit request."""
    raw=json.dumps({"schema":USER_SCHEMA,"presets":[{"key":p.key,"title":p.title,"condition":p.condition,
        "candidates":[{"key":c.key,"name":c.name,"species_ids":list(c.species_ids),"acquisition":c.acquisition,"note":c.note} for c in p.candidates]}
        for p in items if p.kind=="custom"]},ensure_ascii=False,separators=(",",":")).encode("utf-8")
    decode_custom(raw)
    return raw
