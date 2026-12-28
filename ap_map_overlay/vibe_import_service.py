"""Local external Vibe preview and optional explicitly confirmed profile import; no network or game interaction."""
from pathlib import Path
import hashlib,json,time,uuid
from datetime import datetime, timezone
from . import profiles
from .localization_ko import area_label
from copy import deepcopy
from .vibe_adapter import preview,REGIONS

BASE_COMMIT='889d12ab30915cdc1c5a421e8ea9bd89ca0319b8'
SOURCE_VERSION='CN-PC-3217420'
MAP_HASHES={
'valley':'9b90baadc302c46c6e766c15040f84576538a4d8c828057c7ec0772426df5461',
'felis':'e852e36311866eeb037914a812b5b2ef72d624b20a1921d1834ab0ab1543a859',
'chalulu':'799c772230dc665c44c7b6bc317949c351756de9ffd022f860800151a4e9a073',
'housing':'400345171f0355e103e39bd38fbf81eb739fa55726e33e3b0ad09635a4644e6b'}
def region_display_label(db,region):
    aid=REGIONS.get(region)
    area=db.areas.get(aid)
    if area is not None:return area_label(aid,area.name)
    return '하우징 (미지원 지역)' if region=='housing' else region
REASON_LABELS={'review_external_unverified':'이관 검토 후보 (외부 미검증)','already_done':'현재 프로필 완료','local_undone_conflict':'현재 미완료 기록과 충돌','respawning_excluded':'재생성 지점 제외','not_permanent_completion':'영구 완료 대상 아님','unmapped_id':'대응 ID 없음','coordinate_mismatch':'좌표 불일치','category_mismatch':'분류 불일치','region_mismatch':'지역 불일치','source_catalog_missing':'원본 지도 ID 없음','duplicate_source_id':'원본 ID 중복','duplicate_target_id':'대상 ID 중복','invalid_coordinates':'잘못된 좌표'}

def _read_bounded(path,limit):
    if not path.is_file() or path.stat().st_size>limit:raise ValueError('파일이 없거나 크기 제한을 초과했습니다.')
    with path.open('rb') as f:raw=f.read(limit+1)
    if len(raw)>limit:raise ValueError('파일 크기 제한을 초과했습니다.')
    return raw

def load_maps(folder):
    """Accept only known local immutable snapshot with exact hash, no recursive unknown file reads."""
    folder=Path(folder)
    options=(folder,folder/'data',folder/'assets'/'data',folder/'assets')
    d=next((x for x in options if all((x/(r+'.json')).is_file() for r in MAP_HASHES)),None)
    if d is None: raise ValueError('Vibe 지도 데이터 폴더(data)를 선택하세요. valley/felis/chalulu/housing.json이 필요합니다.')
    out={}
    for region,digest in MAP_HASHES.items():
        raw=_read_bounded(d/(region+'.json'),2*1024*1024)
        if hashlib.sha256(raw).hexdigest()!=digest:raise ValueError('지원하지 않는 Vibe 지도 버전입니다. 원본 데이터 검증이 필요합니다.')
        v=json.loads(raw)
        if v.get('region')!=region or v.get('source')!=SOURCE_VERSION or type(v.get('markers')) is not list:raise ValueError('지도 자료 형식이 일치하지 않습니다.')
        v['_sha256']=digest;out[region]=v
    return out

def preview_file(db,path,map_folder):
    raw=_read_bounded(Path(path),8*1024*1024)
    maps=load_maps(map_folder)
    with db._lock:
        # Copy only mapping references and completion keys while protected by existing DB lock.
        catalog=dict(db.poi_by_id)
        done=set(db.done_map); undone=set(db.verified_undone)
        profile=db.active_profile_id; revision=db.state_version
    result=preview(raw,maps,catalog,done,undone)
    # Digest on exact native mapping fields, not user state. Revision is not a promise of KR version equality.
    catalog_fingerprint=hashlib.sha256(json.dumps([[p.id,p.area_id,p.category,p.native_px,p.native_py] for p in sorted(catalog.values(),key=lambda p:p.id)],separators=(',',':'),allow_nan=False).encode()).hexdigest()
    result.update(source_map_version=SOURCE_VERSION,source_map_sha256=MAP_HASHES,target_catalog_sha256=catalog_fingerprint,
                  target_base_commit=BASE_COMMIT,profile_id=profile,state_version=revision,source_version_verified=False,
                  apply_supported=True, snapshot_sha256=hashlib.sha256(raw).hexdigest())
    # Display aliases are additive and do not affect mapping.
    for row in result['records']:
        poi=catalog.get(row['poi_id'])
        row['name_ko']=(getattr(poi,'name_ko','') or poi.name) if poi else ''
    return result


def _fingerprint(result):
    # Entire preview binds exact mapping, source bytes and captured profile state.
    return hashlib.sha256(json.dumps(result,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()

def apply_confirmed(db,path,map_folder,previous,*,accepted=False):
    """User-reviewed external checked state only, never individually verified or auto-history."""
    if accepted is not True:raise ValueError('Vibe 기록을 완료로 가져오는 데 동의해야 합니다.')
    with db._lock:
        current=preview_file(db,path,map_folder)
        if _fingerprint(current)!=_fingerprint(previous):raise ValueError('파일, 지도 자료 또는 현재 진행 기록이 변경되었습니다. 미리보기를 다시 실행하세요.')
        candidates=[r for r in current['records'] if r['reason']=='review_external_unverified']
        if not candidates:raise ValueError('새 완료 후보가 없습니다.')
        before=deepcopy(db._payload())
        backup=db.state_file.with_name(f"{db.state_file.stem}.vibe-import-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:8]}.json")
        db._atomic_json(backup,before)
        profile_backup=backup.with_name(backup.stem+'.profile.json')
        settings=deepcopy(db._saved_settings())
        progress={k:deepcopy(before[k]) for k in ('done_map','verified_undone','auto_history','daily_chest_reset_key')}
        db._atomic_json(profile_backup,{'schema':profiles.SCHEMA,'version':profiles.VERSION,'name':db._names[db.active_profile_id],'settings':settings,'progress':progress})
        payload=deepcopy(before); done=payload['done_map'];now=time.time()
        for row in candidates:
            pid=row['poi_id'];poi=db.poi_by_id[pid]
            if pid in done or pid in payload['verified_undone'] or pid in db._daily_ids:raise ValueError('대상 지점 상태가 충돌합니다.')
            done[pid]={'poi_id':pid,'source':'external_vibe_reviewed','ts':now,'name':poi.name,'category_label':poi.category_label,'area_id':poi.area_id,'distance_m':None,
                'external_provenance':{'origin':'Vibe local found snapshot','source_id':row['source_id'],'source_region':row['region'],'source_map_version':row['source_map_version'],'source_map_sha256':row['source_map_sha256'],'snapshot_sha256':row['source_sha256'],'target_catalog_sha256':current['target_catalog_sha256'],'individually_seen':False,'source_version_verified':False,'user_accepted_external_completion':True}}
        db._write_progress(payload);db.done_map=done;db._invalidate()
        return {'imported':len(candidates),'backup':str(backup),'profile_backup':str(profile_backup)}
