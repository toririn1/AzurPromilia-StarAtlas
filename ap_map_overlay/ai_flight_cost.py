"""Pure advisory flying route order/cost; never imports app, opens network, writes or activates.
All coords must come from an explicitly selected static catalog, not model-generated.
"""
from __future__ import annotations
import math
import json
from itertools import combinations
from collections.abc import Mapping, Callable

MAX_GOALS = 30
MAX_SEGMENTS = 8
MAX_EXACT = 10
MAX_PROMPT_CHARS = 12000
MAX_NEIGHBOR_EDGES = 200
REGIONS = frozenset((100000, 101000, 200000))


def _num(value, label, *, lo=-1e6, hi=1e6):
    if type(value) not in (int, float) or not math.isfinite(value) or not lo <= value <= hi:
        raise ValueError(f'invalid {label}')
    return float(value)


def _id(v):
    if not isinstance(v, str) or not v or len(v)>256 or not v.isprintable():
        raise ValueError('invalid id')
    return v


def _validate(points, segments, penalty, mode):
    if mode != 'fly': raise ValueError('ground/water unsupported without verified terrain')
    p = _num(penalty, 'ascent penalty', lo=0, hi=100)
    if not isinstance(segments, (list, tuple)) or not 1 <= len(segments) <= MAX_SEGMENTS:
        raise ValueError('invalid segments')
    if any(not isinstance(s,(list,tuple)) or not s for s in segments):
        raise ValueError('empty/invalid segment')
    flat = [_id(i) for s in segments for i in s]
    if len(flat)>MAX_GOALS or len(set(flat))!=len(flat): raise ValueError('goal limit or duplicate')
    if not isinstance(points,Mapping): raise ValueError('invalid static points')
    rows = {}
    for i in flat:
        if i not in points: raise ValueError('unknown static ID')
        a=points[i]
        if not isinstance(a,Mapping) or a.get('id')!=i: raise ValueError('point identity mismatch')
        r=a.get('area_id')
        if type(r) is not int or r not in REGIONS: raise ValueError('unknown region')
        h=a.get('world_y')
        if h is not None: h=_num(h,'height')
        if h is None and p>0: raise ValueError('height unavailable: set penalty=0 explicitly for distance-only')
        rows[i] = {'id':i, 'area_id':r, 'x':_num(a.get('world_x'),'x'), 'z':_num(a.get('world_z'),'z'),
                   'h':h, 'label':str(a.get('name_ko') or a.get('name') or '')[:120]}
    for s in segments:
        if len({rows[i]['area_id'] for i in s})!=1: raise ValueError('cross-region link requires explicit segment break')
    return rows,[tuple(s) for s in segments],p


def _edge(a,b,penalty,terrain_sampler=None,clearance=None,altitude_limit=None):
    # Callback must be a trusted, local conservative raster-corridor max sampler, not an LLM input.
    dx=b['x']-a['x']; dz=b['z']-a['z']; d=math.hypot(dx,dz)
    ah,bh=a['h'],b['h']; dy=None if ah is None or bh is None else bh-ah
    ascent=None if dy is None else max(0,dy)
    status='endpoint_only'; terrain_max=None; required=None; revision=None; ground_a=None; ground_b=None; peak_above=None
    if terrain_sampler is not None:
        sample=terrain_sampler(a,b)
        if not isinstance(sample,Mapping) or sample.get('complete') is not True or not sample.get('revision'):
            return None  # cannot imply raster-safe when coverage is missing
        revision=_id(sample['revision'])
        terrain_max=_num(sample.get('max_ground_y'),'terrain max')
        if sample.get('ground_a_y') is not None and sample.get('ground_b_y') is not None:
            ground_a=_num(sample['ground_a_y'],'ground a');ground_b=_num(sample['ground_b_y'],'ground b')
            if terrain_max<max(ground_a,ground_b):return None
            peak_above=terrain_max-max(ground_a,ground_b)
        if ah is None or bh is None: return None
        required=max(ah,bh,terrain_max+clearance)
        if altitude_limit is not None and required>altitude_limit:return None
        ascent=required-ah;status='raster_corridor_heuristic'
    cost=d+(penalty*(ascent or 0))
    return {'from':a['id'],'to':b['id'],'horizontal_m':d,'endpoint_dy_m':dy,'ascent_proxy_m':ascent,
            'max_ground_y':terrain_max,'required_height_proxy':required,'cost':cost,
            'ground_a_y':ground_a,'ground_b_y':ground_b,'ground_dy_m':None if ground_a is None else ground_b-ground_a,
            'ground_endpoint_grade':None if ground_a is None or d==0 else (ground_b-ground_a)/d,
            'terrain_peak_above_ground_endpoints_m':peak_above,
            'terrain_status':status,'terrain_revision':revision,'movement':'fly','verified_travel':False}


