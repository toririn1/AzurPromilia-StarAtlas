"""Temporary, bounded Qt handles for explicit alert placement. No capture/input injection."""
from dataclasses import dataclass, replace
from PyQt6.QtCore import QObject, QRect, Qt, QTimer
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QGridLayout, QLabel, QPushButton, QWidget, QVBoxLayout
from .alert_layout import DEFAULT, reset_position, viewport_metrics, sample_rects

@dataclass(frozen=True)
class Viewport:
    hwnd: int
    physical: tuple
    logical: tuple
    dpr: float
    @property
    def size(self): return self.physical[2:]
    def to_logical(self,x,y,w,h):
        lx,ly,_,_=self.logical
        return QRect(lx+round(x/self.dpr),ly+round(y/self.dpr),
                     max(1,round(w/self.dpr)),max(1,round(h/self.dpr)))
    def from_logical(self,x,y):
        lx,ly,_,_=self.logical
        return (x-lx)*self.dpr,(y-ly)*self.dpr

def convert_viewport(hwnd, rect, monitor_rect, screen_rect, dpr):
    """Convert physical client coordinates on one verified monitor, otherwise decline."""
    x,y,w,h=rect; ml,mt,mr,mb=monitor_rect; sx,sy,sw,sh=screen_rect
    if not (0.5<=dpr<=4 and w>=640 and h>=360 and ml<=x and mt<=y and x+w<=mr and y+h<=mb):
        return None
    if abs(sw*dpr-(mr-ml))>3 or abs(sh*dpr-(mb-mt))>3:
        return None
    logical=(sx+round((x-ml)/dpr),sy+round((y-mt)/dpr),round(w/dpr),round(h/dpr))
    if logical[2]<320 or logical[3]<180:return None
    return Viewport(hwnd,tuple(rect),logical,float(dpr))

def match_qt_screen(screens, device, monitor_rect):
    """Map a Win32 device to one QScreen; Qt may return a model name instead."""
    normalize=lambda name:name.casefold().rsplit(chr(92),1)[-1]
    named=[s for s in screens if normalize(s.name())==normalize(device)]
    if named:
        return named[0] if len(named)==1 else None
    # Windows Qt uses native monitor origins for its screen islands; dimensions
    # are logical. Allow fallback only when a single screen matches both origin
    # and native dimensions. Never guess by resolution or primary display alone.
    ml,mt,mr,mb=monitor_rect
    candidates=[]
    for s in screens:
        g=s.geometry();dpr=float(s.devicePixelRatio())
        if (0.5<=dpr<=4 and abs(g.x()-ml)<=1 and abs(g.y()-mt)<=1
                and abs(g.width()*dpr-(mr-ml))<=3
                and abs(g.height()*dpr-(mb-mt))<=3):
            candidates.append(s)
    return candidates[0] if len(candidates)==1 else None

def read_bound_viewport(hwnd):
    """Only read standard OS window/monitor geometry, never alter the game window."""
    try:
        import win32api, win32gui, win32con
        if not hwnd or not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return None
        a,b,w,h=win32gui.GetClientRect(hwnd)
        x,y=win32gui.ClientToScreen(hwnd,(0,0))
        mon=win32api.GetMonitorInfo(win32api.MonitorFromWindow(hwnd,win32con.MONITOR_DEFAULTTONEAREST))
        screen=match_qt_screen(QApplication.screens(),mon["Device"],tuple(mon["Monitor"]))
        if screen is None:return None
        g=screen.geometry()
        return convert_viewport(hwnd,(x,y,w-a,h-b),tuple(mon["Monitor"]),(g.x(),g.y(),g.width(),g.height()),screen.devicePixelRatio())
    except (ImportError,AttributeError,KeyError,TypeError,ValueError,OSError):
        return None
    except Exception:
        # OS window may disappear during the read.
        return None

