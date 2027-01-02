"""Static target-height hints, never live altitude or flight instructions.

No proximity matching, raster loading, capture, polling or render work. UI may
precompute from exact verified route IDs. Optional ground hints accept an
already-loaded pinned Guide grid only, on existing accepted position updates.
"""
from dataclasses import dataclass
import math

REGIONS=frozenset((100000,101000,200000))
MIN_DELTA_M=10.
MAX_SURFACE_SPAN_M=30.
MAX_SURFACE_DELTA_M=100.
NATIVE_TOLERANCE=.01

def _finite(v):
    return type(v) in (int,float) and math.isfinite(v)

@dataclass(frozen=True)
class Anchor:
    poi_id:str
    area_id:int
    x:float
    y:float
    z:float

@dataclass(frozen=True)
class Surface:
    area_id:int
    revision:str
    center:float
    low:float
    high:float

@dataclass(frozen=True)
class Cue:
    anchor_text:str
    relative_text:str=""
    relation:str="unknown"
    delta_m:float|None=None
    explanation:str="정적 지도 지점 높이이며 현재 캐릭터·탈것 고도가 아닙니다."

def exact_anchor(poi_id,area,by_id,*,native_xy=None):
    """Caller supplies an already verified ID; a coordinate-only route has none."""
    if not isinstance(poi_id,str) or not poi_id or area not in REGIONS:return None
    p=by_id.get(poi_id)
    if p is None or getattr(p,"id",None)!=poi_id or getattr(p,"area_id",None)!=area:return None
    values=(getattr(p,"world_x",None),getattr(p,"world_y",None),getattr(p,"world_z",None))
    if not all(_finite(v) and abs(v)<=1e6 for v in values):return None
    if native_xy is not None:
        pxy=(getattr(p,"native_px",None),getattr(p,"native_py",None))
        if not isinstance(native_xy,(tuple,list)) or len(native_xy)!=2 or not all(_finite(v) for v in (*pxy,*native_xy)):
            return None
        if math.hypot(pxy[0]-native_xy[0],pxy[1]-native_xy[1])>NATIVE_TOLERANCE:return None
    return Anchor(poi_id,area,*map(float,values))

def _absolute(a):
    return f"지도 지점 높이 {round(a.y)}m"

def _relative(delta):
    if abs(delta)<MIN_DELTA_M:return "level"
    return "above" if delta>0 else "below"

def previous_leg(target,previous=None,*,warp_crossing=False):
    if target is None:return None
    if previous is None or previous.area_id!=target.area_id or warp_crossing:
        return Cue(_absolute(target))
    delta=target.y-previous.y
    relation=_relative(delta)
    if relation=="level":return Cue(_absolute(target))
    text=f"이전 지도 지점보다 {'↑' if relation=='above' else '↓'} {round(abs(delta))}m"
    return Cue(_absolute(target),text,relation,delta,
               "이전 지점과 목표 지점의 정적 높이 차이입니다. 현재 캐릭터 고도와 실제 이동 경로는 알 수 없습니다.")

def ground_reference(area,x,z,grid):
    """At most 9 existing grid samples, no call to load(), no edge search.

    A stale/unknown player location must not be passed here. The supplied
    coordinate may be airborne; this samples map terrain beneath XZ only.
    """
    if area not in REGIONS or not _finite(x) or not _finite(z) or grid is None:return None
    from .guide_terrain import SOURCES
    try:
        expected=SOURCES[area][1]
        if grid.revision!=expected:return None
        xy=grid.grid_xy(x,z)
        if xy is None:return None
        ix,iy=map(round,xy)
        if ix<1 or iy<1 or ix+1>=grid.n or iy+1>=grid.n:return None
        # Pinned 513-square lattice; local 3x3 envelope accounts for local
        # sampling variation but is not a collision/cave mesh.
        block=grid.data[iy-1:iy+2,ix-1:ix+2]
        if block.shape!=(3,3):return None
        center=float(grid.anchor_ground_y(x,z))
        lo=float(grid._height(block.min()));hi=float(grid._height(block.max()))
        if not all(_finite(v) for v in (lo,hi,center)) or not lo<=center<=hi:return None
        return Surface(area,expected,center,lo,hi)
    except (AttributeError,IndexError,KeyError,TypeError,ValueError,OverflowError):return None

