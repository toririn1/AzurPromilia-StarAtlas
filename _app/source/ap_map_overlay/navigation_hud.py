"""Compact route HUD on existing UI service ticks; presentation only."""
from dataclasses import dataclass, replace
from math import isfinite
from time import perf_counter
from PyQt6.QtCore import QObject, QRect, QRectF, QPointF, Qt
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication, QWidget, QToolButton
from .alert_drag_editor import read_bound_viewport
from .alert_layout import layout_for, viewport_metrics, positions, candidate_position
from .floating_map import SceneVisibility, confirmed_scene, apply_capture_policy, keep_above_game
from .scene_policy import menu_evidence
from .font_ko import ko_font
from .map_quick_tools import FLAGS, foreground_hwnd, _configure_quick_cursor
from .route_labels_ko import snapshot_waypoint_label
from .live_route_eta import LiveRouteEta, route_content_key
from .tracking_status import classify_tracking
from .ui_text_scale import current_scale
from .overlay_visibility import display_hidden
from .modules.free_follow_compass import compass_layout

TURN={"straight":"지점에서 직진","left":"지점에서 좌회전","right":"지점에서 우회전",
      "uturn":"지점에서 되돌기","end":"마지막 지점","transfer":"다음 구간 이동"}

def distance_text(value):
    if type(value) not in (float,int) or not isfinite(value) or value<0:return "—"
    return f"{value/1000:,.1f}km" if value>=1000 else f"{value:.0f}m"

@dataclass(frozen=True,slots=True)
class CardView:
    icon:str
    next_distance:str
    remaining:str
    action:str
    target:str
    index:int
    total:int
    lap:int
    fresh:bool
    held:bool=False
    eta:str=""

    @property
    def counter(self):
        return (f"{self.lap}회차 · " if self.lap>1 else "")+f"{self.index}/{self.total}"

    @property
    def description(self):
        return f"{'마지막 안내, 위치 확인 중. ' if self.held else ''}{self.action}, 다음 지점 직선 {self.next_distance}, 경로 잔여 {self.remaining}, {self.target}, 지점 순서 {self.counter}. {self.eta} 지점 순서는 실제 이동 거리나 수집 완료가 아닙니다."

def card_view(state,nav,snap,now):
    if not state.active or state.target is None:return None
    idx=state.active_idx+1
    target=" ".join(str(snapshot_waypoint_label(state,state.target.label) or f"경유 지점 {idx}").split())[:120]
    lap=state.lap if state.repeat_enabled else 1
    base=dict(target=target,index=idx,total=len(state.waypoints),lap=lap)
    def waiting(icon,action):return CardView(icon,"—","—",action,**base,fresh=False)
    if state.paused:return waiting("pause","안내 일시정지")
    if state.at_manual_warp:return waiting("warp","수동 순간이동 필요")
    if (classify_tracking(snap,enabled=True,route_active=True,route_area=state.area_id)!="fix"
            or not 0<=now-getattr(snap,"capture_mono",-1)<=.65):
        return waiting("wait","위치 다시 확인 중")
    if nav.status not in ("on","off","approach","transfer") or distance_text(nav.next_m)=="—" or distance_text(nav.remaining_m)=="—":
        return waiting("wait","위치 다시 확인 중")
    if nav.status=="off":
        icon,action="rejoin","경로 복귀 · "+distance_text(nav.rejoin_m)
    elif nav.status=="transfer":
        icon,action="transfer","다음 구간 시작점"
    elif nav.status=="approach":
        icon,action="target","다음 지점으로 이동"
    else:
        icon=nav.turn if nav.turn in TURN else "target"
        action=TURN.get(nav.turn,"다음 지점으로 이동")
    return CardView(icon,distance_text(nav.next_m),distance_text(nav.remaining_m),action,**base,fresh=True)

