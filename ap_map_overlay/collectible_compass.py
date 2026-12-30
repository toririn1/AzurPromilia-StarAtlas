"""Lightweight screen-relative collectibles from existing accepted map observations.
No extra capture, image recognition, game input or automatic completion."""
from dataclasses import dataclass
from pathlib import Path
import json, math, os, tempfile
from .nearby_hint import _map_octant
from .star_compass import map_bearing,relative_bearing

GROUPS=("chest","astraxiom","wumi","egg")
DEFAULT_GROUPS=frozenset(GROUPS[:3])

@dataclass(frozen=True,slots=True)
class CollectibleOptions:
    enabled:bool=True
    groups:frozenset=DEFAULT_GROUPS

def load_options(path):
    try:
        with Path(path).open("rb") as f:raw=f.read(2049)
        if len(raw)>2048:return CollectibleOptions()
        obj=json.loads(raw)
        if type(obj.get("enabled")) is not bool or not isinstance(obj.get("groups"),list):return CollectibleOptions()
        return CollectibleOptions(obj["enabled"],frozenset(g for g in obj["groups"] if isinstance(g,str) and g in GROUPS))
    except (OSError,ValueError,TypeError,AttributeError):return CollectibleOptions()

def save_options(path,options):
    if not isinstance(options,CollectibleOptions) or not options.groups.issubset(GROUPS):raise ValueError("invalid collectible options")
    path=Path(path);tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".collectible-ring-",delete=False,mode="w",encoding="utf8") as f:
            tmp=Path(f.name);json.dump({"enabled":options.enabled,"groups":sorted(options.groups)},f);f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp is not None and tmp.exists():tmp.unlink()

@dataclass(frozen=True,slots=True)
class RingTarget:
    pid:str
    angle_deg:float
    distance_m:int
    icon:str
    group:str
    tier:str
    map_only:bool=False
    @property
    def label(self):return ("지도 · " if self.map_only else "약 ")+str(self.distance_m)+"m"

def _finite(*v):return all(type(x) in (int,float) and math.isfinite(x) for x in v)

def _group(cat):
    if cat in ("chest","daily_chest"):return "chest"
    if cat in ("egg","refresh_egg"):return "egg"
    return cat

def _enabled(db,group):
    return getattr(db,"auto_verify_chest_wumi",False) if group in ("chest","wumi") else getattr(db,"auto_verify_astraxiom",False) if group=="astraxiom" else False

def _target(snap,poi,distance,map_only=False):
    dx,dy=poi.native_px-snap.player_npx,poi.native_py-snap.player_npy
    if abs(dx)+abs(dy)<1e-6:return None
    return RingTarget(poi.id,relative_bearing(map_bearing(dx,dy),snap.camera_heading_deg),max(5,5*round(distance/5)),getattr(poi,"icon_rel",""),getattr(poi,"group_id",poi.category),getattr(poi,"tier","normal"),map_only)

