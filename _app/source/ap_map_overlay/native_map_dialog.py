"""Native atlas viewer; optional visible-only motion refresh from existing snapshots."""
from math import isfinite,hypot,ceil,sqrt,floor
from time import perf_counter
from collections import defaultdict
from functools import lru_cache
from concurrent.futures import ThreadPoolExecutor
from threading import BoundedSemaphore
from heapq import nsmallest
from datetime import datetime,timezone
import hashlib
from PyQt6.QtCore import Qt,QPoint,QPointF,QRectF,QSize,QRect,QTimer,QEvent
from PyQt6.QtGui import QColor,QImage,QImageReader,QPainter,QPainterPath,QPen,QPolygonF,QTransform,QIcon,QPixmap,QCursor,QShortcut,QKeySequence
from PyQt6.QtWidgets import (QDialog,QWidget,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QSplitter,
    QPushButton,QMessageBox,QLineEdit,QListWidget,QListWidgetItem,QGridLayout,QSizeGrip,QApplication,QScrollArea,QCheckBox)
from .app_meta import resource_root
from .scene_policy import confirmed_scene, MENU_SCENES
from .ai_dialog_theme import apply_ai_theme
from .display_atlas import load_display_atlas, load_detail_atlas
from .public_route_catalog_dialog import REGIONS
from .tracking_status import classify_tracking
from .overlay_visibility import display_hidden, read_display, current_snapshot
from .alert_drag_editor import read_bound_viewport
from .gps_router import native_point_in_bounds, _LANE_HALF_M, _offset_border
from .route_navigation import edge_parts,short_label
from .database import KIBO_PIXEL_DIR,COLLECT_ICON_DIR,RAW_APBM_DIR,FILTER_GROUPS,AREA_ID_TO_KEY
from .local_kibo_icons import PREFIX as LOCAL_KIBO_PREFIX, resolve_url
from .localization_ko import category_label,filter_display_label,point_display_category
from .floating_map import (FloatingPreferences, OPACITIES, MAP_REFRESH_RATES, NEAR_SHORTCUTS, load_preferences, save_preferences,
                           guidance_summary, apply_capture_policy, restore_game_focus, keep_above_game, can_start_map_interaction,
                           foreground_domain, SceneVisibility)

def _known_position(snap,enabled,areas,now=None):
    """Conservative accepted-display gate; capture time is NOT a proof of pose age."""
    if classify_tracking(snap,enabled=enabled)!="fix":return None
    now=perf_counter() if now is None else now
    t=getattr(snap,"capture_mono",0.)
    if type(t) not in (int,float) or not isfinite(t) or not 0<=now-t<=1.:return None
    aid=snap.active_area_id
    x,y=snap.player_npx,snap.player_npy
    if aid not in areas or not native_point_in_bounds(areas[aid],x,y):return None
    return aid,x,y

# Static candidate categories, not assertions about current spawn/open state.
_NEAR_GROUPS=(("키보",("capturable_kibo","kibo_spawn","boss")),
              ("채집",("collect",)),("고정 상자",("chest",)),("일일 상자",("daily_chest",)),
              ("알",("egg","refresh_egg")),("키보 퍼즐",("kibo_puzzle",)),
              ("전망·읽을거리",("viewpoint","reading","fine_book","letter")))
# Explicit manual marks only: exclude repeatable resource/spawn locations.
_NEAR_MARK_CATEGORIES=frozenset(("chest","daily_chest","egg","wumi","astraxiom","kibo_puzzle",
    "challenge","exploration_challenge","puzzle_thunder","playable","viewpoint","reading","fine_book","letter"))
_NEAR_MARK_M=30.
_NEAR_AMBIGUITY_M=2.
_NEAR_LIMIT=15
_ICON_LIMIT=60

def _near_group(p):
    return next((label for label,cats in _NEAR_GROUPS if p.category in cats or
                 (label=="채집" and p.group_id=="collect")), "기타")

def _near_label(db,p):
    if p.species:
        return " / ".join(db.kibo_display_label(raw) for raw in p.species)
    return p.name_ko or p.name

def _near_icon(db,p):
    # In an unfiltered nearby list a compound habitat has multiple candidates.
    # Preserve the exact selected species URL from filtered map rows elsewhere.
    if p.species:
        urls=tuple(db._kibo_species.get(raw,{}).get("icon_url","/assets/icon/kibo.png") for raw in p.species)
        return urls[0] if len(urls)==1 else urls
    if p.group_id=="collect":
        return db._collect_items.get(p.name,{}).get("icon_url","")
    return "/assets/icon/"+p.icon_rel if p.icon_rel else ""

@lru_cache(maxsize=1024)
def _small_icon(url,edge=24):
    edge=max(24,min(48,int(edge)));dpr=edge/24
    if isinstance(url,tuple):
        # Local-only composite of verified candidates, never a fake species.
        imgs=[]
        for one in url:
            if len(imgs)>=2:break
            if one=="/assets/icon/kibo.png":continue
            im=_small_icon(one,edge)
            if im is not None:imgs.append(im)
        if not imgs:return _small_icon("/assets/icon/kibo.png",edge)
        image=QImage(edge,edge,QImage.Format.Format_ARGB32_Premultiplied);image.fill(Qt.GlobalColor.transparent)
        image.setDevicePixelRatio(dpr)
        p=QPainter(image)
        for index,im in enumerate(imgs):
            pic=im.scaled(QSize(round(16*dpr),round(16*dpr)),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.FastTransformation)
            pic.setDevicePixelRatio(dpr)
            p.drawImage(QPointF(0 if index==0 else 8,1 if index==0 else 8),pic)
        if len(url)>len(imgs):
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(21,43,48,235));p.drawRoundedRect(QRectF(12,0,12,10),2,2)
            p.setPen(QColor("#EAF2F4"));f=p.font();f.setPixelSize(7);f.setBold(True);p.setFont(f)
            p.drawText(QRectF(12,0,12,10),Qt.AlignmentFlag.AlignCenter,f"+{len(url)-len(imgs)}")
        p.end();return image
    if url.startswith(LOCAL_KIBO_PREFIX):
        path=resolve_url(url)
        if path is None:return _small_icon("/assets/icon/kibo.png",edge)
        root=path.parent;name=path.name
    elif url.startswith("/static/assets/kibo_pixels/"):
        root=KIBO_PIXEL_DIR;name=url.rsplit("/",1)[-1]
    elif url.startswith("/static/assets/collect_icons/"):
        root=COLLECT_ICON_DIR;name=url.rsplit("/",1)[-1]
    elif url.startswith("/assets/icon/"):
        root=RAW_APBM_DIR/"maps/poi/icons";name=url.removeprefix("/assets/icon/")
    else:return None
    # Only local static files under the known resource paths.
    path=(root/name).resolve()
    if not path.is_relative_to(root.resolve()) or path.suffix.lower()!=".png":return None
    reader=QImageReader(str(path));size=reader.size()
    if not size.isValid():return _small_icon("/assets/icon/kibo.png",edge) if url.startswith(LOCAL_KIBO_PREFIX) else None
    size.scale(QSize(edge,edge),Qt.AspectRatioMode.KeepAspectRatio);reader.setScaledSize(size)
    img=reader.read()
    if img.isNull() and url.startswith(LOCAL_KIBO_PREFIX):return _small_icon("/assets/icon/kibo.png",edge)
    if img.isNull():return None
    img.setDevicePixelRatio(dpr)
    return img

def _near_candidates(db,aid,x,y,radius,group="",query=""):
    wx,wz=db.areas[aid].projection.pixel_to_world(x,y)
    groups=defaultdict(list);q=query.casefold().strip()
    rr=radius*radius
    for p in db.pois_by_area.get(aid,()):
        dx,dz=p.world_x-wx,p.world_z-wz;d2=dx*dx+dz*dz
        if d2>rr:continue
        g=_near_group(p)
        if group and g!=group:continue
        if q and q not in (_near_label(db,p)+" "+p.name+" "+g+" "+category_label(p.category_label)).casefold():continue
        groups[g].append((d2,p.id,p))
    return [(g,len(groups[g]),nsmallest(_ICON_LIMIT if group else _NEAR_LIMIT,groups[g],key=lambda v:(v[0],v[1])))
            for g in [label for label,_ in _NEAR_GROUPS]+["기타"] if groups.get(g)]


def _single_destination_payload(db,pid,aid):
    """Coordinate-only one-point route; do not change exploration completion."""
    from . import route_catalog as rc
    from .easy_route_core import selected_points
    area=db.areas.get(aid)
    if area is None:raise ValueError("지도 지역을 확인해 주세요.")
    p=selected_points([pid],aid,db.poi_by_id,area,native_point_in_bounds)[0]
    name=_near_label(db,p).strip()[:120]
    if not name:raise ValueError("지점 이름을 확인해 주세요.")
    coords=[p.native_px,p.native_py]
    digest=hashlib.sha256(rc._encode([aid,pid,coords,name])).hexdigest()
    route={"schema":rc.SCHEMA,"source":"local-route-draft","route_id":digest,"version":"1",
           "name":name,"region":aid,"coord_frame":rc.NATIVE,
           "strokes":[{"id":"1","label":name,"closed":False,"points":[coords]}],
           "provenance":{"url":"local://staratlas/easy-route","revision":"local-single-v1:"+digest,
             "retrieved_at":datetime.now(timezone.utc).isoformat(),"author":"","rights":"Local navigation-only route.",
             "geometry_status":"verified_exact","source_warnings":[],"source_kind":"local single destination",
             "selected_poi_ids":[pid],"source_record_sha256":digest,"method":"단일 지점 안내",
             "navigation_note":"Static map position only; no guarantee of spawn, open-state, walkability or completion."}}
    rc.validate(route)
    return route


# One decoder for all map canvases. Worker receives only a region ID and returns
# an owned QImage; it never invokes a widget or shares mutable image buffers.
_atlas_decoder = ThreadPoolExecutor(max_workers=1, thread_name_prefix="atlas-detail")
_atlas_decode_slot = BoundedSemaphore(1)

def _submit_detail(aid):
    # Do not accumulate obsolete jobs across hide/reopen or region switches.
    if not _atlas_decode_slot.acquire(blocking=False):
        return None
    try:
        future=_atlas_decoder.submit(load_detail_atlas,aid)
    except Exception:
        _atlas_decode_slot.release()
        raise
    future.add_done_callback(lambda _: _atlas_decode_slot.release())
    return future