def surface_hint(target,surface,*,at_target=False,multilayer_unknown=False):
    """Conservative ground-reference cue, never a confirmed cliff/cave label.

    At-target surface compares spawn anchor vs local mapped ground. Current
    XZ surface instead estimates relative to the map ground below the player,
    not player altitude. Caller explicitly chooses mode and accepted XZ.
    """
    if target is None:return None
    plain=Cue(_absolute(target))
    if surface is None or surface.area_id!=target.area_id or multilayer_unknown:return plain
    from .guide_terrain import SOURCES
    if surface.revision!=SOURCES[target.area_id][1]:return plain
    delta=target.y-surface.center
    if (surface.high-surface.low>MAX_SURFACE_SPAN_M or abs(delta)>MAX_SURFACE_DELTA_M or
            not all(_finite(v) for v in (surface.low,surface.high,surface.center)) or
            not surface.low<=surface.center<=surface.high):return plain
    if target.y>=surface.high+MIN_DELTA_M:relation="above"
    elif target.y<=surface.low-MIN_DELTA_M:relation="below"
    else:return plain
    where="목표 주변 지도 지면" if at_target else "현재 위치의 지도 지면"
    text=f"{where}보다 {'↑' if relation=='above' else '↓'} 약 {round(abs(delta))}m (추정)"
    return Cue(_absolute(target),text,relation,delta,
               "지형 높이 자료 기준 추정이며 캐릭터·탈것의 실제 고도나 절벽/동굴 층, 통과 가능 경로는 확인하지 못합니다.")


def compact_previous_hint(cue):
    if cue is None or cue.relation not in ("above","below") or cue.delta_m is None:return ""
    return f"이전 지점 {'▲' if cue.relation=='above' else '▼'}{round(abs(cue.delta_m))}m"


def local_route_cues(route,snapshot,by_id):
    """Only recently generated local drafts; bind each source ID to its exact published point.

    This is navigation-display metadata, never a completion association. Caller
    is the local route editor after a successful start, not the generic importer.
    Return None on any mismatch rather than guessing a partial correspondence.
    """
    if not isinstance(route,dict) or route.get("source")!="local-route-draft":return None
    prov=route.get("provenance",{});area=route.get("region")
    if (area not in REGIONS or area!=snapshot.area_id or
        prov.get("source_kind")!="local recommendation" or prov.get("geometry_status")!="verified_exact"):
        return None
    ids=prov.get("selected_poi_ids");roles=prov.get("point_roles")
    if not isinstance(ids,list) or not ids or len(ids)>5000 or any(not isinstance(i,str) for i in ids):return None
    strokes=route.get("strokes",[])
    if not isinstance(strokes,list) or not strokes:return None
    try:flat=[(si,vi,xy) for si,stroke in enumerate(strokes) for vi,xy in enumerate(stroke["points"])]
    except (KeyError,TypeError):return None
    points=snapshot.waypoints
    if not flat or len(flat)!=len(points) or len(flat)>5000:return None
    if roles is None:
        if len(strokes)!=1 or len(ids)!=len(flat):return None
        roles=[{"point_id":pid,"role":"goal","stroke":0,"vertex":i} for i,pid in enumerate(ids)]
    if not isinstance(roles,list) or len(roles)!=len(flat) or any(not isinstance(r,dict) for r in roles):return None
    if [r.get("point_id") for r in roles if r.get("role")=="goal"]!=ids:return None
    result=[];prior=None;prior_stroke=None
    for (si,vi,xy),role,wp in zip(flat,roles,points):
        pid=role.get("point_id")
        if (role.get("stroke"),role.get("vertex"))!=(si,vi) or wp.area_id!=area:return None
        if (not isinstance(xy,(list,tuple)) or len(xy)!=2 or not all(_finite(v) for v in xy)
                or math.hypot(wp.npx-xy[0],wp.npy-xy[1])>NATIVE_TOLERANCE):return None
        anchor=exact_anchor(pid,area,by_id,native_xy=xy)
        if anchor is None:return None
        if role.get("role")=="manual_warp_anchor":
            if wp.warp_anchor_id!=pid or getattr(by_id.get(pid),"category",None)!="teleport":return None
            result.append(None);prior=None;prior_stroke=None;continue
        if role.get("role")!="goal" or wp.warp_anchor_id is not None:return None
        result.append(previous_leg(anchor,prior,warp_crossing=prior_stroke!=si))
        prior=anchor;prior_stroke=si
    return tuple(result)


def exact_snapshot_cue(snapshot,by_id):
    """Explicit native POI association only. Generic coordinate imports stay unknown."""
    if not snapshot.active or snapshot.target is None:return None
    wp=snapshot.target
    target=exact_anchor(wp.poi_id,snapshot.area_id,by_id,native_xy=(wp.npx,wp.npy))
    if target is None:return None
    prior=None
    if snapshot.active_idx>0 and snapshot.connected(snapshot.active_idx-1):
        before=snapshot.waypoints[snapshot.active_idx-1]
        prior=exact_anchor(before.poi_id,snapshot.area_id,by_id,native_xy=(before.npx,before.npy))
    return previous_leg(target,prior)
