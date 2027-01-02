"""Guide public community-route file adapter. Pure local preview; no network or writes."""
from __future__ import annotations
import collections, datetime, hashlib, json, math, re

GUIDE_SHA='14453041c64ae37ba36225cf7d99371132decb4ef9df85d8b4225a8f4b171a83'
ATLAS_SHA='01a20c1c5025c842723a932c7197a392e2933b1d6a4acbf0a7d8150ba358d325'
ATLAS_COMMIT='889d12ab30915cdc1c5a421e8ea9bd89ca0319b8'
MAPS={'100':100000,'101':101000,'200':200000}
PROOF={'100':(11.0,-44.0,2100.0,0.0,8192),'101':(600.0,600.0,2500.0,0.0,8192),'200':(20.0,-2.2894,350.0,180.0,2048)}
LIST_URL='https://azprguide.xyz/api/map/routes'
GUIDE_FRAME='promilia-guide-uv10000-v1'
NATIVE='staratlas-native-px-v1'
SCHEMA='staratlas-private-route-v1'
RIGHTS='Private local reference only; keep original author and source. No redistribution or publication permission asserted.'
MAX_BYTES=8*1024*1024
MAX_ROUTES=3000
MAX_POINTS=100000

def sha(b):return hashlib.sha256(b).hexdigest()
def canonical(o):return json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf-8')
def unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:raise ValueError('duplicate JSON key')
        d[k]=v
    return d

def decode(raw,limit=MAX_BYTES):
    if not isinstance(raw,bytes) or len(raw)>limit:raise ValueError('invalid/oversize JSON bytes')
    return json.loads(raw.decode('utf-8-sig'),object_pairs_hook=unique,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('nonfinite JSON')))
def finite(x):return type(x) in (int,float) and math.isfinite(x)
def num(x):return finite(x) and 0<=x<=10000

def uv_world(m,u,v):
    if not num(u) or not num(v):raise ValueError('UV outside 0..10000')
    ox,oz,w,h,rot=m['xf'];r=math.radians(rot);u=u/10000-.5;v=v/10000-.5
    return ox+w*(u*math.cos(r)+v*math.sin(r)),oz-h*(-u*math.sin(r)+v*math.cos(r))
def exact_native(m,q,u,v):
    wx,wz=uv_world(m,u,v);theta=math.radians(q['rotation_deg']);c,s=math.cos(theta),math.sin(theta)
    dx,dz=wx-q['offset_x'],wz-q['offset_z'];scale=q['width']/q['scene_width']
    return [q['width']/2+scale*(c*dx+s*dz),q['height']/2-scale*(c*dz-s*dx)]
def strict_boundary(aid,q,p):
    x,y=p
    if not (0<=x<q['width'] and 0<=y<q['height']):return False
    off=3072 if aid==200000 else 0;x+=off;y+=off
    poly=q.get('boundary_z7')
    if not poly or len(poly)<3:return False
    inside=False
    for (ax,ay),(bx,by) in zip(poly,poly[1:]+poly[:1]):
        cross=(x-ax)*(by-ay)-(y-ay)*(bx-ax)
        if abs(cross)<=1e-7 and min(ax,bx)-1e-9<=x<=max(ax,bx)+1e-9 and min(ay,by)-1e-9<=y<=max(ay,by)+1e-9:return False
        if (ay>y)!=(by>y) and x<(bx-ax)*(y-ay)/(by-ay)+ax:inside=not inside
    return inside

def references(guide_raw,atlas_raw):
    if sha(guide_raw)!=GUIDE_SHA or sha(atlas_raw)!=ATLAS_SHA:raise ValueError('reference bytes do not match verified pinned maps')
    g=decode(guide_raw);a=decode(atlas_raw);gm={m['id']:m for m in g['maps']};areas=a['areas'];markers={}
    for mid,aid in MAPS.items():
        m=gm[mid];q=areas[str(aid)];x,z,w,rot,extent=PROOF[mid]
        if m['xf']!=[x,z,w,w,rot] or {k:q[k] for k in ('width','height','scene_width','rotation_deg','offset_x','offset_z')}!={'width':extent,'height':extent,'scene_width':w,'rotation_deg':rot,'offset_x':x,'offset_z':z}:raise ValueError('unexpected map registration')
        d=collections.defaultdict(list)
        for row in m['markers']:d[row[3]].append(row)
        markers[mid]=d
    forward={};conflict=set()
    for p in a['points']:
        mid=next((k for k,v in MAPS.items() if v==p['area_id']),None)
        if mid is None or p['category']=='daily_chest':continue
        match=re.fullmatch('worldmap_'+mid+r'\.json:(\d+)',p['id'])
        if not match:continue
        i=int(match[1]);ms=markers[mid].get(i,[])
        if len(ms)!=1:continue
        row=ms[0];wx,wz=uv_world(gm[mid],row[1],row[2]);dy=abs(p['world_y']-row[4]) if len(row)>4 and finite(row[4]) else math.inf
        if math.hypot(wx-p['world_x'],wz-p['world_z'])>.5 or dy>1:continue
        key=(mid,i)
        if key in forward:conflict.add(key)
        forward[key]=p['id']
    for k in conflict:forward.pop(k,None)
    return gm,areas,markers,forward

