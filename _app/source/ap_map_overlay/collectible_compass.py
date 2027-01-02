"""Bounded, read-only collection bearing from accepted pose and existing map data."""
from dataclasses import dataclass
from pathlib import Path
import json, math, os, tempfile
from .nearby_hint import _map_octant
from .star_compass import map_bearing,relative_bearing

GROUP_LABELS={"chest":"상자","daily_chest":"일일 상자","astraxiom":"별의 선율","wumi":"우미",
              "egg":"키보 알","challenge":"기믹 도전","kibo_puzzle":"키보 퍼즐","explore_misc":"전망·읽을거리"}
GROUPS=tuple(GROUP_LABELS)
DEFAULT_GROUPS=frozenset(("chest","astraxiom","wumi"))
MAP_MODES=("off","eggs","all")
MAP_MODE_LABELS={"off":"끄기","eggs":"알만","all":"선택한 종류"}
_MAP_ONLY_GROUPS=frozenset(("egg","daily_chest","explore_misc"))

@dataclass(frozen=True,slots=True)
class CollectibleOptions:
    enabled:bool=True
    groups:frozenset=DEFAULT_GROUPS
    # The old egg opt-in meant map-only. Do not silently extend it to others.
    map_mode:str="eggs"

def load_options(path):
    try:
        with Path(path).open("rb") as f:raw=f.read(2049)
        if len(raw)>2048:return CollectibleOptions()
        obj=json.loads(raw)
        if type(obj.get("enabled")) is not bool or not isinstance(obj.get("groups"),list):return CollectibleOptions()
        mode=obj.get("map_mode","eggs")
        if mode not in MAP_MODES:mode="off"
        return CollectibleOptions(obj["enabled"],frozenset(g for g in obj["groups"] if isinstance(g,str) and g in GROUPS),mode)
    except (OSError,ValueError,TypeError,AttributeError):return CollectibleOptions()

def save_options(path,options):
    if not isinstance(options,CollectibleOptions) or not options.groups.issubset(GROUPS) or options.map_mode not in MAP_MODES:raise ValueError("invalid collectible options")
    path=Path(path);tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix=".collectible-ring-",delete=False,mode="w",encoding="utf8") as f:
            tmp=Path(f.name);json.dump({"enabled":options.enabled,"groups":sorted(options.groups),"map_mode":options.map_mode},f);f.flush();os.fsync(f.fileno())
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
    recent:bool=False
    display_name:str=""
    @property
    def label(self):
        label=self.display_name or GROUP_LABELS.get(self.group,"수집물")
        return f"{'추정' if self.map_only else '최근 발견' if self.recent else '발견'} · {label} {self.distance_m}m"

def _finite(*v):return all(type(x) in (int,float) and math.isfinite(x) for x in v)

def _group(cat):
    if cat in ("egg","refresh_egg"):return "egg"
    if cat in ("challenge","exploration_challenge","puzzle_thunder","playable"):return "challenge"
    if cat in ("viewpoint","reading","fine_book","letter"):return "explore_misc"
    return cat

def _enabled(db,group):
    if group in ("chest","wumi"):return getattr(db,"auto_verify_chest_wumi",False)
    if group=="astraxiom":return getattr(db,"auto_verify_astraxiom",False)
    if group in ("challenge","kibo_puzzle"):return getattr(db,"auto_verify_kibo_puzzle",False)
    return False

def _visible_group(db,poi):
    groups=getattr(db,"active_groups",None)
    group=getattr(poi,"group_id",_group(poi.category))
    if groups is not None and group not in groups:return False
    q=getattr(db,"search_query","").lower()
    return not q or any(q in getattr(poi,k,"").lower() for k in ("name","category_label","subtitle"))

def _map_groups(opt):
    return opt.groups if opt.map_mode=="all" else opt.groups & {"egg"} if opt.map_mode=="eggs" else frozenset()

def _target(snap,poi,distance,map_only=False,recent=False):
    dx,dy=poi.native_px-snap.player_npx,poi.native_py-snap.player_npy
    if not _finite(dx,dy,distance) or abs(dx)+abs(dy)<1e-6:return None
    from .localization_ko import is_stone_gate
    name="전송 석문" if is_stone_gate(poi.category,getattr(poi,"name",""),getattr(poi,"name_ko","")) else ""
    return RingTarget(poi.id,relative_bearing(map_bearing(dx,dy),snap.camera_heading_deg),max(5,5*round(distance/5)),
                      getattr(poi,"icon_rel",""),_group(poi.category),getattr(poi,"tier","normal"),map_only,recent,name)