def card_rect(view, size, blocked, previous=None):
    """Prefer upper centre; stay clear of reserved UI, otherwise use a nearby slot."""
    x,y,w,h=view.logical;cw,ch=size
    safe=QRect(x+8,y+8,w-16,max(0,round(h*.43)-8))
    if cw>safe.width() or ch>safe.height():return None
    blocks=[b.adjusted(-6,-6,6,6) for b in blocked]
    if (previous is not None and previous.width()==cw and previous.height()==ch
            and safe.contains(previous) and not any(previous.intersects(b) for b in blocks)):
        return QRect(previous)
    center=x+(w-cw)//2
    # Edges of obstacles give exact candidate positions; no scan over pixels.
    xs={center,safe.left(),safe.right()-cw+1}
    ys={safe.top()}
    for b in blocks:
        xs.update((b.left()-cw,b.right()+1))
        ys.add(b.bottom()+1)
    options=[]
    for xx in xs:
        for yy in ys:
            box=QRect(xx,yy,cw,ch)
            if safe.contains(box) and not any(box.intersects(b) for b in blocks):
                # Prefer central alignment unless that would push the card low.
                options.append((abs(xx-center)+1.6*(yy-y),yy,abs(xx-center),xx,box))
    return min(options,key=lambda v:v[:4])[-1] if options else None

def reserved_rects(view,db,toolbar=None,panel=None,floating=None,snap=None):
    x,y,w,h=view.logical;pw,ph=view.size
    out=[QRect(b) for b in (toolbar,panel,floating) if b is not None]
    # Existing upper-screen discovery and notification slots, including custom
    # placement. Reserve them even when empty to avoid jumping on an alert.
    if getattr(db,"toast_display_mode","brief")!="off":
        layout=layout_for(db);m=viewport_metrics(pw,ph,layout)
        width,font,_,gap,_,_,detail,_,_=m
        candidate_h=max(detail,2*font+8)
        toast_h=max(detail,3*font+8)
        cx,cy=candidate_position(layout,pw,ph,m,width,candidate_h)
        out.append(view.to_logical(cx,cy,width,candidate_h))
        _,loc=positions(layout,pw,ph,m,[(width,toast_h)]*2,nearby=True)
        for tx,ty in loc:out.append(view.to_logical(tx,ty,width,toast_h))
    # Match the existing centre-alert sprite size and position.
    alert_unit=max(13,min(26,round(17*ph/1080)))/17
    aw,ah=round(228*alert_unit),round(50*alert_unit)
    out.append(view.to_logical((pw-aw)/2,ph*.14-ah/2,aw,ah))
    mm=(getattr(snap,"minimap_cx",0),getattr(snap,"minimap_cy",0),getattr(snap,"minimap_ui_scale",0))
    if all(type(v) in (float,int) and isfinite(v) and v>0 for v in mm):
        cx,cy,unit=mm
        out.append(view.to_logical(cx-130*unit,cy-130*unit,260*unit,260*unit))
    if getattr(db,"star_compass_enabled",True):
        radius,offset=compass_layout(db)
        extent=min(pw,ph)*.16*radius+70
        out.append(view.to_logical(pw/2-extent,ph/2+offset-extent,2*extent,2*extent))
    return out

