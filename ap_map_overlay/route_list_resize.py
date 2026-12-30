"""Per-field list heights, independent of results; local app UI only."""
from __future__ import annotations
import json
import os
from pathlib import Path
import tempfile
from PyQt6.QtCore import Qt, QPointF
from PyQt6.QtGui import QColor,QPainter,QPen
from PyQt6.QtWidgets import QWidget,QVBoxLayout,QSizePolicy
from . import app_meta

DEFAULTS={"results":230,"targets":130,"points":150}
MIN_HEIGHT=64
MAX_HEIGHT=1200
GRIP_HEIGHT=14

def preference_file():
    return app_meta.state_dir()/"route_list_heights.json"

def valid_height(value):
    return type(value) is int and MIN_HEIGHT<=value<=MAX_HEIGHT

def _load_preferences(path=None):
    path=Path(path) if path is not None else preference_file()
    try:
        with path.open("rb") as f:
            raw=f.read(1025)
        if len(raw)>1024:return {}
        data=json.loads(raw)
        if not isinstance(data,dict):return {}
        result={k:v for k,v in data.items() if k in DEFAULTS and valid_height(v)}
        if data.get("point_style") in ("dots","icons"):
            result["point_style"]=data["point_style"]
        return result
    except (OSError,ValueError,TypeError,UnicodeError,RecursionError):
        return {}

def load_heights(path=None):
    return {k:v for k,v in _load_preferences(path).items() if k in DEFAULTS}

def load_point_style(path=None):
    return _load_preferences(path).get("point_style","icons")

def save_height(key,value,path=None):
    if key not in DEFAULTS or not valid_height(value):return False
    return _save_preference(key,value,path)

def save_point_style(value,path=None):
    if value not in ("dots","icons"):return False
    return _save_preference("point_style",value,path)

def _save_preference(key,value,path=None):
    path=Path(path) if path is not None else preference_file()
    settings=_load_preferences(path)
    settings[key]=value
    tmp=None
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w",encoding="utf8",dir=path.parent,prefix="route-list-",suffix=".tmp",delete=False) as f:
            tmp=Path(f.name)
            json.dump(settings,f,separators=(",",":"))
        os.replace(tmp,path)
        tmp=None
        return True
    except OSError:
        return False
    finally:
        if tmp is not None:
            try:tmp.unlink(missing_ok=True)
            except OSError:pass

class EdgeGrip(QWidget):
    def __init__(self,field,label,top=False):
        super().__init__(field)
        self.field=field
        self.direction=-1 if top else 1
        self._start=None
        self.setFixedHeight(GRIP_HEIGHT)
        self.setCursor(Qt.CursorShape.SizeVerCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        edge="위쪽" if top else "아래쪽"
        self.setAccessibleName(f"{label} {edge} 높이 조절")
        self.setToolTip("끌어서 높이 조절 · 두 번 누르면 기본 높이")
    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        active=self.underMouse() or self.hasFocus() or self._start is not None
        c=QColor("#84DBC9" if active else "#73929E")
        p.setPen(QPen(QColor("#42616D" if active else "#2A414B"),1))
        y=self.height()/2
        cx=self.width()/2
        p.drawLine(QPointF(0,y),QPointF(max(0,cx-18),y))
        p.drawLine(QPointF(min(self.width(),cx+18),y),QPointF(self.width(),y))
        # Draw a clear vertical double-arrow, not a font-dependent symbol.
        p.setPen(QPen(c,1.4,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(cx,y-4.5),QPointF(cx,y+4.5))
        for side in (-1,1):
            p.drawLine(QPointF(cx,y-4.5),QPointF(cx+side*3,y-1.5))
            p.drawLine(QPointF(cx,y+4.5),QPointF(cx+side*3,y+1.5))
        p.end()
    def enterEvent(self,event):
        self.update();super().enterEvent(event)
    def leaveEvent(self,event):
        self.update();super().leaveEvent(event)
    def focusInEvent(self,event):
        self.update();super().focusInEvent(event)
    def focusOutEvent(self,event):
        self.update();super().focusOutEvent(event)
    def mousePressEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._start=(event.globalPosition().y(),self.field.height_value)
            self.update();event.accept();return
        super().mousePressEvent(event)
    def _drag(self,event):
        if self._start is not None:
            y,h=self._start
            self.field.set_height(round(h+self.direction*(event.globalPosition().y()-y)))
    def mouseMoveEvent(self,event):
        if self._start is not None and event.buttons()&Qt.MouseButton.LeftButton:
            self._drag(event);event.accept();return
        super().mouseMoveEvent(event)
    def mouseReleaseEvent(self,event):
        if self._start is not None and event.button()==Qt.MouseButton.LeftButton:
            old=self._start[1]
            self._drag(event);self._start=None
            if self.field.height_value!=old:self.field.remember()
            self.update();event.accept();return
        super().mouseReleaseEvent(event)
    def mouseDoubleClickEvent(self,event):
        if event.button()==Qt.MouseButton.LeftButton:
            self._start=None;self.field.reset_height();event.accept();return
        super().mouseDoubleClickEvent(event)
    def keyPressEvent(self,event):
        direction={Qt.Key.Key_Up:-1,Qt.Key.Key_Down:1}.get(event.key())
        if direction is not None:
            self.field.set_height(self.field.height_value+self.direction*direction*16)
            self.field.remember();event.accept();return
        if event.key()==Qt.Key.Key_Home:
            self.field.reset_height();event.accept();return
        super().keyPressEvent(event)

class ResizableListField(QWidget):
    """Both adjacent edges change only this list, not its neighbors."""
    def __init__(self,list_widget,key,label,*,heights=None,parent=None):
        super().__init__(parent)
        self.setProperty("uiTextKeepGeometry",True)
        self.list_widget=list_widget
        self.key=key
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        layout=QVBoxLayout(self);layout.setContentsMargins(0,0,0,0);layout.setSpacing(0)
        self.top_grip=EdgeGrip(self,label,top=True);self.bottom_grip=EdgeGrip(self,label)
        layout.addWidget(self.top_grip)
        layout.addWidget(list_widget)
        layout.addWidget(self.bottom_grip)
        saved=(heights or {}).get(key,DEFAULTS[key])
        self.set_height(saved if valid_height(saved) else DEFAULTS[key])
    def set_height(self,value):
        self.height_value=max(MIN_HEIGHT,min(MAX_HEIGHT,int(value)))
        self.list_widget.setFixedHeight(self.height_value)
        self.setFixedHeight(self.height_value+2*GRIP_HEIGHT)
        self.updateGeometry()
    def remember(self):
        return save_height(self.key,self.height_value)
    def reset_height(self):
        self.set_height(DEFAULTS[self.key])
        self.remember()