class CollectibleCompass:
    """One marker. Up to eight observed rows; one indexed map lookup per .25s."""
    HOLD_S=1.25
    POSE_GRACE_S=.25
    MAP_CACHE_S=.75
    MAX_DISTANCE_M=55.
    MAP_MAX_M=48.5
    MAP_SCAN_MARGIN_M=12.
    MAP_SWITCH_M=3.
    def __init__(self):
        self.last_query=-1e9
        self.reset()
    def reset(self):
        self.ctx=None;self.key=None;self.marker=None;self.map_at=-1e9;self.map_ids=()
        self.last_confirmed=-1e9;self.last_pose=-1e9;self.last_player=None
    def _still_allowed(self,db,opt,snap):
        if self.marker is None:return False
        poi=db.poi_by_id.get(self.marker.pid)
        if poi is None or poi.area_id!=snap.active_area_id or db.is_done(self.marker.pid):return False
        if not _visible_group(db,poi):return False
        group=_group(poi.category)
        return (group in _map_groups(opt) if self.marker.map_only else
                group in opt.groups and _enabled(db,group) and self.marker.pid in db.verified_undone)
    def _distance(self,snap,poi):
        if not _finite(poi.world_x,poi.world_z,poi.native_px,poi.native_py):return None
        return math.hypot(poi.world_x-snap.player_wx,poi.world_z-snap.player_wz)
    def _held(self,snap,db,now):
        if self.marker is None or self.marker.map_only or now-self.last_confirmed>self.HOLD_S:return None
        poi=db.poi_by_id.get(self.marker.pid)
        if poi is None:return None
        # Explicit ambiguous/negative evidence must not be presented as fresh.
        row=next((r for r in snap.nearby_candidates[:8] if r.get("id")==poi.id),None)
        if row is not None and _map_octant(snap,row,poi) is None:return None
        distance=self._distance(snap,poi)
        if distance is None or not 5<=distance<=self.MAX_DISTANCE_M:return None
        return _target(snap,poi,distance,recent=True)
    def _refresh_map(self,snap,db,now,groups):
        if now-self.last_query<.25:return
        self.last_query=now;self.map_at=now;self.map_ids=()
        if not groups or not hasattr(db,"query_visible_pois_indexed"):return
        import numpy as np
        _,rows,xs,ys=db.query_visible_pois_indexed(snap.active_area_id)
        # Native projection is independent of minimap zoom. Existing screen
        # scale is only a fallback for narrow synthetic/legacy adapters.
        area=getattr(db,"areas",{}).get(snap.active_area_id)
        projection=getattr(area,"projection",None)
        scale=getattr(projection,"scale",None)
        if _finite(scale) and scale>0:
            radius=(self.MAP_MAX_M+self.MAP_SCAN_MARGIN_M)*scale
        else:
            scale=getattr(snap,"mm_1080_px_per_native",0)
            if not _finite(scale) or scale<=0:return
            radius=97/scale
        dist2=(xs-snap.player_npx)**2+(ys-snap.player_npy)**2
        ix=np.flatnonzero(dist2<=radius**2)
        found=[]
        for i in ix:
            row=rows[int(i)]
            if row.get("status")=="done":continue
            pid=row.get("id");poi=db.poi_by_id.get(pid)
            if poi is not None and _group(poi.category) in groups and not db.is_done(pid):
                found.append((float(dist2[i]),pid))
        self.map_ids=tuple(pid for _,pid in sorted(found)[:16])
    def sample(self,snap,db,now,*,blocked=False,preferred=None,preferred_confirmed=False):
        opt=getattr(db,"collectible_compass_options",None)
        if (blocked or opt is None or not opt.enabled or not opt.groups or not getattr(db,"star_compass_enabled",False)
                or not getattr(db,"overlay_enabled",False) or not snap.window_found or snap.mode=="big_map" or not _finite(now)):
            self.reset();return None
        ctx=(getattr(db,"profile_revision",0),snap.window_hwnd,snap.active_area_id,snap.viewport_screen_rect,opt,
             frozenset(getattr(db,"active_groups",())),getattr(db,"search_query",""))
        if ctx!=self.ctx:
            self.reset();self.ctx=ctx
        if self.marker and not self._still_allowed(db,opt,snap):
            self.marker=None;self.key=None
        fresh=(snap.mode=="overworld" and snap.player_known and _finite(snap.capture_mono,snap.minimap_confidence,
                    snap.player_npx,snap.player_npy,snap.player_wx,snap.player_wz,getattr(snap,"camera_heading_deg",None))
                and 0<=now-snap.capture_mono<=.5 and snap.minimap_confidence>=.54)
        if not fresh:
            # Map estimates have no pose grace. A recent observation may retain
            # only the last bearing through the existing short transient gap.
            if self.marker is not None and not self.marker.map_only and now-self.last_pose<=self.POSE_GRACE_S:
                from dataclasses import replace
                self.marker=replace(self.marker,recent=True);return self.marker
            # Keep only the indexed candidates through a bounded same-context
            # transient. Never render a direction from a missing camera/pose.
            if now-self.last_pose<=self.POSE_GRACE_S:
                self.key=None
                return None
            self.reset();self.ctx=ctx;return None
        player=(snap.player_wx,snap.player_wz)
        if self.last_player is not None and math.dist(player,self.last_player)>70.:
            self.reset();self.ctx=ctx
        self.last_player=player;self.last_pose=snap.capture_mono
        key=(snap.frame_id,preferred,preferred_confirmed)
        if key==self.key:
            if self.marker and ((self.marker.map_only and now-self.map_at>self.MAP_CACHE_S)
                                or (not self.marker.map_only and now-self.last_confirmed>self.HOLD_S)):self.marker=None
            if self.marker is not None:return self.marker
            # A same-frame completion can invalidate the selected marker;
            # reevaluate other eligible rows instead of hiding until next fix.
        self.key=key
        candidates=[]
        for row in snap.nearby_candidates[:8]:
            pid=row.get("id")
            if not isinstance(pid,str) or pid not in db.verified_undone or db.is_done(pid):continue
            poi=db.poi_by_id.get(pid)
            if poi is None:continue
            group=_group(poi.category)
            if not _visible_group(db,poi) or group not in opt.groups or not _enabled(db,group) or _map_octant(snap,row,poi) is None:continue
            target=_target(snap,poi,row["dist_m"])
            if target is not None:candidates.append((row["dist_m"],target))
        if candidates:
            # Vector priority applies only if that exact PID has a current
            # positive observation. A static held vector is not new evidence.
            chosen=next((t for _,t in candidates if t.pid==preferred),None)
            if chosen is None:
                d,best=min(candidates,key=lambda x:(x[0],x[1].pid))
                old=next((t for od,t in candidates if self.marker is not None and t.pid==self.marker.pid and od<=d+3),None)
                chosen=old or best
            self.marker=chosen;self.last_confirmed=snap.capture_mono;return chosen
        held=self._held(snap,db,now)
        if held is not None:
            self.marker=held;return held
        groups=_map_groups(opt)
        if groups:
            self._refresh_map(snap,db,now,groups)
            options=[]
            if now-self.map_at<=self.MAP_CACHE_S:
                ids=self.map_ids
                # Retain the current eligible point even when a moving
                # dense neighborhood pushes it beyond the bounded scan list.
                if self.marker and self.marker.map_only and self.marker.pid not in ids:
                    ids=(*ids,self.marker.pid)
                for pid in ids:
                    poi=db.poi_by_id.get(pid)
                    if poi is None or poi.area_id!=snap.active_area_id or db.is_done(pid) or not _visible_group(db,poi) or _group(poi.category) not in groups:continue
                    d=self._distance(snap,poi)
                    if d is None or not 5<=d<=self.MAP_MAX_M:continue
                    marker=_target(snap,poi,d,True)
                    if marker:options.append((d,marker))
            if options:
                d,best=min(options,key=lambda x:(x[0],x[1].pid))
                old=next((m for od,m in options if self.marker and self.marker.map_only and m.pid==self.marker.pid and od<=d+self.MAP_SWITCH_M),None)
                self.marker=old or best;return self.marker
        self.marker=None;return None