class NavigationCard(QWidget):
    def __init__(self,stop):
        super().__init__(None,FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("경로 내비게이션")
        self.model=None;self.unit=1.;self.paint_count=0
        self.stop=QToolButton(self)
        self.stop.setText("×")
        self.stop.setAccessibleName("현재 경로 안내 중지")
        self.stop.setToolTip("안내 중지 · 저장된 경로와 수집 기록은 유지")
        self.stop.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.stop.setStyleSheet("QToolButton{color:#DCE6EC;background:#26343D;border:1px solid #4F6570;border-radius:6px;}QToolButton:hover{background:#654047;color:white;}")
        self.stop.clicked.connect(stop)
        _configure_quick_cursor(self)
    def configure(self,unit):
        if self.unit==unit and self.width()==round(390*unit):return
        self.unit=unit;self.setFixedSize(round(390*unit),round(100*unit))
        self.stop.setGeometry(round(356*unit),round(8*unit),round(26*unit),round(26*unit))
        font=ko_font();font.setPixelSize(round(23*unit));self.stop.setFont(font)
        self.update()
    def set_model(self,model):
        if model==self.model:return
        self.model=model
        self.setAccessibleDescription(model.description if model else "")
        self.update()
    def paintEvent(self,event):
        self.paint_count+=1
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.scale(self.unit,self.unit)
        p.setPen(QPen(QColor("#50636E"),1));p.setBrush(QColor(17,27,35,245))
        p.drawRoundedRect(QRectF(.5,.5,389,99),12,12)
        m=self.model
        if m is None:p.end();return
        def text(s,x,y,w,h,px,color,bold=False,align=Qt.AlignmentFlag.AlignLeft):
            f=ko_font();f.setPixelSize(px)
            if bold:f.setWeight(QFont.Weight.DemiBold)
            p.setFont(f);p.setPen(QColor(color))
            s=QFontMetrics(f).elidedText(s,Qt.TextElideMode.ElideRight,int(w))
            p.drawText(QRectF(x,y,w,h),align|Qt.AlignmentFlag.AlignVCenter,s)
        p.setPen(QPen(QColor("#344650"),1));p.drawLine(QPointF(222,10),QPointF(222,66))
        self._icon(p,m.icon)
        text("다음 지점 · 직선",68,8,146,16,11,"#AABBC5")
        text(m.next_distance,68,23,146,29,25,"#F8D477",True)
        text(m.action,12,53,201,17,12,"#EAF2F4",True)
        text("경로 잔여",233,8,119,15,11,"#AABBC5")
        text(m.remaining,233,25,119,25,22,"#F2F6F8",True)
        text("지점 "+m.counter,233,52,149,18,12,"#D0DEE5")
        text(("위치 확인 중 · " if m.held else "")+m.target,12,72,218,15,11,"#AABBC5")
        text(m.eta or "지점 순서",233,72,149,15,12 if m.eta else 10,"#72CDB3" if m.eta else "#9AAEBB",bool(m.eta))
        p.setPen(Qt.PenStyle.NoPen);p.setBrush(QColor("#344650"))
        p.drawRoundedRect(QRectF(12,89,366,4),2,2)
        # Cursor ordinal, NOT measured traversal. Blank on stale/pause/warp.
        if (m.fresh or m.held) and m.total:
            fill=366*max(0,min(1,(m.index-1)/m.total))
            if fill>0:
                p.setBrush(QColor("#72CDB3"));p.drawRoundedRect(QRectF(12,89,fill,4),2,2)
        p.end()
    @staticmethod
    def _icon(p,kind):
        p.save();p.translate(15,12)
        p.setPen(QPen(QColor("#F8D477" if kind not in ("wait","pause") else "#99ADB9"),5,
                      Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        def line(*coords):
            path=QPainterPath(QPointF(*coords[0]))
            for xy in coords[1:]:path.lineTo(QPointF(*xy))
            p.drawPath(path)
        if kind in ("left","right","straight","uturn"):
            if kind=="left":
                line((34,36),(34,13),(8,13));line((18,4),(8,13),(18,22))
            elif kind=="right":
                line((8,36),(8,13),(34,13));line((24,4),(34,13),(24,22))
            elif kind=="uturn":
                line((9,35),(9,7),(32,7),(32,29));line((22,20),(32,29),(42,20))
            else:line((22,36),(22,4));line((10,16),(22,4),(34,16))
        elif kind=="pause":
            line((15,6),(15,34));line((29,6),(29,34))
        elif kind in ("warp","transfer"):
            line((5,20),(37,20));line((27,10),(37,20),(27,30))
            p.drawEllipse(QRectF(1,15,8,10))
        elif kind=="rejoin":
            line((5,30),(19,16),(37,16));line((27,6),(37,16),(27,26))
        elif kind=="end":
            line((9,36),(9,4),(36,4),(36,20),(9,20))
        elif kind=="wait":
            p.drawEllipse(QRectF(9,7,26,26))
            line((22,12),(22,21),(29,24))
        else:
            p.drawEllipse(QRectF(8,5,28,28));p.drawEllipse(QRectF(18,15,8,8))
        p.restore()

class NavigationHud(QObject):
    """Own one no-activate card; use only the hub's existing refresh/service."""
    def __init__(self,hub,publish,*,read_view=read_bound_viewport,read_foreground=foreground_hwnd,clock=perf_counter):
        super().__init__(hub)
        self.hub=hub;self.publish=publish;self.read_view=read_view;self.read_foreground=read_foreground;self.clock=clock
        self.card=None;self.snap=None;self.view=None;self.context=None;self.token=None
        self.scene=SceneVisibility();self.map_hidden=False;self.visible=False;self.ready=None
        self._last_card_key=None;self._last_card=None
        self._eta=LiveRouteEta();self._eta_points=None;self._eta_key=None
        QApplication.instance().aboutToQuit.connect(self.dispose)
    def _identity(self):
        cap=getattr(getattr(self.hub,"engine",None),"capture",None)
        if cap is None or not cap.last_hwnd or not cap.binding_current():return None
        return cap.last_hwnd,self.hub.db.capture_binding()
    def _enabled(self):
        db=self.hub.db
        return bool(not display_hidden(db) and db.overlay_enabled and db.overlay_minimap_gps_enabled and not getattr(self.hub,"_alert_drag_editor",None))
    def _allowed(self):
        context=self._identity()
        if context is None or context!=self.context:return False
        fg=self.read_foreground()
        return bool(fg and fg in (context[0],self.hub.floating_overlay_hwnd()))
    def _set_visible(self,value):
        value=bool(value)
        if value!=self.visible:self.visible=value;self.publish(value)
    def hide(self):
        self._eta.reset();self._eta_points=None;self._eta_key=None
        self.token=None
        self._last_card_key=None;self._last_card=None
        if self.card is not None:self.card.hide()
        self._set_visible(False)
    def refresh(self,snap,state):
        self.snap=snap
        if snap is None:
            self.view=None;self.hide();return
        context=self._identity()
        if context!=self.context:
            self.scene=SceneVisibility();self.view=None;self.hide()
        self.context=context
        self.map_hidden=self.scene.sample(snap,self.clock())
        if not self._enabled() or not state.active or not self._allowed() or not snap.window_found or snap.window_hwnd!=context[0] or self.map_hidden:
            self.view=None;self.hide();return
        view=self.read_view(context[0])
        if view is None or tuple(view.physical)!=tuple(snap.viewport_screen_rect):
            self.view=None;self.hide();return
        same_view=self.view==view
        if self.view is not None and not same_view:self.hide()
        self.view=view
        if self.card is None:
            self.card=NavigationCard(self.stop)
            self.card.winId()
            allow=bool(getattr(getattr(self.hub,"capture_preference",None),"allow_capture",False))
            self.ready=apply_capture_policy(self.card,allow)
        if not self.ready:self.hide();return
        # Respect existing text scale; reduce only the card's outer size on
        # narrow windows, never force an overlap or shrink below readable base.
        quick=getattr(self.hub,"_map_quick_tools",None)
        d=getattr(self.hub,"_native_map_dialog",None)
        def geom(widget):return widget.geometry() if widget is not None and widget.isVisible() else None
        blocks=reserved_rects(view,self.hub.db,geom(getattr(quick,"button",None)),geom(getattr(quick,"panel",None)),geom(d),snap)
        # Try the requested text scale first. Only a genuinely narrow viewport
        # may use the readable 100% baseline rather than overlapping another HUD.
        rect=None
        for scale in range(current_scale(),99,-10):
            unit=scale/100
            rect=card_rect(view,(round(390*unit),round(100*unit)),blocks,
                           self.card.geometry() if same_view and self.visible else None)
            if rect is not None:break
        if rect is None:self.view=None;self.hide();return
        self.card.configure(unit)
        if self.card.geometry()!=rect:self.card.setGeometry(rect)
        self.service()
        if self.visible:keep_above_game(self.card,self.hub.engine,self.hub.floating_overlay_hwnd())
    def _eta_step(self,state,nav,snap,now):
        # Waypoints are immutable tuples. Publishing a GPS snapshot does not
        # necessarily change route content; hash only on tuple replacement.
        if state.waypoints is not self._eta_points:
            self._eta_key=route_content_key(state.waypoints)
            self._eta_points=state.waypoints
        db=self.hub.db
        stamp=getattr(nav,"observation_mono",None)
        status=("complete" if not state.active else "paused" if state.paused else
                "warp" if state.at_manual_warp else "waiting" if stamp is None else nav.status)
        return self._eta.update(now,nav.remaining_m if stamp is not None else None,
            sample_s=stamp,route_id=state.route_id,
            area_id=state.area_id,lap=getattr(state,"lap",1),
            profile=(getattr(db,"active_profile_id",None),getattr(db,"profile_revision",None)),
            target_index=state.active_idx,route_key=self._eta_key,
            paused=bool(state.paused),nav_status=status)

    def service(self):
        if self.view is None or self.map_hidden or not self._enabled() or not self._allowed():
            self.view=None;self.hide();return
        state=self.hub.gps.get_snapshot()
        if not state.active:
            self.view=None;self.hide();return
        now=self.clock()
        snap=self.snap
        # A failed capture can report an unknown area or a fallback backend.
        # Neither changes the bound window or the user's route identity.
        key=(self.context,self.view.physical,state.area_id,state.route_id,state.gps_version,
             state.active_idx,getattr(state,"lap",1),state.target,
             getattr(self.hub.db,"profile_revision",None))
        if key!=self._last_card_key:
            self._last_card_key=key;self._last_card=None
        if (getattr(snap,"mode",None)=="overworld" and getattr(snap,"player_known",False)
                and getattr(snap,"active_area_id",None)!=state.area_id):
            self._last_card=None
        fresh=(classify_tracking(snap,enabled=True,route_active=True,route_area=state.area_id)=="fix"
               and 0<=now-getattr(snap,"capture_mono",-1)<=.65)
        nav=self.hub.gps.navigation_view(state,now=now) if fresh else None
        est=self._eta_step(state,nav,snap,now)
        if not fresh and self._last_card is not None and not state.paused and not state.at_manual_warp:
            model=replace(self._last_card,fresh=False,held=True)
        else:
            model=card_view(state,nav,snap,now)
            if model is not None and model.fresh:
                self._last_card=model
            elif self._last_card is not None and not state.paused and not state.at_manual_warp:
                model=replace(self._last_card,fresh=False,held=True)
        if model is None:self.hide();return
        # Held distance cards must never retain an old numeric ETA.
        model=replace(model,eta=est.display_text or "")
        self.card.set_model(model)
        self.token=(self.context,state.gps_version,state.route_id)
        if not self.card.isVisible():self.card.show()
        self._set_visible(self.card.isVisible())
    def stop(self):
        token=self.token
        if token is None or not self.visible or self.map_hidden or not self._allowed() or not self._enabled():return
        snap=self.hub.engine.get_snapshot()
        if (snap is None or not snap.window_found or snap.window_hwnd!=self.context[0]
                or self.read_view(self.context[0])!=self.view
                or tuple(snap.viewport_screen_rect)!=tuple(self.view.physical)
                or confirmed_scene(snap,self.clock())=="map" or menu_evidence(snap)):
            self.view=None;self.hide();return
        state=self.hub.gps.get_snapshot()
        if not state.active or token!=(self.context,state.gps_version,state.route_id):return
        # Existing atomic archive operation; never delete a saved route.
        self.hub.route_action(self.hub.gps.stop_guidance,gps_version=state.gps_version,route_id=state.route_id)
        self.service()
    def dispose(self):
        self.view=None;self.hide()
        if self.card is not None:self.card.deleteLater();self.card=None