def _score(path, edge):
    c=0.0
    for a,b in zip(path,path[1:]):
        v=edge.get((a,b))
        if v is None:return math.inf
        c+=v['cost']
    return c


def _choose(paths, edges):
    return min(paths,key=lambda p:(_score(p,edges),tuple(p)))


def _nearest(s,edges):
    path=[s[0]];rest=set(s[1:])
    while rest:
        nxt=min(rest,key=lambda i:(edges.get((path[-1],i),{}).get('cost',math.inf),i))
        if edges.get((path[-1],nxt)) is None:return None
        path.append(nxt);rest.remove(nxt)
    return tuple(path)


def _insert(s,edges):
    path=(s[0],);rest=set(s[1:])
    while rest:
        nxt=_choose((path[:j]+(i,)+path[j:] for i in sorted(rest) for j in range(1,len(path)+1)),edges)
        if not math.isfinite(_score(nxt,edges)):return None
        used=set(nxt)-set(path);rest-=used;path=nxt
    return path


def _improve(path,edges):
    if path is None:return None
    n=len(path)
    # Reversal changes directed ascent costs across *all* edges; score whole route.
    for _ in range(12):
        cur=_score(path,edges)
        options=[path]
        options.extend(path[:i]+path[i:j+1][::-1]+path[j+1:] for i in range(1,n) for j in range(i+1,n))
        nxt=_choose(options,edges)
        if _score(nxt,edges)>=cur-1e-9:break
        path=nxt
    return path


def _exact(s,edges):
    if len(s)>MAX_EXACT:return None
    if len(s)==1:return s
    # Held-Karp with fixed start, open path, directed costs; tie-break exact lexicographic id.
    n=len(s); dp={(1,0):(0.0,(s[0],))}
    for size in range(2,n+1):
        for xs in combinations(range(1,n),size-1):
            mask=1|sum(1<<j for j in xs)
            for j in xs:
                prev=mask^(1<<j);opts=[]
                for k in range(n):
                    prev_state=dp.get((prev,k));v=edges.get((s[k],s[j]))
                    if prev_state is not None and v is not None:
                        opts.append((prev_state[0]+v['cost'],prev_state[1]+(s[j],)))
                if opts:dp[(mask,j)]=min(opts)
    opts=[dp[((1<<n)-1,j)] for j in range(1,n) if ((1<<n)-1,j) in dp]
    return min(opts)[1] if opts else None