def marker_layout(marker,state,w,h,radius_scale=1.,offset_y=0):
    """Pure geometry compatibility helper; actual sprite bounds checked by renderer."""
    if marker is None or min(w,h)<320 or not _finite(w,h,radius_scale,offset_y,marker.angle_deg):return None
    font=max(13,min(30,round(min(w,h)*18/1080)))
    unit=font/17;radius=round(min(w,h)*.16*radius_scale)
    near_gps=state.gps is not None and abs(relative_bearing(marker.angle_deg,state.gps.angle_deg))<36
    near_rare=state.kibo is not None and abs(relative_bearing(marker.angle_deg,state.kibo.angle_deg))<36
    spacing=155 if near_rare and near_gps else 120 if near_rare else 95 if near_gps else 0
    radius+=round(spacing*unit)
    a=math.radians(marker.angle_deg);ux,uy=math.sin(a),-math.cos(a)
    center_x,center_y=w/2,h/2+offset_y
    icon_size=max(11,round(17*unit));label_distance=icon_size+font+7
    cx,cy=center_x+radius*ux,center_y+radius*uy
    lx,ly=cx+ux*label_distance,cy+uy*label_distance
    if not (icon_size+4<=cx<=w-icon_size-4 and icon_size+4<=cy<=h-icon_size-4
            and 12<=lx<=w-12 and 12<=ly<=h-12):return None
    return cx,cy,lx,ly,icon_size,font
