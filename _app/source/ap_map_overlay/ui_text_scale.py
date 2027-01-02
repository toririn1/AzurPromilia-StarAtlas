"""App-owned text sizing; not Windows DPI, capture or game HUD scale."""
from pathlib import Path
import json,os,re,tempfile,weakref
from PyQt6.QtCore import QSize,QSignalBlocker,QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import QWidget,QLabel,QAbstractButton,QComboBox,QAbstractSpinBox,QLineEdit,QAbstractItemView
from . import app_meta

MODES=(100,110,120,130,140,150)
DEFAULT=100
PREF="ui_text_preferences.json"
_FONT_SIZE=re.compile(r"(font-size\s*:\s*)([0-9]+(?:\.[0-9]+)?)(px|pt)",re.I)
_windows=weakref.WeakSet()
_selectors=weakref.WeakSet()
_current=None

def preference_file():
    return app_meta.state_dir()/PREF

def load_text_scale(path=None):
    p=Path(path) if path is not None else preference_file()
    try:
        with p.open("rb") as f:raw=f.read(1025)
        if len(raw)<=1024:
            value=json.loads(raw).get("percent")
            if type(value) is int and value in MODES:return value
    except (OSError,ValueError,TypeError,AttributeError,UnicodeError):pass
    return DEFAULT

def save_text_scale(value,path=None):
    if type(value) is not int or value not in MODES:return False
    p=Path(path) if path is not None else preference_file()
    tmp=None
    try:
        p.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.NamedTemporaryFile("w",encoding="utf8",dir=p.parent,prefix="ui-text-",delete=False) as f:
            tmp=Path(f.name);json.dump({"percent":value},f)
        os.replace(tmp,p);tmp=None
        return True
    except OSError:return False
    finally:
        if tmp is not None:
            try:tmp.unlink(missing_ok=True)
            except OSError:pass

def current_scale():
    global _current
    if _current is None:_current=load_text_scale()
    return _current

def scale_qss(style,percent):
    # Only explicit font sizes; do not scale unrelated pixel geometry or game art.
    return _FONT_SIZE.sub(lambda m:m[1]+str(max(1,round(float(m[2])*percent/100)))+m[3],style)

def _skip(w,root):
    q=w
    while q is not None and q is not root:
        if q.property("uiTextSkip"):return True
        q=q.parentWidget()
    return False

def _style_only(window,p):
    base=getattr(window,"_ui_text_base_style",None)
    if base is None:
        window._ui_text_base_style=window.styleSheet()
        base=window._ui_text_base_style
    # 13 logical px at original 100%; QApplication and overlay fonts untouched.
    f=QFont(window.font());f.setPixelSize(round(13*p/100))
    window.setFont(f)
    window.setStyleSheet(scale_qss("QWidget { font-size: 13px; }\n"+base,p))
    window.ensurePolished()

def _adjust_geometry(window,p):
    previous=getattr(window,"_ui_text_geometry_scale",100)
    for w in window.findChildren(QWidget):
        if w.window() is not window or _skip(w,window):continue
        local=w.styleSheet()
        if _FONT_SIZE.search(local):
            if not hasattr(w,"_ui_text_style"):w._ui_text_style=local
            w.setStyleSheet(scale_qss(w._ui_text_style,p))
        w.ensurePolished()
        is_text=(isinstance(w,(QComboBox,QAbstractSpinBox,QLineEdit)) or
                 isinstance(w,(QAbstractButton,QLabel)) and bool(w.text()))
        container=(w.layout() is not None and w.minimumHeight()==w.maximumHeight() and w.minimumHeight()>8)
        marker=w.objectName()=="sidebar"
        # Catalog cards have their own font-metrics-based reflow.
        if w.parentWidget() is not None and w.parentWidget().objectName()=="routeCard" and isinstance(w,QAbstractButton):
            continue
        if (is_text or container or marker) and not w.property("uiTextKeepGeometry"):
            if not hasattr(w,"_ui_text_bounds"):
                w._ui_text_bounds=(w.minimumWidth(),w.maximumWidth(),w.minimumHeight(),w.maximumHeight(),previous)
            mw,xw,mh,xh,baseline=w._ui_text_bounds
            ratio=p/max(1,baseline)
            if mw==xw and mw>8 and (is_text or marker):
                if marker:ratio_w=min(1.16,ratio)
                else:ratio_w=ratio
                desired=max(1,round(mw*ratio_w))
                # Keep normal text controls legible without expanding custom
                # icon-only glyphs or map/art panels.
                if is_text and w.sizeHint().width()>0:
                    desired=max(desired,min(round(mw*1.7),w.sizeHint().width()))
                w.setFixedWidth(desired)
            if mh==xh and mh>8:
                h=max(1,round(mh*ratio))
                hint=w.sizeHint().height()
                if is_text and hint>0:h=max(h,hint)
                w.setFixedHeight(h)
            elif isinstance(w,QLabel) and 8<xh<400:
                w.setMaximumHeight(max(1,round(xh*ratio)))
        if isinstance(w,QAbstractItemView):
            if not hasattr(w,"_ui_text_icon_size"):
                w._ui_text_icon_size=(QSize(w.iconSize()),previous)
            base,bp=w._ui_text_icon_size
            if base.isValid() and not base.isEmpty():
                ratio=p/max(1,bp)
                w.setIconSize(QSize(max(1,round(base.width()*ratio)),max(1,round(base.height()*ratio))))
        w.updateGeometry()
    window._ui_text_geometry_scale=p
    if window.layout() is not None:window.layout().invalidate()
    reflow=getattr(window,"_reflow_cards",None)
    if callable(reflow) and getattr(window,"_cards",None):
        reflow()
    window.updateGeometry();window.update()

def apply_window(window,p=None):
    if p is None:p=current_scale()
    _style_only(window,p);_adjust_geometry(window,p)
    reflow=getattr(window,"_reflow_hub_chrome",None)
    if callable(reflow):reflow()
    fit=getattr(window,"_fit_compact_home",None)
    if callable(fit):fit()

def register_window(window,deferred=False):
    if window in _windows:return
    _windows.add(window)
    if deferred:
        _style_only(window,current_scale())
        ref=weakref.ref(window)
        def finish():
            w=ref()
            if w is not None:
                try:_adjust_geometry(w,current_scale())
                except RuntimeError:pass
        QTimer.singleShot(0,finish)
    else:apply_window(window,current_scale())

def set_text_scale(percent):
    global _current
    if percent not in MODES:return False
    _current=percent
    for window in list(_windows):
        try:apply_window(window,percent)
        except RuntimeError:pass
    for control in list(_selectors):
        try:
            with QSignalBlocker(control):control.setCurrentIndex(control.findData(percent))
        except RuntimeError:pass
    return save_text_scale(percent)

def make_text_selector(parent=None):
    control=QComboBox(parent)
    control.setAccessibleName("글자 크기")
    tip="앱의 글자와 목록 크기만 바꿉니다. 게임 화면 표시와 Windows 설정은 그대로 유지됩니다."
    control.setToolTip(tip)
    for p in MODES:
        control.addItem(f"{p}%"+(" (기본)" if p==DEFAULT else ""),p)
    control.setCurrentIndex(control.findData(current_scale()))
    _selectors.add(control)
    def choose(i):
        value=control.itemData(i)
        if value in MODES:
            ok=set_text_scale(value)
            control.setToolTip(tip if ok else tip+" 이번 실행에 적용했으나 저장에 실패했습니다.")
    control.activated[int].connect(choose)
    return control
