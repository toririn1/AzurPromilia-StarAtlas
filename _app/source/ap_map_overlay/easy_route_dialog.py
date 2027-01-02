"""Map-first local route selection and recommendation; AI is optional."""
from pathlib import Path
from collections import OrderedDict,Counter
import json,re,math
from PyQt6.QtCore import Qt,QPointF,QRectF,QSize
from PyQt6.QtGui import QColor,QIcon,QImageReader,QPainter,QPainterPath,QPen,QPixmap
from PyQt6.QtWidgets import (QApplication,QCheckBox,QComboBox,QDialog,QFileDialog,QHBoxLayout,
    QInputDialog,QLabel,QLineEdit,QListWidget,QListWidgetItem,QMessageBox,QPushButton,QScrollArea,
    QSplitter,QVBoxLayout,QWidget,QSpinBox,QButtonGroup,QStackedWidget,QBoxLayout,QSizePolicy,QFrame)
from .app_meta import resource_root
from .display_atlas import load_display_atlas
from .local_kibo_icons import MISSING_IDS, local_icon_path, local_portrait_path, resolve_url
from .localization_ko import kibo_source_id
from .ai_dialog_theme import apply_ai_theme
from .window_recovery import install_window_recovery
from .easy_route_core import GOALS,MAX_TARGETS,FAMILIES,TargetGroup,groups_for,union_ids,selected_points,recommend,local_route,public_family_route,regional_scan_routes
from .gps_router import native_point_in_bounds
from .shared_route_snapshot import preview_changes,save_snapshot
from .route_save_location import choose_snapshot_parent
from .public_route_catalog_dialog import REGIONS
from . import route_catalog as rc

class _KiboThumbnails:
    """Exact existing local manifest identity; bounded, no network or new assets."""
    LIMIT=96
    def __init__(self,db):
        self.db=db;self.cache=OrderedDict();self._manifest=None;self._ids=None
        self.base=resource_root()/"ap_map_overlay"/"static"/"assets"/"kibo_pixels"
    def _records(self):
        if self._manifest is None:
            self._manifest={};self._ids={}
            try:
                with (self.base/"manifest.json").open("rb") as f:raw=f.read(1048577)
                obj=json.loads(raw) if len(raw)<=1048576 else {}
                if isinstance(obj,dict):
                    for name,row in obj.items():
                        if not isinstance(row,dict):continue
                        pid=row.get("id");file=row.get("file")
                        if isinstance(pid,str) and re.fullmatch(r"[0-9]+",pid) and file==pid+".png":
                            self._manifest[name]=pid;self._ids[pid]=file
            except (OSError,ValueError,UnicodeError):pass
        return self._manifest
    def _load(self,key,path):
        if key in self.cache:
            self.cache.move_to_end(key);return self.cache[key]
        pix=None
        try:
            if path.is_file() and path.stat().st_size<=2*1024*1024:
                reader=QImageReader(str(path));size=reader.size()
                cap=512 if isinstance(key,str) and key.startswith(("local-pixel:","local-portrait:")) else 2048
                if size.isValid() and max(size.width(),size.height())<=cap:
                    size.scale(QSize(26,26),Qt.AspectRatioMode.KeepAspectRatio)
                    reader.setScaledSize(size);img=reader.read()
                    if not img.isNull():pix=QPixmap.fromImage(img)
        except OSError:pass
        self.cache[key]=pix
        if len(self.cache)>self.LIMIT:self.cache.popitem(last=False)
        return pix
    def by_id(self,pid):
        self._records();file=self._ids.get(str(pid))
        if file:
            pix=self._load("pixel:"+str(pid),self.base/file)
            if pix is not None:return pix
        path=local_icon_path(pid)
        if path is not None:
            pix=self._load("local-pixel:"+str(pid),path)
            if pix is not None:return pix
        path=local_portrait_path(pid)
        return self._load("local-portrait:"+str(pid),path) if path is not None else None
    def _url(self,url):
        if not isinstance(url,str) or not url:return None
        path=resolve_url(url)
        if path is None:
            if url.startswith("/assets/icon/"):
                root=resource_root()/"raw_apbm/maps/poi/icons";name=url.removeprefix("/assets/icon/")
            elif url.startswith("/static/assets/collect_icons/"):
                root=resource_root()/"ap_map_overlay/static/assets/collect_icons";name=url.rsplit("/",1)[-1]
            elif url.startswith("/static/assets/kibo_pixels/"):
                root=self.base;name=url.rsplit("/",1)[-1]
            else:return None
            try:
                root=root.resolve();path=(root/name).resolve()
                if not path.is_relative_to(root) or path.suffix.lower()!=".png":return None
            except (OSError,ValueError):return None
        return self._load("url:"+url,path)
    def by_name(self,name):
        pid=self._records().get(name) or MISSING_IDS.get(name)
        pix=self.by_id(pid) if pid else None
        if pix is not None:return pix
        info=getattr(self.db,"_kibo_species",{}).get(name,{})
        url=info.get("icon_url","")
        if url=="/assets/icon/kibo.png":return None
        return self._url(url)
    def _compound(self,names):
        key=("compound",tuple(names))
        if key in self.cache:
            self.cache.move_to_end(key);return self.cache[key]
        images=[]
        for raw in names:
            if len(images)>=2:break
            pix=self.by_name(raw)
            if pix is not None:images.append(pix)
        if not images:return None
        # Two actual candidate sprites, never a fabricated hybrid or single
        # species claim. Original point text retains every candidate.
        result=QPixmap(32,26);result.fill(Qt.GlobalColor.transparent);p=QPainter(result)
        for index,pix in enumerate(images):
            scaled=pix.scaled(QSize(20,20),Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.FastTransformation)
            p.drawPixmap(0 if index==0 else 12,1 if index==0 else 6,scaled)
        remaining=len(names)-len(images)
        if remaining:
            p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor(21,43,48,235));p.drawRoundedRect(QRectF(17,0,15,12),3,3)
            p.setPen(QColor("#EAF2F4"));f=p.font();f.setPixelSize(8);f.setBold(True);p.setFont(f)
            p.drawText(QRectF(17,0,15,12),Qt.AlignmentFlag.AlignCenter,f"+{remaining}")
        p.end();self.cache[key]=result
        if len(self.cache)>self.LIMIT:self.cache.popitem(last=False)
        return result
    def point(self,p):
        if p is None:return None
        species=tuple(dict.fromkeys(getattr(p,"species",())))
        if len(species)==1:
            return self.by_name(species[0])
        if len(species)>1:
            return self._compound(species)
        if p.category in ("capturable_kibo","kibo_spawn","boss"):
            pix=self.by_name(p.name)
            if pix is not None:return pix
        if getattr(p,"group_id","")=="collect":
            info=getattr(self.db,"_collect_items",{}).get(p.name,{})
            pix=self._url(info.get("icon_url"))
            if pix is not None:return pix
        icon=getattr(p,"icon_rel","")
        return self._url("/assets/icon/"+icon) if icon else None
    def representative(self,g,allowed_ids):
        # Only an observed, verified member of this family may stand in.
        counts=Counter()
        records=self._records()
        for i in g.ids:
            p=self.db.poi_by_id.get(i)
            for raw in getattr(p,"species",()):
                identity=kibo_source_id(raw) or records.get(raw)
                if identity in allowed_ids:counts[raw]+=1
        for raw,_ in sorted(counts.items(),key=lambda row:(-row[1],row[0])):
            pix=self.by_name(raw)
            if pix is not None:return pix
        return None
    def _family_final(self,g):
        if g.key.startswith("family:"):
            f=FAMILIES.get(g.key.split(":",1)[1])
            return str(f["evo_ids"][-1]) if f else None
        if g.key.startswith("local-family:") and not g.key.endswith(":lower"):
            return g.key.split(":")[1]
        return None
    def group(self,g):
        if g.key.startswith(("family:","local-family:")):
            final=self._family_final(g)
            pix=self.by_id(final) if final else None
            if pix is not None:return pix
            ids=set(getattr(g,"species_ids",()))
            if not ids and g.key.startswith("family:"):
                f=FAMILIES.get(g.key.split(":",1)[1]);ids={str(i) for i in f["evo_ids"]} if f else set()
            return self.representative(g,ids)
        if g.key.startswith("shiny:"):
            pix=self.by_name(g.key.split(":",1)[1])
            if pix is not None:return pix
        points=[self.db.poi_by_id.get(pid) for pid in g.ids]
        points=[p for p in points if p is not None]
        if len(points)==1:return self.point(points[0])
        # Same non-Kibo target and exact shared icon, not an arbitrary species.
        if points and all(not p.species and p.category not in ("capturable_kibo","kibo_spawn","boss") for p in points):
            if len({(p.name,p.icon_rel) for p in points})==1:return self.point(points[0])
            groups={p.group_id for p in points}
            if len(groups)==1:
                from .database import GROUP_META
                icon=GROUP_META.get(next(iter(groups)),{}).get("icon")
                if icon:return self._url("/assets/icon/"+icon)
        return None
    def group_hint(self,g):
        if not g.key.startswith(("family:","local-family:")):return ""
        final=self._family_final(g)
        if final and self.by_id(final) is not None:return "계열 대표 아이콘 · 보스 출현 지점은 아님"
        return "일반 출현하는 계열 개체 대표 아이콘 · 최종형 아님"
    def fallback(self):
        return self._load("generic",resource_root()/"raw_apbm"/"maps"/"poi"/"icons"/"kibo.png")

