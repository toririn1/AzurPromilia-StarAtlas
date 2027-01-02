"""Bounded, mouse-only map quick controls; never change game input or capture."""
import logging
import os
import time
from PyQt6.QtCore import QEvent, QObject, QPoint, QPointF, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QColor, QPainter, QPen, QPolygonF, QIcon, QPixmap
from .game_menu_mode import MODES, load_game_menu_mode, save_game_menu_mode
from PyQt6.QtWidgets import (QApplication,QFrame,QGridLayout,QHBoxLayout,QLabel,QListWidget,QListWidgetItem,
                             QPushButton,QScrollArea,QVBoxLayout,QWidget,QToolButton)
from .desktop_theme import desktop_qss
from .alert_drag_editor import read_bound_viewport

from .floating_map import confirmed_scene,SceneVisibility
from .overlay_visibility import display_hidden
MAX_AGE=.65
VISIBILITY_LOG_INTERVAL=2.0
log=logging.getLogger(__name__)
FLAGS=(Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint|
       Qt.WindowType.WindowStaysOnTopHint|Qt.WindowType.WindowDoesNotAcceptFocus)

# One menu surface, shared database and navigator; no new capture loop.
FLOAT_MENU_PAGES={
    "home":(("map","지도 열기 / 숨기기"),("filter","수집·탐험"),("routes","경로 · 안내"),
            ("display","게임 화면 · 알림"),("records","수집·자동 체크"),("compact","간편 제어판"),
            ("recovery","게임 연결 · 복구"),("supportlog","진단 로그 저장"),("advanced","상세 제어판")),
    "routes":(("planner","새 루트 만들기"),("saved","내 루트"),("catalog","다른 유저의 공유 루트"),
              ("editor","경로 직접 편집"),("pause","안내 일시정지"),("skip","다음 지점"),
              ("stop","안내 중지"),("timer","파밍 타이머"),("back","‹ 뒤로")),
    "display":(("visibility","게임 표시 숨기기"),("overlay","오버레이 표시"),("points","큰 지도 표시"),("minimap","미니맵 길 안내"),("lane","경로 이탈 안내"),
               ("compass","화면 중앙 안내"),("collectible_ring","수집물 방향 원호"),("collectible_map","지도 후보 표시"),("radar","특수 키보 아이콘"),("notice","화면 알림"),
               ("position","알림 위치 편집"),("menu_style","게임 메뉴 표시 방식"),("menu_hide","게임 메뉴 숨기기"),("back","‹ 뒤로")),
    "records":(("hide_done","완료 지점 숨기기"),("auto_chest","상자·우미 후보 감지"),
               ("auto_kibo","키보·도전 감지"),("auto_melody","선율 완료 표시 확인"),
               ("undo","최근 자동 체크 취소"),("daily","일일 상자 기록 초기화"),
               ("history","전체 완료 기록"),("back","‹ 뒤로")),
}
FLOAT_OPTIONS={"overlay":"overlay_enabled","points":"overlay_bigmap_enabled","minimap":"overlay_minimap_gps_enabled",
               "lane":"minimap_lane_enabled","compass":"star_compass_enabled","radar":"special_kibo_radar_enabled",
               "hide_done":"hide_done","auto_chest":"auto_verify_chest_wumi",
               "auto_kibo":"auto_verify_kibo_puzzle","auto_melody":"auto_verify_astraxiom"}
FLOAT_LABELS={k:v for rows in FLOAT_MENU_PAGES.values() for k,v in rows}

def confirmed_big_map(snap,now):
    return confirmed_scene(snap,now)=="map"

def foreground_hwnd():
    try:
        import win32gui
        return win32gui.GetForegroundWindow()
    except Exception:
        return None