class CollectibleCompass:
    """One marker, max eight current detections; optional egg map lookup 4Hz."""
    def __init__(self):self.reset()
    HOLD_S=1.25
    POSE_GRACE_S=.25
    MAX_DISTANCE_M=55.
    def reset(self):
        self.ctx=None;self.key=None;self.marker=None;self.egg_at=-1e9;self.egg_ids=()
        self.last_confirmed=-1e9;self.last_pose=-1e9;self.last_player=None
    def _still_allowed(self,db,opt,snap):
        if self.marker is None:return False
        poi=db.poi_by_id.get(self.marker.pid)
        if poi is None or poi.area_id!=snap.active_area_id or db.is_done(self.marker.pid):return False
        group=_group(poi.category)
        return group in opt.groups and (self.marker.map_only or (_enabled(db,group) and self.marker.pid in db.verified_undone))
    def _held(self,snap,db,now):
        if self.marker is None or self.marker.map_only or now-self.last_confirmed>self.HOLD_S:return None
        poi=db.poi_by_id.get(self.marker.pid)
        if poi is None or not _finite(poi.world_x,poi.world_z,poi.native_px,poi.native_py):return None
        distance=math.hypot(poi.world_x-snap.player_wx,poi.world_z-snap.player_wz)
        if not 5<=distance<=self.MAX_DISTANCE_M:return None
        return _target(snap,poi,distance)
    def sample(self,snap,db,now,*,blocked=False,preferred=None,preferred_confirmed=False):
        opt=getattr(db,"collectible_compass_options",None)
        if (blocked or opt is None or not opt.enabled or not opt.groups or not getattr(db,"star_compass_enabled",False)
                or not getattr(db,"overlay_enabled",False) or not snap.window_found or snap.mode=="big_map" or not _finite(now)):
            self.reset();return None
        # General database state_version also changes for unrelated map/filter
        # updates. Validate the marker itself instead of discarding its latch.
        ctx=(getattr(db,"profile_revision",0),snap.window_hwnd,snap.active_area_id,snap.viewport_screen_rect,opt)
        if ctx!=self.ctx:
            self.reset();self.ctx=ctx
        if self.marker and not self._still_allowed(db,opt,snap):self.marker=None
        fresh=(snap.mode=="overworld" and snap.player_known and _finite(snap.capture_mono,snap.minimap_confidence,
                    snap.player_npx,snap.player_npy,snap.player_wx,snap.player_wz,getattr(snap,"camera_heading_deg",None))
                and 0<=now-snap.capture_mono<=.5 and snap.minimap_confidence>=.54)
        if not fresh:
            # Do not extrapolate heading from an invalid image. Only retain the
            # last rendered marker through a very short transient gap.
            if self.marker is not None and now-self.last_pose<=self.POSE_GRACE_S:return self.marker
            self.marker=None;self.key=None;return None
        player=(snap.player_wx,snap.player_wz)
        if self.last_player is not None and math.dist(player,self.last_player)>70.:
            self.reset();self.ctx=ctx
        self.last_player=player;self.last_pose=snap.capture_mono
        key=(snap.frame_id,preferred,preferred_confirmed)
        if key==self.key:
            if self.marker and not self.marker.map_only and now-self.last_confirmed>self.HOLD_S:self.marker=None
            return self.marker
        self.key=key
        candidates=[]
        for row in snap.nearby_candidates[:8]:
            pid=row.get("id")
            if not isinstance(pid,str) or pid not in db.verified_undone or db.is_done(pid):continue
            poi=db.poi_by_id.get(pid)
            if poi is None:continue
            group=_group(poi.category)
            if group not in opt.groups or not _enabled(db,group) or _map_octant(snap,row,poi) is None:continue
            target=_target(snap,poi,row["dist_m"])
            if target is not None:candidates.append((row["dist_m"],target))
        # The orange minimap vector already validates a static association.
        # Re-use only that exact point, not an unconfirmed hint or another egg.
        if preferred_confirmed and preferred and preferred in db.verified_undone and not db.is_done(preferred):
            poi=db.poi_by_id.get(preferred)
            if poi is not None and poi.area_id==snap.active_area_id:
                group=_group(poi.category)
                if group in opt.groups and _enabled(db,group) and _finite(poi.world_x,poi.world_z,poi.native_px,poi.native_py):
                    distance=math.hypot(poi.world_x-snap.player_wx,poi.world_z-snap.player_wz)
                    if 5<=distance<=self.MAX_DISTANCE_M:
                        marker=_target(snap,poi,distance)
                        if marker is not None:
                            self.marker=marker;self.last_confirmed=snap.capture_mono
                            return marker
        if candidates:
            # Align with the existing confirmed dotted guide if that category is
            # enabled. Else choose nearest, with 3m hysteresis to avoid swaps.
            chosen=next((t for _,t in candidates if t.pid==preferred),None)
            if chosen is None:
                d,best=min(candidates,key=lambda x:(x[0],x[1].pid))
                old=next((t for od,t in candidates if self.marker is not None and t.pid==self.marker.pid and od<=d+3),None)
                chosen=old or best
            self.marker=chosen;self.last_confirmed=snap.capture_mono;return chosen
        # A brief missed icon is not a newly discovered location: re-evaluate
        # only the already associated static map point with the current fix.
        held=self._held(snap,db,now)
        if held is not None:
            self.marker=held;return held
        # Eggs have no verified detector in this build. Optional *map-only*
        # guidance is explicitly labeled, never promoted to confirmed discovery.
        if "egg" in opt.groups and hasattr(db,"query_visible_pois_indexed"):
            if now-self.egg_at>=.25:
                import numpy as np
                _,rows,xs,ys=db.query_visible_pois_indexed(snap.active_area_id)
                scale=getattr(snap,"mm_1080_px_per_native",0);u=getattr(snap,"minimap_ui_scale",0)
                self.egg_ids=()
                if _finite(scale,u) and min(scale,u)>0:
                    dist2=(xs-snap.player_npx)**2+(ys-snap.player_npy)**2
                    ix=np.flatnonzero(dist2<=(79/scale)**2)
                    found=[(float(dist2[i]),rows[int(i)]["id"]) for i in ix if rows[int(i)].get("group_id")=="egg" and rows[int(i)].get("status")!="done"]
                    self.egg_ids=tuple(pid for _,pid in sorted(found)[:12])
                self.egg_at=now
            eggs=[]
            for pid in self.egg_ids:
                poi=db.poi_by_id.get(pid)
                if poi is None or poi.area_id!=snap.active_area_id or db.is_done(pid) or not _finite(poi.world_x,poi.world_z,poi.native_px,poi.native_py):continue
                d=math.hypot(poi.world_x-snap.player_wx,poi.world_z-snap.player_wz)
                if not 8.5<=d<=48.5:continue
                marker=_target(snap,poi,d,True)
                if marker:eggs.append((d,marker))
            if eggs:
                self.marker=min(eggs,key=lambda x:(x[0],x[1].pid))[1];return self.marker
        self.marker=None;return None