class AtlasCanvas(QWidget):
    def __init__(self,parent,selected):
        super().__init__(parent);self.setMinimumSize(280,200)
        self.selected=selected;self.aid=None;self.extent=8192;self.image=None
        self.center=QPointF(4096,4096);self.span=8192.;self.fill_viewport=False
        self.markers={};self.marker_groups={};self._dot_tiles={};self.selected_id=None
        self.route_paths=[];self.warp_lines=[];self.route_token=None
        self.route_line_enabled=True;self.route_guides_enabled=False
        self._guide_state=None;self._guide_scale=None;self._guide_geometry_key=None;self._guide_path=QPainterPath()
        self._coverage_image=None;self._coverage_size=None
        self.target=None;self.player=None;self.player_stale=False;self._drag=None;self._press=None
        self.destination_line=False;self.rejoin_target=None;self.manual_pan=None;self.zoom_centered=None
        self.draft_points=[];self.draft_path=QPainterPath()
        self.icon_mode=False;self.icon_urls={};self.icon_groupable=set();self.cluster_icons=False
        self.marker_sizes={}
        self._sized_dot_groups=None
        self._icon_grid_key=None;self._icon_grid=();self._icon_cluster_counts={}
        self._icon_layer=None;self._icon_layer_grid=None;self._icon_layer_key=None
        self._detail_image=None;self._detail_future=None;self._detail_ticket=None
        self._detail_generation=0;self._detail_failed=False
        self._detail_timer=QTimer(self)
        self._detail_timer.setSingleShot(True)
        self._detail_timer.timeout.connect(self._service_detail)

    def _invalidate_detail(self):
        self._detail_generation+=1;self._detail_image=None;self._detail_failed=False
        self._detail_timer.stop()
        # Drop even a running future: no widget callback and no hidden result
        # retained. The global slot prevents another job until it finishes.
        if self._detail_future is not None:
            self._detail_future.cancel()
        self._detail_future=None;self._detail_ticket=None

    def _wants_detail(self):
        if self.aid not in (100000,101000) or self.image is None or not self.isVisible():
            return False
        # Device pixels, not logical widget pixels (150% DPI included).
        density=self._rect().height()*self.devicePixelRatioF()*self.extent/max(1.,self._view_span())
        return density>self.image.width()*1.10

    def _schedule_detail(self):
        if not self.isVisible() or self._detail_timer.isActive():
            return
        if self._detail_future is not None:
            self._detail_timer.start(40)
        elif self._wants_detail() and self._detail_image is None and not self._detail_failed:
            self._detail_timer.start(160)

    def _service_detail(self):
        if not self.isVisible():
            return
        if self._detail_future is not None:
            if not self._detail_future.done():
                self._detail_timer.start(40);return
            future,ticket=self._detail_future,self._detail_ticket
            self._detail_future=None;self._detail_ticket=None
            if ticket==(self._detail_generation,self.aid) and self._wants_detail():
                try: image=future.result()
                except Exception: image=None
                if image is not None and not image.isNull():
                    self._detail_image=image;self.update()
                else:
                    self._detail_failed=True
        if self._wants_detail() and self._detail_image is None and not self._detail_failed:
            try: self._detail_future=_submit_detail(self.aid)
            except Exception:
                self._detail_failed=True;return
            if self._detail_future is not None:
                self._detail_ticket=(self._detail_generation,self.aid)
            self._detail_timer.start(40)

    def hideEvent(self,event):
        self._dot_tiles.clear()
        self._icon_layer=None;self._icon_layer_grid=None
        self._invalidate_detail()
        super().hideEvent(event)

    def showEvent(self,event):
        super().showEvent(event)
        self._schedule_detail()

    def region(self,aid,extent):
        if aid==self.aid and extent==self.extent:return
        self._sized_dot_groups=None;self._icon_cluster_counts={};self.marker_sizes={}
        self._invalidate_detail();self.set_coverage(None);self._reset_guides()
        self.aid=aid;self.extent=extent;self.span=float(extent);self.center=QPointF(extent/2,extent/2)
        self.image=load_display_atlas(aid)
        self.route_token=None;self.route_paths=[];self.warp_lines=[];self.target=None;self.rejoin_target=None
        self.markers={};self.marker_groups={};self._dot_tiles={};self.icon_urls={};self.selected_id=None;self.player=None;self.player_stale=False;self._icon_grid_key=None;self._icon_grid=();self._icon_layer=None;self._icon_layer_grid=None;self.update()

    def clear_cache(self):
        self._sized_dot_groups=None;self._icon_cluster_counts={};self.marker_sizes={}
        self._invalidate_detail();self.set_coverage(None);self._reset_guides()
        self.aid=None;self.image=None;self.markers={};self.marker_groups={};self._dot_tiles={};self.icon_urls={}
        self._icon_grid_key=None;self._icon_grid=();self._icon_layer=None;self._icon_layer_grid=None
        self.route_paths=[];self.warp_lines=[];self.target=None;self.rejoin_target=None;self.player=None;self.player_stale=False;self.route_token=None
        self.draft_points=[];self.draft_path=QPainterPath()

    def _rect(self):
        if self.fill_viewport:
            return QRectF(6,6,max(1,self.width()-12),max(1,self.height()-12))
        height=max(1,min(self.width()-12,self.height()-12))
        width=max(1,min(self.width()-12,height*self.extent/self.span))
        return QRectF((self.width()-width)/2,(self.height()-height)/2,width,height)
    def _view_span(self):
        # Floating map fills a freely resized rectangle by cropping, never by
        # stretching. Full management map retains the square fit behavior.
        if not self.fill_viewport:return self.span
        r=self._rect()
        return min(self.span,self.extent,self.extent*r.height()/r.width())
    def set_fill_viewport(self,enabled):
        if self.fill_viewport==bool(enabled):return
        self.fill_viewport=bool(enabled);self._clamp();self._icon_grid_key=None;self.update()
    def _horizontal_span(self):
        r=self._rect()
        return self._view_span()*r.width()/r.height()
    def _origin(self):
        return self.center.x()-self._horizontal_span()/2,self.center.y()-self._view_span()/2
    def _clamp(self):
        hx=self._horizontal_span()/2;hy=self._view_span()/2;e=self.extent
        self.center=QPointF(max(hx,min(e-hx,self.center.x())),max(hy,min(e-hy,self.center.y())))
    def resizeEvent(self,event):
        self._clamp();super().resizeEvent(event)
    def _native(self,q):
        r=self._rect();x0,y0=self._origin();scale=self._view_span()/r.height()
        return QPointF(x0+(q.x()-r.left())*scale,y0+(q.y()-r.top())*scale)
    def _screen(self,q):
        r=self._rect();x0,y0=self._origin();scale=r.height()/self._view_span()
        return QPointF(r.left()+(q.x()-x0)*scale,r.top()+(q.y()-y0)*scale)
    def fit(self):
        self.span=float(self.extent);self.center=QPointF(self.extent/2,self.extent/2);self._clamp();self.update()
    def recenter(self,x,y):
        self.span=min(self.span,self.extent/3);self.center=QPointF(x,y);self._clamp();self.update()
    def set_markers(self,rows):
        # Visible DB entries hold rounded presentation positions only. Caller
        # supplies exact local static coordinates for hits, never round on edit.
        # Keep only entries that the new filter still supplies. Avoid thousands
        # of temporary Qt wrappers when a small category changes on a dense map.
        previous=self.markers
        markers={}
        changed=False
        for pid,x,y,status in rows:
            entry=previous.get(pid)
            if entry is None or entry[1]!=status or entry[0].x()!=x or entry[0].y()!=y:
                entry=(QPointF(x,y),status)
                changed=True
            markers[pid]=entry
        if not changed and len(markers)==len(previous) and all(a==b for a,b in zip(markers,previous)):
            return
        self.markers=markers
        self._sized_dot_groups=None
        grouped=defaultdict(list)
        for p,status in self.markers.values():grouped[status].append(p)
        self.marker_groups={s:QPolygonF(q) for s,q in grouped.items()}
        self._dot_tiles.clear()
        self._icon_cluster_counts.clear();self._icon_grid_key=None;self._icon_grid=();self._icon_layer=None;self._icon_layer_grid=None
        if self.selected_id not in self.markers:self.selected_id=None
        self.update()
    def set_icons(self,urls,enabled,groupable=()):
        urls=urls if enabled else {};groupable=set(groupable) if enabled else set()
        if self.icon_urls==urls and self.icon_mode==enabled and self.icon_groupable==groupable:return
        self.icon_urls=urls;self.icon_mode=enabled;self.icon_groupable=groupable
        self._icon_cluster_counts.clear();self._icon_grid_key=None;self._icon_grid=();self._icon_layer=None;self._icon_layer_grid=None;self.update()

    def set_marker_sizes(self, sizes):
        if sizes==self.marker_sizes:return
        self.marker_sizes=sizes
        self._sized_dot_groups=None
        self._icon_layer=None;self._icon_layer_grid=None;self._dot_tiles.clear();self.update()

    def set_cluster_icons(self,enabled):
        if self.cluster_icons==bool(enabled):return
        self.cluster_icons=bool(enabled);self._icon_cluster_counts.clear();self._icon_grid_key=None;self._icon_grid=();self._icon_layer=None;self._icon_layer_grid=None;self.update()

    def _stable_icon_grid(self,r):
        """Only identical, dense resource markers may share one 24px cell.
        Never hide a landmark or a collectible behind a different category.
        World-anchoring keeps identities stable during pan/follow motion.
        """
        h=max(1.,r.height())
        view_span=self._view_span();key=(view_span/h,self.cluster_icons)
        if self._icon_grid_key==key:return self._icon_grid
        step=24*view_span/h
        cells={};counts=defaultdict(int);individual=[];bulk=[]
        for pid,(q,status) in self.markers.items():
            url=self.icon_urls.get(pid)
            if not self.cluster_icons or pid not in self.icon_groupable or not url:
                (bulk if pid in self.icon_groupable else individual).append((pid,q,status));continue
            x,y=floor(q.x()/step),floor(q.y()/step)
            cell=(x,y,url,status);counts[cell]+=1
            cx=(x+.5)*step;cy=(y+.5)*step
            rank=((q.x()-cx)**2+(q.y()-cy)**2,str(pid))
            prior=cells.get(cell)
            if prior is None or rank<prior[0]:cells[cell]=(rank,pid,q,status)
        # Draw landmarks and collectible objects above bulk resources.
        self._icon_grid=tuple((pid,q,status) for _,pid,q,status in cells.values())+tuple(bulk)+tuple(individual)
        self._icon_cluster_counts={row[1]:counts[cell] for cell,row in cells.items()}
        self._icon_cluster_counts.update((pid,1) for pid,_,_ in bulk+individual)
        self._icon_grid_key=key
        return self._icon_grid

    def _visible_stable_icons(self,r):
        x0,y0=self._origin();view_span=self._view_span();scale=r.height()/view_span
        x1=x0+r.width()/scale;y1=y0+view_span
        # Keep partially visible icons at the boundary, rather than popping
        # them when their centre crosses the clip rect.
        pad=64/scale
        for pid,q,status in self._stable_icon_grid(r):
            if x0-pad<=q.x()<=x1+pad and y0-pad<=q.y()<=y1+pad:
                yield pid,QPointF(r.left()+(q.x()-x0)*scale,r.top()+(q.y()-y0)*scale),status

    def set_coverage(self,image,size=None):
        if self._coverage_image is image and self._coverage_size==size:return
        self._coverage_image=image;self._coverage_size=size;self.update()

    def set_route_line_enabled(self,enabled):
        if self.route_line_enabled==bool(enabled):return
        self.route_line_enabled=bool(enabled);self.update()

    def _reset_guides(self):
        self._guide_state=None;self._guide_scale=None;self._guide_geometry_key=None
        self._guide_path=QPainterPath()

    def set_route_guides_enabled(self,enabled):
        if self.route_guides_enabled==bool(enabled):return
        self.route_guides_enabled=bool(enabled)
        self._refresh_route_guides()
        self.update()

    def _refresh_route_guides(self):
        state,scale=self._guide_state,self._guide_scale
        if not self.route_guides_enabled or state is None or scale is None or not isfinite(scale) or scale<=0 or state.active_area_id!=self.aid or state.completed:
            if self._guide_geometry_key is not None or not self._guide_path.isEmpty():
                self._guide_geometry_key=None;self._guide_path=QPainterPath()
            return
        # Do not rebuild on every observation interval or change of active index.
        key=(state.waypoints,state.active_area_id,scale)
        if key==self._guide_geometry_key:return
        self._guide_geometry_key=key
        path=QPainterPath();run=[];last=-2
        def flush():
            if len(run)<2:return
            for half in (_LANE_HALF_M*scale,-_LANE_HALF_M*scale):
                tail=None
                for ax,ay,bx,by,_ in _offset_border(run,half):
                    if tail!=(ax,ay):path.moveTo(ax,ay)
                    path.lineTo(bx,by);tail=(bx,by)
        # edge_parts excludes manual warps and segment breaks; do not offset
        # across gaps or invent an approach beyond the actual route endpoints.
        for i,_,_,_ in edge_parts(state,()):
            a,b=state.waypoints[i:i+2]
            start,end=(a.npx,a.npy),(b.npx,b.npy)
            if not all(isfinite(v) for v in (*start,*end)) or hypot(end[0]-start[0],end[1]-start[1])<=1e-6:
                flush();run=[];last=-2;continue
            if i!=last+1 or not run or run[-1]!=start:
                flush();run=[start]
            run.append(end);last=i
        flush()
        self._guide_path=path

    def set_route(self,state,navigation=None,projection_scale=None):
        self._guide_state=state;self._guide_scale=projection_scale
        self._refresh_route_guides()
        intervals=navigation.intervals if navigation is not None else ()
        token=(state.gps_version,state.route_id,state.active_idx,state.active_area_id,self.aid,intervals)
        if token==self.route_token:return
        self.route_token=token;self.target=None;self.rejoin_target=None;paths={};warps=[]
        if state.active_area_id==self.aid and not state.completed:
            route=state.waypoints
            for a,b in zip(route,route[1:]):
                if b.warp_anchor_id is not None:
                    warps.append((QPointF(a.npx,a.npy),QPointF(b.npx,b.npy)))
            for i,lo,hi,observed in edge_parts(state,intervals):
                a,b=route[i:i+2];dx=b.npx-a.npx;dy=b.npy-a.npy
                p=QPointF(a.npx+lo*dx,a.npy+lo*dy);q=QPointF(a.npx+hi*dx,a.npy+hi*dy)
                path=paths.setdefault(observed,QPainterPath());path.moveTo(p);path.lineTo(q)
            if state.target is not None:self.target=QPointF(state.target.native_px,state.target.native_py)
        # At crossings, unobserved geometry remains visible over gray.
        self.route_paths=sorted(paths.items(),key=lambda item:not item[0]);self.warp_lines=warps;self.update()
    def set_draft(self,points):
        self.draft_points=[QPointF(p.native_px,p.native_py) for p in points]
        self.draft_path=QPainterPath()
        if self.draft_points:
            self.draft_path.moveTo(self.draft_points[0])
            for q in self.draft_points[1:]:self.draft_path.lineTo(q)
        self.update()
    def follow_player(self,x,y):
        old=QPointF(self.center)
        self.center=QPointF(x,y);self._clamp()
        if self.center!=old:self.update()
    def set_rejoin(self,target):
        p=QPointF(*target) if target is not None else None
        if p!=self.rejoin_target:self.rejoin_target=p;self.update()
    def set_player(self,pos,*,stale=False):
        q=None if pos is None else QPointF(pos[0],pos[1])
        stale=bool(stale and q is not None)
        if stale or q is None:self.set_rejoin(None)
        if q==self.player and stale==self.player_stale:return
        self.player=q;self.player_stale=stale;self.update()
    @staticmethod
    def _pen(color,width,style=Qt.PenStyle.SolidLine):
        p=QPen(QColor(color),width,style,Qt.PenCapStyle.RoundCap);p.setCosmetic(True);return p
    def _paint_icon_rows(self,p,r,rows):
        edge=24 if self.devicePixelRatioF()<=1 else 36 if self.devicePixelRatioF()<=1.5 else 48
        for pid,screen,status in rows:
            url=self.icon_urls.get(pid)
            img=_small_icon(url,edge) if url else None
            iw,ih=(img.width()/img.devicePixelRatio(),img.height()/img.devicePixelRatio()) if img is not None else (16,16)
            factor=self.marker_sizes.get(pid,100)/100
            iw*=factor;ih*=factor
            p.setOpacity(.50 if status=="done" else 1.)
            if img is not None:
                p.drawImage(QRectF(screen.x()-iw/2,screen.y()-ih/2,iw,ih),img)
            else:
                # Unknown/missing art is a deliberate outlined pin, not a
                # false game-specific icon or an unexplained cyan dot.
                p.setPen(self._pen("#1A3441",1.6));p.setBrush(QColor("#AACCC6"))
                d=7*factor
                p.drawPolygon(QPolygonF([screen+QPointF(0,-d),screen+QPointF(d,0),screen+QPointF(0,d),screen+QPointF(-d,0)]))
            p.setOpacity(1.)
            count=self._icon_cluster_counts.get(pid,1)
            if count>1:
                count_text=str(count)
                bw=max(16,p.fontMetrics().horizontalAdvance(count_text)+6)
                badge=QRectF(min(r.right()-bw,screen.x()+iw/2-4),max(r.top(),screen.y()-ih/2-5),bw,15)
                p.setPen(self._pen("#A0BFC7",1));p.setBrush(QColor("#19313E"))
                p.drawRoundedRect(badge,5,5);p.setPen(QColor("#F2FAFC"));p.drawText(badge,Qt.AlignmentFlag.AlignCenter,count_text)
            if status=="done":
                # The icon itself stays subdued; an explicit tiny check
                # distinguishes completed from unavailable/low-confidence.
                badge=QPointF(screen.x()+iw/2-3,screen.y()+ih/2-3)
                p.setPen(self._pen("#233039",1));p.setBrush(QColor("#B7D0C4"))
                p.drawEllipse(badge,5,5)
                p.setPen(self._pen("#204137",1.4))
                p.drawLine(badge+QPointF(-2.5,0),badge+QPointF(-.5,2))
                p.drawLine(badge+QPointF(-.5,2),badge+QPointF(3,-2))

    def _paint_icons(self,p,r):
        # Cache the static all-map marker layer for overview scales. Pan/follow,
        # player and route updates then composite one image instead of 6000 icons.
        # At close zoom retain the existing viewport-only renderer; max 9 MiB.
        grid=self._stable_icon_grid(r)
        scale=r.height()/self._view_span();dpr=self.devicePixelRatioF()
        side=self.extent*scale*dpr
        if side>1536 or side<1:
            self._icon_layer=None;self._icon_layer_grid=None;self._icon_layer_key=None
            self._paint_icon_rows(p,r,self._visible_stable_icons(r));return
        key=(scale,dpr,p.font().toString(),self.extent)
        if self._icon_layer_grid is not grid or self._icon_layer_key!=key:
            size=ceil(side)
            im=QImage(size,size,QImage.Format.Format_ARGB32_Premultiplied)
            if im.isNull():
                self._paint_icon_rows(p,r,self._visible_stable_icons(r));return
            im.fill(Qt.GlobalColor.transparent)
            painter=QPainter(im);painter.scale(dpr,dpr);painter.setFont(p.font())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            extent_rect=QRectF(0,0,self.extent*scale,self.extent*scale)
            self._paint_icon_rows(painter,extent_rect,((pid,QPointF(q.x()*scale,q.y()*scale),status) for pid,q,status in grid))
            painter.end()
            self._icon_layer=im;self._icon_layer_grid=grid;self._icon_layer_key=key
        x0,y0=self._origin()
        p.drawImage(r,self._icon_layer,QRectF(x0*scale*dpr,y0*scale*dpr,r.width()*dpr,r.height()*dpr))

    def _paint_dot_markers(self,p,r,x0,y0,view_span,dirty=None):
        if self.marker_sizes:
            if self._sized_dot_groups is None:
                groups=defaultdict(list)
                for pid,(q,status) in self.markers.items():
                    groups[(status,self.marker_sizes.get(pid,100))].append(q)
                self._sized_dot_groups={key:QPolygonF(points) for key,points in groups.items()}
            for (status,size),poly in self._sized_dot_groups.items():
                p.setPen(self._pen({"done":"#8195A1","verified_undone":"#F5D283"}.get(status,"#8AF0D3"),
                                   max(2,round(4*size/100))))
                p.drawPoints(poly)
            return
        # Only dense, zoomed-out-of-view point layers benefit. Keep the
        # original opaque batch/order for overview and small lists. Index
        # lazily, with the exact marker geometry as its only dependency.
        units=view_span/r.height()
        width=r.width()*units
        # QWidget backing-store damage can be much smaller than the viewport
        # (e.g. the local software cursor moves above the canvas). Qt clips
        # raster output to that damage, but still submits the full dot batch.
        # Bound point submission by a conservative superset of the damage.
        left,top,right,bottom=x0,y0,x0+width,y0+view_span
        if dirty is not None:
            clipped=QRectF(dirty).intersected(r)
            if clipped.isEmpty():return
            left=x0+(clipped.left()-r.left())*units
            top=y0+(clipped.top()-r.top())*units
            right=x0+(clipped.right()-r.left())*units
            bottom=y0+(clipped.bottom()-r.top())*units
        narrow=(right-left)*(bottom-top) < self.extent*self.extent*.36
        margin=4*units  # conservative cosmetic pen footprint incl. fractional pixels
        left-=margin;top-=margin;right+=margin;bottom+=margin
        for status,poly in self.marker_groups.items():
            p.setPen(self._pen({"done":"#8195A1","verified_undone":"#F5D283"}.get(status,"#8AF0D3"),4))
            if not narrow or len(poly)<512:
                p.drawPoints(poly)
                continue
            tiles=self._dot_tiles.get(status)
            if tiles is None:
                # Fixed number of cells on the atlas, bounded by point count.
                # Preserve full polygon for overview; no view-dependent
                # state or new worker, no impact on hit testing or icons.
                cells=defaultdict(list)
                step=max(1.,self.extent/16.)
                # Iterating QPolygonF materializes a QPointF copy per dot.
                # The source dict has the same within-status insertion order.
                for q,point_status in self.markers.values():
                    if point_status!=status:continue
                    if not (isfinite(q.x()) and isfinite(q.y())):
                        cells=None
                        break
                    cells[(floor(q.x()/step),floor(q.y()/step))].append(q)
                if cells is None:
                    # Defensive fallback for unexpected nonfinite input:
                    # do not change the existing Qt batch's behavior.
                    self._dot_tiles[status]=False
                    p.drawPoints(poly)
                    continue
                tiles=[]
                for points in cells.values():
                    batch=QPolygonF(points)
                    tiles.append((batch,batch.boundingRect().getCoords()))
                tiles=tuple(tiles)
                self._dot_tiles[status]=tiles
            if tiles is False:
                p.drawPoints(poly)
                continue
            for batch,(xmin,ymin,xmax,ymax) in tiles:
                if xmin<=right and xmax>=left and ymin<=bottom and ymax>=top:
                    p.drawPoints(batch)

    def paintEvent(self,event):
        p=QPainter(self);p.fillRect(self.rect(),QColor("#101C26"));r=self._rect()
        if self.image is None:
            p.setPen(QColor("#D8E6ED"));p.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"지도 자료를 불러오지 못했습니다.");return
        self._schedule_detail()
        image=self._detail_image if self._detail_image is not None and self._wants_detail() else self.image
        x0,y0=self._origin();s=image.width()/self.extent;view_span=self._view_span()
        # Preserve Beta16 smooth-only magnification, including physical DPI.
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,r.height()*self.devicePixelRatioF()>view_span*s)
        p.drawImage(r,image,QRectF(x0*s,y0*s,self._horizontal_span()*s,view_span*s))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,False)
        p.setClipRect(r)
        tr=QTransform();tr.translate(r.left(),r.top());tr.scale(r.height()/view_span,r.height()/view_span);tr.translate(-x0,-y0)
        p.setWorldTransform(tr)
        if self._coverage_image is not None and self._coverage_size is not None:
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,True)
            cw,ch=self._coverage_size
            target=QRectF(x0,y0,self._horizontal_span(),view_span).intersected(QRectF(0,0,cw,ch))
            if not target.isEmpty():
                iw,ih=self._coverage_image.width(),self._coverage_image.height()
                src=QRectF(target.x()*iw/cw,target.y()*ih/ch,target.width()*iw/cw,target.height()*ih/ch)
                p.drawImage(target,self._coverage_image,src)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform,False)
        if not self.icon_mode:
            self._paint_dot_markers(p,r,x0,y0,view_span,event.rect())
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        if self.route_line_enabled:
            if self.route_guides_enabled and not self._guide_path.isEmpty():
                p.setPen(self._pen("#50E6DA",1.5,Qt.PenStyle.DashLine));p.drawPath(self._guide_path)
            for observed,path in self.route_paths:
                p.setPen(self._pen("#101C26",4));p.drawPath(path)
                p.setPen(self._pen("#84969B" if observed else "#F8C764",2));p.drawPath(path)
            p.setPen(self._pen("#C8A5FF",3,Qt.PenStyle.DashLine))
            for a,b in self.warp_lines:p.drawLine(a,b)
        if self.draft_points:
            p.setPen(self._pen("#12202C",5));p.drawPath(self.draft_path)
            p.setPen(self._pen("#FFD373",2.8));p.drawPath(self.draft_path)
        if self.destination_line and not self.player_stale and self.player is not None and self.target is not None:
            # Bearing only, not a terrain-aware route.
            p.setPen(self._pen("#A8E4D5",1.5,Qt.PenStyle.DashLine))
            p.drawLine(self.player,self.target)
        if self.rejoin_target is not None and self.player is not None and not self.player_stale:
            p.setPen(self._pen("#F0B966",2,Qt.PenStyle.DashLine))
            p.drawLine(self.player,self.rejoin_target)
        p.resetTransform()
        def pin(q,color,radius):
            if q is None:return
            q=self._screen(q)
            if not r.contains(q):return
            p.setPen(self._pen("#12202C",2));p.setBrush(QColor(color));p.drawEllipse(q,radius,radius)
        if self.icon_mode:self._paint_icons(p,r)
        pin(self.target,"#FFD373",6)
        if self.rejoin_target is not None and self.player is not None and not self.player_stale:pin(self.rejoin_target,"#F0B966",4)
        if self.selected_id in self.markers:pin(self.markers[self.selected_id][0],"#FFFFFF",max(4,round(7*self.marker_sizes.get(self.selected_id,100)/100)))
        bridge = self.estimate_source() if getattr(self, "estimate_source", None) else None
        if bridge is not None:
            from .rare_estimate_ui import marker_image
            for record in bridge.snapshot():
                if record.area != self.aid:
                    continue
                q = self._screen(QPointF(record.x, record.y))
                if r.contains(q):
                    p.drawImage(QRectF(q.x()-12, q.y()-12, 24, 24), marker_image(record.status))
        pin(self.player,"#F0B966" if self.player_stale else "#4CDBFF",6)
        placed=[]
        for i,q in enumerate(self.draft_points,1):
            pos=self._screen(q)
            if not r.contains(pos):continue
            pin(q,"#FFD373",5)
            badge=QRectF(pos.x()+6,pos.y()-9,26,18)
            if not r.contains(badge) or any(badge.intersects(old) for old in placed):continue
            p.setPen(self._pen("#12202C",1));p.setBrush(QColor("#FFD373"));p.drawRoundedRect(badge,3,3)
            p.setPen(QColor("#12202C"));p.drawText(badge,Qt.AlignmentFlag.AlignCenter,str(i));placed.append(badge)
        if self.player_stale:
            p.setClipping(False)
            label="마지막 위치 · 인식 중"
            fm=p.fontMetrics()
            width=min(self.width()-12,fm.horizontalAdvance(label)+20)
            badge=QRectF(6,max(6,self.height()-fm.height()-18),max(1,width),fm.height()+10)
            p.setPen(self._pen("#D8AC68",1));p.setBrush(QColor("#242C32"))
            p.drawRoundedRect(badge,4,4)
            p.setPen(QColor("#F6D49A"));p.drawText(badge,Qt.AlignmentFlag.AlignCenter,label)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton and self._rect().contains(e.position()):
            self._press=e.position();self._drag=(e.position(),QPointF(self.center))
    def mouseMoveEvent(self,e):
        if self._drag is None:return
        q,c=self._drag;delta=e.position()-q
        if hypot(delta.x(),delta.y())>=3:
            if self.manual_pan is not None:self.manual_pan()
            scale=self._view_span()/self._rect().height()
            self.center=c-QPointF(delta.x()*scale,delta.y()*scale);self._clamp();self.update()
    def mouseReleaseEvent(self,e):
        if self._drag is None:return
        q=self._press;self._drag=None;self._press=None
        if hypot((e.position()-q).x(),(e.position()-q).y())>=4:return
        loc=e.position();best=None
        if not self._rect().contains(loc):return
        candidates=self._visible_stable_icons(self._rect()) if self.icon_mode else (
            (pid,self._screen(pos),status) for pid,(pos,status) in self.markers.items())
        for pid,screen,_ in candidates:
            dist=hypot(screen.x()-loc.x(),screen.y()-loc.y())
            # Landmark/collectible priority breaks only coincident ties.
            rank=(dist,pid in self.icon_groupable,str(pid))
            if dist<=max(10, 10*self.marker_sizes.get(pid,100)/100) and (best is None or rank<best[0]):best=(rank,pid)
        self.selected_id=best[1] if best else None;self.selected(self.selected_id);self.update()
    def wheelEvent(self,e):
        delta=e.angleDelta().y() or e.pixelDelta().y()
        if not delta:return
        self.zoom(.8 if delta>0 else 1.25,e.position());e.accept()
    def zoom(self,factor,anchor=None):
        centered=self.zoom_centered is not None and self.zoom_centered()
        where=self._rect().center() if anchor is None or centered else anchor
        before=self._native(where)
        self.span=max(self.extent/64,min(self.extent,self._view_span()*factor))
        self.center+=before-self._native(where);self._clamp();self.update()

class FloatingDragHandle(QLabel):
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:
            handle=self.window().windowHandle()
            if handle is not None and handle.startSystemMove():
                e.accept();return
        super().mousePressEvent(e)