def quick_rects(view, button_size, panel_size):
    """Bounded upper edge, centered away from corner back/map controls."""
    x,y,w,h=view.logical
    bw,bh=button_size;pw,ph=panel_size
    # Keep the launcher available even when the complete menu needs to scroll.
    available=h-bh-16
    if bw>w or pw>w or available<80:return None
    box=QRect(x+(w-bw)//2,y+8,bw,bh)
    panel=QRect(x+(w-pw)//2,box.bottom()+1,pw,min(ph,available))
    return box,panel

class _LocalCursorMarker(QWidget):
    """Local painted pointer; its tip is always the original Qt event position."""
    def __init__(self,parent):
        super().__init__(parent)
        self.setFixedSize(18,24)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAutoFillBackground(False);self.setStyleSheet("background:transparent;border:0;")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._flip_x=self._flip_y=False
        self._arrow_pen=QPen(QColor("#101820"),1.8)
        self._arrow_brush=QColor("#F9FDFF")
        self._arrow_polygon=QPolygonF([QPointF(x,y) for x,y in
                                      ((1,1),(1,18),(5.7,14.2),(9,22),(12,20.5),(8.8,13),(16,13))])
        self.hide()

    def hotspot(self):
        return QPoint(self.width()-2 if self._flip_x else 1,
                      self.height()-2 if self._flip_y else 1)

    def place_at(self,point):
        # Mirror at the right/bottom edge instead of shifting the click point
        # or drawing the entire arrow outside our own widget.
        parent=self.parentWidget()
        flips=(point.x()+self.width()-1>=parent.width(),
               point.y()+self.height()-1>=parent.height())
        if flips!=(self._flip_x,self._flip_y):
            self._flip_x,self._flip_y=flips
            self.update()
        pos=point-self.hotspot()
        if self.pos()!=pos:self.move(pos)
        # The marker remains topmost among the owned children. Raising it
        # for every mouse movement creates unnecessary stacking events.
        if self.isHidden():
            self.raise_();self.show()

    def paintEvent(self,event):
        p=QPainter(self);p.setRenderHint(QPainter.RenderHint.Antialiasing,True)
        if self._flip_x:p.translate(self.width()-1,0);p.scale(-1,1)
        if self._flip_y:p.translate(0,self.height()-1);p.scale(1,-1)
        p.setPen(self._arrow_pen);p.setBrush(self._arrow_brush)
        p.drawPolygon(self._arrow_polygon)
        p.end()


class _LocalCursorScope(QObject):
    """Event-only cursor for owned quick widgets; never an OS cursor override."""
    def __init__(self,widget,*,eligible=None):
        super().__init__(widget)
        self.widget=widget
        self.eligible=eligible or (lambda:True)
        self.marker=_LocalCursorMarker(widget)
        self._last_global=None
        self._saved_cursors={}
        self._watch_tree(widget)

    def _watch_tree(self,root):
        for child in (root,*root.findChildren(QWidget)):
            if child is self.marker or child.window() is not self.widget:
                continue
            if not child.hasMouseTracking():child.setMouseTracking(True)
            child.installEventFilter(self)
            if self._last_global is not None:
                self._blank_explicit(child)

    def _blank_explicit(self,child):
        # Inheriting children already see the root's local BlankCursor.
        # Preserve explicit child cursors (e.g. a list viewport) on leave.
        if child not in self._saved_cursors and (
                child is self.widget or child.testAttribute(Qt.WidgetAttribute.WA_SetCursor)):
            self._saved_cursors[child]=child.cursor()
            child.setCursor(Qt.CursorShape.BlankCursor)

    def _clear(self):
        if self._last_global is None and not self._saved_cursors and self.marker.isHidden():return
        self._last_global=None
        self.marker.hide()
        saved,self._saved_cursors=self._saved_cursors,{}
        for child,cursor in saved.items():
            try:child.setCursor(cursor)
            except RuntimeError:pass  # A transient owned child may have been deleted.

    def _place(self,global_point):
        point=self.widget.mapFromGlobal(global_point)
        if not self.widget.isVisible() or not self.widget.rect().contains(point) or not self.eligible():
            self._clear()
            return
        if self._last_global is None:
            # Blank only this widget tree, only while the painted cursor is
            # visible. Native cursor remains the fallback before an enter.
            for child in (self.widget,*self.widget.findChildren(QWidget)):
                if child is not self.marker and child.window() is self.widget:
                    self._blank_explicit(child)
        self._last_global=QPoint(global_point)
        self.marker.place_at(point)

    def eventFilter(self,watched,event):
        t=event.type()
        if watched is self.widget and t in (QEvent.Type.Hide,QEvent.Type.Close,
                QEvent.Type.Leave,QEvent.Type.WindowDeactivate):
            self._clear()
        elif t==QEvent.Type.ChildPolished:
            child=event.child()
            if isinstance(child,QWidget) and child is not self.marker:
                self._watch_tree(child)
                if self.marker.isVisible():self.marker.raise_()
        elif t==QEvent.Type.CursorChange and self._last_global is not None:
            # Qt-owned child controls may set a cursor on hover. Keep the
            # latest explicit choice for restoration, without a second arrow.
            if (watched.testAttribute(Qt.WidgetAttribute.WA_SetCursor)
                    and watched.cursor().shape()!=Qt.CursorShape.BlankCursor):
                self._saved_cursors[watched]=watched.cursor()
                watched.setCursor(Qt.CursorShape.BlankCursor)
        elif watched is self.widget and t in (QEvent.Type.Move,QEvent.Type.Resize):
            # A menu reflow under a stationary pointer must keep the hotspot
            # aligned or restore the native cursor if the pointer is outside.
            if self._last_global is not None:self._place(self._last_global)
        elif t in (QEvent.Type.Enter,QEvent.Type.MouseMove,QEvent.Type.MouseButtonPress,
                   QEvent.Type.MouseButtonRelease,QEvent.Type.Wheel):
            position=getattr(event,"globalPosition",None)
            if callable(position):self._place(position().toPoint())
        return False


def _configure_quick_cursor(widget):
    # Keep the software-compatible pointer by default until native cursor
    # visibility is verified in game. Explicit 0 retains the native option.
    widget.setCursor(Qt.CursorShape.ArrowCursor)
    if os.environ.get("AP_QUICK_PANEL_SOFT_CURSOR","1")=="1":
        widget._local_cursor_scope=_LocalCursorScope(widget)


class _QuickButton(QPushButton):
    def __init__(self,owner):
        super().__init__("StarAtlas ▾" if owner.global_menu else "필터 · 설정",None)
        self.controller=owner
        self.setWindowFlags(FLAGS)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setAccessibleName("StarAtlas 게임 메뉴" if owner.global_menu else "지도 필터 및 빠른 설정")
        self.setToolTip("지도·경로·표시·기록 바로 열기" if owner.global_menu else "지도 위 설정 바로 열기")
        self.clicked.connect(owner.toggle)
        self.direct_buttons={}
        self._direct_caption=None
        self._direct_mode=False
        self.points_button=None
        self._points_icons={}
        if not owner.global_menu:
            child=QToolButton(self)
            child.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            child.setCheckable(True)
            child.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            child.setStyleSheet(desktop_qss("QToolButton{font-family:@UI_FONT@;color:#261C09;background:#F3C66E;border:2px solid #F3C66E;border-radius:5px;padding:3px 7px;font-weight:700;} QToolButton:checked{color:#102922;background:#73E6BD;border-color:#A5F7D8;} QToolButton:hover{border-color:#FFFFFF;}"))
            self._points_icons={enabled:self.direct_icon("points_on" if enabled else "points_off") for enabled in (True,False)}
            child.clicked.connect(lambda _=False:owner.action("points"))
            self.points_button=child
        if owner.global_menu:
            layout=QVBoxLayout(self);layout.setContentsMargins(3,3,3,3);layout.setSpacing(2)
            row=QHBoxLayout();row.setContentsMargins(0,0,0,0);row.setSpacing(3)
            layout.addLayout(row)
            self._short_names={"map":"지도","filter":"수집·탐험","routes":"경로","position":"알림 위치","visibility":"숨기기","menu":"더 보기","collapse":"접기"}
            for key,title in (("map","지도 열기 / 닫기"),("filter","수집·탐험"),("routes","경로"),("position","알림 위치 이동"),("visibility","게임 표시 숨기기 · 트레이에서 복원"),("menu","더 보기"),("collapse","게임 메뉴 접기")):
                child=QToolButton(self);child.setFixedSize(34,34);child.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                child.setAccessibleName(title);child.setToolTip(title)
                child.setStyleSheet(desktop_qss("QToolButton{font-family:@UI_FONT@;color:#EAF2F4;background:#253741;border:1px solid #56717B;border-radius:5px;padding:3px;} QToolButton:hover{background:#365B60;border-color:#7ED1B4;}"))
                child.setIcon(self.direct_icon(key));child.setIconSize(QSize(22,22))
                child.clicked.connect(lambda _=False,k=key:self._direct_click(k))
                child.installEventFilter(self)
                self.direct_buttons[key]=child;row.addWidget(child)
            self._direct_caption=QLabel(self)
            self._direct_caption.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._direct_caption.setFixedHeight(18)
            self._direct_caption.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self._direct_caption.setStyleSheet(desktop_qss("QLabel{font-family:@UI_FONT@;font-size:12px;font-weight:600;color:#EFF8F5;background:transparent;border:0;}"))
            layout.addWidget(self._direct_caption)
            self._direct_caption.hide()
        self.setFixedSize(108 if owner.global_menu else 100,30)
        if owner.global_menu:self.apply_mode(owner.launcher_mode)
        self.setStyleSheet(desktop_qss("QPushButton{font-family:@UI_FONT@;font-size:13px;background:@UI_BUTTON@;color:#EAF2F4;border:1px solid @UI_ACCENT@;border-radius:6px;padding:3px;} QPushButton:hover{background:@UI_HOVER@;}"))
        if self.points_button is not None:self.apply_map_toolbar()
        _configure_quick_cursor(self)

    def apply_map_toolbar(self):
        from .ui_text_scale import current_scale
        from .font_ko import ko_font
        scale=current_scale()
        view=getattr(self.controller,"view",None)
        available=max(1,view.logical[2]-16) if view is not None else 1000
        key=(scale,available)
        if getattr(self,"_map_scale",None)==key:return
        self._map_scale=key
        font=ko_font();font.setPixelSize(max(13,round(13*scale/100)));self.setFont(font)
        child=self.points_button
        child.setFont(font)
        icon_side=max(18,round(20*scale/100))
        side=max(36,self.fontMetrics().height()+14,icon_side+12)
        filter_width=self.fontMetrics().horizontalAdvance("필터 · 설정")+22
        def label_width(labels):
            return max(self.fontMetrics().horizontalAdvance(t) for t in labels)
        points_width=label_width(("지점·경로 숨기기","지점·경로 다시 표시"))+icon_side+24
        self._short_points=points_width>available
        child.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        if self._short_points:
            text_width=label_width(("지점·경로 끄기","지점·경로 켜기"))
            points_width=text_width+icon_side+24
            if points_width>available:
                child.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
                points_width=text_width+20
        gap=6
        stacked=filter_width+gap+points_width>available
        if stacked:
            # Keep the existing map panel's minimum usable height on small viewports.
            side=max(32,self.fontMetrics().height()+8,icon_side+6)
        child_width=min(points_width,available) if stacked else points_width
        child.setFixedSize(child_width,side)
        child.setIconSize(QSize(icon_side,icon_side))
        if stacked:
            width=min(available,max(filter_width,child_width))
            height=side*2+gap
            child.move((width-child_width)//2,side+gap)
            padding=f"text-align:center;padding-bottom:{side+gap}px;"
        else:
            width=filter_width+gap+child_width
            height=side
            child.move(width-child_width-1,0)
            padding=f"text-align:left;padding-left:8px;padding-right:{child_width+gap}px;"
        self.setFixedSize(width,height)
        self.setStyleSheet(desktop_qss("QPushButton{font-family:@UI_FONT@;background:@UI_BUTTON@;color:#EAF2F4;border:1px solid @UI_ACCENT@;border-radius:6px;"+padding+"} QPushButton:hover{background:@UI_HOVER@;}"))

    def sync_points(self,enabled):
        if self.points_button is None:return
        b=self.points_button;enabled=bool(enabled)
        b.setChecked(enabled)
        icon=self._points_icons[enabled]
        if b.icon().cacheKey()!=icon.cacheKey():b.setIcon(icon)
        if getattr(self,"_short_points",False):
            text="지점·경로 끄기" if enabled else "지점·경로 켜기"
        else:
            text="지점·경로 숨기기" if enabled else "지점·경로 다시 표시"
        if b.text()!=text:b.setText(text)
        state="켜짐" if enabled else "꺼짐"
        action="끄기" if enabled else "켜기"
        b.setAccessibleName("M 지도 지점·경로 표시 "+state)
        b.setToolTip("M 지도 지점·경로 표시 "+action+" · 개별 필터와 경로 기록은 유지합니다.")

    def _direct_click(self,key):
        self._hide_caption()
        self.controller.direct_action(key)

    def _show_caption(self,child):
        # The native tooltip already exposes the localized name. Never resize
        # the toolbar during hover; named mode has permanent in-button labels.
        return

    def _hide_caption(self):
        if self._direct_caption is not None:self._direct_caption.hide()

    def eventFilter(self,watched,event):
        return super().eventFilter(watched,event)

    def hideEvent(self,event):
        self._hide_caption()
        super().hideEvent(event)

    @staticmethod
    def direct_icon(key):
        pix=QPixmap(24,24);pix.fill(Qt.GlobalColor.transparent)
        p=QPainter(pix);p.setRenderHint(QPainter.RenderHint.Antialiasing)
        pen=QPen(QColor("#EAF2F4"),1.8);pen.setCapStyle(Qt.PenCapStyle.RoundCap);pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin);p.setPen(pen)
        if key=="map":
            p.drawPolygon(QPolygonF([QPointF(3,6),QPointF(9,3),QPointF(15,6),QPointF(21,3),QPointF(21,18),QPointF(15,21),QPointF(9,18),QPointF(3,21)]));p.drawLine(9,3,9,18);p.drawLine(15,6,15,21)
        elif key in ("points_on","points_off"):
            # Same pin silhouette; slash denotes hidden without relying on color.
            p.drawEllipse(7,3,10,10)
            p.drawLine(7,9,12,21);p.drawLine(17,9,12,21)
            p.drawEllipse(10,6,4,4)
            if key=="points_off":
                p.setPen(QPen(QColor("#253741"),4.0));p.drawLine(3,3,21,21)
                p.setPen(pen);p.drawLine(3,3,21,21)
        elif key=="visibility":
            p.drawPolygon(QPolygonF([QPointF(2,12),QPointF(7,7),QPointF(12,5),QPointF(17,7),QPointF(22,12),QPointF(17,17),QPointF(12,19),QPointF(7,17)]))
            p.drawEllipse(9,9,6,6)
            p.setPen(QPen(QColor("#253741"),4.5));p.drawLine(3,3,21,21)
            p.setPen(pen);p.drawLine(3,3,21,21)
        elif key=="filter":
            p.drawPolygon(QPolygonF([QPointF(3,4),QPointF(21,4),QPointF(14,12),QPointF(14,19),QPointF(10,21),QPointF(10,12)]))
        elif key=="routes":
            p.drawEllipse(3,16,5,5);p.drawEllipse(16,3,5,5);p.drawLine(8,18,12,12);p.drawLine(12,12,18,8)
        elif key=="position":
            p.drawLine(4,12,20,12);p.drawLine(12,4,12,20)
            for a,b,c in (((4,12),(7,9),(7,15)),((20,12),(17,9),(17,15)),((12,4),(9,7),(15,7)),((12,20),(9,17),(15,17))):
                p.drawLine(*a,*b);p.drawLine(*a,*c)
        elif key=="collapse":
            p.drawLine(5,9,19,9);p.drawLine(8,14,12,18);p.drawLine(12,18,16,14)
        else:
            for y in (6,12,18):p.drawLine(5,y,19,y)
        p.end();return QIcon(pix)

    def apply_mode(self,mode,*,narrow=False):
        self._hide_caption()
        from .ui_text_scale import current_scale
        from .font_ko import ko_font
        direct=mode in ("named","icon") and not narrow and bool(self.direct_buttons)
        self._direct_mode=direct
        named=mode=="named"
        px=max(12,round(13*current_scale()/100))
        for key,child in self.direct_buttons.items():
            child.setVisible(direct)
            if not direct:continue
            child.setText(self._short_names[key] if named else "")
            child.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon if named else Qt.ToolButtonStyle.ToolButtonIconOnly)
            font=ko_font();font.setPixelSize(px);child.setFont(font)
            width=max(48,child.fontMetrics().horizontalAdvance(self._short_names[key])+14) if named else 34
            child.setFixedSize(width,30+child.fontMetrics().height()+9 if named else 34)
        if direct:
            self.setIcon(QIcon());self.setText("")
            self.setFixedSize(sum(b.width() for b in self.direct_buttons.values())+3*(len(self.direct_buttons)-1)+6,max(b.height() for b in self.direct_buttons.values())+6)
        elif mode=="collapsed":
            self.setIcon(QIcon());self.setText("메뉴 ▸");self.setFixedSize(max(84,px*6),34)
        elif mode=="icon":
            self.setIcon(self.direct_icon("menu"));self.setIconSize(QSize(24,24));self.setText("");self.setFixedSize(44,40)
        else:
            self.setIcon(QIcon());self.setText("메뉴 ▾" if mode=="named" else "StarAtlas ▾");self.setFixedSize(108,34)

class _FilterList(QListWidget):
    """A row is a checkbox target; native scrolling remains on the list."""
    def mousePressEvent(self,event):
        point=event.position().toPoint()
        item=self.itemAt(point)
        self._pressed_row=None
        if event.button()==Qt.MouseButton.LeftButton and item is not None:
            self.setCurrentItem(item)
            self._pressed_row=(self.indexFromItem(item),point)
            event.accept();return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self,event):
        pressed=getattr(self,"_pressed_row",None)
        self._pressed_row=None
        if event.button()==Qt.MouseButton.LeftButton and pressed is not None:
            point=event.position().toPoint()
            item=self.itemAt(point)
            if (item is not None and self.indexFromItem(item)==pressed[0]
                    and (point-pressed[1]).manhattanLength()<QApplication.startDragDistance()):
                item.setCheckState(Qt.CheckState.Unchecked if item.checkState()==Qt.CheckState.Checked else Qt.CheckState.Checked)
            event.accept();return
        super().mouseReleaseEvent(event)


