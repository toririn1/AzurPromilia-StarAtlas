"""Candidate: read-only north-up collection guide, no capture or game input."""
from dataclasses import dataclass
from math import hypot,isfinite,ceil
from pathlib import Path
import tempfile,os
from .nearby_hint import _map_octant

@dataclass(frozen=True)
class GuideVector:
    target:str
    context:tuple
    frame:int
    at:float
    cx:float
    cy:float
    dx:float
    dy:float
    length:float
    scale:float
    clipped:bool


def _finite(*values):return all(type(v) in (float,int) and isfinite(v) for v in values)


def update_guide(previous,snap,state,db,now):
    """No camera heading, no support for guessed location or unconfirmed target."""
    if not state or not getattr(db,'nearby_vector_enabled',True) or not getattr(db,'nearby_hint_enabled',False) or not db.overlay_enabled or not snap.window_found or snap.mode=='big_map':return None
    hint=state.hint;poi=db.poi_by_id.get(hint.poi_id)
    if poi is None or db.is_done(hint.poi_id):return None
    ctx=(getattr(db,'profile_revision',0),snap.window_hwnd,snap.active_area_id,snap.viewport_screen_rect)
    fresh=(snap.mode=='overworld' and snap.player_known and _finite(now,snap.capture_mono,snap.minimap_confidence) and 0<=now-snap.capture_mono<=.5 and snap.minimap_confidence>=.54)
    if previous is not None and (previous.target!=hint.poi_id or previous.context[:2]!=ctx[:2] or previous.context[3:]!=ctx[3:] or (fresh and previous.context[2]!=ctx[2])):previous=None
    if not fresh:return previous if previous and now-previous.at<=1.5 else None
    if previous is not None and previous.frame==snap.frame_id:return previous if now-previous.at<=1.5 else None
    if poi.area_id!=snap.active_area_id:return None
    if hint.map_octant is None and previous is None:
        row=next((r for r in getattr(snap,"nearby_candidates",())[:8] if r.get("id")==hint.poi_id),None)
        if _map_octant(snap,row,poi) is None:return None
    if not _finite(snap.minimap_cx,snap.minimap_cy,snap.mm_1080_px_per_native,snap.minimap_ui_scale,poi.native_px,poi.native_py,snap.player_npx,snap.player_npy):return None
    cx,cy=snap.minimap_cx,snap.minimap_cy; u=snap.minimap_ui_scale;scale=snap.mm_1080_px_per_native*u
    if min(cx,cy,u,scale)<=0:return None
    dx=(poi.native_px-snap.player_npx)*scale;dy=(poi.native_py-snap.player_npy)*scale;n=hypot(dx,dy)
    if n<5*u:return None
    radius=79*u;length=min(n,radius)
    return GuideVector(hint.poi_id,ctx,snap.frame_id,now,cx,cy,dx/n,dy/n,length,u,n>radius)


def vector_rows(vector,w,state_opacity,now):
    if vector is None:return []
    v=vector;age=max(0.,now-v.at);alpha=min(.9,max(0.,state_opacity))* (1. if age<=.5 else .65)
    if alpha<=0:return []
    # Render at most twelve segments, no new textures. Route remains turquoise;
    # collectible uses warm amber and is drawn below the normal route row.
    start=min(v.length*.3,7*v.scale);span=v.length-start
    count=max(1,min(12,ceil(span/(9*v.scale))))
    def p(dist):return v.cx+v.dx*dist,v.cy+v.dy*dist
    rows=[]
    for i in range(count):
        a=start+i*span/count;b=min(v.length,a+span/count*.66)
        ax,ay=p(a);bx,by=p(b)
        rows.append([ax,ay,bx,by,.99,.72,.30,1.7*v.scale,alpha,w+64,1.,.65*v.scale])
    tx,ty=p(v.length)
    if v.clipped:rows.append([tx,ty,v.dx,v.dy,.99,.72,.30,4.4*v.scale,alpha,w+64,2.,0.])
    else:rows.append([tx,ty,tx+.1,ty,.99,.72,.30,4*v.scale,alpha,w+64,1.,.7*v.scale])
    return rows

def load_vector_mode(path):
    try:
        with Path(path).open("rb") as f:mode=f.read(8).decode("ascii").strip()
        if mode in ("on","off"):return mode=="on"
    except (OSError,UnicodeError):pass
    return True

def save_vector_mode(path,enabled):
    path=Path(path);tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".nearby-vector-",delete=False) as f:
            tmp=Path(f.name);f.write(b"on" if enabled else b"off");f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp is not None and tmp.exists():tmp.unlink()
