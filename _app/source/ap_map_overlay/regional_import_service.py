"""Local regional exploration import; no capture, network or automatic game interaction."""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
import hashlib, json, re, time, uuid
from pathlib import Path
from .region_progress_plan import region_plan
from .database import RAW_APBM_DIR
from . import profiles

CATEGORY_LABELS={"puzzle":"키보 퍼즐","challenge":"탐험 도전","wumi":"우미","astral":"별의 선율",
                 "teleport":"성맥 활성화","facility":"강화 시설 건설","boss":"강적 도전","photo":"촬영 포인트"}
def read_goal_table():
    p=RAW_APBM_DIR/"maps/poi/region-exploration-data.js"
    if p.stat().st_size>32*1024*1024:
        raise ValueError("지역 지도 데이터가 너무 큽니다.")
    data=p.read_bytes()
    m=re.search(r"RegionExplorationData\s*=\s*(\{.*\})\s*;?\s*$",data.decode("utf-8"),re.S)
    if not m: raise ValueError("지역 지도 데이터 형식을 확인할 수 없습니다.")
    return json.loads(m.group(1)),hashlib.sha256(data).hexdigest()

def available_regions(db):
    table,digest=read_goal_table(); out=[]
    for area_key,rs in table.get("maps",{}).items():
        aid=int(area_key.split("-")[-1]); area=db.areas.get(aid)
        if not area:continue
        aliases={s["id"]:s.get("name_ko") or str(s.get("id")) for s in area.subregions}
        for region in rs:
            groups={}
            for goal in region.get("goals",[]):
                cat=goal.get("category")
                if cat:groups[cat]=groups.get(cat,0)+1
            if groups:
                out.append({"area_id":aid,"region_id":region["id"],"name":aliases.get(region["id"],str(region["id"])),
                            "groups":groups,"goal_table_sha256":digest})
    return out

def _token(doc):
    return hashlib.sha256(json.dumps(doc,ensure_ascii=False,sort_keys=True,separators=(",",":"),allow_nan=False).encode()).hexdigest()

def _prepare_locked(db, area_id, region_id, counts, matched_confirmed, inference_accepted):
    table,digest=read_goal_table()
    matches=[r for r in table.get("maps",{}).get(f"tc-{area_id}",[]) if r.get("id")==region_id]
    if len(matches)!=1:raise ValueError("지역을 찾을 수 없거나 중복됩니다.")
    groups={}
    for g in matches[0].get("goals",[]):
        cat=g.get("category")
        if cat:groups[cat]=groups.get(cat,0)+1
    # Strict validation: every known group denominator, not just selected completed groups.
    all_match=(set(counts)==set(groups) and all(isinstance(counts[k],(list,tuple)) and len(counts[k])==2
               and all(type(x) is int for x in counts[k]) and 0<=counts[k][0]<=counts[k][1]
               and counts[k][1]==groups[k] for k in groups))
    catalog={k:{"id":v.id,"area_id":v.area_id,"category":v.category,
                 "world_xyz":[v.world_x,v.world_y,v.world_z]} for k,v in db.poi_by_id.items()}
    observation={"area_id":area_id,"region_id":region_id,"source_region_name":matches[0].get("name"),
                 "counts":counts,"evidence_ref":"manual_game_screen_counts",
                 "goal_table_sha256":digest}
    plan=region_plan(table,catalog,observation,actual_goal_table_sha256=digest,
                     existing_done=db.done_map,existing_undone=db.verified_undone,
                     version_confirmed=bool(matched_confirmed and inference_accepted and all_match))
    done=[r for r in plan["candidates"] if r["completed"] is True]
    hold=any(r["status"]=="held" and r.get("category") in groups and r["observed"][0]==r["observed"][1] for r in plan["results"])
    eligible=bool(all_match and matched_confirmed is True and inference_accepted is True and done and not hold)
    basis={"profile_id":db.active_profile_id,"state_version":db.state_version,"area_id":area_id,"region_id":region_id,
           "counts":counts,"matched_confirmed":matched_confirmed is True,"inference_accepted":inference_accepted is True,
           "goal_table_sha256":digest,"source_version_verified":False,
           "all_denominators_match":all_match,"eligible_apply":eligible,"plan":plan}
    return {**basis,"token":_token(basis)}

def preview(db,area_id,region_id,counts,matched_confirmed=False,inference_accepted=False):
    with db._lock:
        return _prepare_locked(db,area_id,region_id,counts,matched_confirmed,inference_accepted)

def apply_confirmed(db,previous):
    """Apply only a freshly recomputed preview, after dialog confirmation.
    Disk write and profile update under existing lock. No zero or uncertain records.
    """
    with db._lock:
        current=_prepare_locked(db,previous["area_id"],previous["region_id"],previous["counts"],
                                previous["matched_confirmed"],previous["inference_accepted"])
        if current["token"]!=previous.get("token"):
            raise ValueError("미리보기 이후 기록 또는 프로필이 변경되었습니다. 다시 미리보세요.")
        if not current["eligible_apply"]:
            raise ValueError("전체 분모 확인 또는 집계 추론에 대한 동의가 부족하거나 적용할 지점이 없습니다.")
        # Backup full existing state (including other profiles) using unique path, before mutation.
        before=deepcopy(db._payload())
        backup=db.state_file.with_name(f"{db.state_file.stem}.region-import-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}.json")
        db._atomic_json(backup,before)
        profile_backup=backup.with_name(backup.stem+".profile.json")
        settings=deepcopy(db._saved_settings())
        progress={k:deepcopy(before[k]) for k in ("done_map","verified_undone","auto_history","daily_chest_reset_key")}
        db._atomic_json(profile_backup,{"schema":profiles.SCHEMA,"version":profiles.VERSION,
                        "name":db._names[db.active_profile_id],"settings":settings,"progress":progress})
        payload=deepcopy(before); done=payload["done_map"]; imported=0; now=time.time()
        for row in current["plan"]["candidates"]:
            if row["completed"] is not True:continue
            pid=row["poi_id"]; poi=db.poi_by_id[pid]
            if pid in done or pid in payload["verified_undone"] or pid in db._daily_ids:
                raise ValueError("대상 지점의 진행 상태가 충돌합니다. 다시 미리보세요.")
            done[pid]={"poi_id":pid,"source":"regional_aggregate","ts":now,"name":poi.name,
                       "category_label":poi.category_label,"area_id":poi.area_id,"distance_m":None,
                       "regional_provenance":{"region_id":row["region_id"],"goal_key":row["goal_key"],
                        "category":row["region_goal_category"],"observed_count":row["observed_count"],
                        "observed_total":row["observed_total"],"goal_table_sha256":row["goal_table_sha256"],
                        "individually_seen":False,"source_version_verified":False,
                        "user_confirmed_denominators":True,"user_accepted_aggregate_inference":True,
                        "evidence_ref":"manual_game_screen_counts"}}
            imported+=1
        # Native atomic replace; in-memory state not published until disk write succeeds.
        db._write_progress(payload)
        db.done_map=done
        db._invalidate()
        return {"imported":imported,"backup":str(backup),"profile_backup":str(profile_backup),"source":"regional_aggregate"}