class NativeMapDialog(QDialog):
    """Hub supplies refresh_existing(snapshot,gps_state) only while visible.
    On open and explicit user action read existing snapshots at most once; no timer.
    """
    def __init__(self,parent,db,gps,engine=None,*,nearby_enabled=True,destination_enabled=True):
        super().__init__(parent);self.db=db;self.gps=gps;self.engine=engine
        self._nearby_enabled=bool(nearby_enabled);self._destination_enabled=bool(destination_enabled)
        self._destination_editing=False
        self._floating=False;self._float_locked=False;self._float_compact=False
        self._float_intent=False;self._float_suppressed=False;self._float_scene=SceneVisibility();self._float_leave_since=None
        self._float_manual_scene=None
        self._float_prefs=None;self._float_normal_geometry=None;self._float_normal_flags=None
        self._coverage_token=None;self._sweep_controls=[];self._route_guide_controls=[];self._sweep_ui_token=None
        self._float_allow_capture=False;self._float_follow_first=True;self._float_last_status=None
        self._float_overlay_hwnd=lambda:0
        self._float_hover=False;self._float_filter_token=None;self._float_filter_rows={}
        self._drawer_base=None;self._drawer_open_geometry=None;self._drawer_page=None;self._drawer_transition=False
        self._drawer_body_sizes=None;self._drawer_left=False;self._float_mode_geometry={}
        self._inline_expand_base=None
        # Default remains the hub's 250 ms update; faster motion is opt-in.
        self._motion_timer=QTimer(self)
        self._motion_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._motion_timer.timeout.connect(self._refresh_float_motion)
        self._loading_float_prefs=False
        self._marker_preference_loaded=False
        self._float_text_input=False;self._float_interaction=False;self._float_alt_attempted=False;self._float_focus_transition=False;self._float_initial_zoom=True
        self._float_near=False;self._float_filter=False;self._float_normal_min=None
        self._initial_region_pending=True
        self._float_fix=None
        self._cache_token=None;self._rows=[];self._selected=None;self._last_pos=None
        self._profile_revision=None;self._state_version=None;self._last_status=None
        self._near_rows=[];self._near_token=None;self._near_pos=None;self._last_gps=None;self._near_hwnd=None
        self._near_initial_fit=False
        self._near_snapshot=None;self._near_bound=None;self._near_undo_record=None
        self._near_refresh_pending=False
        self.setWindowTitle("전체 지도");apply_ai_theme(self)
        self.setMinimumSize(560,400)
        avail=self.screen().availableGeometry();self.resize(min(870,avail.width()-20),min(570,avail.height()-30))
        layout=QVBoxLayout(self);layout.setContentsMargins(10,9,10,9);layout.setSpacing(6)
        self.float_menu=QWidget(self);self.float_menu.setObjectName("floatingMapMenu")
        self.float_menu_layout=QVBoxLayout(self.float_menu)
        self.float_menu_layout.setContentsMargins(0,0,0,0);self.float_menu_layout.setSpacing(4)
        self.float_header=QWidget();header=QHBoxLayout(self.float_header)
        header.setContentsMargins(0,0,0,0);header.setSpacing(4)
        self.float_drag=FloatingDragHandle("지도 · F9");self.float_drag.setCursor(Qt.CursorShape.SizeAllCursor)
        self.float_drag.setToolTip("이곳을 끌어 지도 위치 이동")
        self.float_drag.setObjectName("aiCount");header.addWidget(self.float_drag,1)
        self.float_rate=QComboBox()
        self.float_rate.setAccessibleName("지도 위치 표시 갱신 속도")
        self.float_rate.setToolTip("지도 위치만 갱신합니다. 게임 화면 인식 속도는 바뀌지 않아요.")
        for rate in MAP_REFRESH_RATES:
            self.float_rate.addItem("기본 (4회/초)" if rate==4 else f"{rate}회/초",rate)
        self.float_settings_btn=QPushButton("지도 표시 설정");self.float_settings_btn.setCheckable(True)
        self.float_settings_btn.setToolTip("지도 갱신 속도·투명도·확대·클릭 통과·확장")
        header.addWidget(self.float_settings_btn)
        self.float_rate.currentIndexChanged.connect(self._float_rate_changed)
        self.float_close_btn=QPushButton("×");self.float_close_btn.setFixedWidth(32)
        self.float_close_btn.setAccessibleName("게임 위 지도 숨기기")
        self.float_close_btn.clicked.connect(self.hide_floating);header.addWidget(self.float_close_btn)
        self.float_header.hide();self.float_menu_layout.addWidget(self.float_header)
        floating=QGridLayout();floating.setSpacing(4)
        self.float_btn=QPushButton("게임 위 지도");self.float_btn.setToolTip("같은 지도 창을 게임 위에 띄웁니다. F9로 열고 닫을 수 있어요.")
        self.float_follow=QPushButton("따라가기");self.float_follow.setCheckable(True);self.float_follow.setChecked(True)
        self.float_follow.setToolTip("켜면 현재 위치를 따라갑니다. 지도를 끌면 꺼집니다.")
        self.float_follow.setStyleSheet("QPushButton:checked { background:#2D7569; border-color:#8AC7BA; color:#FFFFFF; }")
        self.float_compact_btn=QPushButton("상세 보기");self.float_compact_btn.setToolTip("간편 지도와 상세 조작 화면을 전환합니다. 지도 배율은 그대로 유지됩니다.")
        self.float_lock_btn=QPushButton("지도 조작 잠금");self.float_lock_btn.setToolTip("게임 조작을 위해 지도 클릭을 통과시킵니다. F9로 숨긴 뒤 다시 열면 잠금이 풀립니다.")
        self.float_opacity=QComboBox();self.float_opacity.setAccessibleName("플로팅 지도 투명도")
        for n in OPACITIES:self.float_opacity.addItem(f"{n}%",n)
        self.float_opacity.setToolTip("게임 위 지도 창의 불투명도")
        self.float_zoom_in=QPushButton("+");self.float_zoom_out=QPushButton("−")
        self.float_zoom_in.setAccessibleName("게임 위 지도 확대")
        self.float_zoom_out.setAccessibleName("게임 위 지도 축소")
        self.float_zoom_in.setToolTip("지도 확대 (휠 위)")
        self.float_zoom_out.setToolTip("지도 축소 (휠 아래)")
        self.float_filter_btn=QPushButton("수집·탐험");self.float_filter_btn.setCheckable(True)
        self.float_filter_btn.setToolTip("탐험 대상 표시와 미니맵 후보 감지를 설정합니다.")
        self._retry_display = None
        self._retry_until = 0.
        self.float_recenter=QPushButton("내 위치")
        self.float_recenter.setToolTip("현재 인식 위치로 한 번 이동합니다. 따라가기 설정은 유지합니다.")
        self.float_recenter.setEnabled(False)
        self.float_recenter.clicked.connect(self._recenter)
        self.float_marker_btn=QPushButton("표시: 점")
        self.float_marker_btn.setCheckable(True)
        self.float_marker_btn.setAccessibleName("지도 점·아이콘 전환")
        self.float_marker_btn.setToolTip("현재 점 표시 · 클릭하면 아이콘 표시")
        self.float_marker_btn.clicked.connect(lambda checked:self.icon_btn.setChecked(checked))
        self.float_done_btn=QPushButton("완료 숨기기")
        self.float_done_btn.setCheckable(True)
        self.float_done_btn.setAccessibleName("완료한 지도 지점 표시 전환")
        self.float_done_btn.setToolTip("완료 기록은 유지됩니다. 체크 취소하려면 완료 지점을 다시 표시하고 선택하세요.")
        self.float_done_btn.clicked.connect(lambda checked:self._float_update_filters(hide_done=checked))
        self.float_discovery_btn=QPushButton("발견 위치")
        self.float_discovery_btn.setEnabled(False)
        self.float_discovery_btn.setToolTip("최근 인식된 지도 지점의 위치 보기 · 기존 경로는 유지")
        self.float_discovery_btn.clicked.connect(self._show_discovery)
        self._discovery_id=None
        self.float_cluster_btn=QPushButton("채집물 묶기: 꺼짐");self.float_cluster_btn.setCheckable(True);self.float_cluster_btn.setChecked(False)
        self.float_cluster_btn.setToolTip("같은 채집물만 겹칠 때 묶습니다. 끄면 모든 아이콘을 개별 표시합니다.")
        self.float_cluster_btn.clicked.connect(self._float_cluster_changed)
        self.float_near_btn=QPushButton("주변 목록")
        self.float_near_btn.setAccessibleName("주변 지점 목록 열기")
        self.float_near_btn.setToolTip("상세 지도로 자동 확장하여 주변의 정적 지도 후보 목록을 표시합니다.")
        self.float_near_btn.clicked.connect(self._open_float_nearby)
        self.float_controls=(self.float_recenter,self.float_follow,self.float_marker_btn,
                              self.float_done_btn,self.float_filter_btn,self.float_discovery_btn,self.float_cluster_btn,self.float_near_btn)
        floating.addWidget(self.float_btn,0,0,1,3)
        for i,w in enumerate(self.float_controls):
            if w is self.float_cluster_btn:floating.addWidget(w,3,0,1,2)
            elif w is self.float_near_btn:floating.addWidget(w,3,2)
            else:floating.addWidget(w,1+i//3,i%3)
            w.hide()
        for col in range(3):floating.setColumnStretch(col,1)
        self.float_menu_layout.addLayout(floating)
        # Inline settings page: no new window or focus transition.
        self.float_settings=QScrollArea();self.float_settings.setWidgetResizable(True)
        self.float_settings.setFrameShape(QScrollArea.Shape.NoFrame)
        self.float_settings.setStyleSheet("QScrollArea{background:#192630;border:0;}")
        self.float_settings.viewport().setStyleSheet("background:#192630;")
        self.float_settings_content=QWidget();self.float_settings_content.setObjectName("floatingSettingsContent")
        self.float_settings_content.setStyleSheet("QWidget#floatingSettingsContent{background:#192630;}")
        settings=QGridLayout(self.float_settings_content)
        self.float_settings.setWidget(self.float_settings_content)
        settings.setContentsMargins(4,4,4,4);settings.setSpacing(4)
        self._float_settings_grid=settings
        self._float_speed_label=QLabel("지도 갱신 속도");self._float_speed_label.setToolTip("지도 위치 표시 갱신 속도 (게임 FPS와 별개)")
        self._float_opacity_label=QLabel("불투명도")
        self._float_hint_label=QLabel("근처 발견물 안내")
        self._settings_reflow_key=None
        self.float_hint_buttons={}
        for i,(mode,title) in enumerate((("brief","잠깐"),("persistent","계속"),("off","끄기"))):
            btn=QPushButton(title);btn.setCheckable(True);btn.setAccessibleName("근처 발견물 안내 "+title)
            btn.clicked.connect(lambda _=False,m=mode:self._set_float_hint_mode(m))
            self.float_hint_buttons[mode]=btn
        from PyQt6.QtWidgets import QSpinBox
        self.float_hint_time_label=QLabel("잠깐 표시 시간")
        self.float_hint_seconds=QSpinBox();self.float_hint_seconds.setRange(1,30);self.float_hint_seconds.setSuffix("초")
        self.float_hint_seconds.setAccessibleName("근처 발견물 표시 시간")
        self.float_hint_seconds.valueChanged.connect(self._set_float_hint_seconds)
        self.float_sweep_widget=self._make_sweep_controls()
        self._reflow_float_settings(0)
        self._settings_viewport=self.float_settings.viewport()
        self._settings_viewport.installEventFilter(self)
        self.float_settings.hide()
        self.float_settings_btn.toggled.connect(self._float_settings_open)
        self.float_btn.clicked.connect(self._toggle_floating_button)
        self.float_follow.toggled.connect(self._follow_changed)
        self.float_compact_btn.clicked.connect(lambda:self._set_float_compact(not self._float_compact))
        self.float_lock_btn.clicked.connect(self._lock_floating)
        self.float_opacity.currentIndexChanged.connect(self._float_opacity_changed)
        self.float_status=QLabel("");self.float_status.setWordWrap(True);self.float_status.setObjectName("aiCount")
        self.float_status.hide();self.float_menu_layout.addWidget(self.float_status)
        self.float_filters=QScrollArea();self.float_filters.setWidgetResizable(True)
        self.float_filters.setFrameShape(QScrollArea.Shape.NoFrame)
        self.float_filters.setStyleSheet("QScrollArea{background:#192630;border:0;}")
        self.float_filters.viewport().setStyleSheet("background:#192630;")
        self.float_filter_content=QWidget();self.float_filter_content.setObjectName("floatingFilterContent")
        self.float_filter_content.setStyleSheet("QWidget#floatingFilterContent{background:#192630;}")
        ff=QVBoxLayout(self.float_filter_content)
        ff.setContentsMargins(2,2,2,2);ff.setSpacing(4)
        scope=QLabel("모든 지역 · 즉시 반영 · 완료 기록 유지");scope.setWordWrap(True);ff.addWidget(scope)
        self.float_filter_sets_btn=QPushButton("필터 세트")
        self.float_filter_sets_btn.setAccessibleName("지도 필터 세트 저장 및 적용")
        self.float_filter_sets_btn.clicked.connect(self._open_named_filter_sets)
        ff.addWidget(self.float_filter_sets_btn)
        self.float_preview=QCheckBox("미니맵에 미완료 탐험 지점 표시")
        self.float_preview.setToolTip("게임 아이콘이 나타나기 전에도 지도에 기록된 퍼즐·도전 위치를 미리 표시합니다. 실제 등장이나 완료를 의미하지 않습니다.")
        self.float_preview.setChecked(getattr(self.db,"exploration_preview_enabled",True))
        self.float_preview.toggled.connect(self._toggle_exploration_preview)
        ff.addWidget(self.float_preview)
        self.float_ring_controls=self._add_ring_controls(ff)
        self.float_auto_checks=self._add_auto_checks(ff,responsive=True)
        self.float_bulk={};self.float_groups={}
        self.float_bulk_controls=QWidget();bulk=QGridLayout(self.float_bulk_controls)
        bulk.setContentsMargins(0,0,0,0);bulk.setSpacing(3)
        ff.addWidget(self.float_bulk_controls)
        self._float_bulk_grid=bulk
        self.float_bulk_controls.hide()
        for i,(kind,title) in enumerate((("kibo","키보"),("collect","채집물"))):
            check=QCheckBox(f"전체 {title}");check.setTristate(True)
            check.setToolTip("모든 지역의 "+title+" 종류 전체 선택 / 전체 해제")
            detail=QPushButton("종류 선택");detail.setCheckable(True)
            bulk.addWidget(check,i,0);bulk.addWidget(detail,i,1)
            check.clicked.connect(lambda _=False,k=kind:self._float_bulk_toggle(k))
            detail.toggled.connect(lambda checked,k=kind:self._float_show_types(k,checked))
            self.float_bulk[kind]=(check,detail)
        self.float_type_panel=QWidget();tl=QVBoxLayout(self.float_type_panel)
        tl.setContentsMargins(0,0,0,0)
        self.float_type_search=QLineEdit();self.float_type_search.setPlaceholderText("종류 검색")
        self.float_type_search.installEventFilter(self)
        self.float_type_search.textChanged.connect(self._float_fill_types);tl.addWidget(self.float_type_search)
        self.float_type_list=QListWidget();self.float_type_list.setMinimumHeight(70)
        self.float_type_list.itemChanged.connect(self._float_type_changed)
        tl.addWidget(self.float_type_list,1);self.float_type_panel.hide();ff.addWidget(self.float_type_panel,1)
        self._float_type_kind=None
        self.float_general_panel=QWidget();general=QVBoxLayout(self.float_general_panel)
        general.setContentsMargins(0,0,0,0);general.setSpacing(3)
        grid=QGridLayout();grid.setSpacing(3)
        for g in FILTER_GROUPS:
            key=g["id"]
            if key in ("capturable_kibo","collect"):continue
            check=QCheckBox(filter_display_label(g))
            if key=="daily_chest":check.setToolTip("매일 05시 기준 초기화되는 로컬 체크. 실제 오늘 등장 여부는 알 수 없습니다.")
            if key=="explore_misc":
                check.setToolTip("전망 지점·읽을거리·고급 문서·편지. 완료 체크는 직접 할 수 있어요.")
            check.clicked.connect(lambda checked,k=key:self._map_toggle_group(k,checked))
            i=len(self.float_groups);self.float_groups[key]=check;grid.addWidget(check,i//2,i%2)
        general.addLayout(grid)
        self._float_group_grid=grid
        self.float_hide_done=QCheckBox("완료 지점 숨기기")
        self.float_hide_done.clicked.connect(lambda checked:self._float_update_filters(hide_done=checked))
        general.addWidget(self.float_hide_done)
        self.float_icon_mode=QCheckBox("종류별 아이콘 표시")
        self.float_icon_mode.toggled.connect(lambda checked:self.icon_btn.setChecked(checked))
        general.addWidget(self.float_icon_mode)
        self.float_clear_search=QPushButton("지도 검색 제한 해제")
        self.float_clear_search.clicked.connect(lambda:self._float_update_filters(search_query=""))
        general.addWidget(self.float_clear_search);self.float_clear_search.hide()
        ff.addWidget(self.float_general_panel,1)
        self.float_filters.setWidget(self.float_filter_content)
        self._filter_reflow_key=None
        self._filter_viewport=self.float_filters.viewport()
        self._filter_viewport.installEventFilter(self)
        self.float_filters.hide()
        self.float_filter_btn.toggled.connect(self._float_filter_open)
        self.float_point_box=QWidget();point=QVBoxLayout(self.float_point_box)
        point.setContentsMargins(0,0,0,0);point.setSpacing(3)
        self.float_point_label=QLabel("");self.float_point_label.setWordWrap(True);point.addWidget(self.float_point_label)
        row=QHBoxLayout();self.float_point_go=QPushButton("여기로 안내");self.float_point_mark=QPushButton("완료 체크")
        row.addWidget(self.float_point_go);row.addWidget(self.float_point_mark);point.addLayout(row)
        self.float_point_go.clicked.connect(self._start_destination);self.float_point_mark.clicked.connect(self._mark)
        self.float_point_box.hide();self.float_menu_layout.addWidget(self.float_point_box)
        layout.addWidget(self.float_menu)
        self.top_controls=QWidget();top=QHBoxLayout(self.top_controls);top.setContentsMargins(0,0,0,0)
        self.region=QComboBox();self.category=QComboBox()
        for aid in db.areas:self.region.addItem(REGIONS.get(aid,str(aid)),aid)
        self.category.addItem("표시 중인 모든 종류","")
        self.region.setAccessibleName("지도 지역");self.category.setAccessibleName("현재 표시 중인 지점 종류")
        self.category.setToolTip("현재 켜진 지도 지점 중 이 창에서 보여줄 종류를 고릅니다.")
        self.fit_btn=QPushButton("전체 보기");self.recenter_btn=QPushButton("내 위치 찾기")
        self.zoom_in=QPushButton("+");self.zoom_out=QPushButton("-")
        self.zoom_in.setToolTip("확대");self.zoom_out.setToolTip("축소")
        self.zoom_in.setAccessibleName("지도 확대");self.zoom_out.setAccessibleName("지도 축소")
        for b in (self.zoom_in,self.zoom_out):b.setMaximumWidth(36)
        for w in (self.region,self.category,self.fit_btn,self.recenter_btn):top.addWidget(w)
        self.estimate_btn = QPushButton("이로치 추정 기록")
        self.estimate_btn.setEnabled(False)
        self.estimate_btn.setAccessibleName("이로치 추정 기록 보기 및 판정")
        self.estimate_btn.clicked.connect(self._open_rare_estimates)
        top.addWidget(self.estimate_btn)
        layout.addWidget(self.top_controls)
        self.mode_controls=QWidget();modes=QHBoxLayout(self.mode_controls);modes.setContentsMargins(0,0,0,0);self.near_btn=QPushButton("주변 지점 목록");self.near_btn.setCheckable(True)
        self.near_btn.setToolTip("현재 위치 주변의 정적 지도 지점 목록을 봅니다. 실제 발견·획득 여부는 보장하지 않습니다.")
        self.icon_btn=QPushButton("점으로 보기");self.icon_btn.setCheckable(True)
        self.icon_btn.setToolTip("점 또는 종류별 아이콘 전환 · 아이콘 없는 지점은 테두리 표식")
        self.icon_btn.setAccessibleName("지도 점·아이콘 전환")
        for btn in (self.near_btn,self.icon_btn):
            btn.setStyleSheet("QPushButton:checked { background:#2D7569; border-color:#8AC7BA; color:#FFFFFF; }")
        modes.addWidget(self.near_btn);modes.addWidget(self.icon_btn)
        self.map_filter_btn=QPushButton("수집요소 표시 설정");self.map_filter_btn.setCheckable(True)
        self.map_filter_btn.setToolTip("이곳에서 바꾼 설정은 전체 지도와 게임 위 지도에 함께 적용됩니다.")
        self.map_filter_btn.setVisible(self._nearby_enabled);self.map_filter_btn.setMinimumHeight(28)
        modes.addWidget(self.map_filter_btn);modes.addStretch(1)
        from .ui_text_scale import make_text_selector
        modes.addWidget(QLabel("글자 크기"));self.text_scale_select=make_text_selector(self);modes.addWidget(self.text_scale_select);layout.addWidget(self.mode_controls)
        self.near_btn.setVisible(self._nearby_enabled);self.near_btn.setEnabled(self._nearby_enabled)
        self.map_filter_panel=QWidget();fl=QVBoxLayout(self.map_filter_panel);fl.setContentsMargins(0,0,0,0);fl.setSpacing(4)
        scope=QLabel("전체 지도·게임 위 지도 공통 설정 · 완료 기록은 유지");scope.setWordWrap(True);fl.addWidget(scope)
        self.map_filter_sets_btn=QPushButton("필터 세트")
        self.map_filter_sets_btn.setAccessibleName("지도 필터 세트 저장 및 적용")
        self.map_filter_sets_btn.clicked.connect(self._open_named_filter_sets)
        fl.addWidget(self.map_filter_sets_btn)
        fl.addWidget(self._make_sweep_controls())
        self.map_ring_controls=self._add_ring_controls(fl)
        self.map_auto_checks=self._add_auto_checks(fl)
        grid=QGridLayout();grid.setSpacing(4);self.map_group_buttons={}
        for g in FILTER_GROUPS:
            key=g["id"]
            if key in ("capturable_kibo","collect"):continue
            btn=QPushButton(filter_display_label(g));btn.setCheckable(True);btn.setMinimumHeight(28)
            if key=="daily_chest":btn.setToolTip("일일 후보 위치 · 실제 등장 여부 미확인 · 오늘의 로컬 체크")
            if key=="explore_misc":
                btn.setToolTip("전망 지점·읽을거리·고급 문서·편지. 완료 체크는 직접 할 수 있어요.")
            btn.setStyleSheet("QPushButton:checked { background:#2D7569; border-color:#8AC7BA; color:#FFFFFF; }")
            btn.setIcon(QIcon(str(RAW_APBM_DIR/"maps/poi/icons"/g["icon"])))
            btn.clicked.connect(lambda checked,k=key:self._map_toggle_group(k,checked))
            i=len(self.map_group_buttons);self.map_group_buttons[key]=btn;grid.addWidget(btn,i//3,i%3)
        fl.addLayout(grid)
        types=QHBoxLayout()
        for kind,title in (("kibo","키보 종류 선택"),("collect","채집물 종류 선택")):
            btn=QPushButton(title);btn.setMinimumHeight(28)
            btn.clicked.connect(lambda _=False,k=kind:self._map_pick_kind(k));types.addWidget(btn)
        fl.addLayout(types)
        self.map_filter_panel.hide();layout.addWidget(self.map_filter_panel)
        self.map_filter_btn.toggled.connect(self._map_show_filters)
        self._map_filter_token=None
        self.near_controls=QWidget();near=QHBoxLayout(self.near_controls);near.setContentsMargins(0,0,0,0)
        self.near_group=QComboBox();self.near_group.addItem("모든 종류","")
        for label,_ in _NEAR_GROUPS:self.near_group.addItem(label,label)
        self.near_group.addItem("기타","기타")
        self.near_radius=QComboBox()
        for radius in (150,300,600):self.near_radius.addItem(f"반경 {radius}m",radius)
        self.near_search=QLineEdit();self.near_search.setPlaceholderText("이름 검색 (Enter)")
        self.near_group.setAccessibleName("주변 지점 종류");self.near_radius.setAccessibleName("주변 탐색 반경")
        self.near_search.setAccessibleName("주변 지점 이름 검색")
        self.near_refresh=QPushButton("새로 보기")
        for w in (self.near_group,self.near_radius,self.near_search,self.near_refresh):near.addWidget(w)
        layout.addWidget(self.near_controls);self.near_controls.hide()
        self.near_actions=QWidget();actions=QVBoxLayout(self.near_actions);actions.setContentsMargins(0,0,0,0);actions.setSpacing(2)
        self.near_feedback=QLabel("가까운 지점을 선택한 뒤 직접 완료를 확인하세요.");self.near_feedback.setWordWrap(True)
        self.near_feedback.setTextFormat(Qt.TextFormat.PlainText);self.near_feedback.setAccessibleName("주변 목록 작업 결과")
        actions.addWidget(self.near_feedback)
        self.near_policy_hint=QLabel("이 종류는 주변 완료 체크 대상이 아닙니다. 전체 지도에서 직접 확인하세요. 이 목록은 자동 획득을 판정하지 않습니다.")
        self.near_policy_hint.setWordWrap(True);self.near_policy_hint.setTextFormat(Qt.TextFormat.PlainText)
        self.near_policy_hint.hide();actions.addWidget(self.near_policy_hint)
        action_row=QHBoxLayout();self.near_undo=QPushButton("최근 체크 취소");self.near_undo.setEnabled(False);self.near_undo.setAutoDefault(False)
        self.near_undo.setAccessibleName("이 목록에서 최근 직접 체크한 지점 취소")
        self.near_key=QComboBox();self.near_key.setAccessibleName("주변 목록 전용 체크 단축키")
        for key in NEAR_SHORTCUTS:self.near_key.addItem(key or "단축키 없음",key)
        action_row.addWidget(self.near_undo);action_row.addStretch(1);action_row.addWidget(self.near_key);actions.addLayout(action_row)
        layout.addWidget(self.near_actions);self.near_actions.hide()
        self.near_undo.clicked.connect(self._undo_near)
        self.near_key.currentIndexChanged.connect(self._near_key_changed)
        self.body_layout=body=QSplitter(Qt.Orientation.Horizontal);body.setChildrenCollapsible(False);self.canvas=AtlasCanvas(self,self._select);self.canvas.manual_pan=self._manual_pan;self.canvas.zoom_centered=lambda:self._floating and self.float_follow.isChecked();body.addWidget(self.canvas);body.setStretchFactor(0,1)
        self.canvas.estimate_source = lambda: getattr(self.engine, "rare_estimates", None)
        self.near_list=QListWidget();self.near_list.setMinimumWidth(160)
        self.near_list.setAccessibleName("주변 지점 목록");self.near_list.setToolTip("지점을 클릭하거나 방향키로 선택한 뒤 Enter를 누르면 지도에서 위치를 확인합니다.")
        self.near_list.setIconSize(QSize(24,24));self.near_list.setWordWrap(True);body.addWidget(self.near_list);body.setStretchFactor(1,0);body.setSizes([600,230])
        self._near_shortcut=QShortcut(QKeySequence(),self.near_list)
        self._near_shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._near_shortcut.setAutoRepeat(False);self._near_shortcut.setEnabled(False)
        self._near_shortcut.activated.connect(self._near_shortcut_action)
        self.near_list.hide();layout.addWidget(body,1)
        from .gamepad_runtime import NearbyPad
        self.near_pad = NearbyPad(self, action_row)
        # Map tools are always at the map edge, never buried in a settings page.
        self.map_tools=QWidget(self.canvas); self.map_tools.setObjectName("mapEdgeTools")
        self.map_tools.setStyleSheet("QWidget#mapEdgeTools {background:#101A23;border:1px solid #526875;border-radius:6px;} QWidget#mapEdgeTools QPushButton {padding:2px 8px;min-height:30px;}")
        tools=QHBoxLayout(self.map_tools);tools.setContentsMargins(3,3,3,3);tools.setSpacing(3)
        for b in (self.zoom_in,self.zoom_out,self.float_zoom_in,self.float_zoom_out,self.float_compact_btn):
            b.setMinimumWidth(34);b.setMaximumWidth(42);tools.addWidget(b)
        self.float_compact_btn.setMinimumWidth(88);self.float_compact_btn.setMaximumWidth(132)
        self.float_zoom_in.hide();self.float_zoom_out.hide();self.float_compact_btn.hide()
        self.canvas.installEventFilter(self)
        self._place_map_tools()
        self.float_drawer=QWidget(self);self.float_drawer.setObjectName("mapSideDrawer")
        self.float_drawer.setStyleSheet("QWidget#mapSideDrawer {background:#101A23;border:1px solid #405862;border-radius:6px;}")
        self.float_drawer_layout=QVBoxLayout(self.float_drawer);self.float_drawer_layout.setContentsMargins(10,8,10,8);self.float_drawer_layout.setSpacing(6)
        drawer_header=QHBoxLayout();self.float_drawer_title=QLabel("수집·탐험")
        drawer_header.addWidget(self.float_drawer_title,1)
        self.float_drawer_close=QPushButton("×");self.float_drawer_close.setFixedWidth(34)
        self.float_drawer_close.setAccessibleName("설정 패널 닫기")
        self.float_drawer_close.clicked.connect(self._close_drawer_page)
        drawer_header.addWidget(self.float_drawer_close);self.float_drawer_layout.addLayout(drawer_header)
        # Keep the two pages in their usual host even when closed. Moving a
        # styled subtree between parents repolishes every child on Windows.
        body.insertWidget(1,self.float_drawer)
        self.float_drawer_layout.addWidget(self.float_settings,1)
        self.float_drawer_layout.addWidget(self.float_filters,1)
        self.float_drawer.hide()
        self.note=QLabel("지도: 현재 표시 설정 기준 · 드래그/휠 확대 · 노란 실선: 경로 · 보라 점선: 수동 순간이동 · 하늘색 점: 최근 인식 위치")
        self.note.setWordWrap(True);layout.addWidget(self.note)
        self.status=QLabel("");self.status.setTextFormat(Qt.TextFormat.PlainText);self.status.setWordWrap(True);layout.addWidget(self.status)
        self.bottom_controls=QWidget();bottom=QHBoxLayout(self.bottom_controls);bottom.setContentsMargins(0,0,0,0);self.detail=QLabel("지도 지점을 눌러 자세히 보기")
        self.detail.setTextFormat(Qt.TextFormat.PlainText);self.detail.setWordWrap(True)
        self.mark_btn=QPushButton("완료 체크");self.mark_btn.setEnabled(False);self.mark_btn.setAutoDefault(False)
        self.mark_btn.setToolTip("직접 획득한 지점만 체크하세요. 잘못 체크했다면 완료 지점을 다시 표시해 선택 후 취소할 수 있습니다.")
        self.float_point_mark.setToolTip(self.mark_btn.toolTip())
        self.destination_btn=QPushButton("여기로 안내");self.destination_btn.setObjectName("aiPrimary")
        self.destination_btn.setEnabled(False);self.destination_btn.setVisible(self._destination_enabled)
        self.destination_btn.setToolTip("선택한 지도 좌표 한 곳만 안내합니다. 실제 등장이나 획득 여부는 알 수 없습니다.")
        bottom.addWidget(self.detail,1);bottom.addWidget(self.destination_btn);bottom.addWidget(self.mark_btn);layout.addWidget(self.bottom_controls)
        self.float_grip=QSizeGrip(self);self.float_grip.hide();layout.addWidget(self.float_grip,0,Qt.AlignmentFlag.AlignRight)
        self.region.currentIndexChanged.connect(self._change_region)
        self.category.currentIndexChanged.connect(self._filter_changed)
        self.fit_btn.clicked.connect(self.canvas.fit);self.recenter_btn.clicked.connect(self._recenter)
        self.zoom_in.clicked.connect(lambda:self.canvas.zoom(.8));self.zoom_out.clicked.connect(lambda:self.canvas.zoom(1.25))
        self.float_zoom_in.clicked.connect(lambda:self.canvas.zoom(.8))
        self.float_zoom_out.clicked.connect(lambda:self.canvas.zoom(1.25))
        self.mark_btn.clicked.connect(self._mark)
        self.destination_btn.clicked.connect(self._start_destination)
        self.near_btn.toggled.connect(self._toggle_near)
        self.icon_btn.toggled.connect(self._toggle_icons)
        self._loading_float_prefs=True
        saved=load_preferences()
        self.canvas.set_route_line_enabled(saved.route_line);self.canvas.set_route_guides_enabled(saved.route_guides);self._sync_sweep_controls()
        self.near_key.blockSignals(True);self.near_key.setCurrentIndex(max(0,self.near_key.findData(saved.nearby_shortcut)));self.near_key.blockSignals(False)
        self._near_shortcut.setKey(QKeySequence(saved.nearby_shortcut))
        self.icon_btn.setChecked(saved.icons)
        self._float_cluster_changed(saved.cluster_icons)
        self._loading_float_prefs=False
        self._marker_preference_loaded=True
        # F9 is a different top-level window from the quick menu. It needs
        # its own local painted cursor in the same compatibility mode.
        import os
        if os.environ.get("AP_QUICK_PANEL_SOFT_CURSOR","1")=="1":
            from .map_quick_tools import _LocalCursorScope
            self._f9_cursor=_LocalCursorScope(self,eligible=self._f9_cursor_allowed)
        else:self._f9_cursor=None
        self.near_group.currentIndexChanged.connect(self._near_changed)
        self.near_radius.currentIndexChanged.connect(self._near_changed)
        self.near_search.returnPressed.connect(self._near_changed)
        self.near_refresh.clicked.connect(self._near_changed)
        self.near_list.itemClicked.connect(self._near_selected)
        self.near_list.itemActivated.connect(self._near_selected)
        self.near_list.currentItemChanged.connect(lambda item,_old:self._near_selected(item) if self.near_btn.isChecked() else None)
    def _toggle_floating_button(self):
        if self._floating:self.leave_floating()
        else:self.show_floating(user_requested=True)

    def _f9_cursor_allowed(self):
        return (not display_hidden(self.db) and self._floating and self.floating_requested and not self._float_suppressed
                and not self._float_locked and self.isVisible()
                and QApplication.activePopupWidget() is None
                and QApplication.activeModalWidget() is None
                and foreground_domain(self,self.engine,self._float_overlay_hwnd()) in ("game","own","unsupported"))

    def _refresh_f9_cursor(self):
        scope=getattr(self,"_f9_cursor",None)
        if scope is None:return
        # _place revalidates eligibility for every inside event; avoid a
        # second foreground query on each hub refresh.
        scope._place(QCursor.pos())

    def set_float_capture_policy(self, allow_capture):
        self._float_allow_capture=bool(allow_capture)

    def set_float_overlay_provider(self,provider):
        self._float_overlay_hwnd=provider

    def _floating_minimum(self, w, h):
        if self._floating and self.screen() is not None:
            avail=self.screen().availableGeometry();w=min(w,avail.width());h=min(h,avail.height())
        self.setMinimumSize(w,h)
        recovery=getattr(self,"_window_recovery",None)
        if recovery is not None:recovery.nominal_minimum=QSize(w,h)

    def _float_cluster_changed(self,checked):
        self.canvas.set_cluster_icons(checked)
        self.float_cluster_btn.setChecked(checked)
        self.float_cluster_btn.setText("채집물 묶기: 켜짐" if checked else "채집물 묶기: 꺼짐")
        if not self._loading_float_prefs and self._floating and not self._save_floating():
            self._loading_float_prefs=True
            try:self._float_cluster_changed(load_preferences().cluster_icons)
            finally:self._loading_float_prefs=False
            self.float_status.setText("묶기 설정 저장 실패 · 이전 설정 유지")

    def _save_floating(self):
        if not self._floating:return
        g=self._drawer_map_geometry() if self._drawer_base is not None else (self._inline_expand_base or self.geometry())
        self._float_mode_geometry[self._float_compact]=QRect(g)
        def stored(mode):
            r=self._float_mode_geometry.get(mode)
            return None if r is None else (r.x(),r.y(),r.width(),r.height())
        self._float_prefs=FloatingPreferences(self._float_compact,
             int(self.float_opacity.currentData() or 85),(g.x(),g.y(),g.width(),g.height()),int(self.float_rate.currentData() or 4),self.icon_btn.isChecked(),stored(True),stored(False),self.canvas.cluster_icons,self.near_key.currentData() or "",self.canvas.route_line_enabled,self.canvas.route_guides_enabled)
        return save_preferences(self._float_prefs)

    def _show_floating_window(self):
        if display_hidden(self.db) or getattr(self,"_display_restore_pending",False):
            self._float_suppressed=True;self.hide();return False
        if not self.floating_requested:return False
        # Tool windows do not add an app taskbar button; frameless avoids native chrome.
        flags=Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        if (self._float_compact and not (self._float_text_input or self._float_interaction)) or self._float_locked:
            flags|=Qt.WindowType.WindowDoesNotAcceptFocus
        if self._float_locked:
            flags|=Qt.WindowType.WindowTransparentForInput
        g=self.geometry()
        if self.windowFlags()!=flags:self.setWindowFlags(flags)
        self.setGeometry(g)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True)
        # Force creation of our own HWND, before making it visible.
        self.winId()
        if not apply_capture_policy(self,self._float_allow_capture):
            self._float_intent=False;self._float_suppressed=False;self.hide()
            QMessageBox.warning(None,"게임 위 지도","화면 공유 설정을 적용하지 못해 지도를 표시하지 않았어요.")
            return False
        if self.isMinimized():self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.show()
        keep_above_game(self,self.engine,self._float_overlay_hwnd())
        self._refresh_f9_cursor()
        return True

    @property
    def floating_requested(self):
        return self._floating and self._float_intent

    def _float_scene_allowed(self,snap):
        nonplay=self._float_scene.sample(snap,fresh_menu_only=True)
        domain=foreground_domain(self,self.engine,self._float_overlay_hwnd())
        eligible=domain in ("game","own","unsupported") and not display_hidden(self.db)
        manual=getattr(self,"_float_manual_scene",None)
        scene=confirmed_scene(snap)
        if manual is not None:
            if not eligible or manual!=(getattr(snap,"window_hwnd",0),scene) or scene not in MENU_SCENES:
                self._float_manual_scene=None
            else:
                nonplay=False
        return eligible and not nonplay

    def _allow_manual_float_scene(self,snap):
        # Only explicit F9 may reveal this positively identified menu.
        if self.isMinimized() or display_hidden(self.db) or getattr(self,"_display_restore_pending",False):return False
        scene=confirmed_scene(snap)
        domain=foreground_domain(self,self.engine,self._float_overlay_hwnd())
        if scene not in MENU_SCENES or domain not in ("game","own","unsupported"):return False
        self._float_manual_scene=(getattr(snap,"window_hwnd",0),scene)
        return True

    def recover_floating(self,snap):
        if not self.floating_requested or self.isMinimized() or display_hidden(self.db):return False
        self._allow_manual_float_scene(snap)
        shown=self._sync_float_visibility(snap)
        if not shown:self._float_manual_scene=None
        return shown

    def _sync_float_visibility(self,snap):
        if not self.floating_requested:return False
        if self.isMinimized():
            self._float_manual_scene=None;return False
        display=read_display(self.db)
        if display.epoch!=getattr(self,"_display_epoch",0):
            self._display_epoch=display.epoch
            self._float_fix=None;self.canvas.set_player(None)
            self.canvas.destination_line=False;self.canvas.update()
            self._near_bound=None;self._near_undo_record=None
            self._display_restore_pending=True
        allowed=self._float_scene_allowed(snap)
        if getattr(self,"_display_restore_pending",False) and allowed:
            capture=getattr(self.engine,"capture",None)
            hwnd=getattr(capture,"last_hwnd",0)
            view=read_bound_viewport(hwnd)
            allowed=bool(view is not None and capture.binding_current() and current_snapshot(snap,hwnd,view.physical,perf_counter()))
            if allowed:self._display_restore_pending=False
        if not allowed:
            self._near_bound=None;self._near_undo_record=None
            self._float_suppressed=True
            self.canvas.set_coverage(None);self._coverage_token=None
            self._float_interaction=False;self._float_text_input=False;self._float_alt_attempted=False
            self._float_leave_since=None
            if self.isVisible():self.hide()
            self._motion_timer.stop()
            return False
        if self._float_suppressed:
            self._float_suppressed=False
            if not self._show_floating_window():return False
        return self.isVisible() and not self.isMinimized()

    def _apply_float_geometry(self,compact,*,initial=False):
        from .window_recovery import fit_frame,choose_work_area
        avail=self.screen().availableGeometry()
        remembered=self._float_mode_geometry.get(bool(compact))
        if remembered is not None:
            work=choose_work_area(remembered,[screen.availableGeometry() for screen in QApplication.screens()],avail)
            if work is not None:avail=work
            target=QRect(remembered)
        else:
            w,h=self._preset_float_size(compact,avail)
            target=QRect(avail.right()-w-17,avail.top()+48,w,h) if initial else QRect(self.x(),self.y(),w,h)
        # On a genuinely short logical work area, a fixed 200px child
        # minimum can exceed the remaining splitter height. Qt then clips
        # the canvas (including its bottom controls) instead of resizing it.
        # Allow a smaller but functional viewport in detailed F9 only.
        self.canvas.setMinimumHeight(120 if not compact and avail.height()<700 else 200)
        self.setGeometry(fit_frame(target,avail,self.minimumSize()))
        self.layout().activate();self.canvas._clamp();self._place_map_tools()

    def show_floating(self,*,user_requested=False):
        if self.floating_requested:return
        was_floating=self._floating
        self._float_intent=True;self._float_suppressed=False;self._float_leave_since=None
        if not was_floating:
            if self.isVisible():self.hide()
            self._float_normal_flags=self.windowFlags()
            self._float_normal_geometry=self.geometry()
            self._float_normal_min=self.minimumSize()
            self._float_prefs=load_preferences()
            self._float_mode_geometry={mode:QRect(*g) for mode,g in ((True,self._float_prefs.compact_geometry),(False,self._float_prefs.detail_geometry)) if g is not None}
            if self._float_prefs.geometry:self._float_mode_geometry[self._float_prefs.compact]=QRect(*self._float_prefs.geometry)
            self._float_near=self.near_btn.isChecked()
            self._float_filter=self.map_filter_btn.isChecked()
            self._floating=True
            self.canvas.set_fill_viewport(True)
        self._loading_float_prefs=True
        saved=load_preferences()
        self.canvas.set_route_line_enabled(saved.route_line);self.canvas.set_route_guides_enabled(saved.route_guides);self._sync_sweep_controls()
        self.near_key.blockSignals(True);self.near_key.setCurrentIndex(max(0,self.near_key.findData(saved.nearby_shortcut)));self.near_key.blockSignals(False)
        self._near_shortcut.setKey(QKeySequence(saved.nearby_shortcut))
        self.icon_btn.setChecked(saved.icons)
        self.float_rate.setCurrentIndex(self.float_rate.findData(self._float_prefs.refresh_rate))
        self._float_cluster_changed(saved.cluster_icons)
        self._loading_float_prefs=False
        self._float_locked=False;self._float_text_input=False;self._float_interaction=False;self._float_alt_attempted=False
        self.float_btn.hide();self.float_bulk_controls.setVisible(self.float_filter_btn.isChecked())
        self.recenter_btn.hide();self.icon_btn.hide();self.map_filter_btn.setChecked(False);self.map_filter_btn.hide()
        self.float_settings_btn.setChecked(False)
        self.float_header.show();self.float_grip.show()
        for w in self.float_controls:w.show()
        self.float_status.show();self._sync_float_pages()
        self.float_lock_btn.setEnabled(True)
        self.float_lock_btn.setText("지도 조작 잠금")
        self.float_opacity.setCurrentIndex(self.float_opacity.findData(self._float_prefs.opacity))
        self.setWindowOpacity(self._float_prefs.opacity/100)
        if not was_floating:
            self._set_float_compact(self._float_prefs.compact, resize=False)
        self._float_hover=False
        self._apply_float_menu_mode()
        self._place_map_tools()
        if not was_floating:self._float_follow_first=True;self._float_initial_zoom=True
        # Apply mode geometry before the first visible frame (including
        # restored saved sizes), not after showEvent/Qt layout recovery.
        if not was_floating:self._apply_float_geometry(self._float_compact,initial=True)
        snap=self.engine.get_snapshot() if self.engine else None
        if user_requested:self._allow_manual_float_scene(snap)
        if not self._float_scene_allowed(snap):
            self._near_bound=None;self._near_undo_record=None
            self._float_suppressed=True;self.hide();return
        if not self._show_floating_window():return
        self.update_float_hover()
        self._sync_motion_timer()

    def hide_floating(self):
        self._float_manual_scene=None
        self._near_undo_record=None;self._near_bound=None
        self._float_intent=False;self._float_suppressed=False;self._float_leave_since=None
        self._refresh_f9_cursor()
        self._float_text_input=False;self._float_interaction=False;self._float_alt_attempted=False
        self.float_settings_btn.setChecked(False);self.float_filter_btn.setChecked(False)
        active=self.isActiveWindow()
        self._save_floating()
        restore_game_focus(self,self.engine,active)
        self.hide()

    def leave_floating(self):
        self._float_manual_scene=None
        self._near_undo_record=None;self._near_bound=None
        if not self._floating:return
        self._save_floating();self._float_locked=False
        self._set_float_compact(False,resize=False)
        self._floating=False;self._float_intent=False;self._float_suppressed=False;self._float_leave_since=None
        self._refresh_f9_cursor()
        self.canvas.set_fill_viewport(False)
        self.canvas.setMinimumHeight(200)
        self._place_map_tools()
        self._float_fix=None;self.canvas.set_player(None)
        self._motion_timer.stop()
        self._apply_float_menu_mode()
        self.setWindowFlags(self._float_normal_flags)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,False)
        self.setWindowOpacity(1.)
        self._floating_minimum(self._float_normal_min.width(),self._float_normal_min.height())
        self.setGeometry(self._float_normal_geometry)
        self.float_btn.setText("게임 위 지도");self.float_btn.show()
        self.recenter_btn.show();self.icon_btn.show();self.map_filter_btn.setVisible(self._nearby_enabled)
        self.float_filter_btn.setChecked(False);self.float_settings_btn.setChecked(False)
        self.float_settings.hide();self.float_bulk_controls.hide();self.float_point_box.hide()
        self.float_header.hide();self.float_grip.hide()
        for w in self.float_controls:w.hide()
        self.float_menu.show()
        self.float_status.hide();self.canvas.destination_line=False
        if self._float_near:self.near_btn.setChecked(True)
        if self._float_filter:self.map_filter_btn.setChecked(True)
        self.winId();apply_capture_policy(self,True)
        self.show();self.raise_();self.activateWindow()

    @staticmethod
    def _preset_float_size(compact,avail):
        return (440,380) if compact else (min(1200,max(850,round(avail.width()*.62))),min(900,max(650,round(avail.height()*.82))))

    def _set_float_compact(self,compact,*,resize=True):
        if resize and self._floating:
            self._float_mode_geometry[self._float_compact]=QRect(self._drawer_map_geometry() if self._drawer_base is not None else (self._inline_expand_base or self.geometry()))
        self.float_filter_btn.setChecked(False);self.float_settings_btn.setChecked(False)
        self._float_compact=bool(compact);self._float_text_input=False;self._float_interaction=False;self._float_alt_attempted=False
        self._sync_float_control_visibility()
        if compact:
            self.near_btn.setChecked(False);self.map_filter_btn.setChecked(False)
        for w in (self.top_controls,self.mode_controls,self.note,self.status,self.bottom_controls):
            w.setVisible(not compact)
        self.float_compact_btn.setText("상세 보기" if compact else "간편 보기")
        self._place_map_tools()
        self._floating_minimum(380,300) if compact else self._floating_minimum(560,400)
        self._apply_float_menu_mode()
        if resize:
            self._apply_float_geometry(compact)
            if self._floating and self.isVisible():
                if compact:restore_game_focus(self,self.engine,self.isActiveWindow())
                self._show_floating_window()
            self.update_float_hover()
        self._float_opacity_changed()

    def _apply_float_menu_mode(self):
        """Keep the map geometry unchanged on hover. Controls are a child overlay,
        not a separate window or a row that shrinks/reflows the map.
        """
        layout=self.layout()
        compact=self._floating and self._float_compact
        if compact:
            if self.float_menu.parentWidget() is not self.canvas:
                layout.removeWidget(self.float_menu);self.float_menu.setParent(self.canvas)
                layout.removeWidget(self.float_grip);self.float_grip.setParent(self.canvas)
            self.float_menu.setStyleSheet("""QWidget#floatingMapMenu { background:#101A23; border:1px solid #405862; border-radius:6px; }
                QWidget#floatingMapMenu QPushButton { padding:3px 7px; }
                QWidget#floatingMapMenu QComboBox { padding:3px 5px; }
                QWidget#floatingMapMenu QPushButton:checked { background:#2D7569; border-color:#8AC7BA;color:#FFFFFF; }""")
            self.float_menu_layout.setContentsMargins(6,5,6,5)
            layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
            self._set_float_hover(False)
        else:
            if self.float_menu.parentWidget() is self.canvas:
                self.float_menu.hide();self.float_menu.setParent(self)
                layout.insertWidget(0,self.float_menu)
                self.float_grip.hide();self.float_grip.setParent(self)
                layout.addWidget(self.float_grip,0,Qt.AlignmentFlag.AlignRight)
            self.float_menu.setStyleSheet("")
            self.float_menu_layout.setContentsMargins(0,0,0,0)
            layout.setContentsMargins(10,9,10,9);layout.setSpacing(6)
            self.float_menu.show()
            self.float_grip.setVisible(self._floating)

    def _set_float_hover(self,hover):
        if not (self._floating and self._float_compact) or self._float_focus_transition or self._drawer_transition:return
        pinned=self.float_settings_btn.isChecked() or self.float_filter_btn.isChecked()
        visible=bool((hover or pinned) and not self._float_locked)
        self._float_hover=visible
        if visible:
            self._sync_float_filters()
            self._sync_float_point()
            self.float_menu.show()
            self._sync_float_drawer()
            self._sync_float_control_visibility()
            self._place_float_menu()
        else:
            # Hide only the visual surface; keep page, filter and search selection.
            self._close_float_drawer()
            self._end_float_interaction()
        self.float_menu.setVisible(visible)
        self.float_grip.setVisible(visible)
        self._place_map_tools()
        if visible:
            self.float_menu.raise_();self.float_grip.raise_()

    def _place_float_menu(self):
        w=max(1,self.canvas.width()-12)
        available=max(1,self.canvas.height()-12)
        inline_page=(self.float_filters if self.float_filter_btn.isChecked() else self.float_settings if self.float_settings_btn.isChecked() else None)
        if inline_page is not None and self._drawer_page is not inline_page:
            fixed=0
            for i in range(self.float_menu_layout.count()):
                item=self.float_menu_layout.itemAt(i);widget=item.widget()
                if widget is inline_page or (widget is not None and widget.isHidden()):continue
                fixed+=item.sizeHint().height()+self.float_menu_layout.spacing()
            fixed+=10
            inline_page.setFixedHeight(max(65,available-fixed))
        h=min(available,self.float_menu_layout.sizeHint().height())
        rect=QRect(6,6,w,max(1,h))
        if self.float_menu.geometry()!=rect:self.float_menu.setGeometry(rect)
        self.float_grip.adjustSize()
        self.float_grip.move(max(0,self.canvas.width()-self.float_grip.width()-4),
                             max(0,self.canvas.height()-self.float_grip.height()-4))

    def update_float_hover(self):
        self._refresh_f9_cursor()
        if not (self._floating and self._float_compact and self.isVisible()) or self._float_focus_transition or self._drawer_transition:return
        popup=QApplication.activePopupWidget()
        own_popup=popup is not None and (self.isAncestorOf(popup) or self.float_opacity.view().isVisible() or self.float_rate.view().isVisible())
        inside=self.rect().contains(self.mapFromGlobal(QCursor.pos())) or own_popup
        # Keep an ongoing drag inside the map's own interaction until release.
        dragging=self._float_interaction and QApplication.mouseButtons()!=Qt.MouseButton.NoButton
        pinned=self.float_settings_btn.isChecked() or self.float_filter_btn.isChecked()
        now=perf_counter()
        if inside or dragging:
            self._float_leave_since=None
        elif self._float_leave_since is None:self._float_leave_since=now
        outside=not inside and not dragging and self._float_leave_since is not None and now-self._float_leave_since>=.20
        visible=bool((inside or dragging or pinned or (self._float_hover and not outside)) and not self._float_locked)
        if visible!=self._float_hover:self._set_float_hover(visible)
        elif visible:self._place_float_menu()
        if inside and not own_popup:self._maybe_begin_float_interaction()
        elif outside:
            self._float_alt_attempted=False
            # Release local focus after a genuine leave; the explicit page
            # stays open. Alt release inside the drawer is not a leave.
            if self._float_interaction or self._float_text_input:self._end_float_interaction()

    def enterEvent(self,event):
        super().enterEvent(event)
        if self._floating and self._float_compact:
            self._set_float_hover(True);self._maybe_begin_float_interaction()

    def leaveEvent(self,event):
        super().leaveEvent(event)
        if self._floating and self._float_compact:QTimer.singleShot(0,self.update_float_hover)

    def _drawer_available_geometry(self):
        return self.screen().availableGeometry()

    def _drawer_map_geometry(self):
        if self._drawer_base is None:return self.geometry()
        if self.geometry()==self._drawer_open_geometry:return QRect(self._drawer_base)
        if not self._float_compact:
            g=QRect(self.geometry());deduct=self.float_drawer.width()+self.body_layout.handleWidth()
            if self._drawer_left:g.setLeft(g.left()+deduct)
            else:g.setRight(g.right()-deduct)
            return g
        return QRect(self.canvas.mapToGlobal(QPoint(0,0)),self.canvas.size())

    def _close_drawer_page(self):
        self.float_settings_btn.setChecked(False);self.float_filter_btn.setChecked(False)

    def _close_float_drawer(self):
        if self._drawer_transition or self._drawer_page is None:return
        self._drawer_transition=True
        center=QPointF(self.canvas.center)
        try:
            base=self._drawer_map_geometry()
            self._drawer_page.hide()
            self.float_drawer.hide()
            # Drop the splitter handle now, before restoring the canvas size.
            self.body_layout.refresh()
            self._drawer_page=None;self._drawer_base=None;self._drawer_open_geometry=None
            self._floating_minimum(380,300) if self._float_compact else self._floating_minimum(560,400)
            self.setGeometry(base)
            # The drawer can switch sides. Restore by widget, not by index.
            body=self.body_layout
            body.setSizes([self._drawer_body_sizes[body.widget(i)] for i in range(body.count())])
            self._drawer_body_sizes=None
            self.canvas.center=center
            self.canvas._clamp()
            self._place_map_tools()
        finally:self._drawer_transition=False

    def _sync_float_drawer(self):
        if self._drawer_transition or not hasattr(self,"float_drawer"):return
        page=None
        if self._floating and not self._float_locked:
            if self.float_settings_btn.isChecked():page=self.float_settings
            elif self.float_filter_btn.isChecked():page=self.float_filters
        if page is self._drawer_page and page is not None:return
        if self._drawer_page is not None:self._close_float_drawer()
        if page is None:
            if self._inline_expand_base is not None:
                base=self._inline_expand_base;self._inline_expand_base=None;self.setGeometry(base)
            return
        base=QRect(self._inline_expand_base or self.geometry());avail=self._drawer_available_geometry();handle=max(4,self.body_layout.handleWidth())
        if page is self.float_filters:
            # Start with a compact, single-column minimum before measuring.
            self._reflow_float_filters(0)
        else:self._reflow_float_settings(0)
        content=page.widget()
        content.layout().activate()
        minimum_side=max(236,content.minimumSizeHint().width()+44)
        desired=max(320,minimum_side)
        # Prefer enough room for two columns; a narrow side can wrap instead.
        if page is self.float_filters:
            desired=max(desired, min(460, max(b.sizeHint().width() for b in self.float_auto_checks.values())*3+52))
        width=min(desired,avail.width()-base.width()-handle)
        # On genuinely narrow screens the inline page remains usable; no off-screen window.
        if width<minimum_side:
            if page.parentWidget() is not self.float_menu:
                before=self.float_status if page is self.float_settings else self.float_point_box
                self.float_menu_layout.insertWidget(self.float_menu_layout.indexOf(before),page)
                page.show()
            # A narrow monitor cannot fit both panes. Expand vertically to a
            # bounded window so the settings still have proper scroll space.
            if self._inline_expand_base is None:
                self._inline_expand_base=QRect(base)
                height=min(avail.height(),max(base.height(),560 if self._float_compact else 820))
                expanded_width=min(avail.width(),max(base.width(),desired))
                x=max(avail.left(),min(base.x(),avail.right()-expanded_width+1))
                self.setGeometry(x,max(avail.top(),min(base.y(),avail.bottom()-height+1)),expanded_width,height)
            page.setMinimumHeight(0);page.setMaximumHeight(16777215)
            self._place_float_menu()
            if page is self.float_filters:self._reflow_float_filters(page.viewport().width())
            else:self._reflow_float_settings(page.viewport().width())
            return
        if self._inline_expand_base is not None:
            self._inline_expand_base=None;self.setGeometry(base)
        side_left=base.x()-avail.x()>=width+handle
        if not side_left and avail.right()-base.right()<width+handle:
            side_left=base.x()-avail.x()>avail.right()-base.right()
        x=base.x()-width-handle if side_left else base.x()
        total=base.width()+width+handle;x=max(avail.x(),min(x,avail.right()-total+1))
        self._drawer_transition=True
        # Intermediate splitter widths can clamp a panned viewport to the
        # atlas midpoint. Only the final canvas bounds should constrain it.
        center=QPointF(self.canvas.center)
        try:
            self._drawer_base=base;self._drawer_page=page;self._drawer_left=side_left
            body=self.body_layout
            self._drawer_body_sizes={body.widget(i):size for i,size in enumerate(body.sizes())}
            if page.parentWidget() is not self.float_drawer:
                self.float_drawer_layout.addWidget(page,1)
            page.setMinimumHeight(0);page.setMaximumHeight(16777215)
            self.float_drawer_title.setText("지도 설정" if page is self.float_settings else "수집·탐험")
            self.float_drawer.setMinimumWidth(236)
            side=0 if side_left else 1
            if body.indexOf(self.float_drawer)!=side:
                body.insertWidget(side,self.float_drawer)
            self.body_layout.setStretchFactor(1 if side_left else 0,1)
            self.body_layout.setStretchFactor(0 if side_left else 1,0)
            page.show();self.float_drawer.show()
            self._floating_minimum(380+236+handle,300) if self._float_compact else self._floating_minimum(560+236+handle,400)
            self.setGeometry(x,base.y(),total,base.height())
            self.layout().activate()
            self.body_layout.setSizes([width,base.width(),0] if side_left else [base.width(),width,0])
            self.canvas.center=center
            self.canvas._clamp()
            self._drawer_open_geometry=QRect(self.geometry())
            if page is self.float_filters:self._reflow_float_filters(page.viewport().width())
            else:self._reflow_float_settings(page.viewport().width())
            self._place_map_tools()
        finally:self._drawer_transition=False

    def _maybe_begin_float_interaction(self):
        if not (self._floating and self._float_compact and self.isVisible()) or self._float_locked:return
        alt=bool(QApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.AltModifier)
        if not alt:
            self._float_alt_attempted=False
            return
        if self._float_interaction or self._float_alt_attempted or self._float_focus_transition:return
        if not can_start_map_interaction(self,self.engine):return
        self._float_alt_attempted=True
        self._float_interaction=True
        self._float_focus_transition=True
        try:
            if self._show_floating_window() and self.isVisible() and foreground_domain(self,self.engine,self._float_overlay_hwnd()) in ("game","own","unsupported"):
                # Standard Qt activation; no cursor warping, capture, hooks or game input.
                self.activateWindow()
            else:self._float_interaction=False
        finally:self._float_focus_transition=False

    def _end_float_interaction(self):
        had_focus=self._float_interaction or self._float_text_input
        self._float_interaction=False;self._float_text_input=False
        if had_focus and self._floating and self._float_compact and self.isVisible():
            self._float_focus_transition=True
            try:
                restore_game_focus(self,self.engine,self.isActiveWindow())
                self._show_floating_window()
            finally:self._float_focus_transition=False

    def _place_map_tools(self):
        if not hasattr(self,"map_tools"):return
        self.zoom_in.setVisible(not self._floating);self.zoom_out.setVisible(not self._floating)
        self.float_zoom_in.setVisible(self._floating);self.float_zoom_out.setVisible(self._floating)
        self.float_compact_btn.setVisible(self._floating)
        was_hidden=self.map_tools.isHidden()
        self.map_tools.setVisible(not self._float_locked)
        if was_hidden and not self.map_tools.isHidden():self._map_tools_stack_dirty=True
        desired=self.map_tools.sizeHint()
        if self.map_tools.size()!=desired:self.map_tools.resize(desired)
        pos=QPoint(max(2,self.canvas.width()-self.map_tools.width()-10),
                   max(2,self.canvas.height()-self.map_tools.height()-26))
        if self.map_tools.pos()!=pos:self.map_tools.move(pos)
        # Compact menu/grip deliberately stack above tools on hover. Do not
        # reorder the same tools on each repeat layout/refresh.
        if not self.map_tools.isHidden() and getattr(self,"_map_tools_stack_dirty",True):
            self.map_tools.raise_();self._map_tools_stack_dirty=False

    def _reflow_float_filters(self,width):
        # Use real styled size hints, not nominal pixels or font reduction.
        # Leave room for the vertical scrollbar to avoid a reflow oscillation.
        content=self.float_filter_content
        margins=content.layout().contentsMargins()
        available=max(0,width-margins.left()-margins.right()-18)
        autos=list(self.float_auto_checks.values())
        groups=list(self.float_groups.values())
        bulk=[w for pair in self.float_bulk.values() for w in pair]
        def columns(widgets,limit,spacing):
            biggest=max(w.sizeHint().width() for w in widgets)
            return max(1,min(limit,(available+spacing)//max(1,biggest+spacing)))
        ac=columns(autos,3,4);gc=columns(groups,2,3);bc=columns(bulk,2,3)
        preview="미니맵에 미완료 탐험 지점 표시"
        # A checkbox has no automatic word-wrap. Preserve every word.
        if self.float_preview.fontMetrics().horizontalAdvance(preview)+30>available:
            preview="미니맵에 미완료\n탐험 지점 표시"
        key=(ac,gc,bc,preview)
        if key==self._filter_reflow_key:return
        self._filter_reflow_key=key
        for layout,widgets,n in ((self._float_auto_grid,autos,ac),(self._float_group_grid,groups,gc),(self._float_bulk_grid,bulk,bc)):
            for w in widgets:layout.removeWidget(w)
            for i,w in enumerate(widgets):layout.addWidget(w,i//n,i%n)
            for i in range(3):layout.setColumnStretch(i,1 if i<n else 0)
            layout.invalidate()
        self.float_preview.setText(preview)
        content.updateGeometry()

    def _reflow_float_settings(self,width):
        grid=self._float_settings_grid
        margins=grid.contentsMargins()
        available=max(0,width-margins.left()-margins.right()-18)
        pairs=((self._float_speed_label,self.float_rate),
               (self._float_opacity_label,self.float_opacity),
               (self.float_hint_time_label,self.float_hint_seconds))
        hints=list(self.float_hint_buttons.values())
        # Choose a 3-column wide layout only when all three columns and
        # full text really fit. Otherwise stack the controls, vertically scroll.
        need=max(3*max(l.sizeHint().width() for l,_ in pairs[:2])+8,
                 3*max((v.sizeHint().width()+1)//2 for _,v in pairs[:2])+8,
                 3*((pairs[2][0].sizeHint().width()+1)//2)+8,
                 3*pairs[2][1].sizeHint().width()+8,
                 3*max(b.sizeHint().width() for b in hints)+8)
        wide=available>=need
        if wide==self._settings_reflow_key:return
        self._settings_reflow_key=wide
        widgets=[w for pair in pairs for w in pair]+hints+[self.float_lock_btn,self._float_hint_label,self.float_sweep_widget]
        for w in widgets:grid.removeWidget(w)
        for row in range(14):grid.setRowStretch(row,0)
        for col in range(3):grid.setColumnStretch(col,1 if wide or col==0 else 0)
        if wide:
            for i,(l,v) in enumerate(pairs[:2]):
                grid.addWidget(l,i,0);grid.addWidget(v,i,1,1,2)
            grid.addWidget(self.float_lock_btn,2,0,1,3);grid.addWidget(self._float_hint_label,3,0,1,3)
            for i,b in enumerate(hints):grid.addWidget(b,4,i)
            grid.addWidget(pairs[2][0],5,0,1,2);grid.addWidget(pairs[2][1],5,2)
            grid.addWidget(self.float_sweep_widget,6,0,1,3);grid.setRowStretch(7,1)
        else:
            order=[*pairs[0],*pairs[1],self.float_lock_btn,self._float_hint_label,*hints,*pairs[2],self.float_sweep_widget]
            for row,w in enumerate(order):grid.addWidget(w,row,0)
            grid.setRowStretch(len(order),1)
        grid.invalidate();self.float_settings_content.updateGeometry()

    def eventFilter(self,watched,event):
        if (event.type()==QEvent.Type.Resize and watched is getattr(self,"_settings_viewport",None)):
            self._reflow_float_settings(event.size().width())
        if (event.type()==QEvent.Type.Resize and watched is getattr(self,"_filter_viewport",None)):
            self._reflow_float_filters(event.size().width())
        if watched is getattr(self,"canvas",None) and event.type()==QEvent.Type.Resize:
            self._place_map_tools()
        if (watched is getattr(self,"float_type_search",None) and event.type()==QEvent.Type.MouseButtonPress
                and self._floating and self._float_compact and not self._float_locked
                and not self._float_text_input):
            # Only an explicit click in the text field may take keyboard focus.
            self._float_text_input=True
            if self._show_floating_window() and self.isVisible() and foreground_domain(self,self.engine,self._float_overlay_hwnd()) in ("game","own","unsupported"):
                self.activateWindow();self.float_type_search.setFocus()
            else:self._float_text_input=False
        return super().eventFilter(watched,event)

    def _end_float_text_input(self):
        if not self._float_text_input:return
        self._float_text_input=False
        if self._float_interaction:return
        if self._floating and self._float_compact and self.isVisible():
            restore_game_focus(self,self.engine,self.isActiveWindow())
            self._show_floating_window()

    def _sync_float_hint_settings(self):
        mode=getattr(self.db,"nearby_hint_mode","brief")
        for value,button in self.float_hint_buttons.items():button.setChecked(mode==value)
        self.float_hint_time_label.setVisible(mode=="brief");self.float_hint_seconds.setVisible(mode=="brief")
        self.float_hint_seconds.blockSignals(True);self.float_hint_seconds.setValue(getattr(self.db,"nearby_hint_seconds",3));self.float_hint_seconds.blockSignals(False)
    def _set_float_hint_mode(self,mode):
        try:self.db.set_nearby_hint_mode(mode)
        except (OSError,ValueError):self.float_status.setText("발견 안내 저장 실패")
        self._sync_float_hint_settings()
    def _set_float_hint_seconds(self,value):
        try:self.db.set_nearby_hint_seconds(value)
        except (OSError,ValueError):self.float_status.setText("발견 안내 시간 저장 실패")
        self._sync_float_hint_settings()
    def _float_settings_open(self,on):
        if on:
            self.float_filter_btn.setChecked(False);self._sync_float_hint_settings()
            if self._floating and self._float_compact:self._set_float_hover(True)
        self._sync_float_pages()
        self._sync_float_point()
        if self._floating and self._float_compact:self._place_float_menu()

    def _sync_float_pages(self):
        settings=self._floating and self.float_settings_btn.isChecked()
        filters=self._floating and self.float_filter_btn.isChecked()
        self.float_settings_btn.setText("‹ 지도" if settings else "지도 설정")
        self.float_settings.setVisible(settings)
        self.float_filters.setVisible(filters)
        self.float_bulk_controls.setVisible(filters)
        self.float_filter_btn.setText("필터 닫기" if filters else "수집·탐험")
        self._sync_float_drawer()
        self._sync_float_control_visibility(settings,filters)
        self._float_opacity_changed()

    def _sync_float_control_visibility(self,settings=None,filters=None):
        if settings is None:settings=self._floating and self.float_settings_btn.isChecked()
        if filters is None:filters=self._floating and self.float_filter_btn.isChecked()
        for w in self.float_controls:
            w.setVisible(self._floating and (w is not self.float_near_btn or (self._float_compact and self._nearby_enabled)) and not settings and (not filters or (w is self.float_filter_btn and self._drawer_page is None)))
        self.float_status.setVisible(self._floating and not settings and not filters)
        short_near=bool(self._floating and not self._float_compact and self.near_btn.isChecked()
                        and self.screen() is not None and self.screen().availableGeometry().height()<700)
        if self._floating and not self._float_compact:self.status.setVisible(not short_near)

    def _float_filter_open(self,on):
        if on:
            self.float_settings_btn.setChecked(False)
            if self._floating and self._float_compact:self._set_float_hover(True)
        self._sync_float_pages()
        if on:self._sync_float_filters(force=True)
        else:
            for _,detail in self.float_bulk.values():detail.setChecked(False)
            self._end_float_text_input()
        self._sync_float_point()
        if self._floating and self._float_compact:self._place_float_menu()

    def _toggle_exploration_preview(self,enabled):
        try:self.db.set_exploration_preview_enabled(enabled)
        except (OSError,ValueError):
            self.float_preview.blockSignals(True);self.float_preview.setChecked(getattr(self.db,"exploration_preview_enabled",True));self.float_preview.blockSignals(False)
            self.float_status.setText("탐험 미리보기 설정을 저장하지 못했습니다.")

    def _float_rows(self,kind):
        if kind not in self._float_filter_rows:
            from .native_filter_picker import filter_rows
            self._float_filter_rows[kind]=filter_rows(self.db,kind)
        return self._float_filter_rows[kind]

    def _float_update_filters(self,**changes):
        try:
            with self.db.profile_access():self.db.update_filters(**changes)
        except (OSError,ValueError):
            self.float_status.setText("표시 설정을 저장하지 못했습니다.")
        self._cache_token=None;self._reload_points()
        self._sync_map_filters(force=True);self._sync_float_filters(force=True)
        if self.near_btn.isChecked():self._update_near(force=True)

    def _float_bulk_toggle(self,kind):
        from .native_filter_picker import FILTERS
        key=FILTERS[kind][0]
        values={r.raw for r in self._float_rows(kind)}
        with self.db.profile_access():
            state=self.db.get_filter_state();current=set(state[key])
            group="capturable_kibo" if kind=="kibo" else "collect"
            # Global scope is explicit. An inactive group is not displayed even
            # if its previously saved species selection is still complete.
            new=[] if values and values.issubset(current) and group in state["active_groups"] else sorted(values)
            self._float_update_filters(**{key:new})

    def _float_show_types(self,kind,on):
        if on:
            if not self.float_filter_btn.isChecked():self.float_filter_btn.setChecked(True)
            for k,(_,btn) in self.float_bulk.items():
                if k!=kind and btn.isChecked():btn.setChecked(False)
            self._float_type_kind=kind
            self.float_general_panel.hide()
            self.float_type_panel.show();self.float_type_search.clear();self._float_fill_types()
        elif self._float_type_kind==kind:
            self._float_type_kind=None;self.float_type_panel.hide()
            self.float_general_panel.show()
        if self._floating and self._float_compact:self._place_float_menu()

    def _float_fill_types(self,*_):
        kind=self._float_type_kind
        if kind is None:return
        from .native_filter_picker import FILTERS
        key=FILTERS[kind][0]
        selected=set(self.db.get_filter_state()[key])
        words=self.float_type_search.text().casefold().split()
        self.float_type_list.blockSignals(True)
        self.float_type_list.clear()
        for row in self._float_rows(kind):
            if not all(w in row.words for w in words):continue
            item=QListWidgetItem(row.label)
            item.setData(Qt.ItemDataRole.UserRole,row.raw)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if row.raw in selected else Qt.CheckState.Unchecked)
            self.float_type_list.addItem(item)
        self.float_type_list.blockSignals(False)

    def _float_type_changed(self,item):
        kind=self._float_type_kind
        if kind is None:return
        from .native_filter_picker import FILTERS
        key=FILTERS[kind][0]
        raw=item.data(Qt.ItemDataRole.UserRole)
        if not isinstance(raw,str):return
        with self.db.profile_access():
            values=set(self.db.get_filter_state()[key])
            if item.checkState()==Qt.CheckState.Checked:values.add(raw)
            else:values.discard(raw)
            self._float_update_filters(**{key:sorted(values)})

    def _sync_float_filters(self,force=False):
        if not self._floating:return
        if not self.float_menu.isVisible() and not self._float_hover and not force:return
        self._sync_ring_controls(self.float_ring_controls)
        self.float_preview.blockSignals(True);self.float_preview.setChecked(getattr(self.db,"exploration_preview_enabled",True));self.float_preview.blockSignals(False)
        token=(self.db.profile_revision,self.db.state_version)
        if token==self._float_filter_token and not force:return
        self._float_filter_token=token
        state=self.db.get_filter_state()
        for key,btn in self.float_auto_checks.items():btn.setChecked(state[key])
        from .native_filter_picker import FILTERS
        for kind,(check,_) in self.float_bulk.items():
            values={r.raw for r in self._float_rows(kind)}
            selected=values.intersection(state[FILTERS[kind][0]])
            check.blockSignals(True)
            group="capturable_kibo" if kind=="kibo" else "collect"
            active=group in state["active_groups"]
            check.setCheckState(Qt.CheckState.Checked if active and values and selected==values else Qt.CheckState.PartiallyChecked if active and selected else Qt.CheckState.Unchecked)
            check.setText(("전체 키보" if kind=="kibo" else "전체 채집물")+f" ({len(selected)}/{len(values)})")
            check.blockSignals(False)
        for key,check in self.float_groups.items():check.setChecked(key in state["active_groups"])
        self.float_hide_done.setChecked(state["hide_done"])
        self.float_done_btn.setChecked(state["hide_done"])
        self.float_done_btn.setText("완료 다시 보기" if state["hide_done"] else "완료 숨기기")
        self.float_clear_search.setVisible(bool(state.get("search_query")))
        self.float_icon_mode.blockSignals(True);self.float_icon_mode.setChecked(self.icon_btn.isChecked());self.float_icon_mode.blockSignals(False)
        if self.float_filters.isVisible():self._reflow_float_filters(self.float_filters.viewport().width())
        if self._float_type_kind is not None:
            key=FILTERS[self._float_type_kind][0];selected=set(state[key])
            self.float_type_list.blockSignals(True)
            for i in range(self.float_type_list.count()):
                item=self.float_type_list.item(i);item.setCheckState(Qt.CheckState.Checked if item.data(Qt.ItemDataRole.UserRole) in selected else Qt.CheckState.Unchecked)
            self.float_type_list.blockSignals(False)

    def _lock_floating(self):
        if not self._floating or self._float_locked:return
        active=self.isActiveWindow()
        self._float_locked=True;self._float_text_input=False;self._float_interaction=False;self._float_alt_attempted=False
        self._refresh_f9_cursor()
        self.float_filter_btn.setChecked(False);self.float_settings_btn.setChecked(False)
        self._place_map_tools()
        if self._float_compact:self._set_float_hover(False)
        self.float_lock_btn.setText("잠김 · F9")
        self.float_lock_btn.setEnabled(False)
        restore_game_focus(self,self.engine,active)
        self._show_floating_window()

    def _float_opacity_changed(self,*_):
        if self._floating:
            editing=not self._float_compact or self.float_settings_btn.isChecked() or self.float_filter_btn.isChecked()
            self.setWindowOpacity(1.0 if editing else (self.float_opacity.currentData() or 85)/100)

    def _follow_changed(self,on):
        self._float_follow_first=bool(on)

    def _manual_pan(self):
        if self._floating and self.float_follow.isChecked():self.float_follow.setChecked(False)

    def _float_rate_changed(self,*_):
        if self._loading_float_prefs:return
        self._sync_motion_timer()
        self._save_floating()

    def _sync_motion_timer(self):
        rate=self.float_rate.currentData()
        if self._floating and self.isVisible() and not self.isMinimized() and self.engine is not None and rate in MAP_REFRESH_RATES[1:]:
            interval=max(1,round(1000/rate))
            if not self._motion_timer.isActive() or self._motion_timer.interval()!=interval:
                self._motion_timer.start(interval)
        else:self._motion_timer.stop()

    def _refresh_float_motion(self):
        # No capture, route rebuild, filter query, Z-order or hover work here.
        if not self._floating or not self.isVisible() or self.isMinimized() or self.engine is None or display_hidden(self.db):
            self._motion_timer.stop();return
        snap=self.engine.get_snapshot()
        pos=_known_position(snap,self.db.overlay_enabled,self.db.areas)
        if pos and pos[0]==self.canvas.aid and self.float_follow.isChecked():
            self.canvas.follow_player(*pos[1:])
        self._display_float_position(snap,pos)
        state=self.gps.get_snapshot()
        nav=self._navigation_view(state)
        self._sync_rejoin(state,pos,nav)
        if state.guidance_active and not state.at_manual_warp:
            if nav is not None:
                msg=short_label(nav) if pos is not None else "현재 위치 확인 필요"
                if pos is None and self.canvas.player_stale:msg="최근 위치 유지 · "+msg
                if msg!=self._float_last_status:self.float_status.setText(msg);self._float_last_status=msg

    def _display_float_position(self,snap,pos):
        # Rendering-only cache; profile/window/region boundaries clear it.
        profile=self.db.profile_revision
        hwnd=getattr(snap,"window_hwnd",None)
        if pos is not None:
            self._float_fix=(profile,hwnd,pos) if pos[0]==self.canvas.aid else None
            self.canvas.set_player(pos[1:] if self._float_fix else None)
        else:
            fix=self._float_fix
            if (not self.db.overlay_enabled or (fix and (fix[0]!=profile or
                    (hwnd and fix[1] and hwnd!=fix[1]) or fix[2][0]!=self.canvas.aid or (getattr(snap,"active_area_id",None) is not None and snap.active_area_id!=fix[2][0])))):
                self._float_fix=None
            fix=self._float_fix
            self.canvas.set_player(fix[2][1:] if fix else None,stale=bool(fix))
        if pos is None or pos[0]!=self.canvas.aid:
            if self.canvas.destination_line:
                self.canvas.destination_line=False;self.canvas.update()

    def hideEvent(self,e):
        self._motion_timer.stop()
        scope=getattr(self,"_f9_cursor",None)
        if scope is not None:scope._clear()
        super().hideEvent(e)

    def showEvent(self,e):
        super().showEvent(e)
        self._sync_motion_timer()
        snap=self.engine.get_snapshot() if self.engine else None
        pos=_known_position(snap,self.db.overlay_enabled,self.db.areas)
        initial=pos[0] if pos else self.gps.get_snapshot().active_area_id
        i=self.region.findData(initial)
        if self._initial_region_pending and i>=0:self.region.setCurrentIndex(i)
        self._initial_region_pending=False
        self.refresh_existing(snap,self.gps.get_snapshot())
    def closeEvent(self,e):
        self._float_manual_scene=None
        if self._floating:
            self._save_floating()
            self._float_intent=False;self._float_suppressed=False;self._float_leave_since=None
            restore_game_focus(self,self.engine,self.isActiveWindow())
        self._initial_region_pending=True
        self._float_fix=None
        self.canvas.clear_cache();self._coverage_token=None;self._cache_token=None;self._rows=[];self._last_pos=None
        self._selected=None;self._near_rows=[];self._near_token=None;self._near_pos=None;self._last_gps=None;self._near_hwnd=None
        self._near_initial_fit=self.near_btn.isChecked()
        self._near_bound=None;self._near_undo_record=None;self._near_snapshot=None;self._near_refresh_pending=False
        self.near_list.clear();super().closeEvent(e)
    def _change_region(self,*_):
        self._near_bound=None;self._near_undo_record=None
        self._float_fix=None
        self._cache_token=None;self._selected=None;self._near_token=None;self._near_pos=None;self._near_rows=[];self.near_list.clear();self._reload_points()
        if self.near_btn.isChecked():self._update_near(force=True)
        state=self.gps.get_snapshot();self._set_canvas_route(state,self._navigation_view(state));self._sync_coverage();self._set_detail()
    def _map_show_filters(self,on):
        self.map_filter_panel.setVisible(on and not self.near_btn.isChecked())
        self.map_filter_btn.setText("수집 설정 접기" if on else "수집·탐험 설정")
        if on:self._sync_map_filters(force=True)

    def _set_canvas_route(self,state,navigation):
        area=self.db.areas.get(self.canvas.aid)
        self.canvas.set_route(state,navigation,area.projection.scale if area is not None else None)

    def _make_sweep_controls(self):
        widget=QWidget();layout=QVBoxLayout(widget);layout.setContentsMargins(0,0,0,0);layout.setSpacing(4)
        route=QPushButton("경로 선 표시");route.setCheckable(True)
        route.setToolTip("노란 실선: 예정 경로 · 회색 실선: 관측한 이동 구간 · 보라: 순간이동")
        route.clicked.connect(self._change_route_line);layout.addWidget(route)
        guides=QPushButton("경로 양옆 점선");guides.setCheckable(True)
        guides.setToolTip("중앙 실선을 유지하고 좌우 20 m에 청록색 점선을 추가합니다.")
        guides.clicked.connect(self._change_route_guides);layout.addWidget(guides)
        self._route_guide_controls.append(guides)
        sweep=QPushButton("지나간 곳 색칠");sweep.setCheckable(True)
        sweep.clicked.connect(lambda checked:self._change_sweep_option(sweep_footprint_enabled=checked))
        layout.addWidget(sweep)
        radius=QComboBox();radius.setAccessibleName("추정 탐색 반경")
        for r in (50,100):radius.addItem(f"추정 탐색 반경 {r} m",float(r))
        radius.activated.connect(lambda i:self._change_sweep_option(sweep_footprint_radius_m=radius.itemData(i)))
        layout.addWidget(radius)
        clear=QPushButton("이 지역 탐색 기록 지우기");clear.clicked.connect(self._clear_sweep_area);layout.addWidget(clear)
        note=QLabel("회색 영역: 관측한 위치 주변의 추정 탐색 범위. 이번 실행 · 현재 프로필. 반경 변경은 이후 이동에 적용됩니다. 수집 완료와 무관합니다.")
        note.setWordWrap(True);layout.addWidget(note)
        self._sweep_controls.append((route,sweep,radius,clear,note))
        return widget

    def _sync_sweep_controls(self):
        from .modules.sweep_footprint import active
        from .feature_modules import is_enabled
        enabled=is_enabled("sweep_footprint")
        checked=active(self.db)
        token=(self.canvas.route_line_enabled,self.canvas.route_guides_enabled,checked,getattr(self.db,"sweep_footprint_radius_m",50.),enabled)
        if token==self._sweep_ui_token:return
        self._sweep_ui_token=token
        for guides in self._route_guide_controls:
            guides.setChecked(self.canvas.route_guides_enabled)
            guides.setEnabled(self.canvas.route_line_enabled)
        for route,sweep,radius,clear,note in self._sweep_controls:
            route.setChecked(self.canvas.route_line_enabled)
            sweep.setChecked(checked)
            i=radius.findData(getattr(self.db,"sweep_footprint_radius_m",50.))
            if i>=0:radius.setCurrentIndex(i)
            for w in (sweep,radius,clear,note):w.setVisible(enabled)

    def _change_route_line(self,checked):
        from dataclasses import replace
        old=load_preferences()
        if save_preferences(replace(old,route_line=bool(checked))):
            self.canvas.set_route_line_enabled(checked)
        else:self.float_status.setText("경로 표시 설정을 저장하지 못했습니다.")
        self._sweep_ui_token=None;self._sync_sweep_controls()

    def _change_route_guides(self,checked):
        from dataclasses import replace
        old=load_preferences()
        if save_preferences(replace(old,route_guides=bool(checked))):
            self.canvas.set_route_guides_enabled(checked)
        else:self.float_status.setText("경로 점선 설정을 저장하지 못했습니다.")
        self._sweep_ui_token=None;self._sync_sweep_controls()

    def _change_sweep_option(self,**changes):
        try:
            with self.db.profile_access():
                if self._profile_revision==self.db.profile_revision:self.db.update_filters(**changes)
        except (OSError,ValueError):
            self.float_status.setText("탐색 표시 설정을 저장하지 못했습니다.")
        self._sweep_ui_token=None;self._sync_coverage()

    def _clear_sweep_area(self):
        with self.db.profile_access():
            if self._profile_revision==self.db.profile_revision and self.canvas.aid in self.db.areas:
                self.db.clear_footprint(self.canvas.aid)
        self._sync_coverage()

    def _sync_coverage(self):
        # Historical coverage only: the recognition thread is the sole writer.
        # Read at the normal hub refresh rate, never in the motion timer/paint.
        from .modules.sweep_footprint import active
        with self.db.profile_access():
            aid=self.canvas.aid;area=self.db.areas.get(aid)
            tracker=getattr(self.db,"footprint_tracker",None)
            if area is None or tracker is None or not active(self.db) or not self.db.overlay_enabled:
                self._coverage_token=None;self.canvas.set_coverage(None)
            else:
                proj=area.projection
                token=(tracker,self.db.profile_revision,aid,proj,tracker.swept_version)
                if token!=self._coverage_token:
                    image=tracker.swept_layer(aid)
                    self.canvas.set_coverage(image,(proj.width,proj.height) if image is not None else None)
                    self._coverage_token=token
        self._sync_sweep_controls()

    def _add_ring_controls(self,layout):
        from .collectible_compass import MAP_MODES,MAP_MODE_LABELS
        toggle=QPushButton("수집물 방향 원호");toggle.setCheckable(True);toggle.setMinimumHeight(28)
        toggle.setToolTip("화면 중앙에 가까운 수집물 한 개 표시 · 관측과 지도 후보 구분")
        toggle.setAccessibleName("수집물 방향 원호")
        mode=QComboBox();mode.setAccessibleName("지도 후보 표시 범위")
        mode.setToolTip("지도에 기록된 위치만 안내합니다. 실제 등장·획득 여부 미확인. 표시 중인 지도 종류와 원호 선택 종류에 적용.")
        for key in MAP_MODES:mode.addItem("지도 후보 · "+MAP_MODE_LABELS[key],key)
        layout.addWidget(toggle);layout.addWidget(mode)
        toggle.clicked.connect(lambda checked:self._change_ring_option(enabled=checked))
        mode.currentIndexChanged.connect(lambda _:self._change_ring_option(map_mode=mode.currentData()))
        self._sync_ring_controls((toggle,mode))
        return toggle,mode

    def _sync_ring_controls(self,controls):
        opt=getattr(self.db,"collectible_compass_options",None)
        toggle,mode=controls
        toggle.setEnabled(opt is not None);mode.setEnabled(opt is not None and opt.enabled)
        if opt is None:return
        toggle.setChecked(opt.enabled)
        old=mode.blockSignals(True);mode.setCurrentIndex(mode.findData(opt.map_mode));mode.blockSignals(old)

    def _change_ring_option(self,**changes):
        try:self.db.set_collectible_compass(**changes)
        except (OSError,ValueError):QMessageBox.warning(self,"수집물 원호","설정을 저장하지 못했어요. 이전 설정을 유지합니다.")
        for name in ("float_ring_controls","map_ring_controls"):
            controls=getattr(self,name,None)
            if controls is not None:self._sync_ring_controls(controls)

    def _add_auto_checks(self,layout,responsive=False):
        title=QLabel("후보 감지 / 완료 표시 확인");title.setObjectName("aiCount")
        layout.addWidget(title)
        row=QGridLayout() if responsive else QHBoxLayout()
        row.setContentsMargins(0,0,0,0);row.setSpacing(4)
        if responsive:self._float_auto_grid=row
        choices=(("auto_verify_chest_wumi","상자·우미"),("auto_verify_kibo_puzzle","키보 퍼즐"),("auto_verify_astraxiom","별의 선율"))
        buttons={}
        for key,label in choices:
            b=QPushButton(label);b.setCheckable(True)
            b.setToolTip("상자·우미는 후보 감지만 지원합니다. 획득 후 직접 체크하세요." if key=="auto_verify_chest_wumi" else "지원 지점의 고유한 미니맵 완료 표시만 자동 기록합니다.")
            b.setAccessibleName(label+" 감지 설정")
            b.setStyleSheet("QPushButton:checked { background:#2D7569; border-color:#8AC7BA; color:#FFFFFF; }")
            b.clicked.connect(lambda checked,k=key:self._float_update_filters(**{k:checked}))
            buttons[key]=b
            if responsive:row.addWidget(b,len(buttons)-1,0)
            else:row.addWidget(b,1)
        layout.addLayout(row)
        return buttons

    def _sync_map_filters(self,force=False):
        if not self.map_filter_panel.isVisible():return
        self._sync_ring_controls(self.map_ring_controls)
        token=(self.db.profile_revision,self.db.state_version)
        if token==self._map_filter_token and not force:return
        self._map_filter_token=token
        state=self.db.get_filter_state();current=set(state["active_groups"])
        for key,btn in self.map_group_buttons.items():btn.setChecked(key in current)
        for key,btn in self.map_auto_checks.items():btn.setChecked(state[key])

    def _map_toggle_group(self,key,checked):
        if self.near_btn.isChecked():return
        try:
            with self.db.profile_access():
                groups=set(self.db.get_filter_state()["active_groups"])
                if checked:groups.add(key)
                else:groups.discard(key)
                self.db.update_filters(active_groups=sorted(groups))
        except (OSError,ValueError):
            QMessageBox.warning(self,"지도 표시 설정","저장하지 못했어요. 기존 표시를 다시 확인합니다.")
        self._cache_token=None;self._reload_points();self._sync_map_filters(force=True);self._sync_float_filters(force=True)

    def _bind_rare_estimates(self):
        bridge = getattr(self.engine, "rare_estimates", None)
        previous = getattr(self, "_estimate_bridge", None)
        if bridge is not previous:
            if previous is not None:
                previous.changed.disconnect(self.canvas.update)
            if bridge is not None:
                bridge.changed.connect(self.canvas.update)
            self._estimate_bridge = bridge
        self.estimate_btn.setEnabled(bridge is not None)
        return bridge

    def _open_rare_estimates(self):
        bridge = self._bind_rare_estimates()
        if bridge is not None:
            from .rare_estimate_ui import RareEstimateDialog
            dialog = RareEstimateDialog(bridge, self)
            dialog.exec()
            dialog.deleteLater()
            self.canvas.update()

    def _open_named_filter_sets(self):
        from .named_filter_sets_dialog import NamedFilterSetsDialog
        before=self.db.state_version
        NamedFilterSetsDialog(self.db,self).exec()
        if self.db.state_version != before:
            self._cache_token=None;self._reload_points()
        self._sync_map_filters(force=True);self._sync_float_filters(force=True)
        if self.near_btn.isChecked():self._update_near(force=True)

    def _map_pick_kind(self,kind):
        from .native_filter_picker import edit_native_map_filter
        if edit_native_map_filter(self,self.db,kind,initial_area=self.region.currentData()):
            self._cache_token=None;self._reload_points();self._sync_map_filters(force=True)

    def _filter_changed(self,*_):
        self._apply_points();self._set_detail()
    def _reload_points(self):
        aid=self.region.currentData()
        if aid not in self.db.areas:return
        area=self.db.areas[aid];self.canvas.region(aid,area.projection.width)
        with self.db.profile_access():
            revision=self.db.profile_revision
            token=(aid,self.db.state_version,revision)
            if token==self._cache_token:return
            ver,visible,_,_=self.db.query_visible_pois_indexed(aid)
            token=(aid,ver,revision)
            if self._profile_revision is not None and revision!=self._profile_revision:
                self._selected=None;self.canvas.selected_id=None;self.canvas.set_player(None)
                self._near_bound=None;self._near_undo_record=None
                self._near_pos=None;self._near_token=None;self._near_rows=[];self.near_list.clear()
            self._cache_token=token;self._profile_revision=revision;self._state_version=ver
            self._rows=[(row,self.db.poi_by_id.get(row["id"])) for row in visible if row["id"] in self.db.poi_by_id]
        old=self.category.currentData();self.category.blockSignals(True);self.category.clear()
        self.category.addItem("표시 중인 모든 종류","")
        labels={g["id"]:filter_display_label(g) for g in FILTER_GROUPS}
        cats={row["group_id"]:labels.get(row["group_id"],row["group_id"]) for row,_ in self._rows}
        for key,label in sorted(cats.items(),key=lambda x:(x[1],x[0])):self.category.addItem(label,key)
        i=self.category.findData(old)
        if old and i<0:
            self.category.addItem(labels.get(old,old)+" · 표시 없음",old);i=self.category.count()-1
        self.category.setCurrentIndex(max(0,i));self.category.blockSignals(False)
        # Nearby rows belong to a distinct search centre/profile. Refresh
        # them in _update_near, not with an older set during DB invalidation.
        if not self.near_btn.isChecked():self._apply_points();self._set_detail()
    def _apply_points(self):
        if self.near_btn.isChecked():
            rows=self._near_rows;key=""
        else:
            rows=self._rows;key=self.category.currentData()
        selected=[(row,p) for row,p in rows if p is not None and p.area_id==self.canvas.aid and self.db.poi_by_id.get(p.id) is p and (not key or row["group_id"]==key)]
        self.canvas.set_markers((p.id,p.native_px,p.native_py,row["status"]) for row,p in selected)
        sizes=getattr(self.db,"marker_sizes",{})
        self.canvas.set_marker_sizes({p.id:sizes[p.group_id] for _,p in selected if p.group_id in sizes})
        self.canvas.set_icons({p.id:row.get("icon_url") or _near_icon(self.db,p) for row,p in selected}
                              if self.icon_btn.isChecked() else {},self.icon_btn.isChecked(),
                              (p.id for _,p in selected if p.group_id=="collect" or p.category=="collect"))
        if self._selected not in self.canvas.markers:self._selected=None
        self.canvas.selected_id=self._selected

    def _sync_rejoin(self,state,pos,navigation):
        self.canvas.set_rejoin(navigation.rejoin_native if navigation is not None
            and state.guidance_active and navigation.status=="off" and pos is not None
            and pos[0]==state.area_id==self.canvas.aid else None)

    def _navigation_view(self,state):
        read=getattr(self.gps,'navigation_view',None)
        return read(state) if callable(read) else None

    def refresh_existing(self,snap,gps_state=None):
        self._bind_rare_estimates()
        if self._floating and not self._sync_float_visibility(snap):return
        if not self.isVisible() or self.isMinimized():
            self._motion_timer.stop();return
        if self._floating:
            self._sync_motion_timer()
            keep_above_game(self,self.engine,self._float_overlay_hwnd())
            self.update_float_hover()
        self._reload_points();self._sync_map_filters();self._sync_float_filters();state=gps_state if gps_state is not None else self.gps.get_snapshot()
        self._last_gps=state
        pos=_known_position(snap,self.db.overlay_enabled,self.db.areas)
        hwnd=getattr(snap,"window_hwnd",None)
        if hwnd and self._near_hwnd and hwnd!=self._near_hwnd:
            self._near_pos=None;self._near_token=None
        if hwnd:self._near_hwnd=hwnd
        self._near_snapshot=snap
        self._last_pos=pos
        self._sync_position_buttons(snap, pos)
        hint=getattr(snap,"nearby_hint",None)
        pid=getattr(hint,"poi_id",None)
        self._discovery_id=pid if pos and pid in self.canvas.markers and not self.db.is_done(pid) else None
        self.float_discovery_btn.setEnabled(self._discovery_id is not None)
        if self._floating and self.float_follow.isChecked() and pos is not None:
            if self.region.currentData()!=pos[0]:
                self.region.setCurrentIndex(self.region.findData(pos[0]))
                self._float_follow_first=True;self._float_initial_zoom=True
            if self._float_follow_first:
                if self._float_initial_zoom and self._float_compact:
                    span=600*self.db.areas[pos[0]].projection.scale
                    self.canvas.span=max(self.canvas.extent/64,min(self.canvas.span,span))
                self.canvas.follow_player(*pos[1:]);self._float_follow_first=False;self._float_initial_zoom=False
            else:self.canvas.follow_player(*pos[1:])
        navigation=self._navigation_view(state)
        self._set_canvas_route(state,navigation)
        self._sync_coverage()
        if self._floating:self._display_float_position(snap,pos)
        else:
            self._float_fix=None
            self.canvas.set_player(pos[1:] if pos and pos[0]==self.canvas.aid else None)
        self._sync_rejoin(state,pos,navigation)
        line=bool(self._floating and state.guidance_active and not getattr(state,"at_manual_warp",False)
                  and pos and pos[0]==state.active_area_id==self.canvas.aid)
        if line!=self.canvas.destination_line:self.canvas.destination_line=line;self.canvas.update()
        if self._floating:
            msg=guidance_summary(state,pos,self.db.areas)
            if navigation is not None and state.guidance_active and not state.at_manual_warp:
                msg=short_label(navigation) if pos is not None else '현재 위치 확인 필요'
            if pos is None and self.canvas.player_stale:
                msg="최근 위치 유지 · "+msg
            if msg!=self._float_last_status:self.float_status.setText(msg);self._float_last_status=msg
        if self.near_btn.isChecked():
            if self._near_initial_fit and pos is not None:
                if self.region.currentData()!=pos[0]:self.region.setCurrentIndex(self.region.findData(pos[0]))
                self._fit_near_position();self._near_initial_fit=False
            self._update_near()
            self.note.setText("주변 후보: "+("마지막 인식 위치 기준 · " if pos is None and self._near_pos else "정적 지도 · ")+"수평 직선거리(m) · 실제 등장·획득 미확인 · 경로와 별개")
        status="최근 인식 위치 표시 가능" if pos else "현재 위치 확인 불가 · 지도는 오프라인 자료"
        if state.has_manual_warps:status+=" · 순간이동 경로는 읽기 전용 (추천에서 재구성)"
        if getattr(state,"at_manual_warp",False) and getattr(state,"guidance_active",False):
            status+=f" · {state.manual_warp_name}(으)로 순간이동"
        if getattr(state,"paused",False):status+=" · 안내 일시정지"
        if navigation is not None and state.guidance_active:
            if not state.at_manual_warp:status+= " · "+(short_label(navigation) if pos is not None else "위치 다시 확인 중")
            status+="\n청록 점선: 예정 경로 · 회색: 관측한 이동 구간 · 주황 점선: 복귀점 직선"
        if status!=self._last_status:self.status.setText(status);self._last_status=status
        if self._destination_enabled and self.gps is not None and self._destination_editing!=self.gps.editing_mode:
            self._destination_editing=self.gps.editing_mode
            self.destination_btn.setEnabled(self._destination_point() is not None)
    def _show_discovery(self):
        snap=self.engine.get_snapshot() if self.engine else None
        pos=_known_position(snap,self.db.overlay_enabled,self.db.areas)
        hint=getattr(snap,"nearby_hint",None)
        pid=getattr(hint,"poi_id",None)
        if not pos or not pid or self.db.is_done(pid):return
        point=self.db.poi_by_id.get(pid)
        if point is None or point.area_id!=pos[0] or pid not in self.canvas.markers:return
        self.float_follow.setChecked(False)
        self.canvas.recenter(point.native_px,point.native_py)
        self.canvas.selected_id=pid;self._select(pid);self.canvas.update()

    def _sync_position_buttons(self, snap, pos):
        now = perf_counter()
        eligible = getattr(self.engine, "minimap_retry_available", None)
        lost = pos is None and callable(eligible) and eligible(snap) is True
        waiting = lost and now < self._retry_until
        self._retry_display = (snap, self.db.capture_binding()) if lost and not waiting else None
        for button, normal, retry in ((self.recenter_btn, "내 위치 찾기", "내 위치 다시 찾기"),
                                      (self.float_recenter, "내 위치", "다시 찾기")):
            label = ("자동 탐색 중" if waiting else retry) if lost else normal
            if button.text() != label:
                button.setText(label)
            tip = ("필드의 미니맵을 보이게 하세요. 이전 탐색 단서를 지우고 자동 인식을 다시 시도합니다."
                   if lost else "현재 인식 위치로 한 번 이동합니다. 따라가기 설정은 유지합니다.")
            if button.toolTip() != tip:
                button.setToolTip(tip)
            button.setEnabled(pos is not None or (lost and not waiting))

    def _recenter(self):
        if self._retry_display is not None:
            displayed, binding = self._retry_display
            if self.engine.request_minimap_retry(displayed, binding):
                self._retry_until = perf_counter() + 3.
                self._sync_position_buttons(displayed, None)
            else:
                self._retry_display = None
                self.recenter_btn.setEnabled(False)
                self.float_recenter.setEnabled(False)
            return
        snap=self.engine.get_snapshot() if self.engine else None
        pos=_known_position(snap,self.db.overlay_enabled,self.db.areas) if self.engine else self._last_pos
        if pos is None:
            self.recenter_btn.setEnabled(False);self.float_recenter.setEnabled(False)
            if self._floating:self._display_float_position(snap,None)
            else:self.canvas.set_player(None)
            return
        if self.region.currentData()!=pos[0]:self.region.setCurrentIndex(self.region.findData(pos[0]))
        self.canvas.set_player(pos[1:]);self.canvas.recenter(*pos[1:])
        self._last_pos=pos
        if self.near_btn.isChecked():self._update_near(force=True)
    def _open_float_nearby(self):
        if not self._nearby_enabled:return
        if self._float_compact:self._set_float_compact(False)
        self.near_btn.setChecked(True)

    def _toggle_near(self,enabled):
        if not self._nearby_enabled:
            self.near_btn.blockSignals(True);self.near_btn.setChecked(False);self.near_btn.blockSignals(False);return
        self.near_controls.setVisible(enabled);self.near_list.setVisible(enabled);self.near_actions.setVisible(enabled)
        self._near_bound=None;self._near_refresh_pending=False;self._near_undo_record=None
        self._near_shortcut.setEnabled(bool(enabled and self.near_key.currentData()))
        self.category.setEnabled(not enabled)
        self.map_filter_btn.setEnabled(not enabled)
        self.map_filter_panel.setVisible(not enabled and self.map_filter_btn.isChecked())
        self.near_btn.setText("주변 목록 닫기" if enabled else "주변 지점 목록")
        if self._floating:self._sync_float_control_visibility()
        self.note.setText("주변 후보: 정적 지도·수평 직선거리(m) · 실제 등장/미개봉 여부는 알 수 없음 · 경로와 별개"
                          if enabled else "지도: 현재 표시 설정 기준 · 드래그/휠 확대 · 노란 실선: 경로 · 보라 점선: 수동 순간이동 · 하늘색 점: 최근 인식 위치")
        self._selected=None;self._near_token=None
        self._near_initial_fit=bool(enabled)
        if enabled:
            if self._last_pos and self._last_pos[0]!=self.region.currentData():
                self.region.setCurrentIndex(self.region.findData(self._last_pos[0]))
            if self._last_pos:self._fit_near_position();self._near_initial_fit=False
            self._update_near(force=True)
        else:
            self._near_rows=[];self.near_list.clear();self._apply_points();self._set_detail()

    def show_nearby(self, snap, gps_state):
        """Open the existing nearby view using the current accepted snapshot."""
        self.refresh_existing(snap, gps_state)
        if not self.near_btn.isChecked():
            self.near_btn.setChecked(True)
        elif self._last_pos and self._last_pos[0] != self.region.currentData():
            self.region.setCurrentIndex(self.region.findData(self._last_pos[0]))

    def _fit_near_position(self):
        pos=self._last_pos;aid=self.region.currentData()
        if not pos or pos[0]!=aid:return
        span=self.near_radius.currentData()*2.6*self.db.areas[aid].projection.scale
        self.canvas.span=max(self.canvas.extent/12,min(self.canvas.extent,span))
        self.canvas.center=QPointF(*pos[1:]);self.canvas._clamp();self.canvas.update()

    def _toggle_icons(self,enabled):
        self.icon_btn.setText("아이콘으로 보기" if enabled else "점으로 보기")
        self.float_marker_btn.setChecked(enabled)
        self.float_marker_btn.setText("표시: 아이콘" if enabled else "표시: 점")
        self.float_marker_btn.setToolTip("현재 아이콘 표시 · 클릭하면 점 표시" if enabled else "현재 점 표시 · 클릭하면 아이콘 표시")
        self.float_icon_mode.blockSignals(True);self.float_icon_mode.setChecked(enabled);self.float_icon_mode.blockSignals(False)
        if self._marker_preference_loaded and not self._loading_float_prefs:
            if self._floating:ok=self._save_floating()
            else:
                from dataclasses import replace
                ok=save_preferences(replace(load_preferences(),icons=bool(enabled)))
            if not ok:
                self._loading_float_prefs=True
                try:self.icon_btn.setChecked(load_preferences().icons)
                finally:self._loading_float_prefs=False
                self.float_status.setText("아이콘 설정 저장 실패 · 이전 설정 유지")
                self.status.setText("아이콘 설정 저장 실패 · 이전 설정 유지")
                return
        self._apply_points()
        if self.near_btn.isChecked():self._update_near(force=True)

    def _near_changed(self,*_):
        if self.near_btn.isChecked():
            if self.engine:
                self._near_snapshot=self.engine.get_snapshot()
                self._last_pos=_known_position(self._near_snapshot,self.db.overlay_enabled,self.db.areas)
            self._fit_near_position()
            self._update_near(force=True)

    def _near_interacting(self):
        return any(w.underMouse() or w.hasFocus() for w in
                   (self.near_list,self.near_list.viewport(),self.mark_btn,self.near_undo))

    def _near_context(self,snap):
        if snap is None:return None
        return (self.region.currentData(),getattr(snap,"active_area_id",None),
                getattr(snap,"window_hwnd",None),getattr(snap,"capture_method",None),
                self.db.profile_revision,self.db.state_version,self.near_group.currentData(),
                self.near_radius.currentData(),self.near_search.text(),getattr(self._last_gps,"gps_version",None),
                getattr(snap,"viewport_screen_rect",None))

    def _near_live(self,snap,*,bound=True):
        if (not self.near_btn.isChecked() or not self.isVisible() or self.isMinimized()
                or self._float_locked or (self._floating and self._float_compact)
                or not self.db.overlay_enabled or snap is None
                or not getattr(snap,"window_hwnd",0) or getattr(snap,"capture_method",None) in (None,"","none","unknown")
                or not isinstance(getattr(snap,"minimap_confidence",None),(int,float))
                or not isfinite(snap.minimap_confidence) or snap.minimap_confidence<.54):
            return None
        pos=_known_position(snap,True,self.db.areas)
        if pos is None or pos[0]!=self.region.currentData() or not 0<=perf_counter()-snap.capture_mono<=.65:return None
        if bound and self._near_bound!=self._near_context(snap):return None
        return pos

    def _near_key_conflict(self,key):
        from .hotkeys import DEFAULT_HOTKEYS
        return bool(key and any(QKeySequence(key)==QKeySequence(str(getattr(self.db,k,v))) for k,v in DEFAULT_HOTKEYS.items()))

    def _near_key_changed(self,*_):
        from dataclasses import replace
        key=self.near_key.currentData() or ""
        old=load_preferences()
        if self._near_key_conflict(key) or not save_preferences(replace(old,nearby_shortcut=key)):
            self.near_key.blockSignals(True);self.near_key.setCurrentIndex(max(0,self.near_key.findData(old.nearby_shortcut)));self.near_key.blockSignals(False)
            self.near_feedback.setText("단축키 충돌 또는 저장 실패 · 변경하지 않았습니다.")
            return
        self._near_shortcut.setKey(QKeySequence(key));self._near_shortcut.setEnabled(bool(key and self.near_btn.isChecked()))

    def _near_shortcut_action(self):
        # No global registration, no action from search/edit fields or another window.
        if (self.near_btn.isChecked() and self.isActiveWindow() and self.near_list.hasFocus()
                and not self._near_key_conflict(self.near_key.currentData()) and self.mark_btn.isEnabled()):
            item=self.near_list.currentItem()
            if item is not None and item.data(Qt.ItemDataRole.UserRole)!=self._selected:
                self._near_selected(item);return
            self._mark()

    def _near_choice(self,pos):
        """Action-time exact nearest query; all nearby collection markers compete,
        including hidden/done candidates, to avoid silently picking a farther point."""
        aid,x,y=pos;area=self.db.areas[aid];wx,wz=area.projection.pixel_to_world(x,y)
        ranked=[]
        for p in self.db.pois_by_area.get(aid,()):
            if p.category not in _NEAR_MARK_CATEGORIES:continue
            d=hypot(p.world_x-wx,p.world_z-wz)
            if isfinite(d) and d<=_NEAR_MARK_M+_NEAR_AMBIGUITY_M:ranked.append((d,p.id,p))
        ranked.sort(key=lambda row:(row[0],row[1]))
        if not ranked or ranked[0][0]>_NEAR_MARK_M:return None
        d,pid,p=ranked[0]
        if len(ranked)>1 and ranked[1][0]-d<=_NEAR_AMBIGUITY_M:return None
        if self.db.is_done(pid) or pid not in self.canvas.markers or self.db.poi_by_id.get(pid) is not p:return None
        if not any(q is p for _,q in self._near_rows):return None
        return p

    def _near_actions_state(self):
        if not self.near_btn.isChecked():return
        live=self._near_live(self._near_snapshot)
        row=next((r for r,p in self._near_rows if p and p.id==self._selected and p.id in self.canvas.markers),None)
        eligible=bool(row and row["category"] in _NEAR_MARK_CATEGORIES)
        group=self.near_group.currentData()
        group_unsupported=bool(self._selected is None and group and any(
            label==group and not any(c in _NEAR_MARK_CATEGORIES for c in cats)
            for label,cats in _NEAR_GROUPS))
        show_hint=bool((row and not eligible) or group_unsupported)
        if self.near_policy_hint.isHidden()==show_hint:self.near_policy_hint.setVisible(show_hint)
        self.mark_btn.setEnabled(bool(live and (self._selected is None or eligible)))
        if self._selected is None:self.mark_btn.setText("가까운 지점 선택")
        if self._near_undo_record and self._near_undo_record[0]!=self._near_undo_context(self._near_snapshot):
            self._near_undo_record=None
        self.near_undo.setEnabled(bool(self._near_live(self._near_snapshot,bound=False) and self._near_undo_record))
        if not live:self.destination_btn.setEnabled(False)
        self._near_shortcut.setEnabled(bool(self.near_key.currentData() and not self._near_key_conflict(self.near_key.currentData())))

    def _near_undo_context(self,snap):
        if snap is None:return None
        return (self.db.profile_revision,self.db.state_version,self.region.currentData(),getattr(snap,"window_hwnd",None),
                getattr(snap,"capture_method",None),self.near_group.currentData(),self.near_radius.currentData(),
                self.near_search.text(),self.db.daily_chest_reset_key,
                getattr(snap,"active_area_id",None),getattr(snap,"viewport_screen_rect",None),
                getattr(self._last_gps,"gps_version",None))

    def _undo_near(self):
        if not self.isActiveWindow():return
        snap=self.engine.get_snapshot() if self.engine else None
        route=self.gps.get_snapshot() if self.gps else None
        entry=self._near_undo_record
        self._near_undo_record=None
        try:
            with self.db.profile_access():
                if (not entry or not self._near_live(snap,bound=False) or entry[0]!=self._near_undo_context(snap)
                        or getattr(route,"gps_version",None)!=getattr(self._last_gps,"gps_version",None)
                        or self.db.done_map.get(entry[1].id)!=entry[2] or self.db.poi_by_id.get(entry[1].id) is not entry[1]):
                    self.near_feedback.setText("최근 체크가 바뀌었거나 현재 위치가 불확실합니다.");return
                from .profiles import daily_reset_key
                if entry[1].category=="daily_chest" and self.db.daily_chest_reset_key!=daily_reset_key():
                    self.near_feedback.setText("일일 초기화 이후에는 이전 체크를 취소하지 않습니다.");return
                if not self.db.unmark_done(entry[1].id):return
            self.near_feedback.setText(f"체크 취소: {_near_label(self.db,entry[1])}")
        except OSError:
            self._near_undo_record=entry
            self.near_feedback.setText("저장 실패 · 기존 체크를 유지했습니다.")
        finally:
            self._cache_token=None;self._reload_points();self._update_near(force=True);self._near_actions_state()

    def _mark_near(self):
        if not self.isActiveWindow():return
        snap=self.engine.get_snapshot() if self.engine else None
        route=self.gps.get_snapshot() if self.gps else None
        with self.db.profile_access():
            pos=self._near_live(snap) if getattr(route,"gps_version",None)==getattr(self._last_gps,"gps_version",None) else None
            if pos is None:
                self.near_feedback.setText("목록 또는 위치가 바뀌었습니다. 다시 확인하세요.");return
            selecting=self._selected is None
            p=self._near_choice(pos) if selecting else None
            if selecting:
                if p is None:
                    self.near_feedback.setText("30m 안에 확실한 미완료 지점이 없습니다.");return
                point=p
            else:
                pid=self._selected
                point=self.db.poi_by_id.get(pid)
                if point is None or point.category not in _NEAR_MARK_CATEGORIES or pid not in self.canvas.markers:return
                done=self.db.is_done(pid)
                if not any(q is point and (r["status"]=="done")==done for r,q in self._near_rows):
                    self.near_feedback.setText("표시된 지점 또는 체크 상태가 바뀌었습니다.");return
                # An explicitly chosen list row is the user's disambiguation; only
                # the automatic nearest pick above needs the 2 m ambiguity guard.
                area=self.db.areas[pos[0]]
                if point.area_id!=pos[0] or hypot(pos[1]-point.native_px,pos[2]-point.native_py)/area.projection.scale>_NEAR_MARK_M:
                    self.near_feedback.setText("30m 안의 지점만 주변 목록에서 확인할 수 있습니다.");return
                ctx=self._near_context(snap)
        if selecting:
            # Qt selection/recenter may read route state; outside DB lock.
            for i in range(self.near_list.count()):
                item=self.near_list.item(i)
                if item.data(Qt.ItemDataRole.UserRole)==point.id:
                    self.near_list.setCurrentItem(item);self._near_selected(item);break
            self.near_feedback.setText(f"선택: {_near_label(self.db,point)} · 획득했다면 완료 체크")
            return
        verb="체크를 취소할까요?" if done else "직접 획득한 지점인가요?"
        if QMessageBox.question(self,"지점 완료 기록",f"{_near_label(self.db,point)} · {verb}\n게임의 진행은 변경하지 않습니다.",
                QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        try:
            # Never acquire the engine/GPS lock while holding profile lock.
            fresh=self.engine.get_snapshot() if self.engine else None
            fresh_route=self.gps.get_snapshot() if self.gps else None
            with self.db.profile_access():
                pos=self._near_live(fresh)
                if (pos is None or getattr(fresh_route,"gps_version",None)!=getattr(route,"gps_version",None)
                        or ctx!=self._near_context(fresh) or self._selected!=pid
                        or self.db.poi_by_id.get(pid) is not point or self.db.is_done(pid)!=done
                        or pid not in self.canvas.markers
                        or not any(q is point and (r["status"]=="done")==done for r,q in self._near_rows)
                        or hypot(pos[1]-point.native_px,pos[2]-point.native_py)/self.db.areas[pos[0]].projection.scale>_NEAR_MARK_M):
                    self.near_feedback.setText("지점 또는 위치가 바뀌어 체크하지 않았습니다.");return
                from .profiles import daily_reset_key
                if point.category=="daily_chest" and self.db.daily_chest_reset_key!=daily_reset_key():
                    self.near_feedback.setText("일일 초기화 확인 후 다시 시도하세요.");return
                if done:
                    if not self.db.unmark_done(pid):return
                    self._near_undo_record=None
                else:
                    rec=self.db.mark_done(pid,source="manual")
                    if rec is None:return
                    self._near_undo_record=(self._near_undo_context(fresh),point,rec)
            self.near_feedback.setText(("체크 취소: " if done else "완료 체크: ")+_near_label(self.db,point))
        except OSError:
            self.near_feedback.setText("저장 실패 · 기존 기록을 유지했습니다.")
        finally:
            self._cache_token=None;self._reload_points();self._update_near(force=True);self._near_actions_state()

    def _update_near(self,force=False):
        if not self.isVisible() or not self.near_btn.isChecked():return
        pos=self._last_pos;aid=self.region.currentData();state=self._last_gps
        valid=pos is not None and pos[0]==aid
        # Only use the last accepted static search center for display. Never
        # write it to _last_pos or treat it as a fresh navigation/arrival fix.
        held=bool(not valid and self.db.overlay_enabled and self._near_pos and
                  self._near_token and self._near_pos[0]==aid and
                  self._near_token[2]==self.db.profile_revision and pos is None)
        search_pos=pos if valid else self._near_pos if held else None
        token=(aid,self.db.state_version,self.db.profile_revision,self.near_group.currentData(),
               self.near_radius.currentData(),self.near_search.text(),self.icon_btn.isChecked(),
               getattr(state,"gps_version",None),search_pos is not None)
        if not force and not self._near_refresh_pending and token==self._near_token and (not valid or self._near_bound==self._near_context(self._near_snapshot)):
            if not valid or (self._near_pos and hypot(pos[1]-self._near_pos[1],pos[2]-self._near_pos[2])/self.db.areas[aid].projection.scale<25):
                self._near_actions_state();return
        # Do not replace a row under a pointer/focused keyboard while the
        # player or state changes. State changes disable writes immediately.
        if self._near_token is not None and self._near_rows and self._near_interacting():
            self._near_refresh_pending=True
            self._near_actions_state();return
        self._near_refresh_pending=False
        new_bound=self._near_context(self._near_snapshot) if valid else None
        if self._near_bound!=new_bound:
            self._selected=None;self.canvas.selected_id=None
        self._near_token=token;self._near_pos=search_pos
        self._near_bound=new_bound
        selected=self._selected;scroll=self.near_list.verticalScrollBar().value()
        self.near_list.blockSignals(True)
        self.near_list.clear();self._near_rows=[]
        if search_pos is None:
            item=QListWidgetItem("현재 지역의 인식 위치가 필요합니다. 내 위치 찾기로 이동하세요.")
            item.setFlags(Qt.ItemFlag.NoItemFlags);self.near_list.addItem(item)
        else:
            routes={w.poi_id for w in state.waypoints if w.poi_id} if state and state.active_area_id==aid and not state.completed else set()
            route_coords={(w.native_px,w.native_py) for w in state.waypoints} if state and state.active_area_id==aid and not state.completed else set()
            groups=_near_candidates(self.db,aid,*search_pos[1:],self.near_radius.currentData(),
                                    self.near_group.currentData(),self.near_search.text())
            groups=[(g,total,[entry for entry in items if self.db.poi_by_id.get(entry[1]) is entry[2]]) for g,total,items in groups]
            with self.db.profile_access():
                self._profile_revision=self.db.profile_revision;self._state_version=self.db.state_version
                done_ids={pid for _,_,items in groups for _,pid,_ in items if self.db.is_done(pid)}
                hide_done=self.db.get_filter_state()["hide_done"]
            for group,total,items in groups:
                if hide_done:items=[item for item in items if item[1] not in done_ids]
                if not items:continue
                head=QListWidgetItem(f"{group} · {len(items)}/{total}곳")
                head.setFlags(Qt.ItemFlag.NoItemFlags);head.setForeground(QColor("#9DD0C4"));self.near_list.addItem(head)
                for d2,pid,p in items:
                    name=_near_label(self.db,p);status="done" if pid in done_ids else "undone"
                    url=_near_icon(self.db,p)
                    row=dict(id=pid,name=p.name,name_ko=name,category=p.category,group_id=p.group_id,
                             category_label_ko=point_display_category(p.category,p.category_label,p.name,p.name_ko),status=status,icon_url=url,
                             nearby_distance=round(d2**.5),nearby_route=pid in routes or (p.native_px,p.native_py) in route_coords)
                    self._near_rows.append((row,p))
                    item=QListWidgetItem(f"{name} · {row['nearby_distance']}m"+(" · 경로" if row["nearby_route"] else "")+(" · 체크" if pid in done_ids else ""))
                    item.setData(Qt.ItemDataRole.UserRole,pid);item.setToolTip(name)
                    if self.icon_btn.isChecked():
                        edge=24 if self.devicePixelRatioF()<=1 else 36 if self.devicePixelRatioF()<=1.5 else 48
                        img=_small_icon(url,edge)
                        if img is not None:item.setIcon(QIcon(QPixmap.fromImage(img)))
                    self.near_list.addItem(item)
                    if pid==selected:self.near_list.setCurrentItem(item)
            if not self._near_rows:
                item=QListWidgetItem("이 범위에 해당 후보가 없습니다. 범위를 넓히거나 이름을 확인하세요.")
                item.setFlags(Qt.ItemFlag.NoItemFlags);self.near_list.addItem(item)
        self.near_list.verticalScrollBar().setValue(scroll)
        self.near_list.blockSignals(False)
        self._apply_points();self._set_detail();self._near_actions_state()

    def _near_selected(self,item):
        if item is None:
            if self.near_btn.isChecked():
                self._selected=None;self.canvas.selected_id=None;self._set_detail()
            return
        pid=item.data(Qt.ItemDataRole.UserRole)
        if self.near_btn.isChecked() and self._near_bound!=self._near_context(self._near_snapshot):return
        if pid not in self.canvas.markers:return
        if self._selected==pid and self.canvas.selected_id==pid:return
        self.canvas.selected_id=pid;self._select(pid)
        q=self.canvas.markers[pid][0];self.canvas.recenter(q.x(),q.y())

    def _current_rows(self):
        return self._near_rows if self.near_btn.isChecked() else self._rows

    def _select(self,pid):
        self._selected=pid;self._set_detail()
        if self._floating and self._float_compact and pid is not None:
            self._set_float_hover(True)
        self._sync_float_point()
    def _set_detail(self):
        row=next((r for r,p in self._current_rows() if p and p.id==self._selected and p.id in self.canvas.markers),None)
        self.mark_btn.setEnabled(row is not None)
        self.destination_btn.setEnabled(self._destination_point() is not None)
        if not row:
            self.detail.setText("지도 지점을 눌러 자세히 보기");self.mark_btn.setText("완료 체크");self._near_actions_state();self._sync_float_point();return
        done=row["status"]=="done"
        status="내 체크 완료" if done else "지도 위치 · 미체크"
        if row.get("status")=="verified_undone":status="아이콘 발견 기록 · 미체크"
        self.detail.setText(f"{row.get('name_ko') or row['name']} · {row.get('category_label_ko') or row['category']} · {status}")
        if "nearby_distance" in row:
            self.detail.setText(self.detail.text()+f" · 약 {row['nearby_distance']}m · "+("현재 경로 지점" if row["nearby_route"] else "경로 외 후보"))
        self.mark_btn.setText("완료 체크 취소" if done else "완료 체크")
        self._near_actions_state();self._sync_float_point()

    def _sync_float_point(self):
        if not hasattr(self,"float_point_box"):return
        visible=bool(self._floating and self._float_compact and self._selected is not None
                     and not self.float_filter_btn.isChecked() and not self.float_settings_btn.isChecked())
        self.float_point_box.setVisible(visible)
        if visible:
            self.float_point_label.setText(self.detail.text())
            self.float_point_go.setEnabled(self.destination_btn.isEnabled())
            self.float_point_mark.setEnabled(self.mark_btn.isEnabled())
            self.float_point_mark.setText(self.mark_btn.text())

    def _destination_point(self):
        if not self._destination_enabled or self.gps is None or self.gps.editing_mode:return None
        pid=self._selected;aid=self.region.currentData()
        if pid not in self.canvas.markers:return None
        if self.db.profile_revision!=self._profile_revision or self.db.state_version!=self._state_version:return None
        if self.near_btn.isChecked() and self._near_bound!=self._near_context(self._near_snapshot):return None
        p=next((p for _,p in self._current_rows() if p and p.id==pid),None)
        area=self.db.areas.get(aid)
        if (p is None or p.area_id!=aid or self.db.poi_by_id.get(pid) is not p or area is None
                or not getattr(area,"boundary_z7",None)
                or not native_point_in_bounds(area,p.native_px,p.native_py)):return None
        return p

    def _fresh_near_destination(self,p):
        if not self.near_btn.isChecked():return True
        pos=_known_position(self.engine.get_snapshot(),self.db.overlay_enabled,self.db.areas) if self.engine else None
        if pos is None or pos[0]!=p.area_id:return False
        distance=hypot(pos[1]-p.native_px,pos[2]-p.native_py)/self.db.areas[p.area_id].projection.scale
        return distance<=self.near_radius.currentData()

    def _start_destination(self):
        from .exact_route_import import prepare_exact_import,confirm_exact_import
        p=self._destination_point()
        if p is None or not self._fresh_near_destination(p):
            self.destination_btn.setEnabled(False)
            QMessageBox.information(self,"다시 확인","지점 또는 주변 인식 위치가 변경되었습니다. 지점을 다시 선택하세요.")
            return
        revision=self._profile_revision;version=self._state_version;pid=p.id;aid=p.area_id
        try:
            route=_single_destination_payload(self.db,pid,aid)
            token=prepare_exact_import(self.gps,route)
            prior=self.gps.get_snapshot()
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:
            QMessageBox.information(self,"안내 시작 불가",str(err));return
        text=f"「{route['name']}」 한 곳으로 안내를 시작할까요?\n지도에 기록된 좌표입니다. 실제 출현, 상자 미개봉 여부, 이동 가능 여부는 확인되지 않았습니다. 도착해도 획득 완료로 기록하지 않습니다."
        if prior.waypoints:text+="\n기존 경로와 진행 지점, 일시정지 상태는 ‘이어서 안내’ 목록에 보관됩니다."
        if QMessageBox.question(self,"여기로 안내",text,QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
                                QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        try:
            if (self._selected!=pid or self.region.currentData()!=aid or self.db.profile_revision!=revision
                    or self.db.state_version!=version or self._destination_point() is not p
                    or not self._fresh_near_destination(p)):
                raise ValueError("선택 지점 또는 프로필이 변경되었습니다. 다시 선택하세요.")
            snapshot,_=confirm_exact_import(self.gps,route,confirmation=token)
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:
            QMessageBox.information(self,"안내 시작 불가",str(err));return
        self._set_canvas_route(snapshot,self._navigation_view(snapshot));self._last_gps=snapshot
        self._selected=None;self.canvas.selected_id=None;self.near_list.clearSelection()
        if self.near_btn.isChecked():self._update_near(force=True)
        self._set_detail();self.canvas.update()
        self.status.setText("한 지점 안내 시작 · 직접 이동하세요"+(" · 기존 경로는 이어서 안내에서 선택" if prior.waypoints else ""))

    def _mark(self):
        if self.near_btn.isChecked():return self._mark_near()
        pid=self._selected;row=next((r for r,p in self._current_rows() if p and p.id==pid),None)
        if not row or pid not in self.canvas.markers:return
        done=row["status"]=="done"
        expected_revision=self._profile_revision;expected_version=self._state_version
        expected_area=self.region.currentData()
        action="선택한 지점의 체크를 취소할까요?" if done else "직접 완료한 지점인가요? 지도 위치만으로 획득 여부는 알 수 없어요."
        if QMessageBox.question(self,"로컬 완료 기록",action+"\n게임에는 영향을 주지 않습니다.")!=QMessageBox.StandardButton.Yes:return
        stale=False
        try:
            with self.db.profile_access():
                p=self.db.poi_by_id.get(pid)
                if (p is None or p.area_id!=expected_area or self.region.currentData()!=expected_area or self.db.profile_revision!=expected_revision
                        or self.db.state_version!=expected_version or self.db.is_done(pid)!=done):
                    stale=True
                elif done:self.db.unmark_done(pid)
                else:self.db.mark_done(pid,source="manual")
        except OSError:
            self.status.setText("저장 실패 · 기존 완료 기록을 유지했습니다.")
            return
        self._cache_token=None;self._reload_points()
        if self.near_btn.isChecked():self._update_near(force=True)
        if stale:QMessageBox.information(self,"다시 확인","프로필 또는 완료 상태가 변경되었습니다. 지점을 다시 선택하세요.")