class EasyMap(QWidget):
    def __init__(self,parent,clicked,portrait=None):
        super().__init__(parent)
        self.setMinimumSize(180,100)
        self.clicked=clicked;self.portrait=portrait;self._icons=False;self._view=None;self._drag=None
        self._region=None;self._image=None;self._extent=8192
        self._candidate=[];self._selected=[];self._excluded=set();self._order=[];self._zoom=False;self._warp_route=None
        self._hits=[];self._icon_hits=[];self._icon_geometry=None
    def region(self,aid):
        if aid==self._region:return
        self._region=aid;self._image=None;self._view=None
        self._extent=rc.EXTENTS.get(aid,8192)
        if aid in REGIONS:
            self._image=load_display_atlas(aid,1400)
        self.update()
    def set_points(self,candidate,selected,excluded,order,zoom,warp_route=None):
        self._candidate=list(candidate);self._selected=list(selected);self._excluded=set(excluded);self._icon_hits=[];self._icon_geometry=None
        self._order=list(order)
        if zoom!=self._zoom:self._view=None
        self._zoom=zoom;self._warp_route=warp_route;self.update()
    def _geometry(self):
        span=float(self._extent)
        pts=self._order or self._selected or self._candidate
        x0=y0=0.;w=span
        ratio=max(1.,(self.width()-16)/max(1,min(self.width()-16,self.height()-16)))
        if self._zoom and pts:
            xs=[p.native_px for p in pts];ys=[p.native_py for p in pts]
            if self._warp_route:
                for st in self._warp_route["strokes"]:
                    for x,y in st["points"]:xs.append(x);ys.append(y)
            cx=(min(xs)+max(xs))/2;cy=(min(ys)+max(ys))/2
            w=min(span,max(span*.12,max((max(xs)-min(xs))/ratio,max(ys)-min(ys))*1.25))
            x0=cx-min(span,w*ratio)/2;y0=cy-w/2
        if self._view is not None:x0,y0,w=self._view
        x0,y0,w=self._clamped(x0,y0,w)
        rect=self._rect_for(w)
        return rect,x0,y0,w
    def _rect_for(self,w):
        h=max(1,min(self.width()-16,self.height()-16))
        width=max(1,min(self.width()-16,h*self._extent/w))
        return QRectF((self.width()-width)/2,(self.height()-h)/2,width,h)
    def fit(self):
        self._view=None;self.update()
    def set_icons(self,on):
        if self._icons!=bool(on):self._icons=bool(on);self.update()
    def _clamped(self,x,y,w):
        w=max(self._extent/12,min(float(self._extent),w))
        rect=self._rect_for(w);sx=w*rect.width()/rect.height()
        return max(0,min(self._extent-sx,x)),max(0,min(self._extent-w,y)),w
    def zoom_by(self,factor,anchor=None):
        rect,x,y,w=self._geometry()
        q=rect.center() if anchor is None else anchor
        native_x=x+(q.x()-rect.left())*w/rect.height();native_y=y+(q.y()-rect.top())*w/rect.height()
        nw=max(self._extent/12,min(float(self._extent),w*factor));new=self._rect_for(nw)
        self._view=self._clamped(native_x-(q.x()-new.left())*nw/new.height(),native_y-(q.y()-new.top())*nw/new.height(),nw);self.update()
    def wheelEvent(self,event):
        if self._geometry()[0].contains(event.position()) and event.angleDelta().y():
            self.zoom_by(.8 if event.angleDelta().y()>0 else 1.25,event.position());event.accept()
    def paintEvent(self,event):
        painter=QPainter(self);painter.fillRect(self.rect(),QColor("#102027"));painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect,x0,y0,w=self._geometry();self._hits=[];self._icon_hits=[];self._icon_geometry=(rect,x0,y0,w)
        if self._image is None:
            painter.setPen(QColor("#D8E6ED"));painter.drawText(self.rect(),Qt.AlignmentFlag.AlignCenter,"지도 자료를 불러오지 못했습니다.");return
        src=QRectF(x0/self._extent*self._image.width(),y0/self._extent*self._image.height(),w*rect.width()/rect.height()/self._extent*self._image.width(),w/self._extent*self._image.height())
        painter.drawImage(rect,self._image,src)
        painter.setClipRect(rect)
        def pos(p):return QPointF(rect.left()+(p.native_px-x0)/w*rect.height(),rect.top()+(p.native_py-y0)/w*rect.height())
        if self._warp_route:
            def xy(pt):return QPointF(rect.left()+(pt[0]-x0)/w*rect.height(),rect.top()+(pt[1]-y0)/w*rect.height())
            strokes=self._warp_route["strokes"]
            for st in strokes:
                path=QPainterPath(xy(st["points"][0]))
                for pt in st["points"][1:]:path.lineTo(xy(pt))
                painter.setPen(QPen(QColor("#142329"),5));painter.drawPath(path)
                painter.setPen(QPen(QColor("#F1C66D"),2.6));painter.drawPath(path)
            for i,st in enumerate(strokes[1:],1):
                pen=QPen(QColor("#C9A3FF"),2.8,Qt.PenStyle.DashLine);painter.setPen(pen);painter.drawLine(xy(strokes[i-1]["points"][-1]),xy(st["points"][0]))
                painter.setPen(QPen(QColor("#302047"),1.5));painter.setBrush(QColor("#C9A3FF"));painter.drawEllipse(xy(st["points"][0]),7,7)
        elif len(self._order)>=2:
            path=QPainterPath(pos(self._order[0]))
            for p in self._order[1:]:path.lineTo(pos(p))
            painter.setPen(QPen(QColor("#142329"),5));painter.drawPath(path)
            painter.setPen(QPen(QColor("#F1C66D"),2.6));painter.drawPath(path)
        selected={p.id:p for p in self._selected};order={p.id:i+1 for i,p in enumerate(self._order)}
        pts={p.id:p for p in self._candidate};pts.update(selected)
        badges=[];icon_boxes=[]
        # Selected points receive icon budget first; dense overlap falls back to dots.
        for p in sorted(pts.values(),key=lambda p:(p.id not in selected,p.id)):
            q=pos(p)
            if not rect.contains(q):continue
            chosen=p.id in selected;excluded=p.id in self._excluded
            color="#A5BAC8" if not chosen else "#7CD4BD"
            if excluded:color="#687881"
            number=order.get(p.id)
            if number==1:color="#B3E4A9"
            elif number==len(order) and number is not None:color="#F0A3A1"
            radius=5 if chosen else 3
            painter.setPen(QPen(QColor("#18262C"),1.5));painter.setBrush(QColor(color));painter.drawEllipse(q,radius,radius)
            if self._icons and self.portrait is not None and not excluded and len(icon_boxes)<120:
                box=QRectF(q.x()-11,q.y()-21,22,22)
                if rect.contains(box) and not any(box.intersects(b) for b in icon_boxes):
                    pix=self.portrait(p)
                    if pix is not None:
                        painter.drawPixmap(box,pix,QRectF(pix.rect()));icon_boxes.append(box);self._icon_hits.append((box,p.id))
            if number is not None and (len(order)<=30 or number in (1,len(order)) or number%10==0):
                badges.append((number,q,color))
            if excluded:
                painter.setPen(QPen(QColor("#E7EDF0"),1.5));painter.drawLine(QPointF(q.x()-4,q.y()-4),QPointF(q.x()+4,q.y()+4))
            self._hits.append((q,p.id))
        # Number badges get deterministic nearby free space rather than hiding
        # the exact pins under overlapping numbers. The ordered list always
        # retains every exact point if a dense cluster has no badge space.
        placed=[]
        for n,q,color in sorted(badges,key=lambda b:(0 if b[0] in (1,len(order)) else 1,b[0])):
            for dx,dy in ((7,-8),(-29,-8),(-11,-23),(-11,7),(10,-23),(-32,7),(22,9),(-43,-23)):
                box=QRectF(q.x()+dx,q.y()+dy,22,15)
                if not rect.contains(box) or any(box.adjusted(-2,-2,2,2).intersects(x) for x in placed+icon_boxes):continue
                painter.setPen(QPen(QColor("#233333"),1));painter.drawLine(q,box.center())
                painter.setBrush(QColor(color));painter.drawRoundedRect(box,3,3)
                painter.setPen(QColor("#15252A"));painter.drawText(box,Qt.AlignmentFlag.AlignCenter,str(n))
                placed.append(box);break
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton and self._geometry()[0].contains(event.position()):
            rect,x,y,w=self._geometry();self._drag=(event.position(),x,y,w,rect.height())
    def mouseMoveEvent(self,event):
        if self._drag is None:return
        q,x,y,w,screen=self._drag;delta=event.position()-q
        if math.hypot(delta.x(),delta.y())>=4:
            self._view=self._clamped(x-delta.x()*w/screen,y-delta.y()*w/screen,w);self.update()
    def mouseReleaseEvent(self,event):
        if self._drag is None:return
        q,x,y,w,screen=self._drag;self._drag=None
        if math.hypot(event.position().x()-q.x(),event.position().y()-q.y())>=4:return
        rect,x,y,w=self._geometry()
        if not rect.contains(event.position()):return
        if self._icons and self._icon_geometry==(rect,x,y,w):
            for box,pid in self._icon_hits:
                if box.contains(event.position()):self.clicked(pid);return
        pts={p.id:p for p in self._candidate};pts.update({p.id:p for p in self._selected})
        hits=[]
        for p in pts.values():
            pos=QPointF(rect.left()+(p.native_px-x)/w*rect.height(),rect.top()+(p.native_py-y)/w*rect.height())
            if rect.contains(pos):hits.append(((event.position().x()-pos.x())**2+(event.position().y()-pos.y())**2,p.id))
        if hits:
            dist,pid=min(hits)
            if dist<=100:self.clicked(pid)