def plan(points, segments, *, ascent_penalty=0.0, ai_order=None, mode='fly',
         terrain_sampler:Callable|None=None, clearance=None, altitude_limit=None):
    """Explicit first ID in each segment is fixed. Never infer link/loop/warp or move coordinates."""
    rows,segs,penalty=_validate(points,segments,ascent_penalty,mode)
    if terrain_sampler is not None:
        if not callable(terrain_sampler):raise ValueError('invalid terrain sampler')
        clearance=_num(clearance,'explicit clearance',lo=0,hi=1000)
        if altitude_limit is not None: altitude_limit=_num(altitude_limit,'altitude limit')
    elif clearance is not None or altitude_limit is not None:
        raise ValueError('terrain options require actual sampler')
    ai=None
    if ai_order is not None:
        if not isinstance(ai_order,(list,tuple)) or len(ai_order)!=len(segs):raise ValueError('AI segments mismatch')
        ai=[]
        for s,t in zip(segs,ai_order):
            if not isinstance(t,(list,tuple)) or len(t)!=len(s):raise ValueError('AI order length')
            t=tuple(_id(i) for i in t)
            if t[0]!=s[0] or set(t)!=set(s):raise ValueError('AI cannot change goal/start/segment')
            ai.append(t)
    results=[]
    for idx,s in enumerate(segs):
        edges={}
        for a in s:
            for b in s:
                if a!=b:
                    e=_edge(rows[a],rows[b],penalty,terrain_sampler,clearance,altitude_limit)
                    if e is not None:edges[a,b]=e
        candidates={'given':s,'nearest':_nearest(s,edges),'insertion':_insert(s,edges),'exact_dp':_exact(s,edges)}
        if ai is not None:candidates['ai']=ai[idx]
        for k in ('nearest','insertion','ai'):
            if candidates.get(k) is not None:candidates[k+'_2opt']=_improve(candidates[k],edges)
        valid={k:v for k,v in candidates.items() if v is not None and math.isfinite(_score(v,edges))}
        scores={k:(_score(v,edges) if k in valid else None) for k,v in candidates.items()}
        if not valid:
            results.append({'segment':idx,'status':'unresolved','requested':list(s),'order':None,'legs':[],
                            'candidate_costs':scores,'warning':'no complete route found; no target silently omitted'})
            continue
        best_name=min(valid,key=lambda k:(_score(valid[k],edges),tuple(valid[k]),0 if k=='exact_dp' else 1,k))
        order=valid[best_name]
        legs=[edges[a,b] for a,b in zip(order,order[1:])]
        results.append({'segment':idx,'status':'advisory','method':best_name,'requested':list(s),'order':list(order),'legs':legs,
                        'candidate_costs':scores,'horizontal_m':sum(l['horizontal_m'] for l in legs),
                        'cost':_score(order,edges),'optimal_under_heuristic':len(s)<=MAX_EXACT and candidates['exact_dp'] is not None})
    return {'schema':'staratlas-flight-preview-v1','draft_only':True,'mutated':False,'activation_permitted':False,
            'mode':'fly','terrain_status':'endpoint_only' if terrain_sampler is None else 'raster_corridor_heuristic',
            'cost_units':'metre-equivalent proxy; not time or actual path', 'ascent_penalty':penalty,
            'segment_breaks_are_manual':True,'inferred_teleports':False,'segments':results,
            'warnings':['Point anchor y is not ground elevation. Actual travel/clearance, boundary traversal and flight capabilities are unverified.',
                        'No loop or connection between segments. No route activation or progress changes.']}