def _text(v,maximum,required=False):
    if not isinstance(v,str) or len(v)>maximum or (required and not v.strip()) or '\x00' in v:raise ValueError('invalid text metadata')
    v.encode('utf-8')
    return v

def validate_guide_public_list(list_bytes):
    """Check the public-list envelope before requesting map reference files."""
    doc=decode(list_bytes)
    if type(doc) is not dict or doc.get('ok') is False or type(doc.get('items')) is not list or type(doc.get('cats',[])) is not list or len(doc['items'])>MAX_ROUTES:raise ValueError('expected bounded Guide public route list')
    if 'source' in doc and doc['source']!=LIST_URL:raise ValueError('unexpected source URL')
    if any(type(row) is not dict or any(row.get(k) for k in ('priv','hidden','mine','private')) for row in doc['items']):raise ValueError('private/hidden/mine or invalid data supplied; use public listing only')
    # Refuse account/private list shape; retain no unrelated fields.
    if any(k in doc for k in ('token','authorization','account','password','cookie','backup_code')):raise ValueError('account/private fields not allowed')
    return doc


def convert_guide_shared_list(list_bytes,guide_map_bytes,atlas_catalog_bytes,*,imported_at=None):
    """Input raw public JSON or the known sanitized wrapper. Returns canonical routes, rejects and counts."""
    doc=validate_guide_public_list(list_bytes);input_hash=sha(list_bytes)
    gm,areas,markers,forward=references(guide_map_bytes,atlas_catalog_bytes)
    imported_at=imported_at or datetime.datetime.now(datetime.timezone.utc).isoformat()
    _text(imported_at,128,True);retrieved=doc.get('retrieved_at') or imported_at;_text(retrieved,128,True)
    claimed=doc.get('response_sha256');claimed=claimed if isinstance(claimed,str) and re.fullmatch(r'[0-9a-f]{64}',claimed) else None
    counts=collections.Counter();routes=[];rejected=[];seen=set();total=0
    cats={c.get('id'):c['name'] for c in doc.get('cats',[]) if isinstance(c,dict) and not c.get('hide') and type(c.get('id')) in (str,int) and isinstance(c.get('name'),str) and len(c['name'])<=128}
    for row in doc['items']:
        rid=row.get('id');mid=str(row.get('m'))
        if type(rid) is not int or rid<=0 or rid in seen:raise ValueError('invalid or duplicate route ID')
        seen.add(rid)
        try:
            name=_text(row.get('title',''),2048,True);author=_text(row.get('nick',''),2048,True);desc=_text(row.get('body','') or '',16000)
            pts=row.get('pts');
            if not isinstance(pts,list) or len(pts)<2 or len(pts)>4096:raise ValueError('invalid route point count')
            total+=len(pts)
            if total>MAX_POINTS:raise ValueError('total point count exceeds bound')
            if mid not in MAPS:raise ValueError('unsupported Guide map; no native preview')
            aid=MAPS[mid];m=gm[mid];q=areas[str(aid)];strokes=[];current=None;warnings=[];moved=[];issues=[];raw_markers=[];unlinked=0
            for i,point in enumerate(pts):
                if not isinstance(point,list) or len(point) not in (3,4) or (len(point)==4 and (type(point[3]) is not int or point[3]!=1)) or not num(point[0]) or not num(point[1]) or (point[2] is not None and (type(point[2]) is not int or point[2]<=0)):raise ValueError('invalid point, UV, marker or segment break')
                u,v,pid=point[:3];uv=[u,v];resolved=uv;atlas_id=None;raw_markers.append(pid)
                if pid is not None:
                    hits=markers[mid].get(pid,[])
                    if len(hits)!=1:issues.append({'index':i,'reason':'unresolved Guide marker; saved UV preview only','marker_id':pid});counts['unresolved_original']+=1
                    else:
                        resolved=hits[0][1:3];atlas_id=forward.get((mid,pid))
                        if atlas_id is None:unlinked+=1;counts['known_guide_coordinate_only']+=1
                        else:counts['exact_poi_links']+=1
                        if resolved!=uv:moved.append({'index':i,'stored_uv':uv,'resolved_uv':resolved,'marker_id':pid});counts['moved_marker']+=1
                else:counts['free_uv']+=1
                native=exact_native(m,q,*resolved)
                if not strict_boundary(aid,q,native):issues.append({'index':i,'reason':'outside strict native/map polygon; no clamping'});counts['out_of_bounds']+=1
                if current is None or (i>0 and len(point)==4):
                    current={'id':str(len(strokes)),'closed':None,'points':[],'points_map':[],'map_frame':GUIDE_FRAME,'poi_ids':[]};strokes.append(current)
                current['points'].append(native);current['points_map'].append(uv);current['poi_ids'].append(atlas_id)
            if moved:warnings.append(f'{len(moved)} source marker positions differ from saved UV; preview only')
            if issues:warnings.append(f'{len(issues)} unresolved/out-of-bounds source points; preview only')
            source_version=row.get('up') or row.get('at') or sha(canonical(row));_text(source_version,128,True)
            ver=source_version;url=f'https://azprguide.xyz/map?m={mid}&route={rid}';extent=q['width']
            registration={'map_frame':GUIDE_FRAME,'guide_map':mid,'guide_xf':m['xf'],'atlas_projection':{k:q[k] for k in ('width','height','scene_width','rotation_deg','offset_x','offset_z')},'source_uv_to_native_affine':[[extent/10000,0,0],[0,extent/10000,0]],'guide_map_sha256':GUIDE_SHA,'atlas_commit':ATLAS_COMMIT}
            prov={'url':url,'revision':ver+' / '+input_hash,'retrieved_at':retrieved,'imported_at':imported_at,'retrieved_at_is_file_import_time':not bool(doc.get('retrieved_at')),'author':author,'rights':RIGHTS,'source_kind':'public-user-shared','source_region':mid,'source_listing':LIST_URL,'source_record_sha256':sha(canonical({k:row[k] for k in ('id','m','cat','title','nick','body','at','up','pts') if k in row})),'input_file_sha256':input_hash,'declared_source_response_sha256':claimed,'source_title':name,'description':desc,'tags':[cats.get(row.get('cat'),'기타')],'category_id':row.get('cat'),'registration':registration,'raw_source_points':pts,'moved_source_points':moved,'source_issues':issues,'source_warnings':warnings,'geometry_status':'review_required' if warnings else 'verified_exact','coordinate_only_guide_markers':unlinked,'boundary_sha256':sha(canonical(q['boundary_z7'])),'native_transform':{'algorithm':'guide-uv-world-native-v1','source_frame':GUIDE_FRAME,'scale':[extent/10000,extent/10000],'offset':[0,0],'evidence':'Pinned Guide map SHA256 '+GUIDE_SHA+' and StarAtlas catalog SHA256 '+ATLAS_SHA+'; exact UV→world→native operation order; affine is analytical equivalence only.'}}
            payload={'schema':SCHEMA,'source':'promilia-guide','route_id':str(rid),'version':ver,'name':name,'region':aid,'coord_frame':NATIVE,'strokes':strokes,'provenance':prov};routes.append(payload);counts['routes']+=1;counts['points']+=len(pts);counts['segment_breaks']+=len(strokes)-1;counts['review_required' if warnings else 'geometry_checked']+=1
        except (ValueError,TypeError,OverflowError,KeyError) as exc:
            rejected.append({'route_id':rid,'map_id':mid,'reason':str(exc)});counts['rejected']+=1
    return {'routes':routes,'rejected':rejected,'counts':dict(counts),'provenance':{'source':LIST_URL,'input_file_sha256':input_hash,'declared_source_response_sha256':claimed,'guide_map_sha256':GUIDE_SHA,'atlas_catalog_sha256':ATLAS_SHA,'imported_at':imported_at,'network_enabled':False,'automatic_apply':False,'source_snapshot_complete_claim':False}}