class EasyRouteDialog(QDialog):
    def __init__(self,parent,db,current_root,current_index,*,gps=None,on_imported=None,on_saved=None,on_open_catalog=None):
        super().__init__(parent);self.db=db;self.current_root=current_root;self.current_index=current_index
        self.gps=gps;self.on_imported=on_imported;self.saved_index=None
        self._on_saved=on_saved;self._on_open_catalog=on_open_catalog
        self._opening_profile_revision=getattr(db,"profile_revision",None)
        self._profile_stale=False
        self._saved_draft_signature=None
        self._recent_draft_signature=None
        self._recent_saved_raw=None
        from .public_route_catalog_dialog import _catalog_preference,_saved_index
        self._opening_catalog_preference=_saved_index(_catalog_preference())
        self._thumbnails=_KiboThumbnails(db)
        self._groups={};self._selected={};self._excluded=set();self._rec=None;self._previous_rec=None;self._warp_plan=None;self._confirmed_warps=();self._public=[];self._last_region=None;self._workshop_aliases=None;self._family_index=();self._family_path=""
        apply_ai_theme(self);self.setWindowTitle("새 루트 만들기")
        self.setMinimumSize(560,420);self.resize(1080,750);install_window_recovery(self)
        outer=QVBoxLayout(self);outer.setContentsMargins(12,10,12,10);outer.setSpacing(7)
        from .ui_text_scale import make_text_selector
        heading_row=QHBoxLayout();h=QLabel("새 루트 만들기");h.setObjectName("aiHeading");heading_row.addWidget(h,1)
        heading_row.addWidget(QLabel("글자 크기"));self.text_scale_select=make_text_selector(self);heading_row.addWidget(self.text_scale_select);outer.addLayout(heading_row)
        self.recent_draft_button=QPushButton("최근 추천 이어서")
        self.recent_draft_button.setToolTip("현재 선택 대신 최근 추천 초안을 복원합니다. 안내는 시작하지 않습니다.")
        self.recent_draft_button.clicked.connect(self._restore_recent_draft)
        self.recent_draft_button.hide()
        # Three visible destinations at narrow widths, the same two-pane
        # splitter at wide widths. Widgets are constructed once and never
        # reparented/recreated on resize; route/search and list grips survive.
        nav=QHBoxLayout();nav.setSpacing(5)
        self._pane_buttons=QButtonGroup(self);self._pane_buttons.setExclusive(True)
        self._pane_by_key={}
        for i,(key,title) in enumerate((("search","목표 찾기"),("options","선택·설정"),("map","지도 확인"))):
            button=QPushButton(title);button.setCheckable(True)
            button.setStyleSheet("QPushButton:checked {background:#2D7569;border-color:#8AC7BA;color:#FFFFFF;}")
            self._pane_buttons.addButton(button,i);self._pane_by_key[key]=button;nav.addWidget(button,1)
        self._pane_by_key["search"].setChecked(True)
        nav.addWidget(self.recent_draft_button)
        outer.addLayout(nav)
        self._narrow_layout=None;self._left_page="search";self._narrow_page="search";self._wide_sizes=[390,660]
        self.split=QSplitter(Qt.Orientation.Horizontal);self.split.setChildrenCollapsible(False);outer.addWidget(self.split,1)

        def scroll_page():
            scroll=QScrollArea();scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.Shape.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
            content=QWidget();content.setObjectName("aiContent")
            layout=QVBoxLayout(content);layout.setSpacing(5);layout.setContentsMargins(5,3,5,3)
            scroll.setWidget(content)
            return scroll,layout

        self._left_workspace=QWidget()
        workspace=QVBoxLayout(self._left_workspace);workspace.setContentsMargins(0,0,0,0)
        self._left_stack=QStackedWidget();workspace.addWidget(self._left_stack,1)
        search_page=QWidget();left_outer=QVBoxLayout(search_page)
        left_outer.setContentsMargins(0,0,0,0);left_outer.setSpacing(5)
        self._left_stack.addWidget(search_page)
        self._left,lay=scroll_page()
        left_outer.addWidget(self._left,1)
        self._options_scroll,options=scroll_page();self._left_stack.addWidget(self._options_scroll)
        self.split.addWidget(self._left_workspace)
        def label(t):
            q=QLabel(t);q.setObjectName("aiStepTitle");lay.addWidget(q)
        label("찾을 대상")
        row=QHBoxLayout()
        self.region=QComboBox();self.goal=QComboBox()
        self.region.setAccessibleName("지역");self.goal.setAccessibleName("목표 종류")
        for aid,title in REGIONS.items():
            if aid in db.pois_by_area:self.region.addItem(title,aid)
        goal_labels={"shiny":"반짝런 · 키보","regional":"리셋런 · 지역 순회",
                     "daily_chest":"일일 상자런","egg":"알런","collect":"서리·채집런",
                     "boss":"보스런","chest":"일회성 상자","manual":"직접 선택"}
        for key,(title,_) in GOALS.items():self.goal.addItem(goal_labels.get(key,title),key)
        row.addWidget(self.region,1);row.addWidget(self.goal,1);lay.addLayout(row)
        self.query=QLineEdit();self.query.setAccessibleName("목표 검색");self.query.setPlaceholderText("예: 나이트폴, 팬플, 토마토");lay.addWidget(self.query)
        self.kibo_preset_button=QPushButton("용도별 추천 키보")
        self.kibo_preset_button.setToolTip("캐릭터 또는 하우징 작업별 추천 키보를 목표에 추가")
        self.kibo_preset_button.clicked.connect(self._choose_kibo_preset)

        self.bulk_target_button=QPushButton("지역 전체 후보 선택")
        self.bulk_target_button.clicked.connect(self._choose_whole_category)
        self.bulk_target_button.setToolTip("현재 지역의 모든 키보 또는 채집물 후보를 빠짐없이 구역으로 나눠 선택합니다. 한 경로 최대 200곳.")

        family_row=QHBoxLayout()
        self.family_load_button=QPushButton("추가 키보 계열 불러오기…")
        self.family_load_button.setToolTip("로컬 검증 계열 목록만 불러옵니다. 인터넷에 연결하지 않습니다.")
        self.family_status=QLabel("기본 2개 계열 · 일반 종 검색")
        self.family_status.setObjectName("aiMuted");self.family_status.setWordWrap(True)
        self.family_clear_button=QPushButton("해제")
        self.family_clear_button.setToolTip("추가 계열 목록만 해제합니다. 기존 목표 및 저장된 경로는 유지됩니다.")
        self.family_clear_button.hide()
        self.family_panel=QWidget();family_layout=QVBoxLayout(self.family_panel)
        family_layout.setContentsMargins(0,0,0,0);family_layout.setSpacing(4)
        family_row.addWidget(self.family_load_button);family_row.addWidget(self.family_clear_button)
        family_layout.addLayout(family_row);family_layout.addWidget(self.family_status)
        self.family_toggle=QPushButton("추가 키보 목록 설정")
        self.family_toggle.setCheckable(True);self.family_toggle.setToolTip("선택 사항: 검증된 추가 계열 목록")
        self.family_toggle.toggled.connect(self.family_panel.setVisible)
        self.family_panel.hide()
        # Direct grips touch each list's own top/bottom edge. The existing
        # sidebar scroll absorbs extra height, without shrinking another list.
        from .route_list_resize import ResizableListField, load_heights
        heights=load_heights()
        self.list_fields={}
        result_panel=QWidget();res=QVBoxLayout(result_panel);res.setContentsMargins(0,0,0,0);res.setSpacing(4)
        self.matches=QListWidget();self.matches.setAccessibleName("검색 결과");self.matches.setIconSize(QSize(26,26))
        self.list_fields["results"]=ResizableListField(self.matches,"results","검색 결과",heights=heights);res.addWidget(self.list_fields["results"])
        self.match_note=QLabel();self.match_note.setWordWrap(True);self.match_note.setObjectName("aiMuted");res.addWidget(self.match_note)
        self.group_detail=QLabel();self.group_detail.setObjectName("aiMuted");self.group_detail.setWordWrap(True);res.addWidget(self.group_detail)
        self.add_button=QPushButton("목표 추가");self.add_button.setObjectName("aiPrimary")
        self.add_button.setToolTip("현재 선택한 검색 결과를 경로 목표에 추가합니다.")
        self.public_button=QPushButton("다른 유저의 공유 경로 보기")
        self.selection_summary=QLabel("선택한 목표 없음");self.selection_summary.setObjectName("aiCount")
        self.selection_summary.setWordWrap(True)
        left_outer.addWidget(self.selection_summary)
        self._target_actions=QBoxLayout(QBoxLayout.Direction.TopToBottom);self._target_actions.setSpacing(5)
        self._target_actions.addWidget(self.add_button,1);self._target_actions.addWidget(self.public_button,1)
        left_outer.addLayout(self._target_actions)
        lay.addWidget(result_panel)
        # Optional bulk/preset/family choices follow results, rather than
        # pushing the first useful match off the initial compact viewport.
        extras=QHBoxLayout();extras.addWidget(self.kibo_preset_button);extras.addWidget(self.bulk_target_button);lay.addLayout(extras)
        lay.addWidget(self.family_toggle);lay.addWidget(self.family_panel)
        lay.addStretch(1)
        target_panel=QWidget();tar=QVBoxLayout(target_panel);tar.setContentsMargins(0,0,0,0);tar.setSpacing(4)
        heading=QLabel("선택한 목표");heading.setObjectName("aiStepTitle");tar.addWidget(heading)
        self.targets=QListWidget();self.targets.setAccessibleName("선택한 목표");self.targets.setIconSize(QSize(26,26))
        self.list_fields["targets"]=ResizableListField(self.targets,"targets","선택 목표",heights=heights);tar.addWidget(self.list_fields["targets"])
        row=QHBoxLayout();self.remove_button=QPushButton("목표 제거");self.clear_button=QPushButton("모두 비우기")
        row.addWidget(self.remove_button);row.addWidget(self.clear_button);tar.addLayout(row)
        options.addWidget(target_panel)
        point_panel=QWidget();pts=QVBoxLayout(point_panel);pts.setContentsMargins(0,0,0,0);pts.setSpacing(4)
        self.count=QLabel();self.count.setObjectName("aiCount");self.count.setWordWrap(True);pts.addWidget(self.count)
        self.points_list=QListWidget();self.points_list.setAccessibleName("선택 지점");self.points_list.setIconSize(QSize(26,26))
        self.list_fields["points"]=ResizableListField(self.points_list,"points","선택 지점",heights=heights);pts.addWidget(self.list_fields["points"])
        row=QHBoxLayout();self.toggle_point=QPushButton("지점 제외 / 복원");self.start=QComboBox()
        self.start.setAccessibleName("시작 지점");self.start.setToolTip("실제 플레이어 위치가 아닌 선택한 지도 지점에서 시작")
        row.addWidget(self.toggle_point);pts.addLayout(row)
        options.addWidget(point_panel)
        method=QLabel("추천 방식");method.setObjectName("aiStepTitle");options.addWidget(method)
        self.flight=QCheckBox("지형 높낮이 참고 (최대 30곳)")
        from .flight_route_support import remembered_terrain
        self._terrain_folder=remembered_terrain()
        frow=QHBoxLayout();frow.addWidget(self.flight,1)
        self.terrain_button=QPushButton("높이 지도 설정…");self.terrain_button.setEnabled(False);self.terrain_button.clicked.connect(self.choose_terrain)
        if self._terrain_folder:self.terrain_button.setToolTip(self._terrain_folder)
        frow.addWidget(self.terrain_button)
        self.warp=QCheckBox("순간이동 고려");self.warp.setChecked(True)
        self.warp_controls=QWidget();wrow=QHBoxLayout(self.warp_controls);wrow.setContentsMargins(0,0,0,0)
        self.warp_select=QPushButton("해금된 이동점 선택…");wrow.addWidget(self.warp_select,1)
        self.warp_penalty=QSpinBox();self.warp_penalty.setRange(1,10000);self.warp_penalty.setValue(150);self.warp_penalty.setSuffix(" m");wrow.addWidget(self.warp_penalty)
        self.warp_note=QLabel();self.warp_note.setObjectName("aiMuted");self.warp_note.setWordWrap(True)
        self.warp_select.clicked.connect(self.choose_warps);self.warp.toggled.connect(self._invalidate);self.warp_penalty.valueChanged.connect(self._invalidate)
        self.warp_penalty.setToolTip("순간이동 1회 비용의 직선거리 환산 가정치입니다. 실제 소요시간이 아닙니다.")
        self.title=QLineEdit("추천 파밍 경로");self.title.setMaxLength(120);self.title.setAccessibleName("경로 이름")
        right,maplay=scroll_page()
        maphead=QHBoxLayout();self._map_heading=QLabel("선택한 지점 지도");self._map_heading.setObjectName("aiStepTitle");maphead.addWidget(self._map_heading,1)
        self.show_candidates=QCheckBox("후보 표시");self.show_candidates.setChecked(True);maphead.addWidget(self.show_candidates)
        maplay.addLayout(maphead)
        toolbar=QHBoxLayout()
        self.zoom=QCheckBox("경로 맞춤");self.zoom.setChecked(True);self.zoom.hide()
        self.map_plus=QPushButton("+");self.map_minus=QPushButton("-")
        self.map_plus.setToolTip("지도 확대");self.map_minus.setToolTip("지도 축소")
        self.map_plus.setAccessibleName("지도 확대");self.map_minus.setAccessibleName("지도 축소")
        for b in (self.map_plus,self.map_minus):b.setMaximumWidth(44)
        self.map_fit=QPushButton("경로 맞춤");self.map_full=QPushButton("전체 지도")
        toolbar.addWidget(self.map_fit,1);toolbar.addWidget(self.map_full,1)
        self._map_tools=QBoxLayout(QBoxLayout.Direction.TopToBottom);self._map_tools.setSpacing(5)
        self._map_tools.addLayout(toolbar)
        # Explicit two-way control rather than a hidden dropdown. Separate
        # compact row avoids horizontal toolbar compression on a narrow map.
        from .route_list_resize import load_point_style, save_point_style
        style_row=QHBoxLayout();style_row.setSpacing(4)
        self.point_style=QButtonGroup(self);self.point_style.setExclusive(True)
        self.point_dots=QPushButton("● 점");self.point_icons=QPushButton("아이콘")
        for i,b in enumerate((self.point_dots,self.point_icons)):
            b.setCheckable(True);self.point_style.addButton(b,i)
            b.setStyleSheet("QPushButton:checked {background:#2D7569;border-color:#8AC7BA;color:#FFFFFF;}")
            style_row.addWidget(b)
        self.point_dots.setAccessibleName("지도 지점을 점으로 표시")
        self.point_icons.setAccessibleName("지도 지점을 아이콘으로 표시")
        self.point_icons.setToolTip("실제 아이콘 자료가 없는 지점과 겹치는 지점은 점으로 표시합니다.")
        self.point_style.button(1 if load_point_style()=="icons" else 0).setChecked(True)
        for b in (self.map_minus,self.map_plus):style_row.addWidget(b)
        self._map_tools.addLayout(style_row);maplay.addLayout(self._map_tools)
        self.map=EasyMap(self,self._pin_clicked,self._thumbnails.point);self.map.setMinimumHeight(220);maplay.addWidget(self.map,1)
        self.map_plus.clicked.connect(lambda:self.map.zoom_by(.8));self.map_minus.clicked.connect(lambda:self.map.zoom_by(1.25))
        self.map_fit.clicked.connect(lambda:(self.zoom.setChecked(True),self.map.fit()))
        self.map_full.clicked.connect(lambda:(self.zoom.setChecked(False),self.map.fit()))
        self.map.set_icons(self.point_style.checkedId()==1)
        def change_point_style(i):
            self.map.set_icons(i==1)
            save_point_style("icons" if i==1 else "dots")
        self.point_style.idClicked.connect(change_point_style)
        self.map_legend=QLabel("지도: 끌어서 이동 · 휠 확대/축소 · 지점 선택")
        self.map_legend.setWordWrap(True);self.map_legend.setObjectName("aiMuted")
        maplay.addWidget(self.map_legend)
        self.map.setToolTip(self.map_legend.text())
        self.status=QLabel("먼저 목표를 추가해 주세요.");self.status.setObjectName("aiStatus");self.status.setWordWrap(True);self.status.setTextFormat(Qt.TextFormat.PlainText);maplay.addWidget(self.status)
        self.revert_button=QPushButton("이전 순서 복원");self.revert_button.setToolTip("저장 전에 적용한 AI/MCP 제안 순서를 되돌립니다.");self.revert_button.clicked.connect(self.revert_order);self.revert_button.hide();maplay.addWidget(self.revert_button,0,Qt.AlignmentFlag.AlignRight)
        self.eta_choice=QComboBox();self.eta_choice.setAccessibleName("예상 탐색 시간")
        for name,mode in (("빠른 탐색","fast"),("여유 있게 탐색","slow"),("직접 정하기","custom"),("예상 시간 숨기기","off")):
            self.eta_choice.addItem(name,mode)
        self.eta_choice.setCurrentIndex(self.eta_choice.findData("fast"))
        self.eta_choice.setToolTip("실제 측정값이 아닌 탐색 예시입니다. 전투·포획 시간이 길면 직접 정해 주세요.")
        self.eta_label=QLabel();self.eta_label.setObjectName("aiStatus");self.eta_label.setWordWrap(True)
        self.eta_label.setTextFormat(Qt.TextFormat.PlainText)
        maplay.addWidget(self.eta_label);maplay.addWidget(self.eta_choice)
        self._right=right;self.split.addWidget(right);self.split.setStretchFactor(0,0);self.split.setStretchFactor(1,1);self.split.setSizes([390,660])
        self.advanced_panel=QWidget();advanced_box=QVBoxLayout(self.advanced_panel);advanced_box.setContentsMargins(0,0,0,0)
        advanced=QVBoxLayout();advanced_box.addLayout(advanced)
        options.addLayout(frow)
        self.eta_custom=QWidget();custom=QVBoxLayout(self.eta_custom);custom.setContentsMargins(0,0,0,0)
        self.eta_km=QSpinBox();self.eta_km.setRange(15,3600);self.eta_km.setValue(150);self.eta_km.setSuffix("초")
        self.eta_stop=QSpinBox();self.eta_stop.setRange(0,600);self.eta_stop.setValue(4);self.eta_stop.setSuffix("초")
        self.eta_warp=QSpinBox();self.eta_warp.setRange(0,600);self.eta_warp.setValue(13);self.eta_warp.setSuffix("초")
        for title,w in (("1km 이동",self.eta_km),("목표마다",self.eta_stop),("순간이동마다",self.eta_warp)):
            r=QHBoxLayout();r.addWidget(QLabel(title),1);r.addWidget(w);custom.addLayout(r)
        advanced_box.addWidget(self.eta_custom);self.eta_custom.hide()
        self.eta_detail=QLabel();self.eta_detail.setObjectName("aiMuted");self.eta_detail.setWordWrap(True)
        self.eta_detail.setTextFormat(Qt.TextFormat.PlainText);advanced_box.addWidget(self.eta_detail);self.eta_detail.hide()
        advanced_tip=QLabel("다른 AI에게 현재 경로를 검토받을 수 있습니다. 적용하면 이 지도만 바뀝니다.")
        advanced_tip.setObjectName("aiMuted");advanced_tip.setWordWrap(True);advanced.addWidget(advanced_tip,1)
        self.ai_button=QPushButton("다른 AI에 도움 요청…");advanced.addWidget(self.ai_button)
        self.advanced_panel.hide()
        start_label=QLabel("시작 지점");start_label.setObjectName("aiMuted");start_label.setBuddy(self.start)
        options.addWidget(start_label);options.addWidget(self.start)
        options.addWidget(self.warp);options.addWidget(self.warp_note);options.addWidget(self.warp_controls)
        title_label=QLabel("경로 이름");title_label.setObjectName("aiMuted");title_label.setBuddy(self.title)
        options.addWidget(title_label);options.addWidget(self.title)
        self._feedback=QLabel();self._feedback.setObjectName("aiStatus");self._feedback.setWordWrap(True)
        self._feedback.setTextFormat(Qt.TextFormat.PlainText)
        self._feedback.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._feedback_scroll=QScrollArea();self._feedback_scroll.setWidgetResizable(True)
        self._feedback_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._feedback_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._feedback_scroll.setMaximumHeight(88);self._feedback_scroll.setMinimumHeight(0)
        self._feedback_scroll.setWidget(self._feedback);self._feedback_scroll.hide()
        outer.addWidget(self._feedback_scroll)
        bottom=QHBoxLayout()
        self.recommend_button=QPushButton("경로 만들기");self.recommend_button.setObjectName("aiPrimary")
        self.advanced_toggle=QCheckBox("고급 옵션")
        self.advanced_toggle.setToolTip("선택 사항: 다른 AI 또는 MCP 도움 요청")
        self.advanced_toggle.toggled.connect(self.advanced_panel.setVisible)
        options.addWidget(self.advanced_toggle);options.addWidget(self.advanced_panel);options.addStretch(1)
        self.eta_choice.currentIndexChanged.connect(self._eta_selection_changed)
        for w in (self.eta_km,self.eta_stop,self.eta_warp):w.valueChanged.connect(self._update_eta)
        self.save_button=QPushButton("내 경로 저장")
        self.save_button.setToolTip("저장한 경로 보기에 추가합니다. 이어서 안내 목록에는 아직 추가되지 않습니다.")
        self.start_button=QPushButton("안내 시작");self.start_button.setObjectName("aiPrimary")
        self.start_button.setToolTip("저장하지 않고도 현재 지도 경로로 안내 시작")
        close=self.close_button=QPushButton("돌아가기")
        for b in (self.recommend_button,self.start_button,self.save_button,close):bottom.addWidget(b,1)
        outer.addLayout(bottom)
        self._pane_buttons.idClicked.connect(lambda i:self._select_pane(("search","options","map")[i],explicit=True))
        self.region.currentIndexChanged.connect(self._region_changed);self.goal.currentIndexChanged.connect(self._search)
        self.query.textChanged.connect(self._search);self.matches.currentItemChanged.connect(self._candidate_changed)
        self.add_button.clicked.connect(self._add);self.matches.itemDoubleClicked.connect(lambda *_:self._add())
        self.family_load_button.clicked.connect(self.choose_family_index)
        self.family_clear_button.clicked.connect(self.clear_family_index)
        self.remove_button.clicked.connect(self._remove);self.clear_button.clicked.connect(self._clear)
        self.toggle_point.clicked.connect(self._toggle_selected_point);self.points_list.itemDoubleClicked.connect(lambda *_:self._toggle_selected_point())
        self.start.currentIndexChanged.connect(self._invalidate);self.flight.toggled.connect(self._invalidate)
        self.zoom.toggled.connect(self._draw);self.show_candidates.toggled.connect(self._draw);self.recommend_button.clicked.connect(self.make_recommendation)
        self.ai_button.clicked.connect(self.open_ai);self.public_button.clicked.connect(self.open_public)
        self.save_button.clicked.connect(self.save);self.start_button.clicked.connect(self.start_route);close.clicked.connect(self.reject)
        self.title.textChanged.connect(lambda:self.save_button.setEnabled(self._rec is not None))
        self._region_changed()
        # Only when the route dialog is explicitly opened; no app-start parse.
        from .local_family_index import remembered_index
        remembered=remembered_index()
        if remembered:self._load_family_index(remembered,remember=False)
        self._check_recent_draft()
        self._sync_planner_layout()
        # Qt's construction order is not the visual order after splitting the
        # planner into pages. Explicit Tab order, with hidden pages skipped.
        order=[self.text_scale_select,*self._pane_by_key.values(),self.recent_draft_button,
               self.region,self.goal,self.query,self.list_fields["results"].top_grip,
               self.matches,self.list_fields["results"].bottom_grip,self.add_button,self.public_button,
               self.kibo_preset_button,self.bulk_target_button,self.family_toggle,self.family_load_button,self.family_clear_button,
               self.list_fields["targets"].top_grip,self.targets,self.list_fields["targets"].bottom_grip,
               self.remove_button,self.clear_button,self.list_fields["points"].top_grip,self.points_list,
               self.list_fields["points"].bottom_grip,self.toggle_point,self.flight,self.terrain_button,
               self.start,self.warp,self.warp_select,self.warp_penalty,self.title,self.advanced_toggle,
               self.ai_button,self.eta_km,self.eta_stop,self.eta_warp,self.show_candidates,self.map_fit,
               self.map_full,self.point_dots,self.point_icons,self.map_minus,self.map_plus,self.revert_button,
               self.eta_choice,self._feedback_scroll,self.recommend_button,self.start_button,self.save_button,close]
        for before,after in zip(order,order[1:]):QWidget.setTabOrder(before,after)
        for btn in self.findChildren(QPushButton):
            btn.setAutoDefault(False);btn.setDefault(False)
        self.query.setFocus(Qt.FocusReason.OtherFocusReason)
    def choose_family_index(self):
        path,_=QFileDialog.getOpenFileName(self,"검증된 로컬 계열 목록 선택",self._family_path,"계열 목록 JSON (*.json)")
        if path:self._load_family_index(path,remember=True)
    def clear_family_index(self):
        from .local_family_index import remember_index
        self._family_index=();self._family_path=""
        remember_index("")
        self.family_clear_button.hide()
        self.family_status.setText("기본 2개 계열 · 일반 종 검색")
        self.family_status.setToolTip("")
        self._search()
    def _load_family_index(self,path,*,remember):
        from .local_family_index import load_family_index,remember_index
        try:families=load_family_index(path,self.db.poi_by_id)
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:
            self.family_status.setText(f"새 목록 실패 · 기존 검증 계열 {len(self._family_index)}개 유지" if self._family_index else "계열 목록 불러오기 실패 · 기본 종 검색 사용 가능")
            self.family_status.setToolTip(str(err))
            if remember:self._set_status(str(err))
            return False
        self._family_index=families
        self.family_clear_button.show()
        self._family_path=str(path)
        self.family_status.setText(f"검증 계열 {len(families)}개 · 알 전용/모호한 계열 제외")
        self.family_status.setToolTip("일반 출현 후보만 표시합니다. 개별 계열의 알 전용 여부나 현재 출현 여부를 추정하지 않습니다.")
        if remember:remember_index(path)
        self._search()
        return True
    def _select_pane(self,key,*,explicit=False):
        if key!="map":
            self._left_page=key
            self._left_stack.setCurrentIndex(0 if key=="search" else 1)
        if self._narrow_layout:self._narrow_page=key
        self._left_workspace.setVisible(not self._narrow_layout or key!="map")
        self._right.setVisible(not self._narrow_layout or key=="map")
        self._pane_by_key[key if self._narrow_layout else self._left_page].setChecked(True)
        # Tab navigation stays on the pane button when used from the keyboard.
        # Resizing does not steal focus from any input that stays visible.
        if explicit:self._pane_by_key[key].setFocus(Qt.FocusReason.OtherFocusReason)

    def _sync_planner_layout(self):
        if not hasattr(self,"_pane_by_key") or not hasattr(self,"_right"):return
        narrow=self.width()<900
        if narrow==self._narrow_layout:return
        focus=QApplication.focusWidget()
        if narrow and self._narrow_layout is False:self._wide_sizes=self.split.sizes()
        key=self._left_page
        if narrow:
            if focus is not None and self._right.isAncestorOf(focus):key="map"
            elif focus is None or not self._left_workspace.isAncestorOf(focus):key=self._narrow_page
        self._narrow_layout=narrow
        self._pane_by_key["map"].setVisible(narrow)
        self._target_actions.setDirection(QBoxLayout.Direction.LeftToRight if narrow else QBoxLayout.Direction.TopToBottom)
        self._map_tools.setDirection(QBoxLayout.Direction.LeftToRight if narrow else QBoxLayout.Direction.TopToBottom)
        self._select_pane(key)
        if not narrow:self.split.setSizes(self._wide_sizes)

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._sync_planner_layout()
    def _all(self):
        return self.db.pois_by_area.get(self.region.currentData(),[])
    def _region_changed(self,*_):
        aid=self.region.currentData()
        if self._last_region is not None and aid!=self._last_region and self._selected:
            answer=QMessageBox.question(self,"지역 변경","다른 지역으로 바꾸면 현재 선택한 지점이 지워집니다. 지역별로 별도 경로를 만들어 주세요.",
                          QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
            if answer!=QMessageBox.StandardButton.Yes:
                self.region.blockSignals(True);self.region.setCurrentIndex(self.region.findData(self._last_region));self.region.blockSignals(False);return
        if aid!=self._last_region:
            from .manual_warp_preferences import confirmed_warps
            area=self.db.areas.get(aid)
            allowed={p.id for p in self._all() if p.category=="teleport" and native_point_in_bounds(area,p.native_px,p.native_py)}
            self._confirmed_warps=confirmed_warps(self.db,aid,allowed)
        self._last_region=aid
        self._selected.clear();self._excluded.clear();self._rec=None
        self.map.region(aid);self._search();self._refresh()
    def _group_icon(self,item,g):
        pix=self._thumbnails.group(g)
        actual=pix is not None
        if pix is None and any(self.db.poi_by_id[i].category in ("capturable_kibo","kibo_spawn","boss") for i in g.ids if i in self.db.poi_by_id):
            pix=self._thumbnails.fallback()
        if pix is not None:
            item.setIcon(QIcon(pix))
            hint=self._thumbnails.group_hint(g) if actual else "종별 이미지 없음 · 공통 아이콘"
            if hint:item.setToolTip((item.toolTip() or g.label)+" · "+hint)
    def _point_icon(self,item,p):
        pix=self._thumbnails.point(p)
        actual=pix is not None
        if pix is None and p.category in ("capturable_kibo","kibo_spawn","boss"):pix=self._thumbnails.fallback()
        if pix is not None:item.setIcon(QIcon(pix))
        if len(getattr(p,"species",()))>1:
            item.setToolTip((item.toolTip() or p.name_ko or p.name)+(" · 여러 출현 후보 아이콘" if actual else " · 종별 이미지 없음"))
    def _search(self,*_):
        shiny=self.goal.currentData()=="shiny"
        goal=self.goal.currentData()
        self.bulk_target_button.setVisible(goal in ("shiny","collect"))
        self.bulk_target_button.setText("전체 키보 선택" if shiny else "전체 채집물 선택")
        self.kibo_preset_button.setVisible(shiny)
        self.family_toggle.setVisible(shiny)
        self.family_panel.setVisible(shiny and self.family_toggle.isChecked())
        rows=groups_for(self._all(),self.region.currentData(),self.goal.currentData(),self.query.text())
        if self._family_index and self.goal.currentData()=="shiny":
            from .local_family_index import family_groups
            fallback={g.key for g in rows}
            skipped=tuple(fid for key,fid in (("family:nightfall","500360"),("family:phantomfly","500185")) if key in fallback)
            extra=family_groups(self._family_index,self.region.currentData(),self.query.text(),self.db.poi_by_id,skip_final=skipped)
            rows=[g for g in rows if g.key.startswith("family:")]+extra+[g for g in rows if not g.key.startswith("family:")]
        self._groups={g.key:g for g in rows}
        self.matches.clear()
        for g in rows[:100]:
            item=QListWidgetItem(f"{g.label} · {len(g.ids)}곳")
            item.setData(Qt.ItemDataRole.UserRole,g.key);item.setToolTip(g.detail or g.label);self._group_icon(item,g);self.matches.addItem(item)
        if rows:self.matches.setCurrentRow(0)
        self.match_note.setText(f"목표 {len(rows)}개 · 더블클릭으로 추가"+(" · 처음 100개 표시, 검색으로 좁혀 주세요." if len(rows)>100 else "") if rows else
            ("검증된 일치 지점이 없습니다. 알 전용·모호·자료 누락 계열은 추정하지 않습니다. 일반 종 이름이나 다른 지역을 검색해 보세요." if self._family_index else "일치하는 지점이 없습니다. 반짝런은 일반 개체, 보스는 별도 목표입니다."))
        self.add_button.setEnabled(bool(rows))
        self._update_primary_action()
        entries=(self.current_index or {}).get("entries",{})
        if self.goal.currentData()=="regional":
            self._public=regional_scan_routes(entries,self.region.currentData(),self.query.text())
            self.match_note.setText(f"이 지역 기존 순회 경로 {len(self._public)}개. 원본 순서를 사용합니다. 출현 및 리셋은 보장하지 않습니다." if self._public else "등록된 지역 순회 경로가 없습니다. 기존 공유 경로 목록을 열어 보세요. 임의 순회 경로는 만들지 않습니다.")
            self.public_button.setText(f"지역 순회 {len(self._public)}개 보기" if self._public else "기존 경로 찾아보기")
            self.public_button.setVisible(True);self._candidate_changed();return
        self._public=public_family_route(self.query.text(),entries,self.region.currentData())
        from .public_route_catalog_dialog import display_title,_load_workshop_aliases
        from .easy_route_core import family_key,FAMILIES
        q=self.query.text().strip().casefold();family=family_key(q)
        terms=FAMILIES[family]["names"] if family else (q,)
        if q:
            if self._workshop_aliases is None:self._workshop_aliases=_load_workshop_aliases()
            aliases=self._workshop_aliases
            known={k for k,_ in self._public}
            for key,e in entries.items():
                if key in known or e.get("region")!=self.region.currentData():continue
                title=display_title(e,aliases).casefold()
                if any(t and (t in title if family and len(t)>2 else t==title) for t in terms):
                    self._public.append((key,e));known.add(key)
        self.public_button.setText(f"관련 공유 경로 {len(self._public)}개" if self._public else "기존 경로 찾아보기")
        self.public_button.setToolTip("일치하는 경로를 먼저 보거나 전체 지역의 공개·내 경로 목록을 확인합니다.")
        self.public_button.setVisible(True);self._candidate_changed()
    def _current_group(self):
        item=self.matches.currentItem();return self._groups.get(item.data(Qt.ItemDataRole.UserRole)) if item else None
    def _candidate_changed(self,*_):
        g=self._current_group()
        if self.goal.currentData()=="shiny":
            self.group_detail.setText((g.detail+" · " if g and g.detail else "")+"현재 출현 또는 반짝 개체가 확정된 것은 아닙니다.")
        elif self.goal.currentData() in ("daily_chest","egg"):
            self.group_detail.setText((g.detail+" · " if g and g.detail else "")+"정적 후보 지점입니다. 오늘 실제 출현 또는 보상은 확인하지 않습니다.")
        else:self.group_detail.setText(g.detail if g else "")
        self._draw()
    def _add(self):
        g=self._current_group()
        if not g:return
        self._add_group(g)
    def _choose_whole_category(self):
        from .easy_route_core import whole_category_groups
        aid=self.region.currentData();goal=self.goal.currentData()
        groups=whole_category_groups(self._all(),aid,goal,self.db.areas[aid],native_point_in_bounds)
        if not groups:self._set_status("이 지역에 검증된 후보가 없습니다.");return
        if len(groups)==1:self._add_group(groups[0]);return
        d=QDialog(self);apply_ai_theme(d);d.setWindowTitle("전체 후보 · 구역 선택");d.resize(560,480)
        layout=QVBoxLayout(d)
        total=sum(len(g.ids) for g in groups)
        note=QLabel(f"지역 전체 {total}곳을 {len(groups)}개 구역으로 나눴어요. 한 번에 최대 {MAX_TARGETS}곳까지 경로를 만들 수 있습니다. 원하는 구역을 선택하면 해당 후보가 지도에 표시됩니다.")
        note.setWordWrap(True);layout.addWidget(note)
        listing=QListWidget();layout.addWidget(listing,1)
        for g in groups:
            item=QListWidgetItem(f"{g.label} · {len(g.ids)}곳")
            # Point-only overview: draw dots without suggesting a visiting order.
            item.setToolTip(g.detail);listing.addItem(item)
        listing.setCurrentRow(0)
        row=QHBoxLayout();cancel=QPushButton("취소");cancel.clicked.connect(d.reject);row.addWidget(cancel)
        choose=QPushButton("선택 구역 보기");choose.setObjectName("aiPrimary");choose.clicked.connect(d.accept);row.addWidget(choose);layout.addLayout(row)
        if d.exec()==QDialog.DialogCode.Accepted and self.region.currentData()==aid and 0<=listing.currentRow()<len(groups):
            g=groups[listing.currentRow()];self._groups[g.key]=g
            item=QListWidgetItem(f"{g.label} · {len(g.ids)}곳");item.setData(Qt.ItemDataRole.UserRole,g.key);item.setToolTip(g.detail)
            self.matches.insertItem(0,item);self.matches.setCurrentRow(0)
            self._set_status("선택한 구역을 확인한 뒤 목표 추가를 누르세요. 다른 구역은 별도 경로로 만들 수 있어요.")
        d.deleteLater()
    def _choose_kibo_preset(self):
        from .kibo_preset_dialog import KiboPresetDialog
        region=self.region.currentData()
        dlg=KiboPresetDialog(self,region,self.region.currentText(),self._all())
        if dlg.exec()==QDialog.DialogCode.Accepted and dlg.groups:
            if self.region.currentData()!=region:
                self._set_status("지역이 변경되어 목표를 추가하지 않았습니다.");return
            self._add_groups(dlg.groups)
        dlg.deleteLater()
    def _add_group(self,g):
        return self._add_groups((g,))
    def _add_groups(self,groups):
        # Validate the full selection before changing anything, including cap.
        proposed=dict(self._selected);proposed.update((g.key,g) for g in groups)
        try:
            ids=union_ids(proposed.values())
            selected_points(ids,self.region.currentData(),self.db.poi_by_id,self.db.areas[self.region.currentData()],native_point_in_bounds)
        except (ValueError,KeyError) as err:self._set_status(str(err));return False
        self._selected=proposed;self._refresh();return True
    def _remove(self):
        item=self.targets.currentItem()
        if item:self._selected.pop(item.data(Qt.ItemDataRole.UserRole),None)
        self._refresh()
    def _clear(self):
        self._selected.clear();self._excluded.clear();self._refresh()
    def _ids(self):
        return [i for i in union_ids(self._selected.values()) if i not in self._excluded]
    def _pin_clicked(self,pid):
        if pid in union_ids(self._selected.values()):
            if pid in self._excluded:self._excluded.remove(pid)
            else:self._excluded.add(pid)
            self._refresh()
        else:
            p=self.db.poi_by_id.get(pid)
            if p:self._add_group(TargetGroup("pin:"+pid,p.name_ko or p.name,(pid,)))
    def _toggle_selected_point(self):
        item=self.points_list.currentItem()
        if item and item.data(Qt.ItemDataRole.UserRole):self._pin_clicked(item.data(Qt.ItemDataRole.UserRole))
    @staticmethod
    def _selected_key(listing):
        item=listing.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None

    @staticmethod
    def _restore_list_key(listing,key):
        if key is None:return
        for i in range(listing.count()):
            if listing.item(i).data(Qt.ItemDataRole.UserRole)==key:
                listing.setCurrentRow(i);return

    def _refresh(self):
        target_key=self._selected_key(self.targets);point_key=self._selected_key(self.points_list)
        all_ids=union_ids(self._selected.values());self._excluded.intersection_update(all_ids)
        ids=self._ids();old=self.start.currentData()
        self.targets.clear()
        for g in self._selected.values():
            item=QListWidgetItem(f"{g.label} · {len(set(g.ids)-self._excluded)}곳")
            item.setData(Qt.ItemDataRole.UserRole,g.key);self._group_icon(item,g);self.targets.addItem(item)
        self.points_list.clear();self.start.blockSignals(True);self.start.clear()
        for i in all_ids:
            p=self.db.poi_by_id[i];name=p.name_ko or p.name
            item=QListWidgetItem(("제외 · " if i in self._excluded else "")+f"{name} · {p.world_x:.0f}, {p.world_z:.0f}")
            item.setData(Qt.ItemDataRole.UserRole,i);self._point_icon(item,p);self.points_list.addItem(item)
            if i not in self._excluded:self.start.addItem(f"시작: {name} ({p.world_x:.0f},{p.world_z:.0f})",i)
        n=self.start.findData(old)
        if n>=0:self.start.setCurrentIndex(n)
        self.start.blockSignals(False)
        self._restore_list_key(self.targets,target_key);self._restore_list_key(self.points_list,point_key)
        self.count.setText(f"선택 {len(ids)}곳 (중복 제거) · 제외 {len(self._excluded)}곳")
        self.selection_summary.setText(f"목표 {len(self._selected)}개 · 방문 후보 {len(ids)}곳")
        self._invalidate()
    def _use_warp(self):
        return self.warp.isChecked() and bool(self._confirmed_warps) and not self.flight.isChecked()
    def _set_status(self,text,*,notice=True):
        if self._profile_stale:
            text="프로필이 변경되었습니다. 돌아가기를 누르고 다시 열어 주세요."
            notice=True
        self.status.setText(text)
        # An error must remain visible even when the user is on the target
        # page. The map retains the complete status; no hover-only error.
        self._feedback.setText(text if notice else "")
        self._feedback_scroll.setVisible(notice and bool(text))
        if notice and text:
            self._feedback_scroll.verticalScrollBar().setValue(0)
            self._feedback_scroll.setMaximumHeight(min(88,max(40,self._feedback.heightForWidth(max(100,self.width()-44))+4)))

    def _update_primary_action(self):
        # A stale draft must not advertise a route action that can only fail.
        if self._profile_stale:
            for action in (self.add_button,self.public_button,self.recommend_button,self.start_button,self.save_button,
                           self.recent_draft_button,self.ai_button,self.warp_select,self.terrain_button):
                action.setEnabled(False)
            primary=self.close_button
        elif self._rec is not None:
            primary=self.start_button if self.start_button.isEnabled() else self.save_button if self.save_button.isEnabled() else self.recommend_button
        elif self.recommend_button.isEnabled():
            primary=self.recommend_button
        else:
            primary=self.add_button if self.add_button.isEnabled() else self.public_button
        for btn in (self.add_button,self.public_button,self.recommend_button,self.start_button,self.save_button,self.close_button):
            role="aiPrimary" if btn is primary else ""
            if btn.objectName()!=role:
                btn.setObjectName(role);btn.style().unpolish(btn);btn.style().polish(btn)

    def _invalidate(self,*_):
        self._rec=None;self._previous_rec=None;self._warp_plan=None;self.revert_button.hide();ids=self._ids();n=len(ids)
        requested=self.warp.isChecked();use_warp=self._use_warp();self.warp.setEnabled(not self.flight.isChecked())
        selectable=requested and not self.flight.isChecked()
        self.warp_select.setEnabled(selectable);self.warp_penalty.setEnabled(selectable and bool(self._confirmed_warps));self.warp_penalty.setVisible(selectable and bool(self._confirmed_warps));self.warp_controls.setVisible(selectable)
        self.flight.setEnabled(not use_warp and (n<=30 or self.flight.isChecked()))
        self.warp_note.setText(f"해금 확인 {len(self._confirmed_warps)}곳 · 직접 이동" if use_warp else
                              "해금한 순간이동 지점을 선택하면 반영" if selectable else "순간이동 미반영")
        ready=n>=2 and (not self.flight.isChecked() or n<=30)
        self.recommend_button.setEnabled(ready);self.ai_button.setEnabled(n>=2 and not use_warp);self.ai_button.setToolTip("순간이동 초안의 AI 재정렬은 미지원입니다. 옵션을 끄고 일반 초안을 다시 추천해 주세요." if use_warp else "현재 경로 순서 상담");self.save_button.setEnabled(False);self.start_button.setEnabled(False)
        self.terrain_button.setEnabled(self.flight.isChecked())
        if n==0:status="찾을 대상을 고른 뒤 ‘목표 추가’를 누르세요."
        elif n==1:status="이 목표는 1곳입니다. 한 지점은 목적지일 뿐 경로가 아닙니다. 반짝런은 하위 개체 또는 공개 루트를 선택하세요."

        elif not ready:status="비행 비용은 최대 30곳입니다. 목표를 좁히거나 비행 비용을 끄세요."
        else:status="시작 지점을 확인한 뒤 ‘경로 만들기’를 누르세요."
        self._set_status(status,notice=(n==1 or (n>0 and not ready)));self._draw();self._update_eta()
        self._update_primary_action()
    def _draw(self,*_):
        if not hasattr(self,"map"):return
        g=self._current_group();all_ids=union_ids(self._selected.values())
        cand=[self.db.poi_by_id[i] for i in g.ids if i in self.db.poi_by_id] if g and self.show_candidates.isChecked() else []
        ordered=[self.db.poi_by_id[i] for i in self._rec["ids"]] if self._rec else []
        self.map.set_points(cand,[self.db.poi_by_id[i] for i in all_ids],self._excluded,ordered,self.zoom.isChecked(),self._warp_plan["route"] if self._warp_plan and self._warp_plan["manual_warps"] else None)
        self._map_heading.setText(f"추천 경로 · {len(ordered)}곳" if self._rec else
                                  f"선택 지점 · {len(self._ids())}곳" if all_ids else "후보 지도")
    def choose_warps(self):
        aid=self.region.currentData();area=self.db.areas.get(aid)
        rows=[p for p in self._all() if p.category=="teleport" and native_point_in_bounds(area,p.native_px,p.native_py)]
        d=QDialog(self);apply_ai_theme(d);d.setWindowTitle("실제로 해금된 이동점 선택");d.resize(520,540);lay=QVBoxLayout(d)
        note=QLabel("사용할 수 있는 이동점을 선택하세요. 선택한 목록은 프로필·지역별로 기억합니다.");note.setWordWrap(True);lay.addWidget(note)
        listing=QListWidget();lay.addWidget(listing,1)
        for p in sorted(rows,key=lambda p:(p.name_ko or p.name,p.id)):
            item=QListWidgetItem(f"{p.name_ko or p.name} · {p.world_x:.0f}, {p.world_z:.0f}");item.setData(Qt.ItemDataRole.UserRole,p.id);item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable);item.setCheckState(Qt.CheckState.Checked if p.id in self._confirmed_warps else Qt.CheckState.Unchecked);listing.addItem(item)
        bulk=QHBoxLayout();all_button=QPushButton("모두 체크");none_button=QPushButton("모두 해제");selected_count=QLabel();bulk.addWidget(all_button);bulk.addWidget(none_button);bulk.addWidget(selected_count,1);lay.addLayout(bulk)
        all_button.setEnabled(0<listing.count()<=64);all_button.setToolTip("사용할 수 있는 이동점이 모두 해금됐을 때 선택하세요.")
        row=QHBoxLayout();ok=QPushButton("선택 적용");cancel=QPushButton("취소");row.addWidget(ok);row.addWidget(cancel);lay.addLayout(row)
        selected=lambda:tuple(listing.item(i).data(Qt.ItemDataRole.UserRole) for i in range(listing.count()) if listing.item(i).checkState()==Qt.CheckState.Checked)
        def update(*_):
            n=len(selected());selected_count.setText(f"선택 {n} / {listing.count()}곳");ok.setEnabled(n<=64)
        def selection_changed(*_):update()
        def bulk_select(checked):
            listing.blockSignals(True)
            for i in range(listing.count()):listing.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
            listing.blockSignals(False);selection_changed()
        all_button.clicked.connect(lambda:bulk_select(True));none_button.clicked.connect(lambda:bulk_select(False))
        listing.itemChanged.connect(selection_changed);update();ok.clicked.connect(d.accept);cancel.clicked.connect(d.reject)
        if d.exec()==QDialog.DialogCode.Accepted and len(selected())<=64:
            from .manual_warp_preferences import remember_warps
            try:self._check_profile()
            except ValueError as err:self._set_status(str(err));return
            chosen=selected()
            saved=remember_warps(self.db,aid,chosen,{p.id for p in rows})
            self._confirmed_warps=chosen;self._invalidate()
            if not saved:self._set_status("이번 선택은 적용했지만 목록을 저장하지 못했습니다.")
    def choose_terrain(self):
        folder=QFileDialog.getExistingDirectory(self,"로컬 지형 자료 폴더 선택",self._terrain_folder)
        if folder:
            self._terrain_folder=folder;self.terrain_button.setToolTip(folder);self._invalidate()
    def make_recommendation(self):
        aid=self.region.currentData();terrain=None;msg=""
        try:
            self._check_profile()
            if self._use_warp():
                if self.flight.isChecked():raise ValueError("비행 비용 참고와 순간이동 고려는 함께 사용할 수 없습니다.")
                from .manual_warp_route import build
                plan=build(self._ids(),aid,self.start.currentData(),self.title.text(),self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds,confirmed_warp_ids=self._confirmed_warps,manual_warp_from_current=True,penalty=self.warp_penalty.value())
                self._warp_plan=plan;self._previous_rec=None;self.revert_button.hide()
                rec={"ids":list(plan["goal_ids"]),"distance":plan["moving_m"],"cost":plan["cost_proxy"],"method":"순간이동 고려" if plan["manual_warps"] else "순간이동 이득 없음 · 일반 추천","flight":False}
                self._show_recommendation(rec,f"목표 {plan['goal_count']}곳 · 순간이동 {plan['anchor_count']}회\n이동 거리 {plan['moving_m']:,.0f}m + 순간이동 부담 {plan['anchor_count']}×{self.warp_penalty.value()}m = 비교용 합계 {plan['cost_proxy']:,.0f}m\n일반 루트 {plan['baseline_m']:,.0f}m (실제 시간 아님) · 보라색 점선은 직접 순간이동.")
                return
            if self.flight.isChecked():
                from .flight_route_support import load_terrain
                terrain,kind=load_terrain(self._terrain_folder,aid);msg="지형 높낮이 참고" if terrain is not None else "높이 지도 없음 · 직선거리 기준"
            r=recommend(self._ids(),aid,self.start.currentData(),self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds,
                        flight=self.flight.isChecked() and terrain is not None,terrain=terrain)
        except (ValueError,TypeError,KeyError,OverflowError) as err:self._set_status(str(err));return
        self._previous_rec=None;self.revert_button.hide()
        self._show_recommendation(r,msg)
    def revert_order(self):
        if self._previous_rec is None:return
        prior=self._previous_rec;self._previous_rec=None;self.revert_button.hide()
        self._show_recommendation(prior,"이전 순서 복원 완료. 아직 저장되지 않았습니다.")
    def _show_recommendation(self,r,msg="",*,remember=True):
        self._rec=r;self.zoom.setChecked(True);self.map.fit();self._draw()
        # The editor list reflects the actual proposed sequence, not just counts.
        point_key=self._selected_key(self.points_list)
        self.points_list.clear()
        warp_before={w["to_goal_id"]:w for w in self._warp_plan["manual_warps"]} if self._warp_plan else {}
        from .target_height_cue import exact_anchor,previous_leg,compact_previous_hint
        previous=None
        for n,pid in enumerate(r["ids"],1):
            if pid in warp_before:
                anchor=QListWidgetItem("순간이동 → "+warp_before[pid]["warp_name"]);anchor.setFlags(Qt.ItemFlag.ItemIsEnabled);self.points_list.addItem(anchor)
            p=self.db.poi_by_id[pid]
            anchor=exact_anchor(pid,self.region.currentData(),self.db.poi_by_id,native_xy=(p.native_px,p.native_py))
            cue=previous_leg(anchor,previous,warp_crossing=pid in warp_before)
            hint=compact_previous_hint(cue)
            subtitle=f" · {hint}" if hint else ""
            item=QListWidgetItem(f"{n}. {p.name_ko or p.name} · {p.world_x:.0f}, {p.world_z:.0f}{subtitle}")
            if cue is not None:item.setToolTip(cue.anchor_text+"\n"+cue.explanation)
            item.setData(Qt.ItemDataRole.UserRole,pid);self._point_icon(item,p);self.points_list.addItem(item)
            previous=anchor
        for pid in sorted(self._excluded):
            p=self.db.poi_by_id[pid];item=QListWidgetItem(f"제외 · {p.name_ko or p.name}")
            item.setData(Qt.ItemDataRole.UserRole,pid);self._point_icon(item,p);self.points_list.addItem(item)
        self._restore_list_key(self.points_list,point_key)
        self._set_status(f"{len(r['ids'])}곳 · {r['method']} · 직선거리 약 {r['distance']:,.0f}m. {msg}\n실제 이동 가능성/충돌/이동 시간은 검증되지 않았습니다.",notice=False)
        self.save_button.setEnabled(True);self.start_button.setEnabled(self.gps is not None);self._update_eta()
        self._update_primary_action()
        if self._narrow_layout:
            self._select_pane("map")
            self._right.verticalScrollBar().setValue(0)
        if remember:self._autosave_recent_draft()
    def _eta_selection_changed(self,*_,reveal=True):
        custom=self.eta_choice.currentData()=="custom"
        self.eta_custom.setVisible(custom)
        if custom:
            self.advanced_toggle.setChecked(True)
            if reveal:
                self._select_pane("options")
                self._options_scroll.ensureWidgetVisible(self.eta_custom)
        self._update_eta()
    def _update_eta(self,*_):
        self.eta_detail.clear();self.eta_detail.hide();self.eta_label.setToolTip("")
        if self._rec is None:
            self.eta_choice.setEnabled(False);self.eta_label.setText("추천 경로를 만들면 시간을 계산해요.");return
        self.eta_choice.setEnabled(True);mode=self.eta_choice.currentData()
        if mode=="off":self.eta_label.setText("예상 시간 숨김");return
        from .route_eta import estimate_recommendation,summarize_estimate
        if mode=="fast":
            opts=dict(speed_mps=(5,10),stop_seconds=(2,5),warp_seconds=(5,20),assumptions="illustrative")
            assumptions="1km 이동 100~200초 · 지점 2~5초"
        elif mode=="slow":
            opts=dict(speed_mps=(2.5,5),stop_seconds=(5,15),warp_seconds=(10,30),assumptions="illustrative")
            assumptions="1km 이동 200~400초 · 지점 5~15초"
        else:
            opts=dict(speed_mps=1000/self.eta_km.value(),stop_seconds=self.eta_stop.value(),warp_seconds=self.eta_warp.value(),assumptions="user_selected")
            assumptions=f"1km 이동 {self.eta_km.value()}초 · 지점 {self.eta_stop.value()}초"
        try:
            r=estimate_recommendation(self._warp_plan if self._warp_plan is not None else self._rec,**opts)
            display=summarize_estimate(r)
        except (ValueError,TypeError,KeyError,OverflowError):
            display=None
        if display is None:self.eta_label.setText("이 경로의 시간 추정 불가");return
        if r["manual_warp_count"]:
            warp=r["warp_seconds"]
            assumptions+=f" · 순간이동 {warp[0]:g}~{warp[1]:g}초" if warp[0]!=warp[1] else f" · 순간이동 {warp[0]:g}초"
        self.eta_label.setText(display["primary"]+" · "+display["breakdown"])
        range_text=(f"예시 가정 범위 {display['assumption_range']} · " if display["assumption_range"] else "")
        note="첫 목표부터 마지막 목표까지, 직선거리 기준. 리젠 대기 제외. 전투·포획 시간은 지점 시간에 직접 반영하세요."
        details=range_text+assumptions+"\n"+note
        self.eta_detail.setText(details);self.eta_detail.show()
        self.eta_label.setToolTip(details)
    def open_ai(self):
        from .ai_route_dialog import AIRouteDialog
        if len(self._ids())<2 or self._use_warp():return
        try:
            aid=self.region.currentData()
            selected_points(self._ids(),aid,self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds)
            start=self.start.currentData()
            prior=list(self._rec["ids"]) if self._rec is not None else [start]+[i for i in self._ids() if i!=start]
            dialog=AIRouteDialog(self,self.db,self.current_root,self.current_index,preselected_ids=self._ids(),preselected_region=aid,draft_order=prior)
            dialog.title.setText(self.title.text())
        except (ValueError,TypeError,KeyError) as err:self._set_status(str(err));return
        dialog.setWindowModality(Qt.WindowModality.WindowModal)
        dialog.exec()
        if dialog.draft_result is None:return
        try:
            import math
            order=dialog.draft_result["ids"]
            if aid!=self.region.currentData() or start!=self.start.currentData() or len(order)!=len(prior) or set(order)!=set(prior) or set(order)!=set(self._ids()) or order[0]!=start:
                raise ValueError("현재 선택 지점 또는 시작점이 변경되었습니다. 기존 경로를 유지합니다.")
            pts=selected_points(order,aid,self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds)
            distance=sum(math.hypot(b.world_x-a.world_x,b.world_z-a.world_z) for a,b in zip(pts,pts[1:]))
            method="MCP 제안 순서" if dialog.draft_result["kind"]=="mcp" else "AI 제안 순서"
            previous=self._rec
            if previous is None:
                old_pts=selected_points(prior,aid,self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds)
                old_distance=sum(math.hypot(b.world_x-a.world_x,b.world_z-a.world_z) for a,b in zip(old_pts,old_pts[1:]))
                previous={"ids":list(prior),"distance":old_distance,"cost":None,"method":"상담 전 선택 순서","flight":False}
            r={"ids":list(order),"distance":distance,"cost":None,"method":method,"flight":False}
        except (ValueError,TypeError,KeyError,OverflowError) as err:self._set_status(str(err));return
        self._previous_rec=dict(previous,ids=list(previous["ids"]));self.revert_button.show()
        self._show_recommendation(r,"기존 초안의 순서만 변경했습니다. 아직 저장되지 않았습니다.")
    def open_public(self):
        from .public_route_catalog_dialog import PublicRouteCatalogDialog
        if not self._public:
            self._show_catalog()
            return
        key,entry=self._public[0]
        if len(self._public)>1:
            from .public_route_catalog_dialog import display_title,_load_workshop_aliases
            aliases=_load_workshop_aliases()
            labels=[display_title(e,aliases)+" · "+e["source"] for _,e in self._public]
            text,ok=QInputDialog.getItem(self,"기존 공개 루트","원본 루트 선택",labels,0,False)
            if not ok:return
            key,entry=self._public[labels.index(text)]
        self._show_catalog(key=key,route_id=entry["route_id"])
    def _show_catalog(self,*,key=None,route_id=None,index_path=None):
        if self._on_open_catalog is not None:
            path=index_path if index_path is not None else (Path(self.current_root)/"index.json" if self.current_root is not None else None)
            return self._on_open_catalog(key=key,route_id=route_id,index_path=path)
        from .public_route_catalog_dialog import PublicRouteCatalogDialog
        started=[]
        def imported(snapshot):
            started.append(snapshot)
            if self.on_imported is not None:self.on_imported(snapshot)
        dialog=PublicRouteCatalogDialog(self,gps=self.gps,on_imported=imported,db=self.db)
        path=index_path if index_path is not None else (Path(self.current_root)/"index.json" if self.current_root is not None else None)
        try:
            if path is not None:dialog.open_index(path)
        except (OSError,ValueError,TypeError,KeyError) as err:
            self._set_status(str(err));return
        if route_id:
            try:
                if key is not None:dialog.focus_saved_key(key)
                else:dialog.search.setText(route_id)
            except (OSError,ValueError,TypeError,KeyError) as err:
                self._set_status(str(err));return
        dialog.exec()
        if started:self.accept()
    def _current_route(self,*,now=None):
        if self._rec is None:raise ValueError("추천 순서를 먼저 만들어 주세요.")
        if self._warp_plan is not None:
            from .manual_warp_route import build
            aid=self.region.currentData()
            verified=build(self._ids(),aid,self.start.currentData(),self.title.text(),self.db.poi_by_id,self.db.areas[aid],native_point_in_bounds,confirmed_warp_ids=self._confirmed_warps,manual_warp_from_current=True,penalty=self.warp_penalty.value(),now=now)
            if verified["goal_ids"]!=self._warp_plan["goal_ids"] or verified["route"]["strokes"]!=self._warp_plan["route"]["strokes"] or verified["manual_warps"]!=self._warp_plan["manual_warps"]:
                raise ValueError("순간이동 초안이 변경되었습니다. 다시 추천해 주세요.")
            return verified["route"]
        return local_route(self._rec["ids"],self.region.currentData(),self.title.text(),self.db.poi_by_id,
                          self.db.areas[self.region.currentData()],native_point_in_bounds,method=self._rec["method"],now=now)
    def _check_profile(self):
        if self._profile_stale or getattr(self.db,"profile_revision",None)!=self._opening_profile_revision:
            self._profile_stale=True
            self._update_primary_action()
            self._set_status("")
            raise ValueError("프로필이 변경되었습니다. 이 초안을 닫고 다시 열어 주세요.")

    def _draft_signature(self):
        return (self.region.currentData(), tuple(self._selected), tuple(sorted(self._excluded)),
                self.title.text(), self.start.currentData(),
                tuple(self._rec.get("ids",())) if self._rec else (),
                self.warp.isChecked(),tuple(self._confirmed_warps),self.warp_penalty.value(),self.flight.isChecked())

    def _recent_signature(self):
        from .recent_route_drafts import group_row
        return (self._draft_signature(),tuple(repr(group_row(g)) for g in self._selected.values()),
                self.goal.currentData(),self.query.text(),self.eta_choice.currentData(),
                self.eta_km.value(),self.eta_stop.value(),self.eta_warp.value())
    def _check_recent_draft(self):
        from .recent_route_drafts import load_recent
        try:available=load_recent(self.db,native_point_in_bounds) is not None
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):
            available=False
        self.recent_draft_button.setVisible(available)
    def _autosave_recent_draft(self):
        from .recent_route_drafts import group_row,save_recent
        try:
            self._check_profile()
            route=self._current_route()
            draft={"route":route,"groups":[group_row(g) for g in self._selected.values()],
                   "excluded":sorted(self._excluded),"start":self.start.currentData(),
                   "goal":self.goal.currentData(),"query":self.query.text(),
                   "warp":self.warp.isChecked(),"warps":list(self._confirmed_warps),
                   "penalty":self.warp_penalty.value(),"flight":self.flight.isChecked(),
                   "eta":[self.eta_choice.currentData(),self.eta_km.value(),self.eta_stop.value(),self.eta_warp.value()],
                   "rec":self._rec}
            save_recent(self.db,draft,native_point_in_bounds)
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):
            self._recent_draft_signature=None;self._recent_saved_raw=None
            self.status.setText(self.status.text()+"\n최근 추천 보관 실패. 기존 기록은 유지됩니다.")
            self._feedback.setText("최근 추천 보관 실패. 기존 기록은 유지됩니다.");self._feedback_scroll.show()
            return False
        self._recent_draft_signature=self._recent_signature()
        self._recent_saved_raw=json.loads(json.dumps(draft,ensure_ascii=False,allow_nan=False))
        self.recent_draft_button.show()
        self._set_status(self.status.text()+"\n최근 추천 보관됨.",notice=False)
        return True
    def _restore_recent_draft(self):
        from .recent_route_drafts import load_recent
        try:
            self._check_profile();restored=load_recent(self.db,native_point_in_bounds)
            if restored is None:raise ValueError("복원할 최근 추천이 없습니다.")
            raw=restored["raw"];route=raw["route"];idx=self.region.findData(route["region"])
            if idx<0:raise ValueError("최근 추천 지역을 선택할 수 없습니다.")
            self._check_profile()
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
            self._set_status("최근 추천을 복원하지 못했습니다. 기존 선택은 유지됩니다.");return False
        # User explicitly clicked restore; validate the whole draft before changing fields.
        self._selected={};self._excluded.clear();self._rec=None;self._warp_plan=None
        widgets=(self.region,self.goal,self.query,self.warp,self.warp_penalty,self.flight,
                 self.eta_choice,self.eta_km,self.eta_stop,self.eta_warp,self.title)
        blocked=[w.blockSignals(True) for w in widgets]
        try:
            self.region.setCurrentIndex(idx);self.goal.setCurrentIndex(self.goal.findData(raw["goal"]))
            self.query.setText(raw["query"]);self.warp.setChecked(raw["warp"])
            self.warp_penalty.setValue(raw["penalty"]);self.flight.setChecked(raw["flight"])
            self.title.setText(route["name"])
            self.eta_choice.setCurrentIndex(self.eta_choice.findData(raw["eta"][0]))
            self.eta_km.setValue(raw["eta"][1]);self.eta_stop.setValue(raw["eta"][2]);self.eta_warp.setValue(raw["eta"][3])
            self._region_changed()
            self._selected=restored["groups"];self._excluded=restored["excluded"]
            self._confirmed_warps=tuple(raw["warps"]) if restored["plan"] is not None else self._confirmed_warps
            self._refresh()
            self.start.blockSignals(True);self.start.setCurrentIndex(self.start.findData(raw["start"]));self.start.blockSignals(False)
        finally:
            for w,prior in zip(widgets,blocked):w.blockSignals(prior)
        self._warp_plan=restored["plan"];self._previous_rec=None;self.revert_button.hide()
        self._show_recommendation(restored["rec"],"최근 추천 복원 완료. 아직 안내하지 않습니다.",remember=False)
        self._eta_selection_changed(reveal=not self._narrow_layout)
        self._recent_draft_signature=self._recent_signature()
        self._recent_saved_raw=raw
        return True
    def _recent_is_recoverable(self):
        if self._recent_draft_signature is None or self._recent_signature()!=self._recent_draft_signature:return False
        from .recent_route_drafts import load_recent
        try:
            self._check_profile();restored=load_recent(self.db,native_point_in_bounds)
            return restored is not None and restored["raw"]==self._recent_saved_raw
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):return False
    def _allow_close(self):
        if (not self._selected or self._draft_signature()==self._saved_draft_signature
                or self._recent_is_recoverable()):
            return True
        return QMessageBox.question(self,"저장하지 않은 경로","저장하지 않은 초안을 버리고 닫을까요?",
               QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,
               QMessageBox.StandardButton.No)==QMessageBox.StandardButton.Yes

    def reject(self):
        if self._allow_close():
            super().reject()

    def closeEvent(self,event):
        if self._allow_close():
            event.accept()
            super().reject()
        else:
            event.ignore()

    def start_route(self):
        if self._rec is None or self.gps is None:return
        from .public_route_catalog_dialog import activate_route_ui
        try:
            self._check_profile()
            r=self._current_route()
            snapshot=activate_route_ui(self,self.gps,r,r["name"],direct=True,expected_profile_revision=self._opening_profile_revision)
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:self._set_status(str(err));return
        if snapshot is None:return
        # Read-only static height metadata. Activation remains coordinate-only.
        remember=getattr(self.gps,"remember_local_height_cues",None)
        if callable(remember):remember(r,snapshot)
        if self.on_imported is not None:self.on_imported(snapshot)
        self.accept()
    def save(self):
        if self._rec is None:return
        try:
            self._check_profile()
            from .public_route_catalog_dialog import _catalog_preference,_saved_index
            if self._on_saved is not None and _saved_index(_catalog_preference())!=self._opening_catalog_preference:
                raise ValueError("다른 창에서 저장한 경로 목록이 변경되었습니다. 현재 초안은 유지됩니다. 다시 열어 주세요.")
            r=self._current_route()
            root,index=self.current_root,self.current_index
            revision=getattr(self.db,"profile_revision",None)
            changes=preview_changes(index,[r])
            if not(changes["add"] or changes["revised"]):raise ValueError("기존 목록에 같은 경로가 있습니다.")
            folder=choose_snapshot_parent(self,root)
            if not folder:return
            # Nested location choice can process events; reject changed draft or
            # catalog/profile rather than saving the wrong selection.
            verified=self._current_route(now=r["provenance"]["retrieved_at"])
            if (verified!=r or self.current_root!=root or self.current_index!=index
                    or getattr(self.db,"profile_revision",None)!=revision):
                raise ValueError("경로 또는 프로필이 변경되었습니다. 다시 저장하세요.")
            if self._on_saved is not None and _saved_index(_catalog_preference())!=self._opening_catalog_preference:
                raise ValueError("경로 목록이 변경되었습니다. 다시 열어 주세요.")
            self.saved_index=save_snapshot(folder,root,index,[r],expected=changes)
            self.current_root=self.saved_index.parent
            self.current_index=rc.read_index(self.current_root)
            if self._on_saved is not None:
                self._on_saved(self.saved_index)
                self._opening_catalog_preference=_saved_index(_catalog_preference())
            self._saved_draft_signature=self._draft_signature()
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:self._set_status(str(err));return
        self._set_status("저장 완료 · 경로 보관함에서 다시 찾을 수 있습니다.")
        self.save_button.setEnabled(False);self._update_primary_action()