def marker_layout(marker,state,w,h,radius_scale=1.,offset_y=0):
    if marker is None or min(w,h)<160:return None
    font=max(13,min(30,round(min(w,h)*18/1080)))
    unit=font/17;radius=round(min(w,h)*.16*radius_scale)
    near_gps=state.gps is not None and abs(relative_bearing(marker.angle_deg,state.gps.angle_deg))<24
    near_rare=state.kibo is not None and abs(relative_bearing(marker.angle_deg,state.kibo.angle_deg))<24
    # Rare icon + distance already sits farther than the arc: allocate enough
    # radial clearance rather than covering the rare icon with the chest.
    spacing=140 if near_rare and near_gps else 105 if near_rare else 74 if near_gps else 0
    radius+=round(spacing*unit)
    a=math.radians(marker.angle_deg);ux,uy=math.sin(a),-math.cos(a)
    center_x,center_y=w/2,h/2+offset_y
    icon_size=max(10,round(17*unit));label_distance=icon_size+font+7
    # Limit to the actual viewport (including maximum user radius/offset).
    # If collision clearance cannot fit, preserve the more important route/
    # rare radar instead of drawing a marker over it or off-screen.
    margin=max(icon_size+4,44*unit)
    bounds=[]
    if ux>1e-6:bounds.append((w-margin-center_x)/ux)
    elif ux< -1e-6:bounds.append((margin-center_x)/ux)
    if uy>1e-6:bounds.append((h-margin-center_y)/uy)
    elif uy< -1e-6:bounds.append((margin-center_y)/uy)
    limit=min(bounds,default=radius+label_distance)-label_distance
    if limit<radius and spacing:return None
    radius=min(radius,limit)
    if radius<icon_size+5:return None
    cx,cy=center_x+radius*ux,center_y+radius*uy
    lx,ly=cx+ux*label_distance,cy+uy*label_distance
    return cx,cy,lx,ly,icon_size,font