class _Panel(QWidget):
    def __init__(self,owner):
        super().__init__(None,FLAGS)
        self.controller=owner
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setStyleSheet(desktop_qss("""
            QWidget { font-family:@UI_FONT@; font-size:13px; background:#17252D; color:#EAF2F4; }
            QLabel#quickTitle { font-size:14px; font-weight:600; }
            QPushButton { background:@UI_BUTTON@; color:#EAF2F4; border:1px solid @UI_BORDER@; border-radius:5px; padding:6px; text-align:left; }
            QPushButton:hover { background:@UI_HOVER@; border-color:@UI_FOCUS@; }
            QPushButton:pressed { background:@UI_PRESSED@; }
            QPushButton:checked { background:@UI_SELECTED@; border-color:@UI_ACCENT@; }
            QPushButton:disabled { background:@UI_DISABLED@; color:@UI_DISABLED_INK@; border-color:@UI_DISABLED_BORDER@; }
            QScrollArea { border:0; }
            QScrollBar:vertical { width:10px; background:#17252D; }
            QScrollBar::handle:vertical { background:@UI_SCROLL@; min-height:20px; border-radius:4px; }
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical { height:0; }
        """))
        col=QVBoxLayout(self);col.setContentsMargins(6,6,6,6);col.setSpacing(4)
        header=QHBoxLayout();col.addLayout(header)
        self.title=QLabel("StarAtlas" if owner.global_menu else "지도 설정")
        self.title.setObjectName("quickTitle")
        header.addWidget(self.title,1)
        self.close_button=QPushButton("×");self.close_button.setFixedSize(26,24)
        self.close_button.setAccessibleName("지도 설정 닫기")
        self.close_button.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.close_button.clicked.connect(owner.close_panel);header.addWidget(self.close_button)
        self.scroll=QScrollArea()
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.verticalScrollBar().setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setMinimumHeight(0)
        self.body=QWidget()
        self.scroll.setWidget(self.body)
        col.addWidget(self.scroll,1)
        body_layout=QVBoxLayout(self.body)
        body_layout.setContentsMargins(0,0,0,0)
        body_layout.setSpacing(4)
        body_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.body_layout=body_layout
        self.toolbar=QWidget(self.body)
        self.toolbar_layout=QGridLayout(self.toolbar)
        self.toolbar_layout.setContentsMargins(0,0,0,0);self.toolbar_layout.setSpacing(4)
        body_layout.addWidget(self.toolbar)
        self.toolbar.hide();self._toolbar_active=False
        self.toolbar_icons={}
        self.actions={}
        rows=tuple(FLOAT_LABELS.items()) if owner.global_menu else (("stop","■ 경로 중지"),("filter","◈ 지도 필터"),("notice","◉ 알림"),("visibility","◉ 게임 표시 숨기기"),("position","↔ 알림 위치"),("settings","⚙ 전체 설정"))
        for key,label in rows:
            btn=QPushButton(label);btn.setAccessibleName(label if owner.global_menu else label[2:]);btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda checked=False,k=key:owner.action(k))
            if key=="supportlog":btn.setToolTip("이미지 없이 로그 ZIP을 저장합니다. 자동 전송되지 않아요.")
            if key=="visibility":btn.setToolTip("인식과 진행 기록 유지 · 트레이 또는 제어판에서 복원")
            if key=="menu_hide":btn.setToolTip("게임 메뉴만 숨깁니다. 표시 설정이나 트레이에서 다시 켤 수 있어요.")
            body_layout.addWidget(btn);self.actions[key]=btn
        self.filter_recovery_note=QLabel("지역은 설정에서 선택")
        self.filter_recovery_note.setWordWrap(True)
        self.filter_recovery_note.setAccessibleName("전체 지도 표시 설정에서 지역을 선택할 수 있습니다.")
        body_layout.insertWidget(body_layout.indexOf(self.actions["filter"])+1,self.filter_recovery_note)
        self.filter_recovery_note.hide()
        self.filter_box=QWidget();col.addWidget(self.filter_box,1)
        fc=QVBoxLayout(self.filter_box);fc.setContentsMargins(0,0,0,0);fc.setSpacing(4)
        tabs=QHBoxLayout();fc.addLayout(tabs);self.filter_tabs={}
        for key,label in (("groups","지점 종류"),("kibo","키보"),("collect","채집물")):
            btn=QPushButton(label);btn.setCheckable(True);btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda checked=False,k=key:owner.filter_tab(k))
            tabs.addWidget(btn,1);self.filter_tabs[key]=btn
        self.filter_title=QLabel("");self.filter_title.setAccessibleName("선택 수와 적용 방식")
        fc.addWidget(self.filter_title)
        self.filter_list=_FilterList();self.filter_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.filter_list.setAccessibleName("지도에 표시할 항목")
        self.filter_list.setMinimumHeight(26);self.filter_list.setMaximumHeight(240)
        self.filter_list.setVerticalScrollMode(QListWidget.ScrollMode.ScrollPerPixel)
        self.filter_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.filter_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.filter_list.setStyleSheet(desktop_qss("""
            QListWidget { background:#192630; color:#EDF3F6; }
            QListWidget::item { min-height:24px; padding:3px; }
            QListWidget::item:selected { background:@UI_SELECTED@; color:white; }
            QListWidget::indicator { width:15px; height:15px; border:1px solid #7F929B; border-radius:3px; background:#111D26; }
            QListWidget::indicator:checked { background:@UI_ACCENT@; border-color:@UI_ACCENT@; image:url("@UI_CHECK@"); }
        """))
        self._filter_list_style=self.filter_list.styleSheet()
        self.filter_list.itemChanged.connect(owner.filter_item_changed);fc.addWidget(self.filter_list,1)
        bulk=QHBoxLayout();fc.addLayout(bulk);self.filter_bulk_buttons={}
        for key,label,fn in (("all","모두 선택",lambda:owner.filter_bulk(True)),("none","모두 해제",lambda:owner.filter_bulk(False))):
            btn=QPushButton(label);btn.setFocusPolicy(Qt.FocusPolicy.NoFocus);btn.clicked.connect(fn);bulk.addWidget(btn,1)
            btn.setToolTip("현재 목록만 "+("모두 선택" if key=="all" else "모두 해제")+"합니다. 다른 지역·종류는 유지합니다.")
            btn.setAccessibleName("현재 목록 "+label)
            self.filter_bulk_buttons[key]=btn
        # Keep all four actions outside the scrolling list, even in a short
        # viewport. The existing two bulk actions and two exit actions share
        # one row, without adding another control.
        bulk.addSpacing(4)
        self.filter_back=QPushButton("뒤로");self.filter_apply=QPushButton("적용")
        for btn,fn in ((self.filter_back,owner.close_filter),(self.filter_apply,owner.apply_filter)):
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus);btn.clicked.connect(fn);bulk.addWidget(btn,1)
        self.filter_apply.setObjectName("filterApply")
        self.filter_box.hide();self.setFixedWidth(236 if owner.global_menu else 180)
        _configure_quick_cursor(self)

    def use_toolbar(self,active):
        active=bool(active and self.controller.global_menu)
        if self._toolbar_active==active:return
        self._toolbar_active=active
        keys=tuple(key for key,_ in FLOAT_MENU_PAGES["home"])
        for i,key in enumerate(keys):
            b=self.actions[key]
            if active:
                self.body_layout.removeWidget(b)
                self.toolbar_layout.addWidget(b,i//3,i%3)
                b.setMinimumHeight(36)
                b.setStyleSheet("padding:4px;text-align:center;")
            else:
                self.toolbar_layout.removeWidget(b)
                self.body_layout.addWidget(b)
                b.setMinimumHeight(0);b.setStyleSheet("")
                b.setIcon(QIcon());b.setText(FLOAT_LABELS[key])
        self.toolbar.setVisible(active)
        self.body_layout.invalidate()

    def sizeHint(self):
        # QScrollArea's cached hint does not follow menu pages. Calculate from
        # the visible body contents; the controller caps this to the viewport.
        if not self.filter_box.isHidden():
            body=self.filter_box.layout().sizeHint()
            return QSize(self.width(),12+self.close_button.height()+4+body.height())
        body=self.body.layout().sizeHint()
        return QSize(self.width(),12+24+4+max(32,body.height()))

    def show_filter_page(self,view,scale):
        # Snapshot the app's text preference on explicit open, no periodic
        # font/style or geometry updates and no new persisted setting.
        px=round(13*scale/100)
        self.filter_box.setStyleSheet(desktop_qss(f"""
            QWidget {{font-family:@UI_FONT@; font-size:{px}px;}}
            QPushButton {{padding:3px 5px;text-align:center;}}
            QPushButton#filterApply:enabled {{background:@UI_ACCENT@;color:@UI_ACCENT_INK@;font-weight:600;}}
            QPushButton#filterApply:enabled:hover {{background:@UI_ACCENT_HOVER@;}}
        """))
        self.title.setStyleSheet(f"font-size:{round(14*scale/100)}px;")
        self.close_button.setFixedSize(max(26,px+12),max(24,px+10))
        self.close_button.setStyleSheet(f"font-size:{px}px;padding:0;text-align:center;")
        self.filter_list.setMinimumHeight(max(26,px+10))
        self.filter_list.setMaximumHeight(round(180*scale/100))
        self.filter_list.setStyleSheet(self._filter_list_style
            .replace("min-height:24px",f"min-height:{max(24,px+8)}px"))
        # A single fixed-width popup bounded by the existing viewport gate.
        self.setFixedWidth(min(view.logical[2],280+round(80*(scale-100)/50)))
        self.scroll.hide();self.filter_box.show()

    def hide_filter_page(self):
        self.filter_box.hide();self.scroll.show()
        self.title.setStyleSheet("");self.close_button.setStyleSheet("")
        self.close_button.setFixedSize(26,24)
        self.setFixedWidth(236 if self.controller.global_menu else 180)

    def show_filter_recovery(self,view,scale):
        # Reuse the original filter action, not a second filter or dialog.
        # Only explicit follow-up click opens the existing full settings page.
        self.use_toolbar(False)
        px=round(13*scale/100)
        self.title.setText("필터 공간 부족")
        self.title.setStyleSheet(f"font-size:{px}px;")
        self.setFixedWidth(min(view.logical[2],max(236,2*px+260)))
        for key,button in self.actions.items():button.setVisible(key=="filter")
        button=self.actions["filter"]
        button.setIcon(QIcon())
        button.setText("전체 지도 표시 설정")
        button.setAccessibleName("전체 지도 표시 설정 열기")
        button.setToolTip("현재 지역에 한정되지 않는 기존 표시 설정을 엽니다. 설정에서 지역을 선택할 수 있습니다.")
        button.setStyleSheet(f"font-size:{px}px;padding:4px;text-align:center;")
        self.filter_recovery_note.setStyleSheet(f"font-size:{px}px;")
        self.filter_recovery_note.show()
        self.reset_scroll()

    def hide_filter_recovery(self):
        self.filter_recovery_note.hide()
        button=self.actions["filter"]
        button.setStyleSheet("")
        button.setText(FLOAT_LABELS["filter"] if self.controller.global_menu else "◈ 지도 필터")
        button.setAccessibleName("표시 항목" if self.controller.global_menu else "지도 필터")
        button.setToolTip("")
        self.title.setStyleSheet("")
        self.setFixedWidth(236 if self.controller.global_menu else 180)
        if not self.controller.global_menu:
            self.title.setText("지도 설정")
            for action in self.actions.values():action.show()

    def reset_scroll(self):
        self.scroll.verticalScrollBar().setValue(0)

class MapQuickTools(QObject):
    def __init__(self,hub,read_view=read_bound_viewport,read_foreground=foreground_hwnd,clock=time.perf_counter,*,global_menu=False,capture_guard=False):
        super().__init__(hub)
        self.hub=hub;self.read_view=read_view;self.read_foreground=read_foreground;self.clock=clock
        self.global_menu=bool(global_menu);self.menu_page="home";self._capture_ready=None
        self._capture_guard=bool(global_menu or capture_guard);self._scene_visibility=SceneVisibility()
        self.launcher_mode=load_game_menu_mode() if self.global_menu else "label"
        self._last_expanded_mode=self.launcher_mode if self.launcher_mode in ("named","icon") else "named"
        self.view=None;self.snapshot=None;self.button=None;self.panel=None
        self._display_panel_pending=None
        self.last_notice="brief"
        self.filter_draft=None;self.filter_context=None;self.filter_kind="groups";self.filter_intent={};self.panel_context=None
        self._filter_recovery=False
        self._last_visibility_reason=None;self._last_visibility_log=None
        self._workspace_pending=None
        self._workspace_timer=QTimer(self);self._workspace_timer.setSingleShot(True)
        self._workspace_timer.timeout.connect(self._run_workspace_action)
        QApplication.instance().aboutToQuit.connect(self.dispose)
    def set_launcher_mode(self,mode):
        if not self.global_menu or mode not in MODES:return False
        if mode!=self.launcher_mode and not save_game_menu_mode(mode):return False
        self.launcher_mode=mode
        if mode in ("named","icon"):self._last_expanded_mode=mode
        self._direct_layout_key=None
        self.close_panel()
        if self.button is not None and mode!="hidden":self.button.apply_mode(mode)
        if mode=="hidden":self.hide()
        elif self.snapshot is not None:self.refresh(self.snapshot)
        callback=getattr(self.hub,"refresh_game_menu_mode",None)
        if callable(callback):callback()
        return True
    def _eligibility(self,snap):
        if self._workspace_pending is not None:return None,"workspace-pending"
        if self.global_menu and self.launcher_mode=="hidden":return None,"launcher-hidden"
        if not self.global_menu and not getattr(self.hub.db,"overlay_enabled",False):return None,"overlay-disabled"
        if getattr(self.hub,"_alert_drag_editor",None) is not None:return None,"drag-editor"
        if snap is None or not getattr(snap,"window_found",False) or not getattr(snap,"window_hwnd",0):
            return None,"no-bound-window"
        if self.global_menu:
            now=self.clock()
            self._scene_visibility.sample(snap,now)
            if now<self._scene_visibility.native_map_until:return None,"confirmed-map"
            if display_hidden(self.hub.db):return None,"display-hidden"
            # Navigation/settings are not pixel-derived. A stale vision frame
            # does not invalidate a currently bound, visible foreground window.
            # Keep capture identity and real OS viewport checks below.
            capture=getattr(getattr(self.hub,"engine",None),"capture",None)
            if capture is not None and (getattr(capture,"last_hwnd",0)!=snap.window_hwnd
                    or not capture.binding_current()):
                return None,"binding-changed"
        else:
            if display_hidden(self.hub.db):return None,"display-hidden"
            if getattr(snap,"mode",None)!="big_map":return None,"not-big-map"
            if getattr(snap,"big_map_view",None) is None:return None,"no-map-view"
            if getattr(snap,"big_map_hold_frame",False):return None,"map-hold"
            if not confirmed_big_map(snap,self.clock()):return None,"stale-frame"
        fg=self.read_foreground()
        if fg is None:return None,"foreground-unavailable"
        allowed={snap.window_hwnd}
        if self.global_menu:
            provider=getattr(self.hub,"floating_overlay_hwnd",None)
            if callable(provider):allowed.add(provider())
            dialog=getattr(self.hub,"_native_map_dialog",None)
            for widget in (self.button,self.panel,dialog if dialog is not None and getattr(dialog,"_floating",False) else None):
                if widget is not None and widget.isVisible():
                    try:allowed.add(int(widget.winId()))
                    except (RuntimeError,AttributeError):pass
        if fg not in allowed:return None,"foreground-mismatch"
        view=self.read_view(snap.window_hwnd)
        # Keep strict original client geometry/foreground gate.
        if view is None:return None,"viewport-unavailable"
        if tuple(view.physical)!=tuple(snap.viewport_screen_rect):return None,"viewport-mismatch"
        return view,"eligible"
    def _eligible(self,snap):
        return self._eligibility(snap)[0]
    def _log_visibility(self,reason):
        self._ls_visibility_reason=reason
        # Use existing refresh cadence. Only log a changed outcome, at most once
        # every two seconds; Qt visibility is not a claim of screen compositing.
        now=self.clock()
        if reason==self._last_visibility_reason:return
        if self._last_visibility_log is not None and now-self._last_visibility_log<VISIBILITY_LOG_INTERVAL:return
        self._last_visibility_reason=reason;self._last_visibility_log=now
        log.info("map_quick_tools visibility=%s",reason)
    def _ensure(self):
        if self.button is None:
            self.button=_QuickButton(self);self.panel=_Panel(self)
        if self._capture_guard and self._capture_ready is None:
            from .floating_map import apply_capture_policy
            allow=bool(getattr(getattr(self.hub,"capture_preference",None),"allow_capture",False))
            for widget in (self.button,self.panel):widget.winId()
            self._capture_ready=all(apply_capture_policy(w,allow) for w in (self.button,self.panel))
    def refresh(self,snap):
        self.snapshot=snap
        view,reason=self._eligibility(snap)
        if view is None:
            if reason=="display-hidden":
                if self._display_panel_pending is None:
                    self._display_panel_pending=bool(self.panel is not None and self.panel.isVisible())
                if self.button is not None:self.button.hide()
                if self.panel is not None:self.panel.hide()
            else:self.hide()
            self._log_visibility(reason);return
        if self.view is not None and self.view!=view:
            self.hide();self._log_visibility("viewport-changed");return
        if (self.filter_draft is not None and self._filter_context(snap)!=self.filter_context) or (self.panel_context is not None and self._filter_context(snap)!=self.panel_context):
            self.hide();self._ls_visibility_reason="context-changed";return
        self.view=view
        self._ensure()
        if self._capture_guard and not self._capture_ready:
            self.hide();self._log_visibility("capture-policy-failed");return
        self._update_labels()
        if self.global_menu:
            from .ui_text_scale import current_scale
            scale=current_scale()
            # Prefer the user's named presentation when it actually fits.
            # If labels cannot fit, keep all seven actions directly reachable
            # as icons before falling back to the existing single launcher.
            # This is an ephemeral layout choice, never a preference write.
            w,h=view.logical[2:]
            key=(self.launcher_mode,w,h,scale)
            if getattr(self,"_direct_layout_key",None)!=key:
                mode=self.launcher_mode
                self.button.apply_mode(mode)
                def fits():
                    return self.button.width()+16<=w and h-self.button.height()-16>=80
                if mode=="named" and not fits():
                    self.button.apply_mode("icon")
                if mode in ("named","icon") and not fits():
                    self.button.apply_mode(mode,narrow=True)
                self._direct_layout_key=key
        rects=quick_rects(view,(self.button.width(),self.button.height()),(self.panel.width(),self.panel.sizeHint().height()))
        if rects is None:self.hide();self._log_visibility("insufficient-geometry");return
        if self.button.geometry()!=rects[0]:self.button.setGeometry(rects[0])
        if self.panel.geometry()!=rects[1]:self.panel.setGeometry(rects[1])
        if not self.button.isVisible():self.button.show()
        if self._display_panel_pending:
            self.panel.show()
        self._display_panel_pending=None
        if self._capture_guard:
            from .floating_map import keep_above_game
            provider=getattr(self.hub,"floating_overlay_hwnd",lambda:0)
            engine=getattr(self.hub,"engine",None)
            keep_above_game(self.button,engine,provider())
            if self.panel.isVisible():keep_above_game(self.panel,engine,provider())
        self._log_visibility("qt-visible" if self.button.isVisible() else "qt-not-visible")
    def _update_labels(self):
        if self.panel is None:return
        gps=self.hub.gps.get_snapshot()
        if not self.global_menu:
            self.button.apply_map_toolbar()
            self.button.sync_points(self.hub.db.overlay_bigmap_enabled)
        if self.filter_draft is not None or self._filter_recovery:return
        if self.global_menu:
            keys={k for k,_ in FLOAT_MENU_PAGES[self.menu_page]}
            toolbar=self.menu_page=="home" and self.launcher_mode in ("named","icon")
            self.panel.use_toolbar(toolbar)
            active=bool(getattr(gps,"active",False))
            for key,button in self.panel.actions.items():
                button.setVisible(key in keys)
                button.setEnabled(key not in ("pause","skip","stop") or active)
            self.panel.title.setText({"home":"StarAtlas","routes":"경로 · 안내","display":"게임 화면 · 알림","records":"수집 기록"}[self.menu_page])
            self.panel.actions["pause"].setText("안내 계속" if getattr(gps,"paused",False) else "안내 일시정지")
            dialog=getattr(self.hub,"_native_map_dialog",None)
            self.panel.actions["map"].setText("지도 숨기기" if dialog is not None and getattr(dialog,"floating_requested",dialog.isVisible()) else "지도 열기")
            for key,field in FLOAT_OPTIONS.items():
                self.panel.actions[key].setText(FLOAT_LABELS[key]+" · "+("켜짐" if getattr(self.hub.db,field,False) else "꺼짐"))
            opt=getattr(self.hub.db,"collectible_compass_options",None)
            self.panel.actions["collectible_ring"].setText(FLOAT_LABELS["collectible_ring"]+" · "+("켜짐" if opt is not None and opt.enabled else "꺼짐"))
            self.panel.actions["collectible_ring"].setEnabled(opt is not None)
            from .collectible_compass import MAP_MODE_LABELS
            self.panel.actions["collectible_map"].setText("지도 후보 · "+(MAP_MODE_LABELS[opt.map_mode] if opt is not None else "끄기"))
            self.panel.actions["collectible_map"].setEnabled(opt is not None and opt.enabled)
            self.panel.actions["collectible_map"].setToolTip("클릭하여 끄기 / 알만 / 선택한 종류 전환. 지도 후보는 실제 등장·획득 미확인.")
            mode=getattr(self.hub.db,"toast_display_mode","brief")
            if mode in ("brief","detail"):self.last_notice=mode
            self.panel.actions["notice"].setText("화면 알림 · "+("꺼짐" if mode=="off" else "켜짐"))
            self.panel.actions["menu_style"].setText("아이콘 메뉴로 변경" if self.launcher_mode in ("label","named") else "이름 있는 메뉴로 변경")
            if toolbar:
                # Same direct actions, short labels and native vector icons.
                from PyQt6.QtWidgets import QStyle
                labels={"map":"지도","filter":"수집·탐험","routes":"경로","display":"표시","records":"자동 체크","compact":"홈","recovery":"연결","supportlog":"로그","advanced":"설정"}
                icons={"map":"SP_DirIcon","filter":"SP_FileDialogDetailedView","routes":"SP_ArrowForward","display":"SP_DesktopIcon","records":"SP_FileDialogContentsView","compact":"SP_DirHomeIcon","recovery":"SP_BrowserReload","supportlog":"SP_DialogSaveButton","advanced":"SP_FileDialogInfoView"}
                for key in keys:
                    b=self.panel.actions[key]
                    if key not in self.panel.toolbar_icons:
                        self.panel.toolbar_icons[key]=b.style().standardIcon(getattr(QStyle.StandardPixmap,icons[key]))
                    if b.icon().cacheKey()!=self.panel.toolbar_icons[key].cacheKey():
                        b.setIcon(self.panel.toolbar_icons[key])
                    b.setText("닫기" if key=="map" and dialog is not None and getattr(dialog,"floating_requested",dialog.isVisible()) else labels[key])
                    if key not in ("supportlog",):b.setToolTip(FLOAT_LABELS[key])
            else:
                for key in (k for k,_ in FLOAT_MENU_PAGES["home"]):
                    self.panel.actions[key].setIcon(QIcon())
            for key in keys:
                button=self.panel.actions[key]
                if button.accessibleName()!=button.text():
                    button.setAccessibleName(button.text())
            return
        self.panel.actions["stop"].setVisible(bool(getattr(gps,"active",False) and callable(getattr(self.hub,"stop_current_guidance",None))))
        mode=getattr(self.hub.db,"toast_display_mode","brief")
        if mode in ("brief","detail"):self.last_notice=mode
        self.panel.actions["notice"].setText("◉ 알림 "+("꺼짐" if mode=="off" else "켜짐"))
    def direct_action(self,key):
        if self.view is None or self._eligible(self.snapshot)!=self.view:
            self.hide();return
        if key=="collapse":self.set_launcher_mode("collapsed");return
        if key=="menu":self.toggle();return
        if key=="visibility":
            self.hub.toggle_overlay_display();return
        self.close_panel()
        if key=="routes":
            self.panel_context=self._filter_context(self.snapshot)
            self.menu_page="routes";self.panel.reset_scroll();self.refresh(self.snapshot)
            if self.view is not None:self.panel.show();self.refresh(self.snapshot)
            return
        self.action(key)

    def toggle(self):
        if self.view is None or self._eligible(self.snapshot)!=self.view:
            self.hide();return
        if self.global_menu and self.launcher_mode=="collapsed":
            self.set_launcher_mode(self._last_expanded_mode);return
        if self.panel.isVisible():self.close_panel();return
        self.panel_context=self._filter_context(self.snapshot)
        if self.global_menu:self.menu_page="home"
        self._update_labels()
        self.panel.reset_scroll()
        self.refresh(self.snapshot)
        if self.view is None:return
        self.panel.show()
        if self.global_menu:self.refresh(self.snapshot)
    def close_panel(self):
        self._display_panel_pending=None
        # Explicit close/toggle only; moving back to game never discards a draft.
        self.close_filter(refresh=False);self._clear_filter_recovery();self.panel_context=None
        if self.global_menu:self.menu_page="home"
        if self.panel is not None:self.panel.hide()
    def _queue_workspace_action(self,key,callback):
        # A no-activate, topmost game menu is still processing a native click.
        # Do not show another QWidget while hiding this window in that event.
        if self._workspace_pending is not None:return
        self._workspace_pending=(key,callback)
        self.hide()
        log.info("Floating workspace queued: %s",key)
        self._workspace_timer.start(80)

    def _run_workspace_action(self):
        pending,self._workspace_pending=self._workspace_pending,None
        if pending is None:return
        key,callback=pending
        log.info("Floating workspace opening: %s",key)
        try:callback()
        except Exception:log.exception("Floating workspace failed: %s",key)
        else:log.info("Floating workspace opened: %s",key)

    def _restore_page(self,page):
        self.hub.restore()
        self.hub.select_page(page)

    def _restore_workspace(self,key):
        self.hub.restore()
        if key=="compact":self.hub.set_compact_home(True)
        elif key=="recovery":self.hub.open_tracking_recovery()
        else:self.hub.select_page("records" if key=="history" else "display")

    def action(self,key):
        # Revalidate at click time; never act on an expired map/changed viewport.
        if (self.view is None or self._eligible(self.snapshot)!=self.view
                or (self.panel_context is not None and self._filter_context(self.snapshot)!=self.panel_context)):
            self.hide();return
        if self._filter_recovery:
            if key=="filter":
                self._queue_workspace_action("filter-recovery",lambda:self._restore_page("layers"))
            return
        if key=="filter":
            self.open_filter();return
        if key=="visibility":
            self.hub.toggle_overlay_display();return
        if self.global_menu:
            if key in ("routes","display","records","back"):
                self.menu_page="home" if key=="back" else key
                self.panel.reset_scroll()
                self.refresh(self.snapshot);return
            if key=="collectible_ring":
                opt=getattr(self.hub.db,"collectible_compass_options",None)
                if opt is not None:self.hub.set_collectible_ring_enabled(not opt.enabled)
                self._update_labels();return
            if key=="collectible_map":
                opt=getattr(self.hub.db,"collectible_compass_options",None)
                if opt is not None and opt.enabled:
                    from .collectible_compass import MAP_MODES
                    self.hub.set_collectible_map_mode(MAP_MODES[(MAP_MODES.index(opt.map_mode)+1)%len(MAP_MODES)])
                self._update_labels();return
            if key in FLOAT_OPTIONS:
                field=FLOAT_OPTIONS[key]
                self.hub.set_option(field,not getattr(self.hub.db,field))
                self._update_labels();return
            if key=="map":
                self._queue_workspace_action("map",self.hub.toggle_floating_map);return
            if key=="pause":
                self.hub.toggle_route_pause();return
            if key=="skip":
                if getattr(self.hub.gps.get_snapshot(),"active",False):
                    self.hub.route_action(self.hub.gps.skip_current_waypoint)
                return
            direct={"planner":"open_ai_route_direct","saved":"open_saved_route_catalog",
                    "catalog":"open_public_route_catalog","editor":"open_native_route_editor",
                    "timer":"open_farm_timer","undo":"undo_auto","daily":"confirm_reset_daily"}
            if key in direct:
                self._queue_workspace_action(key,getattr(self.hub,direct[key]));return
            if key=="supportlog":
                self._queue_workspace_action(key,self.hub.export_support_logs);return
            if key=="menu_style":
                self.set_launcher_mode("icon" if self.launcher_mode in ("label","named") else "named");return
            if key=="menu_hide":
                self.set_launcher_mode("hidden");return
            if key in ("compact","recovery","advanced","history"):
                self._queue_workspace_action(key,lambda:self._restore_workspace(key));return
        if key=="stop":
            stop=getattr(self.hub,"stop_current_guidance",None)
            if callable(stop) and getattr(self.hub.gps.get_snapshot(),"active",False):stop()
        elif key=="points":
            self.hub.set_option("overlay_bigmap_enabled",not self.hub.db.overlay_bigmap_enabled)
            self._update_labels()
        elif key=="notice":
            current=getattr(self.hub.db,"toast_display_mode","brief")
            if current in ("brief","detail"):self.last_notice=current
            mode=self.last_notice if current=="off" else "off"
            self.hub.set_toast_display_mode(mode)
            self._update_labels()
        elif key=="position":
            self._queue_workspace_action(key,self.hub._open_alert_drag)
        elif key=="settings":
            self._queue_workspace_action(key,lambda:self._restore_page("layers"))
    def _filter_context(self,snap):
        return (getattr(self.hub.db,"profile_revision",None),None if self.global_menu else getattr(getattr(snap,"big_map_view",None),"area_id",None))
    def open_filter(self):
        if self._filter_recovery or self.view is None or self._eligible(self.snapshot)!=self.view:return
        from .database import FILTER_GROUPS
        from .localization_ko import category_label
        from .native_filter_picker import filter_rows
        state=self.hub.db.get_filter_state()
        self.filter_context=self._filter_context(self.snapshot)
        self.panel_context=self.filter_context
        self.filter_intent.clear()
        area=self.filter_context[1]
        self.filter_draft={kind:set(state[key]) for kind,key in
                           (("groups","active_groups"),("kibo","selected_kibo_species"),("collect","selected_collect_items"))}
        self.filter_rows={"groups":[(g["id"],category_label(g["label"])) for g in FILTER_GROUPS if g["id"] not in ("capturable_kibo","collect")]}
        for kind in ("kibo","collect"):
            self.filter_rows[kind]=[(r.raw,f"{r.label} · {r.count(area)}곳") for r in filter_rows(self.hub.db,kind) if r.count(area)>0]
        for btn in self.panel.actions.values():btn.hide()
        from .ui_text_scale import current_scale
        self.panel.show_filter_page(self.view,current_scale())
        self.panel.reset_scroll()
        self.panel.title.setText("표시 항목 · 전체" if self.global_menu else "표시 항목 · 이 지역")
        self.filter_tab("groups")
        self.panel.layout().activate()
        available=self.view.logical[3]-self.button.height()-16
        minimum=self.panel.minimumSizeHint()
        if minimum.height()>available or minimum.width()>self.panel.width():
            self.close_filter(refresh=False)
            self._filter_recovery=True
            self.panel.show_filter_recovery(self.view,current_scale())
            self.refresh(self.snapshot)
            return
        self.refresh(self.snapshot)
        if self.filter_draft is not None and self.view is not None:self.panel.show()
    def filter_tab(self,kind):
        if self.filter_draft is None or kind not in self.filter_rows:return
        self.filter_kind=kind
        self._filter_error=""
        # On explicit tab navigation, show the latest committed state with
        # this panel's own pending intent layered over it. No extra polling.
        field={"groups":"active_groups","kibo":"selected_kibo_species","collect":"selected_collect_items"}[kind]
        picked=set(self.hub.db.get_filter_state()[field])
        for raw,checked in self.filter_intent.get(kind,{}).items():
            if checked:picked.add(raw)
            else:picked.discard(raw)
        self.filter_draft[kind]=picked
        for key,btn in self.panel.filter_tabs.items():btn.setChecked(key==kind)
        listing=self.panel.filter_list;listing._pressed_row=None
        listing.blockSignals(True);listing.clear()
        choices=self.filter_draft[kind]
        for raw,label in self.filter_rows[kind]:
            item=QListWidgetItem(label);item.setData(Qt.ItemDataRole.UserRole,raw);item.setToolTip(label)
            item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if raw in choices else Qt.CheckState.Unchecked)
            listing.addItem(item)
        listing.blockSignals(False);self._filter_count()
    def _filter_count(self):
        if self.filter_draft is None:return
        raw={r[0] for r in self.filter_rows[self.filter_kind]}
        n=len(raw & self.filter_draft[self.filter_kind])
        pending=any(self.filter_intent.values())
        mode=("즉시 반영" if self.filter_kind=="groups" else
              "적용 필요" if self.filter_intent.get(self.filter_kind) else "적용 후 반영")
        text=f"{n}/{len(raw)} 선택 · {mode}"
        if pending and not self.filter_intent.get(self.filter_kind):text+=" · 적용 대기"
        self.panel.filter_title.setText(self._filter_error or text)
        self.panel.filter_title.setToolTip(text)
        self.panel.filter_apply.setEnabled(pending)
        self.panel.filter_apply.setToolTip("키보·채집물 선택을 함께 적용합니다." if pending else "적용할 키보·채집물 변경이 없습니다.")
        self.panel.filter_back.setText("취소" if pending else "뒤로")
        self.panel.filter_back.setToolTip("적용 전 키보·채집물 선택만 취소합니다. 지점 종류 변경은 유지됩니다.")
        # Even when the draft already matches, bulk clicks explicitly
        # choose every current row; do not disable an unchanged intent.
        for button in self.panel.filter_bulk_buttons.values():button.setEnabled(bool(raw))
        for kind,button in self.panel.filter_tabs.items():
            label={"groups":"지점 종류","kibo":"키보","collect":"채집물"}[kind]
            button.setText(label+(" •" if self.filter_intent.get(kind) else ""))
            button.setAccessibleName(label+(" · 적용 대기" if self.filter_intent.get(kind) else ""))
    def _filter_valid(self):
        return (self.filter_draft is not None and self.view is not None
                and self._eligible(self.snapshot)==self.view
                and self._filter_context(self.snapshot)==self.filter_context)
    def filter_item_changed(self,item):
        if not self._filter_valid():
            self.hide();return
        self._filter_error=""
        raw=item.data(Qt.ItemDataRole.UserRole);selected=self.filter_draft[self.filter_kind]
        checked=item.checkState()==Qt.CheckState.Checked
        if self.filter_kind=="groups":
            success=self.hub.route_action(self.hub.db.set_group_enabled,raw,checked)
            if not self._filter_valid():return
            if not success:
                self.filter_tab("groups");self._filter_error="반영 실패 · 다시 선택";self._filter_count();return
            # Read back the actual committed category state, not stale draft.
            selected=self.filter_draft["groups"]=set(self.hub.db.get_filter_state()["active_groups"])
        before=raw in selected
        if checked:selected.add(raw)
        else:selected.discard(raw)
        if self.filter_kind!="groups" and before!=checked:
            self.filter_intent.setdefault(self.filter_kind,{})[raw]=checked
        self._filter_count()
    def filter_bulk(self,checked):
        if not self._filter_valid():
            self.hide();return
        self._filter_error=""
        raw={r[0] for r in self.filter_rows[self.filter_kind]}
        proposed=set(self.filter_draft[self.filter_kind])
        if checked:proposed.update(raw)
        else:proposed.difference_update(raw)
        if self.filter_kind=="groups":
            actual=set(self.hub.db.get_filter_state()["active_groups"])
            special=actual & {"capturable_kibo","collect"}
            success=self.hub.route_action(self.hub.db.update_filters,active_groups=sorted((proposed-{"capturable_kibo","collect"})|special))
            if not self._filter_valid():return
            if not success:
                self.filter_tab("groups");self._filter_error="반영 실패 · 다시 선택";self._filter_count();return
        if self.filter_kind!="groups":
            # Bulk is explicit intent for every shown item, including unchanged draft rows.
            self.filter_intent.setdefault(self.filter_kind,{}).update({value:checked for value in raw})
        self.filter_draft[self.filter_kind]=proposed
        self.filter_tab(self.filter_kind)
    def apply_filter(self):
        if (self.filter_draft is None or self.view is None
                or self._eligible(self.snapshot)!=self.view
                or self._filter_context(self.snapshot)!=self.filter_context):
            self.hide();return
        # Merge explicit item/bulk intent, not a stale full visible-area snapshot.
        # Changes elsewhere in the same area survive unless this panel explicitly edited them.
        actual=self.hub.db.get_filter_state()
        groups=set(actual["active_groups"]);updates={}
        for key,kind,field in (("capturable_kibo","kibo","selected_kibo_species"),
                               ("collect","collect","selected_collect_items")):
            intent=self.filter_intent.get(kind,{})
            if not intent:continue
            visible={r[0] for r in self.filter_rows[kind]}
            changes={raw:checked for raw,checked in intent.items() if raw in visible}
            if not changes:continue
            current=set(actual[field]);picked=set(current)
            for raw,checked in changes.items():
                if checked:picked.add(raw)
                else:picked.discard(raw)
            if any(changes.values()):groups.add(key)
            elif not picked:groups.discard(key)
            if picked!=current:updates[field]=sorted(picked)
        # Single existing local filter transaction; no capture or route mutation.
        if updates or groups!=set(actual["active_groups"]):
            success=self.hub.route_action(self.hub.db.update_filters,active_groups=sorted(groups),**updates)
            if not self._filter_valid():return
            if not success:
                self._filter_error="적용 실패 · 다시 시도";self._filter_count();return
        self.close_filter()
    def close_filter(self,refresh=True):
        if self.filter_draft is None:return
        self.filter_draft=None;self.filter_context=None;self.filter_intent.clear()
        self.panel.hide_filter_page()
        self.panel.reset_scroll()
        if self.global_menu:self._update_labels()
        else:
            self.panel.title.setText("지도 설정")
            for btn in self.panel.actions.values():btn.show()
        if refresh and self.view is not None:self.refresh(self.snapshot)

    def _clear_filter_recovery(self):
        if self._filter_recovery:
            self._filter_recovery=False
            self.panel.hide_filter_recovery()

    def hide(self):
        self._display_panel_pending=None
        self.close_filter(refresh=False);self._clear_filter_recovery();self.panel_context=None
        self.view=None
        if self.button is not None:self.button.hide()
        if self.panel is not None:self.panel.hide()
    def dispose(self):
        self._workspace_timer.stop();self._workspace_pending=None
        self.hide()
        for widget in (self.button,self.panel):
            if widget is not None:widget.deleteLater()
        self.button=self.panel=None
