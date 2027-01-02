"""Pure local interchange preview. No browser/network, database writes, or game access."""
from collections import Counter
import math, hashlib, json

REGIONS = {'valley':100000, 'felis':101000, 'chalulu':200000, 'housing':None}
SCHEMA = 'local.overlay.vibe-found.v1'
CAT = {'kibo_puzzle':{'kibo_puzzle'}, 'astraxiom':{'astraxiom'}, 'wumi':{'wumi'},
       'challenge':{'challenge','playable','exploration_challenge'}, 'elem_puzzle':{'puzzle_thunder'},
       **{k:{'chest'} for k in ('chest_gold','chest_iron','chest_wood','chest_holy')},
       **{k:{'teleport'} for k in ('tp_major','tp_minor','tp_point')},
       'reading':{'reading','letter','fine_book'}, 'viewpoint':{'viewpoint'},
       'egg':{'egg','refresh_egg'}, 'chest_daily':{'daily_chest'}, 'boss':{'boss'},
       'kibo':{'capturable_kibo','kibo_spawn'}, 'quest':{'sidequest'}, 'duel':{'sidequest'},
       **{k:{'collect'} for k in ('g_crop','g_wood','g_ore','g_flower','g_herb','g_berry')}}
PERMANENT = {'kibo_puzzle','astraxiom','wumi','challenge','playable','exploration_challenge', 'puzzle_thunder','chest','teleport','reading','letter','fine_book','viewpoint'}

def mapped_id(pid):
    prefix, sep, tail = pid.partition(':')
    if not sep: return None
    if prefix in ('100','101','200'): return 'worldmap_'+prefix+'.json:'+tail
    if prefix == 'world_reborn_pos': return prefix+'.json:'+tail
    if prefix == 'task': return pid
    return None

def match(region, row, catalog):
    pid, cat, x, y, *_ = row
    q = catalog.get(mapped_id(pid))
    if not q: return None,'unmapped_id'
    if q.area_id != REGIONS.get(region): return None,'region_mismatch'
    if q.category not in CAT.get(cat,set()): return None,'category_mismatch'
    if type(x) not in (int,float) or type(y) not in (int,float) or not math.isfinite(x) or not math.isfinite(y):return None,'invalid_coordinates'
    if math.hypot(q.native_px-x,q.native_py-y) > .08: return None,'coordinate_mismatch'
    return q,'exact_id_category_area_rounded_pixel'

def _unique(pairs):
    out={}
    for k,v in pairs:
        if k in out: raise ValueError('duplicate JSON key')
        out[k]=v
    return out

def load_snapshot(raw):
    if len(raw)>8*1024*1024: raise ValueError('too large')
    d=json.loads(raw, object_pairs_hook=_unique, parse_constant=lambda s: (_ for _ in ()).throw(ValueError('nonfinite')))
    if type(d) is not dict or set(d)!={'schema','exported_at','regions'} or d['schema']!=SCHEMA:raise ValueError('unexpected schema')
    if type(d['exported_at']) is not int or d['exported_at']<0:raise ValueError('invalid time')
    if type(d['regions']) is not dict or set(d['regions'])-REGIONS.keys():raise ValueError('unknown region')
    for region,val in d['regions'].items():
        if type(val) is not dict or set(val)!={'found','foundAt'}:raise ValueError('unexpected data')
        a,b=val['found'],val['foundAt']
        if type(a) is not list or len(a)>20000 or any(type(x) is not str or not 1<=len(x)<=200 for x in a) or len(a)!=len(set(a)):raise ValueError('invalid ids')
        if type(b) is not dict or set(b)-set(a) or any(type(x) not in (int,float) or not math.isfinite(x) or x<0 or x>d['exported_at']+60000 for x in b.values()):raise ValueError('invalid timestamps')
    return d

def preview(raw, source_maps, catalog, done=(), undone=()):
    source=load_snapshot(raw); out=[]; seen=set(); source_hash=hashlib.sha256(raw).hexdigest()
    for region,v in source['regions'].items():
        doc=source_maps.get(region,{})
        rows={}; duplicate=set()
        for row in doc.get('markers',[]):
            if row[0] in rows:duplicate.add(row[0])
            rows[row[0]]=row
        for pid in v['found']:
            row=rows.get(pid); q=None
            if pid in duplicate: reason='duplicate_source_id'
            elif row is None:reason='source_catalog_missing'
            elif pid in doc.get('respawnPin',{}) or row[1] in doc.get('respawn',{}): reason='respawning_excluded'
            else:
                q,reason=match(region,row,catalog)
                if q:
                    if q.category not in PERMANENT:reason='not_permanent_completion'
                    elif q.id in undone:reason='local_undone_conflict'
                    elif q.id in done:reason='already_done'
                    elif q.id in seen:reason='duplicate_target_id'
                    else:reason='review_external_unverified';seen.add(q.id)
            out.append({'region':region,'source_id':pid,'poi_id':q.id if q else None,'reason':reason,'source':'vibe_found_unverified','individually_seen':False,'source_map_version':doc.get('source'),'source_map_sha256':doc.get('_sha256'),'source_sha256':source_hash})
    return {'schema':'local.overlay.preview.v1','counts':dict(Counter(x['reason'] for x in out)),'records':out,'automatic_apply':False}

def route_preview(route, source_map, catalog, projection):
    region=route['region']; aid=REGIONS.get(region)
    if not aid or source_map.get('region')!=region:raise ValueError('unsupported region')
    rows={}; duplicates=set()
    for row in source_map['markers']:
        if row[0] in rows:duplicates.add(row[0])
        rows[row[0]]=row
    results=[]
    for i,s in enumerate(route['stops']):
        pid=s.get('p'); x,y=s['x'],s['y']; q=None
        if type(x) not in (int,float) or type(y) not in (int,float) or not (math.isfinite(x) and math.isfinite(y)) or not (0<=x<=source_map['size'] and 0<=y<=source_map['size']):raise ValueError('invalid waypoint')
        if pid and pid not in duplicates and pid in rows:
            r=rows[pid]
            if math.hypot(r[2]-x,r[3]-y)<=.08 and s.get('c')==r[1]:q,reason=match(region,r,catalog)
            else:reason='stop_marker_mismatch'
        else:reason='free_coordinate_or_missing_marker'
        # Keep exact source coordinates, never nearest-snap or invent missing POI IDs.
        wx,wz=projection.pixel_to_world(x,y)
        results.append({'index':i,'native_px':x,'native_py':y,'world_x':wx,'world_z':wz,'poi_id':q.id if q else None,'label':s.get('n',''),'reason':reason})
    return {'region':region,'area_id':aid,'name':route.get('title',''),'waypoints':results,'automatic_apply':False,'requires_review':True}
