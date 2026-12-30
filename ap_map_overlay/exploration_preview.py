"""Map-record exploration hints. Never asserts a point is spawned or collected."""
from dataclasses import dataclass
from math import hypot,isfinite
import numpy as np
from .nearby_vector import load_vector_mode,save_vector_mode

GROUPS=frozenset(("kibo_puzzle","challenge","explore_misc"))
MAX_MARKERS=6
RESCAN=.25
HOLD=.65

@dataclass(frozen=True)
class PreviewMarker:
    pid:str
    group:str
    icon:str
    tier:str
    label:str
    nx:float
    ny:float
    x:float
    y:float

@dataclass(frozen=True)
class PreviewFrame:
    at:float
    cx:float
    cy:float
    scale:float
    markers:tuple
    alpha:float=1.

def _finite(*values):return all(type(v) in (int,float) and isfinite(v) for v in values)

class ExplorationPreview:
    def __init__(self):self.reset()
    def reset(self):
        self.context=None;self.version=None;self.scan_at=-100.;self.records=();self.frame=None;self.frame_id=None;self.route_active=False
    def sample(self,snap,db,now,*,blocked=False,gps=None):
        if (blocked or not getattr(db,"exploration_preview_enabled",False) or not db.overlay_enabled
                or not snap.window_found or snap.mode=="big_map"):
            self.reset();return None
        ctx=(getattr(db,"profile_revision",0),snap.window_hwnd,snap.active_area_id,snap.viewport_screen_rect)
        fresh=(snap.mode=="overworld" and snap.player_known and _finite(now,snap.capture_mono,
            snap.minimap_confidence,snap.player_npx,snap.player_npy,snap.minimap_cx,snap.minimap_cy,
            snap.mm_1080_px_per_native,snap.minimap_ui_scale)
            and 0<=now-snap.capture_mono<=.5 and snap.minimap_confidence>=.54
            and min(snap.minimap_cx,snap.minimap_cy,snap.mm_1080_px_per_native,snap.minimap_ui_scale)>0)
        if not fresh:
            f=self.frame
            if f and ctx[:2]==self.context[:2] and ctx[3]==self.context[3] and now-f.at<=HOLD:
                return PreviewFrame(f.at,f.cx,f.cy,f.scale,f.markers,.5)
            self.reset();return None
        version=getattr(db,"state_version",None)
        if self.context!=ctx or self.version!=version:
            self.reset();self.context=ctx;self.version=version
        u=snap.minimap_ui_scale;scale=snap.mm_1080_px_per_native*u
        radius=79*u;scan_radius=radius+18*u
        if now-self.scan_at>=RESCAN:
            _,rows,xs,ys=db.query_visible_pois_indexed(snap.active_area_id)
            dist2=(xs-snap.player_npx)**2+(ys-snap.player_npy)**2
            indices=np.flatnonzero(dist2<=(scan_radius/scale)**2)
            candidates=[]
            for i in indices:
                row=rows[int(i)]
                if row.get("group_id") not in GROUPS or row.get("status")=="done":continue
                candidates.append((float(dist2[int(i)]),row))
            candidates.sort(key=lambda item:(item[0],item[1]["id"]))
            self.records=tuple(r for _,r in candidates[:32])
            self.scan_at=now
            gs=gps.get_snapshot() if gps is not None else None
            self.route_active=bool(gs is not None and gs.active and not gs.paused)
        if self.frame_id==snap.frame_id and self.frame is not None:return self.frame
        points=[]
        for row in self.records:
            nx,ny=float(row["npx"]),float(row["npy"])
            dx=(nx-snap.player_npx)*scale;dy=(ny-snap.player_npy)*scale
            distance=hypot(dx,dy)
            if not 8*u<=distance<=radius-8*u:continue
            if db.is_done(row["id"]):continue
            label="키보 퍼즐" if row["group_id"]=="kibo_puzzle" else "기믹 도전" if row["group_id"]=="challenge" else "탐험 지점"
            points.append((distance,PreviewMarker(row["id"],row["group_id"],row.get("icon",""),row.get("tier",""),label,nx,ny,snap.minimap_cx+dx,snap.minimap_cy+dy)))
        points.sort(key=lambda item:(item[0],item[1].pid))
        markers=[]
        for _,p in points:
            if any(hypot(p.x-old.x,p.y-old.y)<13*u for old in markers):continue
            markers.append(p)
            if len(markers)>=MAX_MARKERS:break
        self.frame_id=snap.frame_id
        self.frame=PreviewFrame(now,snap.minimap_cx,snap.minimap_cy,u,tuple(markers))
        return self.frame

def preview_rows(frame,w,*,line=True,exclude=None):
    """Read-only dashed violet guides and hollow diamonds, visibly unlike actual discoveries."""
    if frame is None:return []
    out=[];r=frame.scale;alpha=.78*frame.alpha;color=(.79,.66,1.)
    markers=[p for p in frame.markers if p.pid!=exclude]
    def segment(x1,y1,x2,y2,a=alpha):out.append([x1,y1,x2,y2,*color,1.7*r,a,w+64,1.,.9*r])
    if line and markers:
        p=markers[0];dx=p.x-frame.cx;dy=p.y-frame.cy;n=hypot(dx,dy)
        if n>13*r:
            for i in range(6):
                a=8*r+(n-13*r)*i/6;b=min(n-5*r,a+(n-13*r)*.12)
                segment(frame.cx+dx*a/n,frame.cy+dy*a/n,frame.cx+dx*b/n,frame.cy+dy*b/n,.56*frame.alpha)
    for p in markers:
        d=6*r;x,y=p.x,p.y
        segment(x,y-d,x+d,y);segment(x+d,y,x,y+d);segment(x,y+d,x-d,y);segment(x-d,y,x,y-d)
    return out