def compact_export(points,segments,*,ascent_penalty=0.0,neighbors=3,char_cap=MAX_PROMPT_CHARS):
    """Short alias prompt input for free LLM; internal exact points remain local."""
    rows,segs,p=_validate(points,segments,ascent_penalty,'fly')
    if type(neighbors) is not int or not 0<=neighbors<=6 or type(char_cap) is not int or not 1000<=char_cap<=MAX_PROMPT_CHARS:
        raise ValueError('invalid export budget')
    aliases={i:f'p{n:02}' for n,i in enumerate(rows,1)}
    compact={'schema':'flight-intent-v1','terrain':'endpoint only; heights are point anchors, not terrain; null unknown',
             'cost_units':'horizontal m + weight*positive endpoint dy, not ETA', 'weight':p,
             'points':[[aliases[i],r['label'],r['area_id'],round(r['x'],1),round(r['z'],1),None if r['h'] is None else round(r['h'],1)] for i,r in rows.items()],
             'fields':['alias','label','region','x_m','z_m','h_anchor_m'],
             'segments':[[aliases[i] for i in s] for s in segs],
             'required':'return only alias order arrays; first fixed; preserve each segment and all goals exactly once; no new links or points'}
    edges=[]
    for s in segs:
        for a in s:
            vals=sorted((_edge(rows[a],rows[b],p)['cost'],aliases[b]) for b in s if a!=b)
            edges.extend([aliases[a],b,round(v,1)] for v,b in vals[:neighbors])
    compact['neighbor_costs']=edges[:MAX_NEIGHBOR_EDGES]
    def render():return json.dumps(compact,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    if len(render())>char_cap:
        compact['neighbor_costs']=[]
    text=render()
    if len(text)>char_cap:raise ValueError('prompt budget exceeded; select fewer goals')
    return {'prompt_json':text,'chars':len(text),'aliases':{v:k for k,v in aliases.items()}}


def resolve_alias_order(alias_order, aliases):
    """Translate strict alias arrays from user/model; plan() revalidates goals/segments/start."""
    if not isinstance(alias_order,(list,tuple)) or not 1<=len(alias_order)<=MAX_SEGMENTS or not isinstance(aliases,Mapping):
        raise ValueError('invalid alias order')
    if any(not isinstance(s,(list,tuple)) or not s for s in alias_order):raise ValueError('invalid alias segment')
    if sum(len(s) for s in alias_order)>MAX_GOALS:raise ValueError('alias goal limit')
    try:return [[aliases[_id(i)] for i in s] for s in alias_order]
    except KeyError:raise ValueError('unknown alias') from None


def compact_terrain_export(points,segments,*,terrain_sampler,clearance,ascent_penalty=0.0,
                           altitude_limit=None,neighbors=3,char_cap=MAX_PROMPT_CHARS):
    """Bounded local LLM prompt with direction-specific raster edge summaries. No upload."""
    rows,segs,p=_validate(points,segments,ascent_penalty,'fly')
    if not callable(terrain_sampler):raise ValueError('invalid terrain sampler')
    clearance=_num(clearance,'explicit clearance',lo=0,hi=1000)
    if altitude_limit is not None:altitude_limit=_num(altitude_limit,'altitude limit')
    if type(neighbors) is not int or not 0<=neighbors<=6 or type(char_cap) is not int or not 1000<=char_cap<=MAX_PROMPT_CHARS:raise ValueError('invalid export budget')
    base=compact_export(points,segments,ascent_penalty=p,neighbors=0,char_cap=char_cap)
    doc=json.loads(base['prompt_json']);rev={v:k for k,v in base['aliases'].items()}
    doc['terrain']='height raster corridor proxy; unknown coverage omitted; not actual flight clearance or ETA'
    doc['cost_units']='horizontal m + weight*positive climb to corridor peak+clearance, not ETA'
    doc['clearance_assumption_m']=clearance;doc['altitude_limit_assumption_m']=altitude_limit
    doc['neighbor_fields']=['from','to','cost_proxy','ground_from_m','ground_to_m','corridor_peak_m','required_height_proxy_m']
    edges=[];revs=set();omitted=0
    rnd=lambda x:None if x is None else round(x,1)
    for s in segs:
        for a in s:
            candidates=[]
            for b in s:
                if a==b:continue
                e=_edge(rows[a],rows[b],p,terrain_sampler,clearance,altitude_limit)
                if e is None:omitted+=1;continue
                revs.add(e['terrain_revision']);candidates.append(e)
            for e in sorted(candidates,key=lambda v:(v['cost'],v['to']))[:neighbors]:
                edges.append([rev[a],rev[e['to']],rnd(e['cost']),rnd(e['ground_a_y']),rnd(e['ground_b_y']),rnd(e['max_ground_y']),rnd(e['required_height_proxy'])])
    doc['neighbor_costs']=edges[:MAX_NEIGHBOR_EDGES];doc['unavailable_directed_edges']=omitted;doc['terrain_revisions']=sorted(revs)
    # Omitted neighbors are NOT inferred traversable; local optimizer examines all selected pairs.
    doc['required']+='; neighbor list sparse; absent edge unknown to model; local solver validates'
    def render():return json.dumps(doc,ensure_ascii=False,separators=(',',':'),allow_nan=False)
    while len(render())>char_cap and doc['neighbor_costs']:doc['neighbor_costs'].pop()
    text=render()
    if len(text)>char_cap:raise ValueError('prompt budget exceeded; select fewer goals')
    return {'prompt_json':text,'chars':len(text),'aliases':base['aliases']}