class PlacementSession:
    def __init__(self,view,layout):
        self.view=view;self.layout=layout
    def metrics(self):
        return viewport_metrics(*self.view.size,self.layout)
    def samples(self):
        return sample_rects(self.layout,*self.view.size)
    def move(self,which,x,y):
        w,h=self.view.size
        candidate,toast=self.samples()
        _,_,pw,ph=candidate if which=="candidate" else toast
        margin=min(8,max(0,int(min(w,h)//12)))
        if which=="toast" and self.layout.linked:
            # Move pair by the same delta, not a jump to the toast's top.
            x+=candidate[0]-toast[0];y+=candidate[1]-toast[1]
        pct=lambda v,span:round(max(0,min(100,100*v/max(1,span))))
        px=pct(x-margin,w-pw-2*margin);py=pct(y,h)
        if which=="candidate" or self.layout.linked:
            self.layout=replace(self.layout,x=px,y=py)
        else:
            self.layout=replace(self.layout,toast_x=px,toast_y=py)
    def link(self,linked):
        if not linked and self.layout.linked:
            c,t=self.samples()
            w,h=self.view.size
            margin=min(8,max(0,int(min(w,h)//12)))
            x=round(max(0,min(100,100*(t[0]-margin)/max(1,w-t[2]-2*margin))))
            y=round(max(0,min(100,100*t[1]/h)))
            self.layout=replace(self.layout,linked=False,toast_x=x,toast_y=y)
        elif linked:
            self.layout=replace(self.layout,linked=True)

FLAGS=Qt.WindowType.Tool|Qt.WindowType.FramelessWindowHint|Qt.WindowType.WindowStaysOnTopHint

class _Handle(QWidget):
    def __init__(self,owner,title,controller,which):
        super().__init__(owner,FLAGS)
        self.controller=controller;self.which=which;self.offset=None
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True)
        self.setCursor(Qt.CursorShape.SizeAllCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAccessibleName(title+" 위치 이동")
        self.setStyleSheet("background:#273B45;color:#EAF2F4;border:2px solid #7ED1B4;border-radius:5px;")
        row=QHBoxLayout(self);row.setContentsMargins(3,2,3,2)
        text=QLabel("↔ "+title);text.setAlignment(Qt.AlignmentFlag.AlignCenter)
        text.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        text.setStyleSheet("border:0;background:transparent;")
        row.addWidget(text)
    def mousePressEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton:
            if not self.controller.validate_binding():return
            self.offset=e.globalPosition().toPoint()-self.pos()
            self.setFocus();e.accept()
    def mouseMoveEvent(self,e):
        if self.offset is not None and e.buttons()&Qt.MouseButton.LeftButton:
            point=e.globalPosition().toPoint()-self.offset
            self.controller.move(self.which,point.x(),point.y());e.accept()
    def mouseReleaseEvent(self,e):
        if e.button()==Qt.MouseButton.LeftButton and self.offset is not None:
            self.offset=None;self.controller.save_boundary()
        e.accept()
    def keyPressEvent(self,e):
        if e.key()==Qt.Key.Key_Escape:self.controller.cancel()
        elif e.key()==Qt.Key.Key_Alt:self.controller._alt_seen=True
        else:super().keyPressEvent(e)
    def keyReleaseEvent(self,e):
        if e.key()==Qt.Key.Key_Alt and not e.isAutoRepeat():self.controller.alt_released()
        else:super().keyReleaseEvent(e)
    def closeEvent(self,e):
        if not self.controller.closed:self.controller.cancel()
        e.accept()

class _Toolbar(QWidget):
    def __init__(self,owner,controller,linked):
        super().__init__(owner,FLAGS)
        self.controller=controller
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True)
        self.setStyleSheet("QWidget{background:#17212A;color:#EAF2F4;border-radius:5px;} QPushButton{padding:5px;background:#273B45;border:1px solid #7ED1B4;} QPushButton:checked{background:#346B60;}")
        col=QVBoxLayout(self);col.setContentsMargins(6,4,6,4);col.setSpacing(3)
        row=QHBoxLayout();row.setSpacing(5);col.addLayout(row)
        row.addWidget(QLabel("끌어 놓으면 자동 저장"))
        self.link=QPushButton("함께 이동");self.link.setCheckable(True);self.link.setChecked(linked)
        self.link.toggled.connect(controller.link);row.addWidget(self.link)
        row=QGridLayout();row.setSpacing(5);col.addLayout(row)
        for i,(title,fn) in enumerate((("기본 위치",controller.reset),("되돌리기",controller.restore),("끝내기",controller.commit),("미저장 취소",controller.cancel))):
            b=QPushButton(title);b.setMinimumHeight(32);b.clicked.connect(fn);row.addWidget(b,i//2,i%2)
            if title=="되돌리기":self.undo=b
        self.link.setMinimumHeight(32)
        self.status=QLabel("Alt를 놓거나 끝내기 · Esc: 미저장 이동 취소")
        self.status.setWordWrap(True);self.status.setMaximumWidth(270);self.status.setAccessibleName("알림 위치 저장 상태")
        col.addWidget(self.status)
    def keyPressEvent(self,e):
        if e.key()==Qt.Key.Key_Escape:self.controller.cancel()
        elif e.key()==Qt.Key.Key_Alt:self.controller._alt_seen=True
        else:super().keyPressEvent(e)
    def keyReleaseEvent(self,e):
        if e.key()==Qt.Key.Key_Alt and not e.isAutoRepeat():self.controller.alt_released()
        else:super().keyReleaseEvent(e)
    def closeEvent(self,e):
        if not self.controller.closed:self.controller.cancel()
        e.accept()

def editor_foreground():
    # Offscreen/synthetic platform is deliberately not a native desktop probe.
    if QApplication.platformName()!="windows":return None
    try:
        import win32gui
        return win32gui.GetForegroundWindow() or 0
    except Exception:return 0

class AlertDragEditor(QObject):
    """Three bounded input windows; nothing lies over the rest of the game."""
    def __init__(self,owner,view,layout,on_commit,on_close,read_view=read_bound_viewport,*,binding_valid=lambda:True,read_foreground=editor_foreground):
        super().__init__(owner)
        self.owner=owner;self.session=PlacementSession(view,layout);self.original_layout=layout
        self.on_commit=on_commit;self.on_close=on_close;self.read_view=read_view
        self.closed=False;self.saved_layout=layout;self.undo_stack=[];self._alt_seen=False
        self.binding_valid=binding_valid;self.read_foreground=read_foreground
        self.handles=(_Handle(owner,"발견 알림",self,"candidate"),_Handle(owner,"완료 알림",self,"toast"))
        self.handles[0].setToolTip("희귀 키보 등 발견 알림 위치")
        self.handles[1].setToolTip("우미·상자 등 완료 알림 위치")
        self.toolbar=_Toolbar(owner,self,layout.linked)
        self.windows=(*self.handles,self.toolbar)
        self.timeout=QTimer(self,singleShot=True,interval=90000)
        self.timeout.timeout.connect(self.cancel)
        self.focus_delay=QTimer(self,singleShot=True,interval=120)
        self.focus_delay.timeout.connect(self._check_focus)
    def start(self):
        if not self.validate_binding():return
        self.refresh_positions()
        for window in self.windows:window.show()
        self._alt_seen=bool(QApplication.queryKeyboardModifiers()&Qt.KeyboardModifier.AltModifier)
        if not self.validate_binding():return
        QApplication.instance().focusWindowChanged.connect(self._focus_changed)
        self.timeout.start()
    def refresh_positions(self):
        v=self.session.view
        for handle,xywh in zip(self.handles,self.session.samples()):
            handle.setGeometry(v.to_logical(*xywh))
        self.toolbar.adjustSize()
        lx,ly,lw,lh=v.logical
        tw,th=self.toolbar.width(),self.toolbar.height()
        # Tool strip is deliberately bounded and located at a free edge.
        candidates=[QRect(lx+max(0,(lw-tw)//2),ly+8,tw,th),
                    QRect(lx+max(0,(lw-tw)//2),ly+max(0,lh-th-8),tw,th),
                    QRect(lx+8,ly+max(0,(lh-th)//2),tw,th),
                    QRect(lx+max(0,lw-tw-8),ly+max(0,(lh-th)//2),tw,th)]
        def overlap(rect):
            return sum(max(0,i.width())*max(0,i.height()) for i in (rect.intersected(handle.geometry()) for handle in self.handles))
        self.toolbar.setGeometry(min(candidates,key=overlap))
    def move(self,which,x,y):
        if self.closed:return
        self.session.move(which,*self.session.view.from_logical(x,y));self.refresh_positions()
    def _set_session(self,layout):
        self.session.layout=layout
        self.toolbar.link.blockSignals(True)
        self.toolbar.link.setChecked(layout.linked)
        self.toolbar.link.blockSignals(False)
        self.refresh_positions()
    def _message(self,text):
        self.toolbar.status.setText(text)
        self.refresh_positions()
    def link(self,value):
        self.session.link(value);self.refresh_positions();self.save_boundary()
    def restore(self):
        if self.closed:return
        if self.session.layout!=self.saved_layout:
            self._set_session(self.saved_layout);self._message("미저장 이동을 취소했어요.");return
        if not self.undo_stack:
            self._message("되돌릴 이동이 없어요.");return
        previous=self.undo_stack[-1]
        self._set_session(previous)
        if self.save_boundary(record=False):
            self.undo_stack.pop()
    def reset(self):
        if self.closed:return
        self._set_session(reset_position(self.session.layout));self.save_boundary()
    def _focus_changed(self,window):
        if not self.closed:self.focus_delay.start()
    def _foreground_allowed(self):
        fg=self.read_foreground()
        if fg is None:return True
        if not fg:return False
        allowed={self.session.view.hwnd,int(self.owner.winId())}
        allowed.update(int(w.winId()) for w in self.windows)
        return fg in allowed
    def _check_focus(self):
        if self.closed:return
        active=QApplication.focusWindow()
        if any(active is w.windowHandle() or active==w.windowHandle() for w in self.windows):return
        # Only a real observed Alt edge in the bound game is an intentional
        # finish, not the fact that focus timed out.
        if self._alt_seen and self.read_foreground()==self.session.view.hwnd and not (QApplication.queryKeyboardModifiers()&Qt.KeyboardModifier.AltModifier):
            self.alt_released()
            return
        self.cancel()
    def validate_binding(self,snap=None):
        if self.closed:return False
        hwnd=self.session.view.hwnd
        if snap is not None and (not getattr(snap,"window_found",False) or getattr(snap,"window_hwnd",None)!=hwnd):
            self.cancel();return False
        try:valid=self.binding_valid() and self._foreground_allowed() and self.read_view(hwnd)==self.session.view
        except Exception:valid=False
        if not valid:
            self.cancel();return False
        return True
    def tick(self,snap):
        if not self.validate_binding(snap):return False
        alt=bool(QApplication.queryKeyboardModifiers()&Qt.KeyboardModifier.AltModifier)
        if self._alt_seen and not alt:
            self._alt_seen=False;self.commit();return not self.closed
        self._alt_seen=alt
        return True
    def alt_released(self):
        if self._alt_seen:
            self._alt_seen=False;self.commit()
    def save_boundary(self,*,record=True):
        if not self.validate_binding():return False
        layout=self.session.layout
        if layout==self.saved_layout:return True
        try:
            success=self.on_commit(layout) is not False
        except (OSError,ValueError):success=False
        if not success:
            self._set_session(self.saved_layout)
            self._message("저장 실패 · 마지막 저장 위치 유지")
            return False
        if record:self.undo_stack=(self.undo_stack+[self.saved_layout])[-16:]
        self.saved_layout=layout
        self._message("저장됨 · 되돌리기로 이전 위치 복원")
        return True
    def commit(self):
        if self.save_boundary():self._finish()
    def cancel(self):
        # Only the unfinished drag is discarded; earlier releases are durable.
        self._finish()
    def _finish(self):
        if self.closed:return
        self.closed=True;self.timeout.stop();self.focus_delay.stop()
        try:QApplication.instance().focusWindowChanged.disconnect(self._focus_changed)
        except (TypeError,RuntimeError):pass
        for window in self.windows:
            window.hide();window.deleteLater()
        self.on_close()
        self.deleteLater()
