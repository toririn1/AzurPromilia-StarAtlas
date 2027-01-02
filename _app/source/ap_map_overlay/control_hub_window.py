"""Native PyQt6 desktop controller for the shared map database, GPS navigator and visual overlay."""
from __future__ import annotations

import ctypes
from functools import partial
from pathlib import Path
import os
import logging
from time import monotonic
from queue import Empty, SimpleQueue

from PyQt6.QtCore import QByteArray, QEvent, QPointF, QRectF, QSize, QSignalBlocker, QStandardPaths, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QIcon,
    QKeySequence,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QTextBlockFormat,
    QTextCharFormat,
    QTextCursor,
)
from PyQt6.QtWidgets import (
    QApplication,
    QCheckBox,
    QBoxLayout,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMenu,
    QMessageBox,
    QPushButton,
    QProgressBar,
    QSlider,
    QScrollArea,
    QSizeGrip,
    QSizePolicy,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import app_meta as meta, diagnostics, update_checker, workshop_client
from .database import FILTER_GROUPS, RAW_APBM_DIR
from .desktop_theme import desktop_qss
from .overlay_visibility import display_label, display_hidden, toggle_display
from .localization_ko import area_label, category_label, map_display_label
from .tracking_status import classify_tracking, STATUS_LABELS, display_tracking, camera_tracking_note
from .connection_recovery import recovery_plan
from .camera_diagnostic import suggested_camera_zip_path, diagnostic_zip_path
from .contextual_help import ContextualHelp, help_target, open_help_target
from .route_labels_ko import route_display_label as runtime_route_label, snapshot_route_label
from .feature_modules import is_enabled
from .hotkeys import DEFAULT_HOTKEYS, KEYS as KEY_CODES, normalize_hotkey, skip_with_toast
from .profiles import MODULE_DEFAULTS
from .vision_engine import DesktopGameWindowCapture
from .window_recovery import install_window_recovery
from .workspace_windows import configure_workspace, present_workspace
from .app_window_size import make_size_selector
from .ui_text_scale import make_text_selector,register_window,current_scale
from .hub_reflow import WrapLayout,wrap_widget,vertical_scroll

# Retained public tuple of the 10 baseline filter switches for bidirectional sync suites.
CORE = (
    ("overlay_bigmap_enabled", "큰 지도 지점 실시간 표시"),
    ("overlay_minimap_gps_enabled", "미니맵 경로 안내 화살표"),
    ("minimap_lane_enabled", "미니맵 경로 가이드선"),
    ("star_compass_enabled", "캐릭터 주변 방향 안내"),
    ("special_kibo_radar_enabled", "특수 키보 방향 알림"),
    ("auto_verify_kibo_puzzle", "키보 퍼즐 감지 / 도전 완료 표시 확인"),
    ("auto_verify_chest_wumi", "보물상자 / 우미 후보 감지"),
    ("auto_verify_astraxiom", "별의 선율 완료 표시 확인"),
    ("hide_done", "완료된 지점 숨기기"),
    ("show_routes", "기본 탐색 경로 표시"),
)

# Purpose presets own only six existing display options. Other profile values,
# global enable, route/progress and individual preferences are deliberately untouched.
DISPLAY_PRESETS = {
    "all": ("모두 보기", {
        "overlay_bigmap_enabled": True, "overlay_minimap_gps_enabled": True,
        "minimap_lane_enabled": True, "star_compass_enabled": True,
        "show_routes": True, "special_kibo_radar_enabled": True,
    }, "아래 여섯 가지 표시를 모두 켭니다."),
    "route": ("길 안내만", {
        "overlay_bigmap_enabled": False, "overlay_minimap_gps_enabled": True,
        "minimap_lane_enabled": True, "star_compass_enabled": True,
        "show_routes": False, "special_kibo_radar_enabled": False,
    }, "미니맵 길 안내·경로 이탈 안내·화면 중앙 안내만 켭니다. 큰 지도와 특수 아이콘 알림은 끕니다."),
    "explore": ("지도 탐색", {
        "overlay_bigmap_enabled": True, "overlay_minimap_gps_enabled": True,
        "minimap_lane_enabled": True, "star_compass_enabled": True,
        "show_routes": True, "special_kibo_radar_enabled": False,
    }, "길 안내와 큰 지도 지점·기본 탐색 경로를 켭니다. 특수 아이콘 알림은 끕니다."),
    "rare": ("특수 아이콘 찾기", {
        "overlay_bigmap_enabled": True, "overlay_minimap_gps_enabled": True,
        "minimap_lane_enabled": True, "star_compass_enabled": True,
        "show_routes": False, "special_kibo_radar_enabled": True,
    }, "길 안내·큰 지도 지점과 특수 아이콘 알림을 켭니다. 기본 탐색 경로는 숨깁니다."),
}


DISPLAY_PRESET_CAPTIONS = {
    "all": "6개 모두 켬",
    "route": "길 안내 3개",
    "explore": "아이콘 알림 제외",
    "rare": "기본 탐색 경로 제외",
}

DISPLAY_OPTIONS = (
    ("overlay_bigmap_enabled", "큰 지도 표시",
     "M 지도에 선택 지점·경로 겹쳐 표시"),
    ("show_routes", "기본 탐색 경로",
     "큰 지도에 순회 경로 표시 · 안내 시작 아님"),
    ("overlay_minimap_gps_enabled", "미니맵 길 안내 (GPS)",
     "다음 지점까지 선·방향·거리 표시"),
    ("minimap_lane_enabled", "경로 이탈 안내",
     "평행 점선과 이탈·복귀 위치 표시"),
    ("star_compass_enabled", "화면 중앙 방향 안내",
     "다음 지점 방향·거리와 특수 아이콘 안내의 기준"),
    ("special_kibo_radar_enabled", "특수 키보 아이콘 알림",
     "보라·금색 미니맵 아이콘 방향·거리, 첫 감지음"),
)

TOAST_CHOICES = (
    ("brief", "핵심만", "완료·취소 우선. 일반 알림 한 장."),
    ("detail", "거리 포함", "완료·취소 우선. 거리 정보가 있으면 함께 표시. 일반 알림 한 장."),
    ("off", "알림 숨김", "일반 알림·근처 후보 숨김. 탐지·기록·길 안내·특수 아이콘 설정은 유지."),
)


KEYS = (
    ("M", "큰 지도 자동 추적 켜기/끄기"),
    ("F6", "큰 지도에서 내 경로 그리기"),
    ("F8", "큰 지도 마우스 선택 / 필터"),
    ("F9", "게임 위 지도 열기 / 숨기기"),
    ("R", "첫 지점부터 다시 안내"),
    ("N", "빈 내 경로 만들기"),
    ("Tab", "저장한 내 경로 전환"),
)

# Stable page IDs keep layout order independent of updates and callbacks.
# Each sidebar destination opens its page directly. Do not hide diagnostics,
# profiles or update information behind a category and a second row of tabs.
TASK_SECTIONS = (
    ("routes", "탐험·루트", (("routes", "탐험·루트"),)),
    ("map", "지도 표시", (("display", "지도 표시 설정"),)),
    ("layers", "수집요소", (("layers", "수집요소 표시 설정"),)),
    ("records", "수집 현황", (("records", "수집 현황"),)),
    ("connection", "게임 연결·캡처", (("connection", "게임 연결·캡처"),)),
    ("diagnostics", "문제 해결·진단", (("diagnostics", "문제 해결·진단"),)),
    ("hotkeys", "단축키", (("hotkeys", "단축키"),)),
    ("settings", "프로필", (("profiles", "프로필"),)),
    ("about", "업데이트·정보", (("about", "업데이트·정보"),)),
)
SIMPLE_TASK_SECTIONS = (
    ("start", "탐험·루트", (("routes", "탐험·루트"),)),
    ("view", "수집요소 표시", (("layers", "수집요소 표시 설정"),)),
    ("map", "지도 표시", (("display", "지도 표시 설정"),)),
    ("records", "수집 현황", (("records", "수집 현황"),)),
    ("help", "게임 연결·캡처", (("connection", "게임 연결·캡처"),)),
    ("diagnostics", "문제 해결·진단", (("diagnostics", "문제 해결·진단"),)),
    ("hotkeys", "단축키", (("hotkeys", "단축키"),)),
    ("profiles", "프로필", (("profiles", "프로필"),)),
    ("about", "업데이트·정보", (("about", "업데이트·정보"),)),
)
SIMPLE_PAGE_GROUP = {page_id: section_id for section_id, _, pages in SIMPLE_TASK_SECTIONS for page_id, _ in pages}
SIMPLE_PAGE_LABELS = {page_id: label for _, _, pages in SIMPLE_TASK_SECTIONS for page_id, label in pages}
PAGE_GROUP = {page_id: section_id for section_id, _, pages in TASK_SECTIONS for page_id, _ in pages}
PAGE_LABELS = {page_id: label for _, _, pages in TASK_SECTIONS for page_id, label in pages}
SECTION_LABELS = {section_id: title for section_id, title, _ in TASK_SECTIONS}
# Compatibility only for older internal GUI test callers; actual UI uses page IDs.
LEGACY_PAGE_ORDER = ("routes", "layers", "records", "display", "hotkeys", "profiles", "about")
SIDEBAR_WIDTH = 168
PANEL_INSET = 16
PANEL_WIDTH = 472
DEFAULT_WIDTH = 1000
DEFAULT_HEIGHT = 660
MIN_WIDTH = 480
MIN_HEIGHT = 360
STARTUP_NOTES_DELAY_MS = 450

BG_DARK = QColor("#0E1A22")
MINT = QColor("#4AF2C2")
GOLD = QColor("#E5B85C")


def label(text, role=None):
    item = QLabel(text)
    if role:
        item.setObjectName(role)
    return item


def box(parent=None, horizontal=False, margins=(0, 0, 0, 0), spacing=0):
    layout = QHBoxLayout(parent) if horizontal else QVBoxLayout(parent)
    layout.setContentsMargins(*margins)
    layout.setSpacing(spacing)
    return layout


def button(text, callback, role=None):
    item = QPushButton(text)
    if role:
        item.setObjectName(role)
    item.setCursor(Qt.CursorShape.PointingHandCursor)
    item.clicked.connect(lambda checked=False: callback())
    return item


class RouteActionGrid(QWidget):
    """Wrap whole route actions into real layout rows at the available width."""
    def __init__(self, spacing=6):
        super().__init__()
        self._buttons=[]
        self._columns=0
        self._gap=spacing
        self.grid=QGridLayout(self)
        self.grid.setContentsMargins(0,0,0,0)
        self.grid.setSpacing(spacing)
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)

    def addWidget(self, widget):
        self._buttons.append(widget)
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self._arrange(force=True)

    def _arrange(self, *, force=False):
        if not self._buttons:return
        width=max(1,self.width())
        wanted=max(w.sizeHint().width() for w in self._buttons)
        columns=max(1,min(3,(width+self._gap)//max(1,wanted+self._gap)))
        if force or columns!=self._columns:
            while self.grid.count():
                self.grid.takeAt(0)
            for col in range(3):
                self.grid.setColumnStretch(col,1 if col<columns else 0)
            for n,w in enumerate(self._buttons):
                self.grid.addWidget(w,n//columns,n%columns)
                w.show()
                w.raise_()
            self._columns=columns
        rows=(len(self._buttons)+columns-1)//columns
        height=rows*max(w.sizeHint().height() for w in self._buttons)+max(0,rows-1)*self._gap
        if self.minimumHeight()!=height:
            self.setMinimumHeight(height)
            self.updateGeometry()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._arrange()


def guidance_icon(kind, color):
    """Local vector icons: independent of emoji fonts or downloaded assets."""
    pix=QPixmap(48,48);pix.setDevicePixelRatio(2.);pix.fill(Qt.GlobalColor.transparent)
    p=QPainter(pix);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor(color),2.,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin))
    if kind=="repeat":
        path=QPainterPath(QPointF(4,9));path.lineTo(4,7);path.quadTo(4,5,7,5);path.lineTo(19,5)
        path.moveTo(15,1.5);path.lineTo(19,5);path.lineTo(15,8.5)
        path.moveTo(20,15);path.lineTo(20,17);path.quadTo(20,19,17,19);path.lineTo(5,19)
        path.moveTo(9,15.5);path.lineTo(5,19);path.lineTo(9,22.5)
        p.drawPath(path)
    elif kind=="stop":
        p.setBrush(QColor(color));p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(5,5,14,14),2.,2.)
    else:
        path=QPainterPath(QPointF(6,9 if kind=="down" else 15))
        path.lineTo(12,15 if kind=="down" else 9);path.lineTo(18,9 if kind=="down" else 15)
        p.drawPath(path)
    p.end()
    return QIcon(pix)


# Original compact vector task glyphs; constructed once per hub, not on refresh.
def task_icon(kind):
    paths = {
        "reset": '<path d="M4 11a8 8 0 1 1 2 6M4 5v6h6"/>',
        "shiny": '<path d="m12 3 2.2 6.8L21 12l-6.8 2.2L12 21l-2.2-6.8L3 12l6.8-2.2z"/>',
        "daily": '<rect x="3" y="7" width="18" height="14" rx="2"/><path d="M3 12h18m-12 0v3h6v-3M6 7V4h12v3"/>',
        "egg": '<path d="M12 3C8 3 5 10 5 14a7 7 0 0 0 14 0c0-4-3-11-7-11Z"/>',
        "collect": '<path d="M5 19C2 9 9 3 21 3c0 11-5 18-15 15m0 1 11-11"/>',
        "boss": '<path d="M4 4l7 7m-7 0 7-7m2 9 7 7m-7 0 7-7M4 20 20 4"/>',
    }
    pix = QPixmap(48, 48)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.GlobalColor.transparent)
    svg = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" '
           'fill="none" stroke="#B2CDCF" stroke-width="1.6" stroke-linecap="round" '
           'stroke-linejoin="round">' + paths[kind] + '</svg>')
    painter = QPainter(pix)
    QSvgRenderer(QByteArray(svg.encode("utf8"))).render(painter,QRectF(0,0,24,24))
    painter.end()
    return QIcon(pix)


def guidance_button_style(btn,role,icon="",color="#D2E0E6"):
    signature=(role,icon,color)
    if getattr(btn,"_guidance_style",None)==signature:return
    btn._guidance_style=signature
    btn.setObjectName(role)
    btn.setIcon(guidance_icon(icon,color) if icon else QIcon())
    btn.setIconSize(QSize(18,18))
    btn.style().unpolish(btn);btn.style().polish(btn)


def rule(vertical=False):
    item = QFrame()
    item.setObjectName("rule")
    if vertical:
        item.setFixedWidth(1)
    else:
        item.setFixedHeight(1)
    return item



# Display aliases for exact, bundled preset IDs/names only; identity stays raw.
_PRESET_LABELS_KO = {}  # Public source: use supplied names/icons or generic fallback.
_GENERATED_PRESET_NAMES_KO = {}  # Public source: use supplied names/icons or generic fallback.

# Only bundled, specifically identified complete exploration routes qualify.
# No name guessing, private catalogue lookup, or live game state is needed.
_RESET_RUN_FULL_IDS = {100000: "gzhzr-xysg-1-full.apbroute", 101000: "gzhzr-fls-1-full.apbroute"}


def reset_run_choices(area_id, routes):
    """Return author + original safe path point counts for explicit segment choice."""
    expected_id = _RESET_RUN_FULL_IDS.get(area_id)
    if expected_id is None:
        return "", ()
    for route_index, route in enumerate(routes):
        if route["id"] == expected_id:
            choices = tuple(((area_id, route_index, i), len(stroke["points_native"]))
                            for i, stroke in enumerate(route["strokes"])
                            if stroke["points_native"])
            return route.get("author", ""), choices
    return "", ()


def preset_display_labels(route):
    source_name = route["name"]
    record = _PRESET_LABELS_KO.get(route["id"])
    if record is not None and source_name == record[0]:
        return record[1], record[2]
    return source_name.split("（")[0].split("·")[-1].strip(), source_name

def route_display_label(route_id, source_name, preset_origin=False):
    if route_id == "route_1" and source_name == "路线 1":
        return "경로 1"
    return _GENERATED_PRESET_NAMES_KO.get(source_name, source_name) if preset_origin else source_name

def profile_display_label(profile_id, source_name):
    return "기본 프로필" if profile_id == "default" and source_name == "默认账号" else source_name

def combo(name):
    widget = QComboBox()
    widget.setAccessibleName(name)
    widget.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    widget.setMinimumContentsLength(4)
    widget.setFixedHeight(28)
    return widget


class HotkeyButton(QPushButton):
    """Capture one key chord and release it on Escape or loss of focus."""

    def __init__(self, hub, field):
        super().__init__()
        self.hub, self.field = hub, field
        self.setObjectName("record")
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(156, 29)
        self.clicked.connect(self._record)
        self.restore()

    def restore(self):
        self.setChecked(False)
        self.setText(getattr(self.hub.db, self.field))

    def _record(self, checked):
        self.setFocus()
        self.setText("조합키를 눌러 주세요…" if checked else getattr(self.hub.db, self.field))
        self.hub.key_hint.setText("Esc로 입력을 취소할 수 있습니다. F6, F8, F9 및 지도 조작키는 예약된 키입니다.")

    def focusOutEvent(self, event):
        self.restore()
        super().focusOutEvent(event)

    def event(self, event):
        if event.type() != QEvent.Type.KeyPress or not self.isChecked():
            return super().event(event)
        key = event.key()
        if event.isAutoRepeat() or key in (
            Qt.Key.Key_Control, Qt.Key.Key_Shift, Qt.Key.Key_Alt, Qt.Key.Key_AltGr, Qt.Key.Key_Meta
        ):
            return True
        if key == Qt.Key.Key_Escape:
            self.restore()
            return True
        mods = event.modifiers()
        keys = [
            name
            for flag, name in (
                (Qt.KeyboardModifier.ControlModifier, "Ctrl"),
                (Qt.KeyboardModifier.AltModifier, "Alt"),
                (Qt.KeyboardModifier.ShiftModifier, "Shift"),
            )
            if mods & flag
        ]
        name = next((k for k, code in KEY_CODES.items() if code == event.nativeVirtualKey()), None)
        keys.append(name or QKeySequence(key).toString(QKeySequence.SequenceFormat.PortableText))
        try:
            if mods & (Qt.KeyboardModifier.MetaModifier | Qt.KeyboardModifier.KeypadModifier):
                raise ValueError("기본 키보드 영역의 키와 Ctrl, Alt, Shift 조합키를 사용하세요.")
            value = normalize_hotkey("+".join(keys))
            self.hub.db.update_filters(**{self.field: value})
            self.hub.key_hint.setText(f"{value} 적용 완료. 게임 화면으로 돌아가면 사용할 수 있습니다.")
        except (ValueError, OSError) as error:
            self.hub.key_hint.setText(meta.display_error_text(str(error)))
        self.restore()
        self.hub.refresh()
        return True


class Switch(QCheckBox):
    def __init__(self, name, large=False):
        super().__init__()
        self.setAccessibleName(name)
        self.setToolTip(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44 if large else 36, 24 if large else 20)

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        w, h = self.width(), self.height()
        if w <= 4 or h <= 8:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        enabled = self.isEnabled()
        border = (GOLD if self.hasFocus() else MINT if self.isChecked() else QColor("#364954")) if enabled else QColor("#53656D")
        p.setPen(QPen(border, 1))
        p.setBrush((MINT if self.isChecked() else QColor("#24343D")) if enabled else QColor("#35444B"))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), (h - 2) / 2, (h - 2) / 2)
        p.setBrush((QColor("#F4FFFC") if self.isChecked() else QColor("#9AABB6")) if enabled else QColor("#92A4AD"))
        p.setPen(Qt.PenStyle.NoPen)
        d = h - 6
        p.drawEllipse(QRectF(w - d - 3 if self.isChecked() else 3, 3, d, d))


class LayerTile(QPushButton):
    """Borderless clickable layer tile replacing boxed mini-switch rows."""

    def __init__(self, title: str, icon_pixmap: QPixmap):
        super().__init__()
        self.setObjectName("layer_tile")
        self.setCheckable(True)
        self.setAccessibleName(title)
        self.setToolTip(f"「{title}」 지점 레이어 표시/숨기기")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(30)

        self._full_icon = icon_pixmap
        row = box(self, horizontal=True, margins=(8, 0, 8, 0), spacing=6)

        self.icon_label = QLabel()
        self.icon_label.setFixedSize(18, 18)
        self.icon_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self.icon_label)

        self.title_label = label(title, "tile_title")
        self.title_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self.title_label)
        row.addStretch()

        self.count_label = label("0 / 0", "quiet")
        self.count_label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self.count_label)

        self.toggled.connect(self._sync_visual)
        self._sync_visual(False)

    def _sync_visual(self, checked: bool):
        if not self._full_icon.isNull():
            if checked:
                self.icon_label.setPixmap(self._full_icon)
            else:
                dim = QPixmap(self._full_icon.size())
                dim.setDevicePixelRatio(self._full_icon.devicePixelRatio())
                dim.fill(Qt.GlobalColor.transparent)
                p = QPainter(dim)
                p.setOpacity(0.42)
                p.drawPixmap(0, 0, self._full_icon)
                p.end()
                self.icon_label.setPixmap(dim)
        self.title_label.setStyleSheet("color: #EAF2F4; font-weight: 600;" if checked else "color: #8FA3AD;")


class DiagnosticCheck(QCheckBox):
    def paintEvent(self, event):
        super().paintEvent(event)
        if self.isChecked():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(QPen(QColor("#09221B"), 1.7))
            mid = self.height() // 2
            p.drawLine(3, mid, 6, mid + 3)
            p.drawLine(6, mid + 3, 12, mid - 3)


class TitleBar(QWidget):
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None and handle.startSystemMove():
                self.drag = None
                return
            self.drag = event.globalPosition().toPoint() - self.window().frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.MouseButton.LeftButton and getattr(self, "drag", None) is not None:
            self.window().move(event.globalPosition().toPoint() - self.drag)

    def mouseReleaseEvent(self, event):
        self.drag = None

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            action = getattr(self.window(), "toggle_maximized", None)
            if callable(action):
                self.drag = None
                action()
                event.accept()
                return
        super().mouseDoubleClickEvent(event)


STYLE = desktop_qss("""
QFrame#compactCurrent { background:#202E36; border:1px solid #344951; border-radius:8px; }
QScrollArea#compactScroll, QWidget#compactViewport, QWidget#compactContent { background:#0E1A22; border:0; }
QScrollArea#compactScroll QScrollBar:vertical { background:#21343E; width:14px; }
QScrollArea#compactScroll QScrollBar::handle:vertical { background:#718B96; min-height:24px; border-radius:5px; }
QScrollArea#compactScroll QScrollBar::handle:vertical:hover { background:#9EBBC2; }
QProgressBar#compactProgress { background:#3A4B52; border:0; border-radius:2px; }
QProgressBar#compactProgress::chunk { background:@UI_ACCENT@; border-radius:2px; }

QLabel#compactNumber { font-size:13px; font-weight:600; color:#C3DAD9; }
QLabel#compactRouteTitle { font-size:16px; font-weight:600; }
QPushButton#compactTask { background:#23323B; border:1px solid #34464F; border-radius:6px; padding:0px; }
QPushButton#compactTask:hover { background:@UI_HOVER@; border-color:@UI_FOCUS@; }
QPushButton#compactTask:pressed { background:@UI_PRESSED@; }
QPushButton#compactTask:focus { border-color:@UI_FOCUS@; }
QPushButton#compactTask:disabled { background:@UI_DISABLED@; border-color:@UI_DISABLED_BORDER@; }
QLabel#compactTaskName { font-size:14px; font-weight:600; }
QLabel#compactTaskHint { font-size:12px; color:#A8BBC4; }
QLabel#compactTaskName:disabled,QLabel#compactTaskHint:disabled { color:@UI_DISABLED_INK@; }
QFrame#workbench_card {
    background: #14232D;
    border: 1px solid #2B424E;
    border-radius: 8px;
}
QFrame#workbench_card QLabel#section { font-size: 17px; color: #D8E8EC; }
QFrame#workbench_card QLabel#route_now { font-size: 15px; }
QFrame#workbench_card QLabel#row_name, QFrame#workbench_card QLabel#quiet { font-size: 14px; }
QFrame#workbench_card QPushButton { font-size: 15px; }
QFrame#workbench_card QPushButton#ghost_link, QFrame#workbench_card QPushButton#segment { font-size: 13px; }
QFrame#status_bar QLabel#badge { font-size: 14px; }
QFrame#status_bar QLabel#signal { font-size: 13px; }
QLabel#author_original {
    font-family: "Microsoft YaHei UI", "Microsoft JhengHei UI", "SimSun", "Malgun Gothic", "Segoe UI", sans-serif;
    font-size: 13px;
    color: #A9BBC4;
}
QScrollArea#workbench_page, QScrollArea#workbench_page > QWidget > QWidget {
    background: transparent;
    border: none;
}
QScrollBar:vertical { background: #14232D; width: 10px; margin: 0; }
QScrollBar::handle:vertical { background: @UI_SCROLL@; min-height: 24px; border-radius: 4px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0px; }
QWidget {
    font-family: @UI_FONT@;
    font-size: 14px;
    color: #EAF2F4;
}
QLabel { background: transparent; }
QLabel#brand { font-size: 15px; font-weight: bold; color: #EAF2F4; }
QLabel#title { font-family: @UI_FONT@; font-size: 21px; font-weight: 700; color: #EAF2F4; }
QLabel#section { font-size: 15px; font-weight: 600; color: #A9BBC4; }
QLabel#row_name { font-size: 14px; color: #EAF2F4; }
QLabel#quiet { color: #A9BBC4; font-size: 13px; }
QLabel#gold { color: #E5B85C; font-size: 12px; }
QLabel#badge {
    background: transparent;
    color: #4AF2C2;
    font-size: 13px;
    font-weight: bold;
    padding: 0px;
}
QLabel#badge[bound="false"] { color: #8FA3AD; font-weight: normal; }
QLabel#badge[severity="warning"] { color: #F2CA82; font-weight: bold; }
QLabel#badge[severity="error"] { color: #FFA5AA; font-weight: bold; }
QLabel#signal {
    background: transparent;
    color: #8FA3AD;
    font-size: 12px;
    padding: 0px;
}
QLabel#route_now {
    color: #EAF2F4;
    font-size: 13px;
    font-weight: bold;
}
QFrame#rule { background: #24343D; }
QScrollArea#hubSidebarScroll, QScrollArea#hubWorkspaceScroll,
QWidget#hubSidebarScrollViewport, QWidget#hubWorkspaceScrollViewport,
QWidget#hubWorkspaceScrollContent { border:0; background:#0E1A22; }
QFrame#sidebar {
    background: rgba(14, 26, 34, 244);
    border-right: 1px solid #24343D;
}
QFrame#status_bar {
    background: rgba(14, 26, 34, 215);
    border-bottom: 1px solid #24343D;
}
QFrame#update_banner {
    background: rgba(58, 46, 26, 232);
    border-bottom: 1px solid #B89452;
}
QLabel#banner_title {
    color: #F6D58E;
    font-size: 12px;
    font-weight: bold;
}
QLabel#banner_summary {
    color: #E5D7B8;
    font-size: 12px;
}
QPushButton#ver_pill {
    background: rgba(23, 38, 47, 180);
    border: 1px solid #24343D;
    border-radius: 5px;
    color: #8FA3AD;
    font-size: 11px;
    font-family: @UI_FONT@;
    font-weight: normal;
    padding: 2px 7px;
    text-align: left;
}
QPushButton#compactHistory {
    background: #223540;
    border: 1px solid #5B7480;
    border-radius: 5px;
    color: #EAF2F4;
    font-weight: normal;
    padding: 3px 7px;
}
QPushButton#compactHistory:hover { background: #304A56; }
QPushButton#compactHistory:focus { border-color: @UI_FOCUS@; }
QPushButton#ver_pill:hover {
    background: #1F323E;
    color: #4AF2C2;
    border-color: rgba(74, 242, 194, 95);
}
QPushButton#banner_cta {
    background: #E5B85C;
    color: #1C1406;
    border: 0;
    border-radius: 5px;
    padding: 2px 10px;
    font-size: 12px;
    font-weight: bold;
}
QPushButton#banner_cta:hover {
    background: #F4CC78;
}
QPushButton#banner_close {
    background: transparent;
    border: 0;
    color: #C8B58A;
    font-size: 14px;
    padding: 0px 4px;
}
QPushButton#banner_close:hover {
    color: #FFF3D6;
}
QWidget#flat_row {
    background: transparent;
    border-radius: 6px;
}
QWidget#flat_row:hover {
    background: rgba(255, 255, 255, 9);
}
QWidget#picker_row {
    background: rgba(23, 38, 47, 195);
    border-radius: 6px;
}
QSlider { background: transparent; }
QSlider::groove:horizontal { height: 4px; background: #24343D; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #4AF2C2; border-radius: 2px; }
QSlider::handle:horizontal { width: 12px; margin: -4px 0; border-radius: 6px; background: #EAF2F4; }
QSlider::handle:horizontal:focus { background: #E5B85C; }
QLabel#cap {
    background: #17262F;
    border: 1px solid #24343D;
    border-bottom: 2px solid #2F4450;
    border-radius: 5px;
    padding: 1px 7px;
    font-size: 12px;
    font-family: @UI_FONT@;
    color: #EAF2F4;
}
QPushButton, QComboBox {
    color: #EAF2F4;
    background: @UI_BUTTON@;
    border: 1px solid @UI_BORDER@;
    border-radius: 6px;
    padding: 3px 9px;
}
QPushButton { font-family: @UI_FONT@; font-size: 14px; font-weight: 500; }
QPushButton:hover, QComboBox:hover {
    background: @UI_HOVER@;
    border-color: @UI_FOCUS@;
}
QPushButton:pressed { background: @UI_PRESSED@; }
QPushButton:focus, QComboBox:focus { border-color: @UI_FOCUS@; }
QPushButton:disabled, QComboBox:disabled {
    color: @UI_DISABLED_INK@;
    background: @UI_DISABLED@;
    border-color: @UI_DISABLED_BORDER@;
}
QPushButton#ghost_link {
    background: transparent;
    border: 0;
    color: #4AF2C2;
    padding: 2px 6px;
    font-size: 12px;
}
QPushButton#ghost_link:hover {
    background: rgba(74, 242, 194, 28);
}
QPushButton#nextGuidance { background: #203541; border: 1px solid #55717E; color: #EAF2F4; }
QPushButton#nextGuidance:hover { background: #304955; border-color: #9BC8CF; }
QPushButton#nextGuidance:disabled { background: #17252E; border: 1px dashed #657A85; color: #A9BBC4; }
QPushButton#stopGuidance {
    background: #682B36; color: #FFF0F1;
    border: 1px solid #B85A66; font-weight: bold;
}
QPushButton#stopGuidance:hover { background: #863846; border-color: #F39AA3; }
QPushButton#stopGuidance:focus { border-color: #FFD6D9; }
QPushButton#stopGuidance:disabled { background: #33262D; color: #9D8790; border-color: #58434C; }
QPushButton#repeatOn {
    background: #214D43; color: #B4F7DF;
    border: 1px solid #76C9AE; font-weight: bold;
}
QPushButton#repeatOn:hover { background: #2A5F53; }
QPushButton#repeatOff { background: #17262F; color: #D2E0E6; border: 1px solid #38505E; }
QPushButton#repeatOff:hover { background: #233B47; }
QPushButton#routeManage { background: #1C303A; color: #D2E0E6; border: 1px solid #405C69; font-size: 12px; }
QPushButton#routeManage:hover { background: #29434E; }
QPushButton#routeManage:checked { background: #29434E; border-color: #80A1AC; }
QPushButton#routeGoal {
    background: #23323B;
    border: 1px solid #34464F;
    border-radius: 4px;
    text-align: left;
    padding: 3px 10px;
    font-weight: 500;
}
QPushButton#routeGoal:hover { background: @UI_HOVER@; border-color: @UI_BORDER@; }
QPushButton#routeGoal:pressed { background: @UI_PRESSED@; }
QPushButton#routeGoal:focus { border-color: @UI_FOCUS@; }
QPushButton#routeGoal:disabled { color: @UI_DISABLED_INK@; background: transparent; border-color: transparent; border-bottom-color: #34464F; }
QProgressBar#guidanceProgress { background: #2A414B; border: 0; border-radius: 3px; }
QProgressBar#guidanceProgress::chunk { background: #65D7AE; border-radius: 3px; }
QPushButton#app_quit {
    background: #A92738;
    color: #FFFFFF;
    border: 2px solid #D95B67;
    border-radius: 6px;
    padding: 4px 12px;
    font-weight: bold;
}
QPushButton#app_quit:hover { background: #C23546; border-color: #F58A92; }
QPushButton#app_quit:pressed { background: #821C2A; }
QPushButton#app_quit:focus { border-color: #FFFFFF; }
QPushButton#danger_btn {
    background: transparent;
    border: 1px solid #CB777A;
    color: #F2777A;
}
QPushButton#danger_btn:hover {
    background: rgba(242, 119, 122, 30);
    border-color: #F2777A;
}
QPushButton#danger_btn:focus { border-color: @UI_FOCUS@; }
QPushButton#danger_btn:disabled {
    color: #5E737D;
    border-color: rgba(36, 52, 61, 120);
    background: transparent;
}
QPushButton#record {
    font-family: @UI_FONT@;
    font-weight: bold;
    color: #4AF2C2;
}
QPushButton#record:checked {
    background: rgba(74, 242, 194, 42);
    color: #EAF2F4;
    border-color: #4AF2C2;
}
QPushButton#daily {
    background: rgba(229, 184, 92, 36);
    color: #E5B85C;
    border: 1px solid rgba(229, 184, 92, 105);
    font-weight: bold;
    text-align: left;
    padding: 4px 12px;
}
QPushButton#daily:hover {
    background: rgba(229, 184, 92, 58);
    border-color: #E5B85C;
}
QPushButton#segment {
    padding: 2px 8px;
    font-size: 12px;
    background: #17262F;
    border: 1px solid #24343D;
    color: #D2E0E6;
}
QPushButton#segment:disabled { color: #82959F; background: #142129; border: 1px dashed #53656D; }
QPushButton#segment:hover {
    background: #1F323E;
    color: #EAF2F4;
}
QPushButton#routePresets {
    padding: 4px 12px;
    background: #203541;
    border: 1px solid #5B7884;
    border-radius: 6px;
    color: #EAF2F4;
    font-size: 13px;
    font-weight: bold;
    text-align: left;
}
QPushButton#routePresets:hover, QPushButton#routePresets:focus {
    background: #304955;
    border-color: #9BC8CF;
}
QPushButton#routePresets:checked {
    background: #285C54;
    border-color: #83C1B4;
    color: #FFFFFF;
}
QPushButton#displayChoice {
    background: @UI_BUTTON@;
    border: 1px solid @UI_BORDER@;
    border-radius: 6px;
    padding: 6px 8px;
    color: #EAF2F4;
    font-size: 14px;
}
QPushButton#displayChoice:hover { background: @UI_HOVER@; border-color: @UI_FOCUS@; }
QPushButton#displayChoice:checked {
    background: @UI_SELECTED@;
    border-color: @UI_ACCENT@;
    color: #EAF2F4;
    font-weight: bold;
}
QPushButton#displayChoice:focus { border: 2px solid @UI_FOCUS@; padding: 5px 7px; }
QPushButton#displayChoice:disabled { background: @UI_DISABLED@; color: @UI_DISABLED_INK@; border-color: @UI_DISABLED_BORDER@; }
QFrame#displayExample {
    background: #17212A;
    border: 1px solid #40525C;
    border-radius: 6px;
}
QPushButton#segment:checked {
    color: #4AF2C2;
    background: rgba(74, 242, 194, 38);
    border-color: rgba(74, 242, 194, 120);
    font-weight: bold;
}
QPushButton#area {
    border-radius: 6px;
    padding: 2px 8px;
    font-size: 12px;
    background: #17262F;
    border: 1px solid transparent;
    color: #8FA3AD;
}
QPushButton#area:hover { color: #EAF2F4; background: #1F323E; }
QPushButton#area:checked {
    background: rgba(74, 242, 194, 38);
    color: #4AF2C2;
    font-weight: bold;
}
QPushButton#layer_tile {
    background: transparent;
    border: 0;
    border-radius: 6px;
    padding: 0px;
    text-align: left;
}
QPushButton#layer_tile:hover {
    background: rgba(255, 255, 255, 11);
}
QPushButton#layer_tile:checked {
    background: rgba(74, 242, 194, 36);
}
QPushButton#layer_tile:checked:hover {
    background: rgba(74, 242, 194, 52);
}
QPushButton#nav {
    text-align: left;
    background: transparent;
    border: 0;
    border-left: 3px solid transparent;
    border-radius: 5px;
    padding: 6px 12px;
    color: #A9BBC4;
    font-size: 16px;
    font-weight: 500;
}
QPushButton#nav:hover {
    background: rgba(255, 255, 255, 10);
    color: #EAF2F4;
}
QPushButton#nav:checked {
    background: rgba(74, 242, 194, 30);
    border-left: 3px solid #4AF2C2;
    color: #EAF2F4;
    font-weight: 600;
}
QPushButton#panelToCompact, QPushButton#panelToDetail {
    border: 2px solid #E2EAF4; border-radius: 7px; padding: 4px 12px;
    font-weight: 700; color: #101820;
}
QPushButton#panelToCompact { background: #71E6BF; }
QPushButton#panelToDetail { background: #C6B2FF; }
QPushButton#panelToCompact:hover { background: #A2F6D9; }
QPushButton#panelToDetail:hover { background: #E0D5FF; }
QPushButton#panelToCompact:focus, QPushButton#panelToDetail:focus { border: 2px solid #FFFFFF; }
QPushButton#panelToCompact:pressed { background: #50BF99; }
QPushButton#panelToDetail:pressed { background: #AA91EF; }
QPushButton#primary {
    background: @UI_ACCENT@;
    color: @UI_ACCENT_INK@;
    border: 1px solid @UI_ACCENT@;
    border-radius: 6px;
    padding: 8px 10px;
    font-weight: 600;
}
QPushButton#primary:hover { background: @UI_ACCENT_HOVER@; }
QPushButton#primary:pressed { background: @UI_ACCENT_PRESSED@; }
QPushButton#primary:focus { border-color: #EDF8F4; }
QPushButton#primary:disabled { background: #1B303A; color: #71858F; border: 1px solid #29414C; }
QPushButton#workshop {
    background: transparent;
    color: #E5B85C;
    border: 0;
    padding: 5px 8px;
    font-size: 12px;
    font-weight: bold;
}
QPushButton#workshop:hover {
    background: rgba(229, 184, 92, 26);
}
QPushButton#update, QPushButton#release {
    font-size: 12px;
    padding: 2px 9px;
    border-radius: 6px;
}
QPushButton#release {
    background: #3D3222;
    border: 1px solid #B89452;
    color: #F2CC7B;
    font-weight: bold;
}
QPushButton#release:hover {
    background: #4F402A;
    border-color: #E5B85C;
}
QPushButton#chrome {
    background: transparent;
    border: 0;
    font-size: 16px;
    font-family: @UI_FONT@;
    color: #8FA3AD;
    padding: 2px;
}
QPushButton#chrome:hover { background: #1F323E; color: #EAF2F4; }
QPushButton#pin {
    background: transparent;
    border: 1px solid transparent;
    border-radius: 5px;
    font-size: 12px;
    color: #8FA3AD;
    padding: 2px 8px;
}
QPushButton#pin:hover { background: #17262F; color: #EAF2F4; }
QPushButton#pin:checked {
    background: rgba(74, 242, 194, 36);
    color: #4AF2C2;
    font-weight: bold;
}
QCheckBox[diagnostic="true"] { color: #8FA3AD; spacing: 6px; font-size: 12px; }
QCheckBox[diagnostic="true"]::indicator {
    width: 13px;
    height: 13px;
    border: 1px solid #38505C;
    background: #17262F;
    border-radius: 3px;
}
QCheckBox[diagnostic="true"]::indicator:checked {
    background: @UI_ACCENT@;
    border-color: @UI_ACCENT@;
    image: url("@UI_CHECK@");
}
QCheckBox[diagnostic="true"]::indicator:focus { border-color: #E5B85C; }
QCheckBox[updatePreference="true"] { spacing: 7px; color: #DCE7EB; }
QCheckBox[updatePreference="true"]::indicator {
    width: 17px; height: 17px; border: 1px solid #78919D;
    background: #17262F; border-radius: 4px;
}
QCheckBox[updatePreference="true"]::indicator:checked {
    background: @UI_ACCENT@; border-color: @UI_ACCENT@; image: url("@UI_CHECK@");
}
QCheckBox[updatePreference="true"]::indicator:focus,
QCheckBox[updatePreference="true"]::indicator:hover { border-color: #E5B85C; }

QLineEdit {
    background: #17262F;
    border: 1px solid #24343D;
    border-radius: 5px;
    padding: 4px 8px;
}
QInputDialog, QMessageBox, QDialog#release_dialog { background: #0E1A22; }
QTextEdit#notes_body {
    background: #13212A;
    color: #C8DCE2;
    border: 1px solid #24343D;
    border-radius: 8px;
    padding: 12px 14px;
    font-size: 13px;
    selection-background-color: #264F46;
}
QTextEdit#notes_body QScrollBar:vertical {
    background: transparent;
    width: 6px;
    margin: 6px 2px 6px 0;
    border: none;
}
QTextEdit#notes_body QScrollBar::handle:vertical {
    background: rgba(143, 163, 173, 85);
    border-radius: 3px;
    min-height: 28px;
}
QTextEdit#notes_body QScrollBar::handle:vertical:hover {
    background: rgba(74, 242, 194, 175);
}
QTextEdit#notes_body QScrollBar::add-line:vertical,
QTextEdit#notes_body QScrollBar::sub-line:vertical,
QTextEdit#notes_body QScrollBar::add-page:vertical,
QTextEdit#notes_body QScrollBar::sub-page:vertical {
    height: 0px;
    background: none;
    border: none;
}
QLabel#dialog_title { font-size: 17px; font-weight: bold; color: #EAF2F4; }
QLabel#dialog_title_gold { font-size: 17px; font-weight: bold; color: #E5B85C; }
QPushButton#dialog_primary {
    background: #4AF2C2;
    color: #08221B;
    border: 0;
    border-radius: 6px;
    padding: 6px 18px;
    font-weight: bold;
}
QPushButton#dialog_primary:hover { background: #74F7D1; }
QPushButton#dialog_secondary {
    color: #EAF2F4;
    background: #17262F;
    border: 1px solid #24343D;
    border-radius: 6px;
    padding: 6px 16px;
}
QPushButton#dialog_secondary:hover { background: #1F323E; }
QComboBox QAbstractItemView, QMenu {
    background: #17262F;
    color: #EAF2F4;
    border: 1px solid #24343D;
    selection-background-color: #234941;
}
""")


class ReleaseNotesDialog(QDialog):
    """Plain-text release notes and update announcement dialog matching the hub theme."""

    def __init__(self, parent, *, window_title, heading, subtitle, body,
                 mode="history", on_download=None, on_dismiss=None):
        super().__init__(parent)
        self.mode = mode
        self._on_download = on_download
        self._on_dismiss = on_dismiss
        self._dismiss_handled = False
        self.setObjectName("release_dialog")
        self.setWindowTitle(window_title)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowType.WindowContextHelpButtonHint)
        self.setModal(False)
        self.setStyleSheet(STYLE)
        register_window(self,deferred=True)
        self.resize(590, 555)
        self.setMinimumSize(480, 360)

        root = box(self, margins=(22, 18, 22, 18), spacing=10)
        self.title_label = label(heading, "dialog_title_gold" if mode == "update_available" else "dialog_title")
        self.title_label.setTextFormat(Qt.TextFormat.PlainText)
        self.title_label.setWordWrap(True)
        root.addWidget(self.title_label)

        self.subtitle_label = label(subtitle, "quiet")
        self.subtitle_label.setTextFormat(Qt.TextFormat.PlainText)
        self.subtitle_label.setWordWrap(True)
        if not subtitle:
            self.subtitle_label.hide()
        root.addWidget(self.subtitle_label)

        root.addSpacing(2)
        root.addWidget(rule())
        root.addSpacing(2)

        self.content_edit = QTextEdit()
        self.content_edit.setObjectName("notes_body")
        self.content_edit.setReadOnly(True)
        self.content_edit.setAcceptRichText(False)
        self.content_edit.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.content_edit.setLineWrapMode(QTextEdit.LineWrapMode.WidgetWidth)
        self._set_formatted_body(body)
        root.addWidget(self.content_edit, 1)

        actions = box(horizontal=True, spacing=8)
        actions.addStretch()
        self.download_btn = None
        if mode == "update_available":
            self.close_btn = button("나중에", self.reject, "dialog_secondary")
            self.download_btn = button("다운로드 페이지 열기", self._handle_download, "dialog_primary")
            actions.addWidget(self.close_btn)
            actions.addWidget(self.download_btn)
            self.download_btn.setDefault(True)
        else:
            self.close_btn = button("확인", self.accept, "dialog_primary")
            actions.addWidget(self.close_btn)
            self.close_btn.setDefault(True)
        root.addLayout(actions)

    def _set_formatted_body(self, text: str):
        doc = self.content_edit.document()
        doc.clear()
        doc.setDocumentMargin(4)
        cursor = self.content_edit.textCursor()

        header_fmt = QTextCharFormat()
        header_fmt.setForeground(QColor("#7EF5D2"))
        header_font = QFont(self.content_edit.font())
        header_font.setPixelSize(14)
        header_font.setWeight(QFont.Weight.DemiBold)
        header_fmt.setFont(header_font)

        bullet_fmt = QTextCharFormat()
        bullet_fmt.setForeground(QColor("#4AF2C2"))
        bullet_fmt.setFontWeight(QFont.Weight.Bold)

        lead_fmt = QTextCharFormat()
        lead_fmt.setForeground(QColor("#EAF2F4"))
        lead_fmt.setFontWeight(QFont.Weight.DemiBold)

        body_fmt = QTextCharFormat()
        body_fmt.setForeground(QColor("#B8CED6"))

        lines = text.splitlines()
        first_block = True
        pending_gap = False
        for raw in lines:
            line = raw.strip()
            if not line:
                pending_gap = True
                continue
            if not first_block:
                cursor.insertBlock()
            bfmt = QTextBlockFormat()
            bfmt.setLineHeight(138, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
            bfmt.setRightMargin(8)
            if line.startswith("• "):
                bfmt.setTopMargin(6 if pending_gap else 0)
                bfmt.setBottomMargin(12)
                bfmt.setLeftMargin(14)
                bfmt.setTextIndent(-14)
                cursor.setBlockFormat(bfmt)
                cursor.insertText("• ", bullet_fmt)
                rest = line[2:]
                if "：" in rest:
                    head, detail = rest.split("：", 1)
                    cursor.insertText(head + "：", lead_fmt)
                    cursor.insertText(detail, body_fmt)
                else:
                    cursor.insertText(rest, body_fmt)
            elif line.startswith(("v", "V")) and ("（" in line or "·" in line):
                bfmt.setTopMargin(14 if (not first_block or pending_gap) else 0)
                bfmt.setBottomMargin(9)
                cursor.setBlockFormat(bfmt)
                cursor.insertText(line, header_fmt)
            else:
                bfmt.setTopMargin(6 if pending_gap else 0)
                bfmt.setBottomMargin(10)
                cursor.setBlockFormat(bfmt)
                cursor.insertText(line, body_fmt)
            first_block = False
            pending_gap = False

        cursor.movePosition(QTextCursor.MoveOperation.Start)
        self.content_edit.setTextCursor(cursor)

    def _handle_download(self):
        if self._on_download is not None:
            self._on_download()
        self.accept()

    def _notify_dismiss(self):
        if not self._dismiss_handled:
            self._dismiss_handled = True
            if self._on_dismiss is not None:
                self._on_dismiss()

    def done(self, result):
        self._notify_dismiss()
        super().done(result)

    def closeEvent(self, event):
        self._notify_dismiss()
        super().closeEvent(event)


class ControlHubWindow(QWidget):
    manual_queue_completed = pyqtSignal(object)
    floating_map_requested=pyqtSignal()
    floating_hotkey_requested=pyqtSignal(object)
    support_export_finished=pyqtSignal(object,object)
    def __init__(self, db, engine, gps, *, web_port=18765, gpu_info=None, tray_enabled=True,
                 show_startup_notes=None, compat_ui=False, on_restore_normal_ui=None,
                 capture_preference=None, defer_startup_tasks=False, offer_first_use=False):
        # Use Qt.WindowType.Dialog (wtype=3) on a parentless QWidget so Qt 6's
        # qwindows.dll calcPosition (which checks w->type() == Qt::Window == 1)
        # skips Direct3DCreate9 / d3d9on12 probing on Intel Xe iGPUs while keeping
        # identical frameless translucent appearance, taskbar entry and minimize support.
        if compat_ui:
            flags = (
                Qt.WindowType.Dialog
                | Qt.WindowType.WindowMinimizeButtonHint
                | Qt.WindowType.WindowMaximizeButtonHint
                | Qt.WindowType.WindowCloseButtonHint
                | Qt.WindowType.WindowSystemMenuHint
            )
        else:
            flags = (
                Qt.WindowType.Dialog
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowMinimizeButtonHint
                | Qt.WindowType.WindowMaximizeButtonHint
                | Qt.WindowType.WindowSystemMenuHint
            )
        super().__init__(None, flags)
        self.db, self.engine, self.gps = db, engine, gps
        self._support_export_busy=False
        self.support_export_finished.connect(self._finish_support_export,Qt.ConnectionType.QueuedConnection)
        from .update_hud import load_preferences as load_update_preferences
        self.update_preferences_path=Path(db.state_file).parent/"update_ui_preferences.json"
        self.update_preferences=load_update_preferences(self.update_preferences_path)
        self._resume_float_after_update=False
        self._auto_was_active=False
        self.capture_preference = capture_preference
        self.capture_restart_callback=None
        self.capture_backend_info=lambda:{}
        self.capture_restart_cancel=None
        self._capture_restart_armed=False
        from .diagnostics import real_windows_build
        self._capture_win11=QApplication.platformName()=="windows" and real_windows_build()>=22000
        self.compat_ui = bool(compat_ui)
        self.web_url = QUrl(f"http://127.0.0.1:{web_port}/")
        self.workshop_url = QUrl(f"http://127.0.0.1:{web_port}/?tab=workshop")
        self.gpu_info = gpu_info or (lambda: {})
        if self.compat_ui:
            self.setAutoFillBackground(True)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(meta.APP_DISPLAY_NAME)
        lumi = QPixmap(str(meta.STATIC_DIR / "assets" / "lumi_icon.png"))
        self.setWindowIcon(QIcon(lumi))
        self.resize(DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
        install_window_recovery(self)
        self.setStyleSheet(STYLE)

        self.switches, self.groups, self.counts = {}, {}, {}
        self._advanced_mode = False
        self._alert_drag_editor = None
        self._route_builder = None
        self._route_catalog_dialog = None
        from .workshop_cache_dialog import WorkshopSync
        self.workshop_sync = WorkshopSync(db,self)
        self._farm_timer_dialog = None
        self._map_quick_tools = None
        self._map_scene_tools = None
        self._navigation_hud = None
        floating_menu=os.environ.get("AP_FLOATING_MENU")=="1" and not compat_ui
        self._floating_menu_start_pending=floating_menu
        if floating_menu or os.environ.get("AP_MAP_QUICK_TOOLS")=="1":
            from .map_quick_tools import MapQuickTools
            self._map_quick_tools = MapQuickTools(self,global_menu=floating_menu)
            if floating_menu:self._map_scene_tools=MapQuickTools(self,capture_guard=True)
        self._advanced_widgets = []
        self.stats_area_id = None
        self.nav = []
        self.nav_by_id = {}
        self.simple_nav_by_id = {}
        self.page_by_id = {}
        self.subnav_by_id = {}
        self.last_version = self.last_gps = -1
        self._displayed_revision = db.profile_revision
        self._opacity_drag_revision = None
        self._opacity_save = QTimer(self, singleShot=True, interval=250)
        self._opacity_save.timeout.connect(self._flush_opacity)
        QApplication.instance().aboutToQuit.connect(self._flush_opacity)

        self.update_results = SimpleQueue()
        self.update_busy = self.update_manual = False
        self.download_url = ""
        self.available_version = ""
        self.available_changelog = ""
        self.release_dialog = None
        self._unread_release_notes=False
        self.startup_check = QTimer(self, singleShot=True, interval=update_checker.STARTUP_DELAY_MS)
        self.startup_check.setTimerType(Qt.TimerType.PreciseTimer)
        self.startup_check.timeout.connect(partial(self.check_update, automatic=True))
        # App update availability is independent of game capture. One tiny
        # metadata check every five minutes, only for a verified portable channel.
        self.portable_update_check=QTimer(self,interval=5*60*1000)
        self.portable_update_check.timeout.connect(self._periodic_portable_update)
        self.startup_notes_timer = QTimer(self, singleShot=True, interval=STARTUP_NOTES_DELAY_MS)
        self.startup_notes_timer.timeout.connect(self._show_startup_release_notes)

        self._compact_active=False
        self._compact_home=None
        shell = box(self, margins=(1, 1, 1, 1))
        self._expanded_panel=QWidget()
        shell.addWidget(self._expanded_panel,1)
        root = box(self._expanded_panel)

        # Preserve the same controls, with whole-control wrapping at narrow widths.
        bar = self._hub_title_bar = TitleBar()
        top = WrapLayout(bar,spacing=8,right=True)
        top.setContentsMargins(10,4,6,4)
        policy=QSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        bar.setSizePolicy(policy)
        size_group=QWidget()
        size_row=box(size_group,True,spacing=5)
        self._size_label=label("창 크기", "quiet")
        size_row.addWidget(self._size_label)
        self.window_size_select = make_size_selector(self, "main", QSize(DEFAULT_WIDTH, DEFAULT_HEIGHT))
        self.window_size_select.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        size_row.addWidget(self.window_size_select)
        top.addWidget(size_group)
        text_group=QWidget()
        text_row=box(text_group,True,spacing=5)
        self._text_label=label("글자 크기", "quiet")
        text_row.addWidget(self._text_label)
        self.text_scale_select=make_text_selector(self)
        self.text_scale_select.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        text_row.addWidget(self.text_scale_select)
        top.addWidget(text_group)
        self.pin_btn = button("항상 위", self.toggle_pin, "pin")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setToolTip("StarAtlas 제어판을 항상 위에 표시합니다(테두리 없는 창 모드에서 게임 화면 위로 조작 가능).")
        top.addWidget(self.pin_btn)
        self.maximize_btn = None
        self._chrome_controls=[]
        if not self.compat_ui:
            chrome_group=QWidget()
            chrome_row=box(chrome_group,True,spacing=2)
            for glyph, name, action in (("−", "최소화", self.showMinimized), ("□", "최대화", self.toggle_maximized), ("×", "창 닫기 (트레이에 유지)", self.close)):
                control = button(glyph, action, "chrome")
                control.setAccessibleName(name)
                control.setToolTip(name)
                if name == "최대화":
                    self.maximize_btn = control
                control.setMinimumSize(40,28)
                chrome_row.addWidget(control)
                self._chrome_controls.append(control)
            top.addWidget(chrome_group)
        root.addWidget(bar)
        modes = box(horizontal=True,spacing=6,margins=(10,2,10,2))
        modes.addStretch(1)
        self.mode_switch_btn=button("간편 제어판으로",self.switch_panel_mode,"panelToCompact")
        self.mode_switch_btn.setMinimumHeight(36)
        self.mode_switch_btn.setMinimumWidth(160)
        self.mode_switch_btn.setAccessibleName("간편 제어판으로")
        self.compact_home_btn=self.detail_mode_btn=self.mode_switch_btn
        modes.addWidget(self.mode_switch_btn,0,Qt.AlignmentFlag.AlignHCenter)
        modes.addStretch(1)
        root.addLayout(modes)
        root.addWidget(rule())

        # 2. Body: Left Scene Sidebar (168px) + Right Workspace
        body = self._hub_body = box(horizontal=True)
        root.addLayout(body, 1)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        self.sidebar = sidebar
        side=WrapLayout(sidebar,spacing=5)
        side.vertical=True
        side.setContentsMargins(12,12,12,10)
        policy=QSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
        policy.setHeightForWidth(True)
        sidebar.setSizePolicy(policy)
        brand_group=QWidget()
        brand=box(brand_group,horizontal=True,spacing=8)
        icon = QLabel()
        icon.setFixedSize(34, 34)
        pixels = round(34 * max(2, self.devicePixelRatioF()))
        brand_pixmap = lumi.scaled(
            pixels, pixels, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        brand_pixmap.setDevicePixelRatio(pixels / 34)
        icon.setPixmap(brand_pixmap)
        brand.addWidget(icon)
        brand_lbl = self._hub_brand = label(meta.APP_DISPLAY_NAME, "brand")
        brand_lbl.setWordWrap(True)
        brand.addWidget(brand_lbl, 1)
        side.addWidget(brand_group)
        self.sidebar_ver_btn = button(f"{meta.DISPLAY_VERSION} · 업데이트 기록", self.show_release_notes, "ver_pill")
        self.sidebar_ver_btn.setToolTip("내장된 버전별 업데이트 기록 보기")
        self.sidebar_ver_btn.setMinimumHeight(22)
        side.addWidget(self.sidebar_ver_btn)
        self.mode_select = combo("화면 구성")
        self.mode_select.addItem("간편 모드", False)
        self.mode_select.addItem("고급 모드", True)
        self.mode_select.setToolTip("간편 모드는 주요 기능만 표시합니다. 고급 모드에서 세부 설정과 경로 관리를 모두 볼 수 있습니다. 게임 설정이나 진행 기록은 변경하지 않습니다.")
        self.mode_select.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        self.mode_select.setMinimumHeight(34)
        self.mode_select.hide()  # existing mode state, not a visible selector

        self.pages = QStackedWidget()
        for section_id, name, pages in SIMPLE_TASK_SECTIONS:
            nav_btn = button(name, partial(self.select_page, pages[0][0]), "nav")
            nav_btn.setAccessibleName(name)
            nav_btn.setCheckable(True)
            nav_btn.setMinimumHeight(42)
            self.simple_nav_by_id[section_id] = nav_btn
            side.addWidget(nav_btn)
        for section_id, name, pages in TASK_SECTIONS:
            nav_btn = button(name, partial(self.select_page, pages[0][0]), "nav")
            nav_btn.setAccessibleName(name)
            nav_btn.setCheckable(True)
            nav_btn.setMinimumHeight(34)
            self.nav.append(nav_btn)
            self.nav_by_id[section_id] = nav_btn
            side.addWidget(nav_btn)
            nav_btn.hide()

        open_workshop = button("다른 유저의 공유 루트", self.open_public_route_catalog, "workshop")
        open_workshop.setToolTip("다른 유저가 만든 경로를 찾아보고 지도에서 확인합니다.")
        side.addWidget(open_workshop)
        self.online_workshop_link = open_workshop
        self.online_workshop_link.show()
        quit_btn = self._hub_quit_btn = button("완전히 종료", self.quit_application, "app_quit")
        quit_btn.setToolTip("숨기기가 아니라 StarAtlas를 완전히 종료합니다.")
        self._sidebar_scroll=vertical_scroll(sidebar,"hubSidebarScroll")
        sidebar.setObjectName("sidebar")
        self._sidebar_scroll.setAccessibleName("제어판 메뉴")
        body.addWidget(self._sidebar_scroll)
        workspace=QWidget()
        main = box(workspace)
        self._workspace_scroll=vertical_scroll(workspace,"hubWorkspaceScroll")
        self._workspace_scroll.setAccessibleName("제어판 작업 공간")
        body.addWidget(self._workspace_scroll,1)

        # 3. Persistent Global Status Bar (46px) — accessible from every tab
        status_frame = QFrame()
        status_frame.setObjectName("status_bar")
        status_outer = box(status_frame,margins=(PANEL_INSET,6,PANEL_INSET,6),spacing=5)
        status_pane,status_row=wrap_widget(spacing=7)
        self.badge = label("", "badge")
        self.heading = label("", "signal")
        for status_label in (self.badge,self.heading):
            status_label.setWordWrap(True)
            status_label.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Minimum)
        self.signal = self.heading  # Unified compact status readout
        status_text = box(spacing=2)
        status_text.addWidget(self.badge)
        status_text.addWidget(self.heading)
        status_outer.addLayout(status_text)
        self._recovery_plan = None
        self.global_connect_btn = button("게임 연결", self.open_tracking_recovery, "segment")
        self.global_connect_btn.setMinimumHeight(34)
        status_row.addWidget(self.global_connect_btn)
        self._native_map_dialog = None
        self.floating_overlay_hwnd=lambda:0
        self.floating_map_requested.connect(self.toggle_floating_map,Qt.ConnectionType.QueuedConnection)
        self.floating_hotkey_requested.connect(self._handle_floating_hotkey,Qt.ConnectionType.QueuedConnection)
        self._native_route_editor = None
        self.global_map_btn = button("전체 지도", self.open_native_map, "primary")
        self.global_map_btn.setAccessibleName("전체 지도")
        self.global_map_btn.setToolTip("앱에서 전체 지도 열기")
        self.global_map_btn.setMinimumHeight(34)
        status_row.addWidget(self.global_map_btn)
        overlay_group=QWidget()
        overlay_row=box(overlay_group,True,spacing=5)
        self._overlay_label=label("게임 위 표시 설정", "quiet")
        overlay_row.addWidget(self._overlay_label)
        overlay_row.addWidget(self.make_switch("overlay_enabled", "게임 위 표시 설정 · 켜짐은 연결이나 실제 표시를 보장하지 않습니다. 끄면 추적이 일시정지됩니다.", True))
        status_row.addWidget(overlay_group)
        self.global_visibility_btn=button("게임 위 표시 복원" if display_hidden(self.db) else "게임 위 표시 잠시 숨기기",self.toggle_overlay_display,"segment")
        self.global_visibility_btn.setToolTip("현재 연결 여부와 관계없이 이번 실행의 표시만 잠시 숨기거나 복원합니다. 인식과 진행 기록은 계속됩니다.")
        status_outer.addWidget(self.global_visibility_btn)
        self.alert_drag_btn=button("알림 위치 편집",self._open_alert_drag,"segment")
        self.alert_drag_btn.setAccessibleName("게임 화면 알림 위치 편집")
        self.alert_drag_btn.setToolTip("게임 위 샘플 알림을 원하는 곳으로 끌어 놓기")
        status_row.addWidget(self.alert_drag_btn)
        status_outer.addWidget(status_pane)
        main.addWidget(status_frame)



        self.subnav,subnav_outer=wrap_widget(spacing=6)
        subnav_outer.setContentsMargins(PANEL_INSET,4,PANEL_INSET,0)
        for page_id, name in PAGE_LABELS.items():
            sub = button(name, partial(self.select_page, page_id), "segment")
            sub.setCheckable(True)
            sub.setMinimumHeight(28)
            sub.setAccessibleName(name)
            self.subnav_by_id[page_id] = sub
            subnav_outer.addWidget(sub)
        main.addWidget(self.subnav)
        self.pages.setMinimumHeight(180)
        main.addWidget(self.pages, 1)
        root.addWidget(rule())

        footer=QWidget()
        foot=box(footer,True,margins=(10,3,6,3),spacing=6)
        credits=QWidget()
        credit_row=box(credits,spacing=1)
        credit = self._hub_credit = label("원작: hikari\n한국어 번역: 하츠네미쿠", "gold")
        credit.setToolTip(f"원작: {meta.AUTHOR_NAME} · {meta.KOREAN_TRANSLATION_CREDIT}")
        credit.setWordWrap(True)
        credit_row.addWidget(credit)
        license_hint = self._hub_license = label("원본 MIT · 결합 GPLv3 · 자료 권리 별도", "quiet")
        license_hint.setToolTip(meta.DATA_SOURCE_SUMMARY_KO)
        license_hint.setWordWrap(True)
        credit_row.addWidget(license_hint)
        foot.addWidget(credits,1)
        quit_btn.setAccessibleName("완전히 종료")
        quit_btn.setMinimumHeight(38)
        quit_btn.setMinimumWidth(110)
        foot.addWidget(quit_btn,0,Qt.AlignmentFlag.AlignVCenter)
        if not self.compat_ui:
            self.window_size_grip = QSizeGrip(self)
            self.window_size_grip.setAccessibleName("제어판 창 크기 조절")
            self.window_size_grip.setToolTip("오른쪽 아래 모서리를 끌어 앱 창 크기를 조절합니다.")
            self.window_size_grip.setFixedSize(28, 28)
            foot.addWidget(self.window_size_grip, 0, Qt.AlignmentFlag.AlignBottom)
        root.addWidget(footer)

        for page_id, build in (
            ("routes", self.navigation_page),
            ("layers", self.layer_page),
            ("records", self.verify_page),
            ("display", self.display_page),
            ("hotkeys", self.hotkey_page),
            ("profiles", self.profile_page),
            ("about", self.about_page),
            ("connection", self.connection_page),
            ("diagnostics", self.diagnostics_page),
        ):
            self.page_by_id[page_id] = build()
            self.pages.addWidget(self.page_by_id[page_id])

        if not self.compat_ui:
            from .compact_home import CompactHome
            self._compact_home=CompactHome(self,TitleBar,task_icon)
            shell.addWidget(self._compact_home,1)
            self._compact_home.hide()
        from .update_strip import UpdateStrip
        self.update_strip=UpdateStrip(self,self._update_strip_geometry,self._mark_current_notes_seen)
        shell.addWidget(self.update_strip)
        self.update_strip.set_allowed(self.db.auto_check_update)
        self._expanded_size=QSize(self.size())
        self._compact_size=None
        self._compact_auto_size=None
        self._hub_reflow_ready=True
        # Keep the existing status actions adjacent in the keyboard focus chain.
        # Set once after all pages exist; no new controls or focus activation.
        status_focus=(self.global_connect_btn,self.global_map_btn,self.switches["overlay_enabled"],self.global_visibility_btn,self.alert_drag_btn)
        for first,second in zip(status_focus,status_focus[1:]):
            QWidget.setTabOrder(first,second)
        register_window(self)
        self._reflow_hub_chrome()
        self.mode_select.currentIndexChanged.connect(self._set_workbench_mode)
        self._set_workbench_mode(0)
        self.select_page("routes")
        self.refresh()
        if os.environ.get("AP_COMPACT_HOME")=="1" and not self.compat_ui:
            self.set_compact_home(True)
            if offer_first_use:self._compact_home.offer_start_help()
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.refresh)
        self._startup_tasks_started=False
        self._startup_notes_override=show_startup_notes
        if not defer_startup_tasks:
            self.start_startup_tasks()

        self.tray = None
        self._tray_shown = False
        self._on_restore_normal_ui = on_restore_normal_ui
        if tray_enabled:
            try:
                native_tray=os.name=="nt" and QApplication.platformName()=="windows"
                if native_tray or QSystemTrayIcon.isSystemTrayAvailable():
                    if native_tray:
                        from .native_desktop_tray import NativeDesktopTray
                        self.tray=NativeDesktopTray(self,meta.APP_DISPLAY_NAME + (" (호환 제어판)" if self.compat_ui else ""),meta.STATIC_DIR/"assets"/"lumi_icon.ico",self.restore)
                        self.tray_menu=self.tray.menu
                        QApplication.instance().aboutToQuit.connect(self.tray.stop)
                    else:
                        self.tray = QSystemTrayIcon(self.windowIcon(), self)
                        self.tray.setToolTip(meta.APP_DISPLAY_NAME + (" (호환 제어판)" if self.compat_ui else ""))
                        self.tray_menu = QMenu(self)
                    self.tray_update_action = self.tray_menu.addAction("★ 새 버전 출시", self._open_update_from_tray)
                    self.tray_update_action.setVisible(False)
                    self.tray_update_sep = self.tray_menu.addSeparator()
                    self.tray_update_sep.setVisible(False)
                    self.tray_menu.addAction("제어판 표시", self.restore)
                    self.tray_overlay_display_action=self.tray_menu.addAction(display_label(self.db),self.toggle_overlay_display)
                    self.tray_menu.addAction("전체 지도 열기", self.open_native_map)
                    self.tray_menu.addAction("게임 위 지도 열기 / 숨기기 (F9)", self.toggle_floating_map)
                    if self._map_quick_tools is not None and self._map_quick_tools.global_menu:
                        self.tray_game_menu_action=self.tray_menu.addAction("게임 메뉴 다시 표시",lambda:self._map_quick_tools.set_launcher_mode("named"))
                        self.refresh_game_menu_mode()
                    self.tray_menu.addAction("웹 지도 열기 (선택)", lambda: QDesktopServices.openUrl(self.web_url))
                    self.tray_menu.addAction("중국 원본 창작마당 열기(웹)", lambda: QDesktopServices.openUrl(self.workshop_url))
                    self.tray_menu.addSeparator()
                    self.tray_menu.addAction("지원 로그 저장", self.export_support_logs)
                    self.tray_menu.addAction("로그 폴더 열기", self.open_logs)
                    if self.compat_ui and self._on_restore_normal_ui is not None:
                        self.tray_menu.addSeparator()
                        self.tray_menu.addAction("기본 제어판 복구 (다음 실행)", self._restore_normal_ui_mode)
                    self.tray_menu.addSeparator()
                    self.tray_menu.addAction("StarAtlas 종료", self.quit_application)
                    if not native_tray:
                        self.tray.setContextMenu(self.tray_menu)
                        self.tray.activated.connect(
                            lambda reason: self.restore()
                            if reason == QSystemTrayIcon.ActivationReason.Trigger
                            else None
                        )
            except Exception:
                self.tray = None

    def start_startup_tasks(self):
        """Activate periodic work once the desktop startup gate has passed."""
        if self._startup_tasks_started:
            return
        self._startup_tasks_started=True
        self.timer.start()
        if update_checker.automatic_check_enabled(self.db):
            self.startup_check.start()
        if self._should_schedule_startup_notes(self._startup_notes_override):
            self.startup_notes_timer.start()
        pref=workshop_client.local_access()
        if pref is not None and pref.startup_refresh and pref.effective_mode != "off":
            QTimer.singleShot(1500,self.workshop_sync.startup)

    def showEvent(self, event):
        super().showEvent(event)
        if self._compact_home is not None and self._compact_active:
            self._compact_home.show_pending_guide()
        if self.tray is not None and not self._tray_shown:
            self._tray_shown = True
            try:
                self.tray.show()
            except Exception:
                self.tray = None

    def _restore_normal_ui_mode(self):
        if self._on_restore_normal_ui is not None:
            if self._on_restore_normal_ui() is False:
                QMessageBox.warning(self, meta.APP_DISPLAY_NAME, "복구 설정을 저장하지 못했습니다. 지원 로그를 저장해 주세요.")
                return
            QMessageBox.information(self, meta.APP_DISPLAY_NAME, "다음 StarAtlas 실행 시 기본 제어판을 다시 시도합니다. 진행 기록은 그대로 유지됩니다.")

    @property
    def hotkeys(self):
        return getattr(self, "_launcher_filter", None)

    @hotkeys.setter
    def hotkeys(self, launcher_filter):
        self._launcher_filter = launcher_filter
        ctypes.windll.user32.UnregisterHotKey(None, 0xA103)

    def hideEvent(self,event):
        super().hideEvent(event)
        for dialog in list(getattr(self,"_compact_pages",{}).values()):
            dialog.close()
        for panel in (getattr(self,"_collectible_quick",None),
                      getattr(self,"_display_quick",None),getattr(self,"_capture_quick",None),
                      getattr(getattr(self,"_compact_home",None),"_guide",None)):
            if panel is not None:panel.hide()

    def closeEvent(self, event):
        if self._alert_drag_editor is not None:
            self._alert_drag_editor.cancel()
        # X-to-tray hides only the controller. Without a usable tray the
        # same X is an explicit quit request, not an invisible running app.
        # Reuse the normal quit path, including each workspace's close veto.
        if self.tray is not None and self.tray.isVisible():
            if self._toast_layout_save_timer.isActive():self._save_toast_layout()
            self._flush_opacity()
            self.hide()
            event.ignore()
            return
        if not self.quit_application():
            event.ignore()
            return
        self.startup_check.stop()
        self.portable_update_check.stop()
        self.startup_notes_timer.stop()
        if self.release_dialog is not None:
            self.release_dialog.close()
        event.accept()

    def nativeEvent(self,event_type,message):
        # A second explicit launcher click restores a quietly restarted hub.
        # This is an app-owned Windows message, not a game input/hook/network call.
        try:
            if bytes(event_type) in (b"windows_generic_MSG",b"windows_dispatcher_MSG"):
                import ctypes
                from ctypes import wintypes
                msg=wintypes.MSG.from_address(int(message))
                message_id=getattr(self,"_restore_hub_message",None)
                if message_id is None:
                    u32=ctypes.WinDLL("user32",use_last_error=True)
                    u32.RegisterWindowMessageW.argtypes=[wintypes.LPCWSTR]
                    u32.RegisterWindowMessageW.restype=wintypes.UINT
                    message_id=self._restore_hub_message=u32.RegisterWindowMessageW("StarAtlasOverlay.RestoreHub.v1")
                if message_id and msg.message==message_id:
                    QTimer.singleShot(0,self.restore)
                    return True,0
        except (OSError,ValueError,TypeError,AttributeError):pass
        # QWidget's default nativeEvent returns (False, None) in PyQt6.
        # Returning None from this Python override can crash while the binding
        # converts qintptr on Windows; the unhandled message must have a
        # concrete integral result. Qt still performs its normal dispatch.
        return False,0

    def start_background(self):
        """Updater restart must not activate or display the management window."""
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,True)
        if self.tray is not None:
            try:
                self.tray.show();self._tray_shown=True
                if self.tray.isVisible():return
            except Exception:self.tray=None
        self.showMinimized()

    def restore(self):
        self._floating_menu_start_pending=False
        def present():
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating,False)
            return present_workspace(self)
        guard = getattr(self,"_ui_recovery_restore",None)
        if guard is not None and (not self.isVisible() or self.isMinimized()):
            guard(present)
        else:
            present()

    def _reflow_hub_chrome(self):
        if not getattr(self,"_hub_reflow_ready",False) or self._compact_active:return
        # Sidebar width follows actual styled hints, not a text-scale heuristic.
        layout=self.sidebar.layout()
        layout.invalidate()
        bar_width=self._sidebar_scroll.verticalScrollBar().sizeHint().width()
        wanted=max(SIDEBAR_WIDTH,layout.columnWidth()+bar_width)
        # On a narrow work area keep the workspace at usable width; the
        # original sidebar remains reachable above it by vertical scrolling.
        stacked=self.width()<wanted+345
        direction=QBoxLayout.Direction.TopToBottom if stacked else QBoxLayout.Direction.LeftToRight
        if self._hub_body.direction()!=direction:self._hub_body.setDirection(direction)
        if layout.vertical==stacked:
            layout.vertical=not stacked
            layout.invalidate()
            self.sidebar.updateGeometry()
        if stacked:
            self._sidebar_scroll.setMinimumWidth(0)
            self._sidebar_scroll.setMaximumWidth(16777215)
            self._sidebar_scroll.setMaximumHeight(max(76,min(150,self.height()//4)))
        else:
            self._sidebar_scroll.setMaximumHeight(16777215)
            self._sidebar_scroll.setFixedWidth(wanted)
        for combo in (self.window_size_select,self.text_scale_select):
            combo.setMinimumWidth(0)
            combo.setMinimumHeight(0)
            combo.setMinimumSize(combo.sizeHint())
        # Dynamic text/checked state may change button size after a refresh.
        self._hub_title_bar.layout().invalidate()
        self._expanded_panel.layout().invalidate()

    def resizeEvent(self,event):
        super().resizeEvent(event)
        self._reflow_hub_chrome()

    def toggle_maximized(self):
        if self.isMaximized():
            self.showNormal()
        else:
            self.showMaximized()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange:
            control = getattr(self, "maximize_btn", None)
            if control is not None:
                maximized = self.isMaximized()
                name = "창 복원" if maximized else "최대화"
                control.setText("▣" if maximized else "□")
                control.setAccessibleName(name)
                control.setToolTip(name)

    def _open_update_from_tray(self):
        self.restore()
        self.open_update()

    def toggle_pin(self):
        pinned = self.pin_btn.isChecked()
        self.pin_btn.setText("항상 위 켜짐" if pinned else "항상 위")
        self._reflow_hub_chrome()
        hwnd = int(self.winId())
        insert_after = -1 if pinned else -2
        ctypes.windll.user32.SetWindowPos(hwnd, insert_after, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)

    def paintEvent(self, event):
        if self.width() <= 2 or self.height() <= 2:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        path = None
        if self.compat_ui:
            p.fillRect(self.rect(), BG_DARK)
        else:
            path = QPainterPath()
            path.addRoundedRect(r, 12, 12)
            p.setClipPath(path)
            p.fillRect(r, BG_DARK)

        p.setPen(QPen(QColor("#24343D"), 1))
        if path is not None:
            p.drawPath(path)
        else:
            p.drawRect(r)

    def _fit_compact_home(self):
        if not self._compact_active:
            return
        scale=current_scale()
        width=440 if scale==100 else 500
        recent=bool(self._compact_home._size_state)
        height=(550 if recent else 435) if scale==100 else (650 if recent else 545)
        nominal=self._update_compact_minimum()
        wanted=QSize(max(width,nominal.width()),max(height,nominal.height()))
        desired=self._compact_size.expandedTo(nominal) if self._compact_size is not None else wanted
        screen=self.screen()
        available=screen.availableGeometry() if screen is not None else None
        if available is not None:
            # A remembered user size that already fits the work area is valid.
            # Reserve extra edge room only for the automatic default size.
            margin_w,margin_h=(0,0) if self._compact_size is not None else (16,32)
            desired=QSize(min(desired.width(),max(nominal.width(),available.width()-margin_w)),
                          min(desired.height(),max(nominal.height(),available.height()-margin_h)))
        self.resize(desired)
        self.layout().activate()
        compact=self._compact_home
        compact.layout().activate()
        compact._reflow_compact()
        content=compact.scroll.widget()
        content.layout().activate()
        needed=max(content.minimumSizeHint().height(),content.layout().minimumSize().height(),
                   content.layout().heightForWidth(compact.scroll.viewport().width()))
        extra=max(0,needed-compact.scroll.viewport().height())
        if extra and available is not None:
            room=max(0,available.height()-32-self.height())
            self.resize(self.width(),self.height()+min(extra,room))
        self._compact_auto_size=QSize(self.size())

    def _update_compact_minimum(self):
        # Keep the real route card and footer readable at the smallest
        # supported width. Only called on explicit layout/route changes.
        from PyQt6.QtWidgets import QLayout
        compact=self._compact_home
        for button in (compact.resume,compact.pause,compact.skip,compact.stop):
            button.setMinimumHeight(max(28,button.fontMetrics().height()+8))
        # QLabel's minimumSizeHint can describe only one line even when
        # the actual route title wraps. Reserve its full wrapped height at
        # the nominal minimum width, including each real layout margin.
        title=compact.route_title
        title_width=max(360,compact.scroll.viewport().width())
        for layout in (self.layout(),compact.layout(),compact.current.layout()):
            margins=layout.contentsMargins()
            title_width-=margins.left()+margins.right()
        title_width-=2*compact.current.frameWidth()
        title.setMinimumHeight(0)
        title.setMinimumHeight(max(title.fontMetrics().height(),title.heightForWidth(max(1,title_width))))
        for layout in compact.findChildren(QLayout):
            layout.invalidate()
        compact.updateGeometry()
        self.layout().invalidate()
        nominal=QSize(400 if current_scale()>100 else 360,300).expandedTo(self.minimumSizeHint())
        self._window_recovery.nominal_minimum=nominal
        self.setMinimumSize(nominal)
        return nominal

    def switch_panel_mode(self):
        if self.compat_ui:
            self.mode_select.setCurrentIndex(0 if self._advanced_mode else 1)
        elif self._compact_active:
            self.open_expanded_management()
        else:
            self.set_compact_home(True)

    def _sync_panel_switch(self):
        if self.compat_ui:
            text="간편 제어판으로" if self._advanced_mode else "상세 제어판으로"
            role="panelToCompact" if self._advanced_mode else "panelToDetail"
        else:
            text="간편 제어판으로"
            role="panelToCompact"
        self.mode_switch_btn.setText(text)
        self.mode_switch_btn.setAccessibleName(text)
        self.mode_switch_btn.setObjectName(role)
        self.mode_switch_btn.style().unpolish(self.mode_switch_btn)
        self.mode_switch_btn.style().polish(self.mode_switch_btn)

    def set_compact_home(self, enabled):
        if self._compact_home is None or self._compact_active==bool(enabled):
            return
        if self.isMaximized() or self.isFullScreen():
            self.showNormal()
        self._compact_active=bool(enabled)
        if enabled:
            self._expanded_size=QSize(self.size())
            self._compact_auto_size=None
            self._expanded_panel.hide()
            self._compact_home.show()
            self._compact_home.sync()
            self._fit_compact_home()
        else:
            for dialog in list(getattr(self,"_compact_pages",{}).values()):
                dialog.close()
            for name in ("_display_quick","_capture_quick","_collectible_quick"):
                dialog=getattr(self,name,None)
                if dialog is not None:dialog.close()
            if self._compact_auto_size is not None and self.size()!=self._compact_auto_size:
                self._compact_size=QSize(self.size())
            if self._compact_home._guide is not None:self._compact_home._guide.hide()
            self._compact_home.hide()
            self._expanded_panel.show()
            self.mode_select.setCurrentIndex(1)
            nominal=QSize(MIN_WIDTH,MIN_HEIGHT)
            self._window_recovery.nominal_minimum=nominal
            self.setMinimumSize(nominal)
            self.layout().activate()
            self.resize(self._expanded_size)
            self._reflow_hub_chrome()
        # Existing event-only recovery also handles a switch near a screen edge.
        self._window_recovery._screen_changed()

    def open_expanded_management(self):
        self.set_compact_home(False)
        self.mode_select.setCurrentIndex(1)

    def select_page(self, page_id):
        if getattr(self,"_compact_active",False):
            self.set_compact_home(False)
        # Explicit deep links can reveal advanced-only pages; switching modes alone
        # falls back to Help instead of leaving a hidden/unchecked section selected.
        if not self._advanced_mode and page_id not in SIMPLE_PAGE_GROUP:
            self.mode_select.setCurrentIndex(1)
        self.pages.setCurrentWidget(self.page_by_id[page_id])
        groups = PAGE_GROUP if self._advanced_mode else SIMPLE_PAGE_GROUP
        labels = PAGE_LABELS if self._advanced_mode else SIMPLE_PAGE_LABELS
        active = groups[page_id]
        for nav_map, visible in ((self.nav_by_id, self._advanced_mode),
                                 (self.simple_nav_by_id, not self._advanced_mode)):
            for section_id, nav_btn in nav_map.items():
                nav_btn.setVisible(visible)
                nav_btn.setChecked(visible and section_id == active)
        multi = sum(group == active for group in groups.values()) > 1
        for key, sub in self.subnav_by_id.items():
            text = labels.get(key, PAGE_LABELS[key])
            sub.setText(text)
            sub.setAccessibleName(text)
            sub.setVisible(multi and groups.get(key) == active)
            sub.setChecked(key == page_id)
        self.subnav.setVisible(multi)
        self.online_workshop_link.show()
        self._reflow_hub_chrome()
        if page_id == "hotkeys" and hasattr(self, "hotkey_privilege_status"):
            self.refresh_hotkey_diagnosis(check_target=False)

    def select_tab(self, index):
        # Backward-compatible shim; visible controls and update logic use IDs.
        self.select_page(LEGACY_PAGE_ORDER[index] if isinstance(index, int) and index < len(LEGACY_PAGE_ORDER)
                         else list(self.page_by_id)[index] if isinstance(index, int) else index)

    def panel(self, spacing=6):
        page = QScrollArea()
        page.setObjectName("workbench_page")
        page.setFrameShape(QFrame.Shape.NoFrame)
        page.setWidgetResizable(True)
        page.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        pane = QWidget()
        pane.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        page.setWidget(pane)
        return page, box(pane, margins=(PANEL_INSET, 12, PANEL_INSET, 10), spacing=spacing)

    @staticmethod
    def page_header(title_text: str, subtitle_text: str = "", right_widgets=(), *, tooltip_text: str = ""):
        row = box(horizontal=True, spacing=8)
        row.addWidget(label(title_text, "title"))
        if subtitle_text:
            sub_lbl = label(subtitle_text, "quiet")
            if tooltip_text:
                sub_lbl.setToolTip(tooltip_text)
            row.addWidget(sub_lbl, 0, Qt.AlignmentFlag.AlignVCenter)
        row.addStretch()
        for w in right_widgets:
            row.addWidget(w)
        return row

    def switch_row(self, key: str, title_text: str, subtitle_text: str = "", extra_widgets=(), *, tooltip_text: str = ""):
        wrap = QWidget()
        wrap.setObjectName("flat_row")
        wrap.setFixedHeight(28)
        row = box(wrap, horizontal=True, margins=(6, 0, 6, 0), spacing=8)
        name_lbl = label(title_text, "row_name")
        if tooltip_text:
            wrap.setToolTip(tooltip_text)
            name_lbl.setToolTip(tooltip_text)
        row.addWidget(name_lbl)
        if subtitle_text:
            sub_lbl = label(subtitle_text, "quiet")
            if tooltip_text:
                sub_lbl.setToolTip(tooltip_text)
            row.addWidget(sub_lbl)
        row.addStretch()
        for w in extra_widgets:
            row.addWidget(w)
        sw = self.make_switch(key, title_text)
        if subtitle_text or tooltip_text:
            sw.setToolTip(tooltip_text or f"{title_text}：{subtitle_text}")
        row.addWidget(sw)
        return wrap

    # =========================================================================
    # Tab 0: 领航 (Default Home — Preset Routes + Active Route + Follow Mode)
    # =========================================================================
    def navigation_page(self):
        page, col = self.panel(spacing=9)
        self.home_col = col

        self.preset_area = combo("안내 지역 선택")
        self._region_explicit = False
        self._detected_route_area = None
        self.preset_area.activated[int].connect(self._mark_route_region_explicit)
        self.preset_area.setFixedWidth(136)
        self.catalog_button = button("내 루트", self.open_saved_route_catalog)
        self.catalog_button.setToolTip("내가 만든 루트를 찾습니다. 즐겨찾기와 최근 사용은 내 루트 목록에서 볼 수 있습니다.")
        col.addLayout(self.page_header("탐험", tooltip_text="게임 조작은 직접, 길 안내만 제공"))
        self.quick_card = QFrame()
        self.quick_card.setObjectName("workbench_card")
        self.quick_card.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        quick = box(self.quick_card, margins=(14, 10, 14, 10), spacing=7)
        region_wrap,region_row = wrap_widget(spacing=6)
        region_row.addWidget(label("탐험할 지역", "row_name"))
        region_row.addWidget(self.preset_area)
        self.current_region_btn = button("현재 지역 사용", self.use_detected_region, "primary")
        self.current_region_btn.setFixedHeight(30)
        self.current_region_btn.hide()
        region_row.addWidget(self.current_region_btn)
        self.home_nearby_btn = button("주변 보기", self.open_nearby_map, "segment")
        self.home_nearby_btn.setToolTip("현재 위치 주변 키보 · 채집물 · 상자 · 알 확인")
        self.home_nearby_btn.setFixedHeight(30)
        region_row.addWidget(self.home_nearby_btn)
        self.home_connection_btn = self.global_connect_btn  # global, always visible
        quick.addWidget(region_wrap)
        self.region_mismatch_hint = label("", "gold")
        self.region_mismatch_hint.setWordWrap(True)
        self.region_mismatch_hint.hide()
        quick.addWidget(self.region_mismatch_hint)
        route_wrap=route_actions=RouteActionGrid(spacing=6)
        self.daily_quick_btn = button("일일 상자런\n매일 상자 후보 순회", self.start_daily_quick)
        self.daily_quick_btn.setMinimumHeight(36)
        self.ai_route_direct_button = button("새 루트 만들기", self.open_ai_route_direct)
        self.ai_route_direct_button.setObjectName("aiRouteDirectButton")
        self.ai_route_direct_button.setToolTip("찾고 싶은 키보·보스·채집물·알을 고르면 방문 순서를 추천합니다. 여러 종류를 함께 선택할 수도 있습니다.")
        self.ai_route_direct_button.setMinimumHeight(34)
        self.catalog_button.setMinimumHeight(34)
        self.reset_run_btn = button("리셋런 경로 선택", self.open_reset_run)
        self.reset_run_btn.setMinimumHeight(36)
        self.reset_run_btn.setAccessibleName("리셋런 전체 탐색 구간 선택")
        # Common tasks share the existing planner; no new route or tracker engine.
        self.goal_shortcuts = {}
        for goal, title, hint in (
            ("shiny", "반짝런 경로 찾기", "찾고 싶은 키보를 골라 후보 서식지 경로를 만듭니다."),
            ("egg", "알런 경로 찾기", "키보 알이 나타날 수 있는 장소를 골라 경로를 만듭니다."),
            ("collect", "채집런 경로 찾기", "농작물, 광석 등 원하는 재료를 고릅니다."),
            ("boss", "보스런 경로 찾기", "원하는 필드 보스의 위치를 골라 경로를 만듭니다."),
        ):
            shortcut = button(title, partial(self.open_ai_route_direct, initial_goal=goal))
            shortcut.setToolTip(hint + " 이미 열린 경로 만들기 창은 그대로 유지합니다.")
            shortcut.setAccessibleDescription(hint)
            shortcut.setMinimumHeight(36)
            self.goal_shortcuts[goal] = shortcut
        for i, (kind,b) in enumerate((("reset",self.reset_run_btn), ("shiny",self.goal_shortcuts["shiny"]),
                                ("daily",self.daily_quick_btn), ("egg",self.goal_shortcuts["egg"]),
                                ("collect",self.goal_shortcuts["collect"]), ("boss",self.goal_shortcuts["boss"]))):
            b.setObjectName("routeGoal")
            b.setIcon(task_icon(kind))
            b.setIconSize(QSize(21,21))
            route_actions.addWidget(b)
        quick.addWidget(route_wrap)
        shared_wrap=shared_row=RouteActionGrid(spacing=8)
        self.preset_expand_btn = button("스타아틀라스 제공 루트", self.toggle_legacy_presets, "routePresets")
        self.preset_expand_btn.setCheckable(True)
        self.preset_expand_btn.setAccessibleName("스타아틀라스 제공 루트")
        self.preset_expand_btn.setToolTip("목적별 대표 추천 경로와 원본 기본 구간을 확인합니다. 추천은 현재 로컬 카탈로그 기준입니다.")
        self.preset_expand_btn.setFixedHeight(34)
        shared_row.addWidget(self.preset_expand_btn)
        self.shared_routes_btn = button("다른 유저의 공유 루트", self.open_public_route_catalog, "workshop")
        self.shared_routes_btn.setFixedHeight(38)
        self.shared_routes_btn.setToolTip("프로밀리아 가이드 · 아주르 바이브 · 중국 StarAtlas 창작마당의 경로를 한곳에서 찾아봅니다.")
        shared_row.addWidget(self.shared_routes_btn)
        quick.addWidget(shared_wrap)
        quick.addWidget(label("경로 관리", "row_name"))
        library_wrap=library_row=RouteActionGrid(spacing=8)
        library_row.addWidget(self.ai_route_direct_button)
        library_row.addWidget(self.catalog_button)
        self.manual_route_btn = button("지도에서 직접 만들기", self.open_native_route_editor)
        self.manual_route_btn.setToolTip("지도 지점을 직접 골라 방문 순서를 정합니다.")
        self.manual_route_btn.setMinimumHeight(34)
        library_row.addWidget(self.manual_route_btn)
        quick.addWidget(library_wrap)
        self.home_route_hint = label("", "quiet")
        self.home_route_hint.setWordWrap(True)
        hint_row=box(horizontal=True,spacing=6)
        hint_row.addWidget(label("상자 출현·획득 미보장","quiet"))
        hint_row.addStretch()
        self.route_help_btn=button("경로 안내",self.toggle_route_help,"ghost_link")
        self.route_help_btn.setCheckable(True)
        self.route_help_btn.setAccessibleDescription("일일 경로와 지역 선택 안내 펼치기")
        hint_row.addWidget(self.route_help_btn)
        quick.addLayout(hint_row)
        self.home_route_hint.setWordWrap(True)
        self.home_route_hint.hide()
        quick.addWidget(self.home_route_hint)

        self.preset_pages = QStackedWidget()
        self.preset_pages.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        self.preset_buttons = {}
        self._preset_recommendation_boxes={}
        self._legacy_preset_panels={}
        self._legacy_preset_toggles={}
        self.daily_quick_choices = {}
        self.reset_run_by_area = {}
        for aid, routes in self.db.routes_by_area.items():
            if not routes:
                continue
            self.preset_area.addItem(area_label(aid, self.db.areas[aid].name), aid)
            self.reset_run_by_area[aid] = reset_run_choices(aid, routes)
            panel = QWidget()
            outer = box(panel, spacing=7)
            recommended=QWidget()
            rec_layout=box(recommended,spacing=5)
            self._preset_recommendation_boxes[aid]=rec_layout
            outer.addWidget(recommended)
            legacy=QWidget()
            group=box(legacy,spacing=5)
            self._legacy_preset_panels[aid]=legacy
            old_toggle=button("원본 기본 구간 더 보기",partial(self._toggle_original_presets,aid),"segment")
            old_toggle.setCheckable(True);old_toggle.setMinimumHeight(30)
            self._legacy_preset_toggles[aid]=old_toggle
            outer.addWidget(old_toggle);outer.addWidget(legacy);legacy.hide()
            ordered = sorted(
                enumerate(routes), key=lambda entry: not entry[1]["id"].startswith("daily_chest_")
            )
            for index, route in ordered:
                strokes = route["strokes"]
                title, preset_full_label = preset_display_labels(route)
                daily = route["id"].startswith("daily_chest_")
                if len(strokes) > 1:
                    group.addWidget(label(title, "section"))
                grid = QGridLayout()
                grid.setContentsMargins(0, 0, 0, 0)
                grid.setSpacing(5)
                for i, stroke in enumerate(strokes):
                    text = str(stroke["label"] or i + 1)
                    import math
                    points=stroke["points_native"]
                    scale=self.db.areas[aid].projection.scale
                    distance=sum(math.dist(a,b) for a,b in zip(points,points[1:]))/scale if scale else 0.
                    warps=[p for p in self.db.pois_by_area.get(aid,()) if p.category=="teleport"]
                    nearest=min(warps,key=lambda p:math.dist(points[0],(p.native_px,p.native_py))) if points and warps else None
                    nearby=(nearest.name_ko or nearest.name).split("·")[0] if nearest and scale and math.dist(points[0],(nearest.native_px,nearest.native_py))/scale<=400 else "지도 출발점"
                    if daily:
                        text = f"일일 상자 후보 {len(points)}곳 · 비행 약 {distance/480:.1f}분"
                    else:
                        text=f"{title if len(strokes)==1 else nearby+' · '+str(i+1)+'구간'}\\n{distance/1000:.2f}km · 약 {distance/480:.1f}분"
                    key = (aid, index, i)
                    btn = button(text, self.start_daily_quick if daily else partial(self.activate_preset, key), "daily" if daily else "segment")
                    stroke_label = area_label(aid, str(stroke["label"])) if daily else stroke["label"]
                    btn.setToolTip(f"{preset_full_label} · {stroke_label}\n일일 보물상자 후보 {len(stroke['points_native'])}개 지점(출현 후보이며 매일 갱신)" if daily else f"{preset_full_label} · {stroke_label}")
                    btn.setAccessibleName(btn.toolTip())
                    btn.setMinimumHeight(34 if daily else 52)
                    btn.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
                    btn.setMinimumWidth(0)
                    self.preset_buttons[key] = btn
                    if daily and stroke["points_native"]:
                        self.daily_quick_choices.setdefault(aid, (key, len(stroke["points_native"])))
                    if daily:grid.addWidget(btn,i,0,1,2)
                    else:grid.addWidget(btn, i // 2, i % 2)
                group.addLayout(grid)
            outer.addStretch()
            self.preset_pages.addWidget(panel)
        self.preset_area.currentIndexChanged[int].connect(self.preset_pages.setCurrentIndex)
        self.preset_area.currentIndexChanged[int].connect(self.refresh_daily_quick)
        self.preset_area.currentIndexChanged[int].connect(self._refresh_expanded_presets)
        self.refresh_daily_quick()
        # Presets are placed after current navigation controls below.

        # A single current-route card, followed by quick start. All actions use existing handlers.
        self.current_card = QFrame()
        self.current_card.setObjectName("workbench_card")
        self.current_card.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Maximum)
        current_col = box(self.current_card, margins=(14, 10, 14, 10), spacing=7)
        now_head = box(horizontal=True, spacing=8)
        now_head.addWidget(label("현재 안내", "section"))
        now_head.addStretch()
        self.manage_btn = button("경로 관리", self.toggle_route_management, "routeManage")
        self.manage_btn.setCheckable(True)
        self.manage_btn.setMinimumHeight(28)
        self.manage_btn.setToolTip("현재 경로의 이름 변경, 역방향, 처음부터 안내, 파일 내보내기, 새 경로, 삭제")
        guidance_button_style(self.manage_btn,"routeManage","down")
        now_head.addWidget(self.manage_btn)
        current_col.addLayout(now_head)

        current = box(horizontal=True, spacing=6)
        self.current_route = label("", "route_now")
        self.current_route.setTextFormat(Qt.TextFormat.PlainText)
        self.current_route.setWordWrap(True)
        current.addWidget(self.current_route, 1)
        if is_enabled("route_segments"):
            self.segment_select = combo("경로 구간 전환")
            self.segment_select.setFixedWidth(138)
            self.segment_select.activated[int].connect(self.select_segment)
            self.segment_select.hide()
            current.addWidget(self.segment_select)
        current_col.addLayout(current)
        self.guidance_progress=QProgressBar()
        self.guidance_progress.setObjectName("guidanceProgress")
        self.guidance_progress.setTextVisible(False)
        self.guidance_progress.setFixedHeight(6)
        self.guidance_progress.setAccessibleName("안내 순서 진행률")
        self.guidance_progress.setToolTip("안내 순서 진행률이며 실제 방문이나 획득 완료율은 아닙니다.")
        self.guidance_progress.hide()
        current_col.addWidget(self.guidance_progress)
        self.daily_status_badge = label("", "quiet")
        self.daily_status_badge.setWordWrap(True)
        self.daily_status_badge.hide()
        self._daily_status_revision = None
        current_col.addWidget(self.daily_status_badge)

        picker_line = box(horizontal=True, spacing=8)
        picker_line.addWidget(label("최근 경로 전환", "quiet"))
        self.route_select = combo("이전에 안내한 경로 전환")
        self.route_select.activated[int].connect(self.switch_route)
        picker_line.addWidget(self.route_select, 1)
        self.saved_catalog_btn = button("내 루트", self.open_saved_route_catalog, "ghost_link")
        self.saved_catalog_btn.setToolTip("아직 안내를 시작하지 않은 경로도 포함한 내가 만든 경로 목록을 엽니다.")
        self.saved_catalog_btn.setFixedHeight(30)
        picker_line.addWidget(self.saved_catalog_btn)
        current_col.addLayout(picker_line)
        self.manual_queue_btn = button("여러 경로 이어가기", self.open_manual_route_queue, "ghost_link")
        self.manual_queue_btn.setToolTip("기존 경로를 순서대로 묶고 다음 안내는 직접 시작합니다.")
        current_col.addWidget(self.manual_queue_btn)
        self.guidance_export_btn = button("\uc548\ub0b4 \uacbd\ub85c \ub0b4\ubcf4\ub0b4\uae30", self.export_guidance_route, "ghost_link")
        self.guidance_export_btn.setToolTip("\ud604\uc7ac \ub610\ub294 \uc800\uc7a5\ub41c \uacbd\ub85c\ub97c JSON\uc73c\ub85c \uc800\uc7a5\ud569\ub2c8\ub2e4. \uc644\ub8cc \uae30\ub85d\uc740 \uc800\uc7a5\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4.")
        self.guidance_export_btn.setFixedHeight(28)


        self.route_action_panel = QWidget()
        actions = box(self.route_action_panel, horizontal=True, spacing=5)
        self.skip = button("다음 지점", lambda: self.route_action(skip_with_toast, self.gps, self.engine), "nextGuidance")
        self.skip.setToolTip("현재 경유 지점 건너뛰기")
        self.restart = button("처음부터 안내", self.restart_current_guidance)
        self.restart.setToolTip("현재 경로 처음부터 안내")
        self.replay = self.restart
        self.pause_route_btn = button("일시정지", self.toggle_route_pause, "primary")
        self.pause_route_btn.setToolTip("현재 경로와 진행 지점을 유지하고 안내만 멈춥니다.")
        self.stop_route_btn = button("안내 종료", self.stop_current_guidance, "stopGuidance")
        guidance_button_style(self.stop_route_btn,"stopGuidance","stop","#FFF0F1")
        self.stop_route_btn.setToolTip("현재 안내를 종료하고 진행 지점을 보관합니다. 삭제하지 않습니다.")
        self.resume_saved_btn = button("이어서 안내", self.resume_saved_guidance, "primary")
        self.resume_saved_btn.hide()
        self._resume_saved_route_id = None
        self._resume_saved_route_version = None
        self._replay_saved_completed = False
        for b in (self.pause_route_btn, self.resume_saved_btn, self.skip, self.stop_route_btn):
            b.setFixedHeight(40)
            actions.addWidget(b, 1)
        self.pause_route_btn.setVisible(callable(getattr(self.gps, "set_paused", None)))
        current_col.addWidget(self.route_action_panel)
        self.repeat_row=QWidget()
        repeat_layout=box(self.repeat_row,horizontal=True,spacing=6)
        repeat_note=label("마지막 지점 후 처음부터","quiet");repeat_note.setWordWrap(True)
        repeat_layout.addWidget(repeat_note,1)
        self.repeat_route_btn=button("반복 꺼짐",self.toggle_route_repeat,"repeatOff")
        self.repeat_route_btn.setCheckable(True)
        guidance_button_style(self.repeat_route_btn,"repeatOff","repeat")
        self.repeat_route_btn.setToolTip("켜면 마지막 지점 도착 후 같은 경로의 안내만 처음부터 이어갑니다. 게임 조작·획득 기록은 바꾸지 않습니다.")
        self.repeat_route_btn.setMinimumHeight(30)
        repeat_layout.addWidget(self.repeat_route_btn)
        self.repeat_row.hide()
        current_col.addWidget(self.repeat_row)
        self.manage_panel = QWidget()
        manage_col = box(self.manage_panel, spacing=6)
        self.manage_col=manage_col
        hint=label("안내를 다시 시작하거나 순서를 바꾸고, 이름·파일·저장 위치를 관리할 수 있습니다.","quiet")
        hint.setWordWrap(True);manage_col.addWidget(hint)
        grid=QGridLayout();grid.setSpacing(6)
        managed=[self.restart,self.guidance_export_btn]
        self.guidance_export_btn.setText("루트 파일 내보내기")
        self.guidance_export_btn.setObjectName("segment")
        if is_enabled("route_reverse"):
            from .modules.route_reverse import reverse_route_state
            self.reverse_btn = button("순서 뒤집기", partial(self.route_action, reverse_route_state, self.gps))
            self.reverse_btn.setToolTip("전체 경로의 순서를 뒤집고 새 첫 지점부터 안내합니다.")
            managed.append(self.reverse_btn)
        if is_enabled("route_editing"):
            self.rename_btn = button("이름 변경", self.rename_route)
            self.rename_btn.setToolTip("현재 경로의 이름을 바꿉니다.")
            managed.append(self.rename_btn)
        self.new_route_btn = button("저장하고 새 경로", partial(self.route_action, self.gps.start_new_route))
        self.new_route_btn.setToolTip("현재 경로와 진행 지점을 저장한 뒤 새로운 빈 경로를 엽니다. 내 경로 목록에서 이전 경로를 다시 선택할 수 있습니다.")
        managed.append(self.new_route_btn)
        self.delete = button("현재 경로 삭제", self.confirm_delete, "danger_btn")
        self.delete.setToolTip("현재 경로를 삭제합니다. 안내 종료와 달리 경로 자체를 삭제하므로 확인을 요청합니다.")
        managed.append(self.delete)
        for i,btn in enumerate(managed):
            btn.setMinimumHeight(32);btn.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
            grid.addWidget(btn,i//2,i%2)
        grid.setColumnStretch(0,1);grid.setColumnStretch(1,1)
        manage_col.addLayout(grid)
        current_col.addWidget(self.manage_panel)
        self.manage_panel.hide()
        col.addWidget(self.quick_card)
        col.addWidget(self.current_card)

        col.addWidget(self.preset_pages)
        self.preset_pages.hide()

        self.farm_timer_btn = button("반복 런 타이머 · 직접 기록", self.open_farm_timer, "segment")
        self.farm_timer_btn.setToolTip("직접 기록한 처치·포획 지점의 경과시간을 확인합니다. 완료 기록이나 반복 안내와는 별개입니다.")
        self.farm_timer_btn.setFixedHeight(30)
        col.addWidget(self.farm_timer_btn)
        self._advanced_widgets.append(self.farm_timer_btn)
        self.farm_timer_btn.hide()

        if is_enabled("free_follow_compass"):
            self.arrival_expand_btn = button("다음 지점 판정 설정", self.toggle_arrival_settings, "segment")
            self.arrival_expand_btn.setCheckable(True)
            self.arrival_expand_btn.setFixedHeight(30)
            self.manage_col.addWidget(self.arrival_expand_btn)
            self._advanced_widgets.append(self.arrival_expand_btn)
            self.arrival_panel = QWidget()
            follow_row = box(self.arrival_panel, horizontal=True, spacing=6)
            follow_row.addWidget(label("다음 지점 판정", "row_name"))
            self.follow_detail = label("", "quiet")
            follow_row.addWidget(self.follow_detail)
            follow_row.addStretch()
            self.follow_buttons = {}
            descriptions = (
                ("strict", "가깝게", "지점 10.5 m 이내 도달"),
                ("relaxed", "넓게", "지점 32 m 이내 도달"),
                ("free", "자유", "전체 경로 표시 · 자유 탐색"),
            )
            for mode, title, detail in descriptions:
                btn = button(title, partial(self.set_option, "gps_follow_mode", mode), "segment")
                btn.setCheckable(True)
                btn.setAutoExclusive(True)
                btn.setAccessibleName(detail)
                btn.setToolTip(detail)
                btn.setFixedSize(50, 26)
                self.follow_buttons[mode] = btn
                follow_row.addWidget(btn)
            self.manage_col.addWidget(self.arrival_panel)
            self.arrival_panel.hide()
        self.advanced_hint = label("세부 도착 설정은 고급 모드에 있습니다.", "quiet")
        col.addWidget(self.advanced_hint)
        col.addStretch()

        return page

    def _set_workbench_mode(self, index):
        self._advanced_mode = bool(self.mode_select.itemData(index))
        self._sync_panel_switch()
        if not self._advanced_mode and self._farm_timer_dialog is not None:
            self._farm_timer_dialog.close()
        if not self._advanced_mode and hasattr(self,"toast_custom_panel"):
            self.toast_custom_panel.hide()
        for widget in self._advanced_widgets:
            widget.setVisible(self._advanced_mode)
        has_route=bool(self.gps.get_snapshot().waypoints)
        self.manage_btn.setVisible(has_route or self._advanced_mode)
        self.manage_panel.setVisible((has_route or self._advanced_mode) and self.manage_btn.isChecked())
        self.preset_pages.setVisible(self.preset_expand_btn.isChecked())
        if hasattr(self, "arrival_panel"):
            self.arrival_panel.setVisible(self._advanced_mode and self.arrival_expand_btn.isChecked())
        self.advanced_hint.setVisible(not self._advanced_mode)
        page = next((key for key, widget in self.page_by_id.items()
                     if widget is self.pages.currentWidget()), "routes")
        if not self._advanced_mode and page not in SIMPLE_PAGE_GROUP:
            page = "connection"
        self.select_page(page)
        self._refresh_capture_tools_visibility()

    def restart_current_guidance(self):
        gps = self.gps.get_snapshot()
        if not gps.waypoints:
            return
        if gps.active_idx > 0 and QMessageBox.question(
            self, "처음부터 안내", "현재 경로의 진행 지점을 처음으로 되돌리고 안내를 시작할까요? 완료 기록과 다른 경로는 유지됩니다.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return
        self.route_action(self.gps.restart_route, resume=True,
                          gps_version=gps.gps_version, route_id=gps.route_id)

    def toggle_route_pause(self):
        action = getattr(self.gps, "set_paused", None)
        if not callable(action):
            return
        gps = self.gps.get_snapshot()
        self.route_action(action, not gps.paused, gps_version=gps.gps_version, route_id=gps.route_id)

    def toggle_route_repeat(self):
        action=getattr(self.gps,"set_repeat_guidance",None)
        if not callable(action):return
        gps=self.gps.get_snapshot()
        self.route_action(action,not gps.repeat_enabled,gps_version=gps.gps_version,route_id=gps.route_id)
        # The GPS snapshot is authoritative even when the request fails.
        self.repeat_route_btn.setChecked(self.gps.get_snapshot().repeat_enabled)

    def open_manual_route_queue(self):
        from .manual_route_queue_dialog import ManualRouteQueueDialog
        dialog = getattr(self, "_manual_route_queue_dialog", None)
        if dialog is not None and (dialog.profile != self.db.active_profile_id
                                   or dialog.revision != self.db.profile_revision):
            dialog.release_token()
            self.manual_queue_completed.disconnect(dialog.on_completion)
            dialog.close()
            dialog.deleteLater()
            dialog = None
        if dialog is None:
            dialog = ManualRouteQueueDialog(self)
            self._manual_route_queue_dialog = dialog
            self.manual_queue_completed.connect(dialog.on_completion, Qt.ConnectionType.QueuedConnection)
        if self.engine is not None:
            self.engine.on_manual_queue_completed = self.manual_queue_completed.emit
        if dialog.state is not None:
            dialog.run(dialog.refresh)
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()

    def stop_current_guidance(self):
        gps = self.gps.get_snapshot()
        if gps.waypoints:
            self.route_action(self.gps.stop_guidance, route_id=gps.route_id)

    def resume_saved_guidance(self):
        gps = self.gps.get_snapshot()
        route_id = self._resume_saved_route_id
        version=self._resume_saved_route_version
        if route_id and self._replay_saved_completed:
            if not gps.waypoints or (gps.completed and gps.route_id==route_id):
                self.route_action(self.gps.replay_completed_guidance, route_id, gps_version=version)
        elif not gps.waypoints and route_id:
            self.route_action(self.gps.resume_saved_guidance, route_id, gps_version=version)

    def toggle_route_management(self):
        visible = self.manage_btn.isChecked()
        self.manage_panel.setVisible(visible)
        self.manage_btn.setText("경로 관리 접기" if visible else "경로 관리 · 이름/순서/저장")
        guidance_button_style(self.manage_btn,"routeManage","up" if visible else "down")

    def toggle_arrival_settings(self):
        visible = self._advanced_mode and self.arrival_expand_btn.isChecked()
        self.arrival_panel.setVisible(visible)
        self.arrival_expand_btn.setText("다음 지점 판정 접기" if visible else "다음 지점 판정 설정")

    def _mark_route_region_explicit(self, *_):
        self._region_explicit = True
        self._update_route_region_hint()

    def use_detected_region(self):
        aid = self._detected_route_area
        index = self.preset_area.findData(aid) if aid is not None else -1
        if index >= 0:
            self._region_explicit = True
            self.preset_area.setCurrentIndex(index)
            self._update_route_region_hint()

    def _refresh_home_region(self, snap):
        # The accepted location is only a browsing default. Never activate or
        # change a route, and never overwrite an explicit region choice.
        from .tracking_status import display_tracking
        from time import perf_counter
        state = display_tracking(snap,enabled=self.db.overlay_enabled,now=perf_counter())
        aid = snap.active_area_id if state == "fix" and snap is not None else None
        if aid is not None and self.preset_area.findData(aid) < 0:
            aid = None
        if aid == self._detected_route_area:
            return
        self._detected_route_area = aid
        if aid is not None and not self._region_explicit:
            self.preset_area.setCurrentIndex(self.preset_area.findData(aid))
        self._update_route_region_hint()

    def _update_route_region_hint(self):
        aid = self._detected_route_area
        mismatch = aid is not None and self.preset_area.currentData() != aid
        self.current_region_btn.setVisible(mismatch)
        self.region_mismatch_hint.setVisible(mismatch)
        if mismatch:
            self.region_mismatch_hint.setText(f"현재 지역은 {area_label(aid, self.db.areas[aid].name)}입니다. 다른 지역 안내를 선택 중입니다.")

    def refresh_daily_quick(self, *_):
        # Region selection is UI-only, never a change to active GPS or capture.
        aid = self.preset_area.currentData()
        _, reset_choices = self.reset_run_by_area.get(aid, ("", ()))
        self.reset_run_btn.setEnabled(bool(reset_choices))
        self.reset_run_btn.setText("리셋런 경로 선택" if reset_choices else "리셋런 경로 없음")
        self.reset_run_btn.setToolTip(
            "시간과 목적에 맞는 추천 순회 경로를 비교합니다. 추천 자료가 없으면 기존 기본 구간을 보여줍니다."
            if reset_choices else "이 지역의 기본 전체 탐색 경로는 아직 없습니다.")
        choice = self.daily_quick_choices.get(aid)
        self.daily_quick_btn.setEnabled(choice is not None)
        self._daily_replay_completed = False
        if choice:
            key, count = choice
            existing = self.gps.find_preset_progress(*key)
            hint = f"일일 상자 후보 {count}곳 · 실제 출현·획득 보장 아님."
            if existing is not None and existing.completed:
                self._daily_replay_completed = True
                self.daily_quick_btn.setText("일일 상자런 · 다시 돌기")
                hint = f"이전 안내 완료 · {len(existing.waypoints)}곳을 처음부터 다시 안내합니다. 상자 출현은 보장하지 않습니다."
            elif existing is not None:
                self.daily_quick_btn.setText("일일 상자런 · 이어서")
                hint = f"일일 상자 후보 {count}곳 · 이전 진행부터 이어서 안내할 수 있어요."
            else:
                self.daily_quick_btn.setText("일일 상자런")
            self.home_route_hint.setText(hint)
            self.home_route_hint.setToolTip(hint)
            self.daily_quick_btn.setToolTip(hint)
        else:
            self.daily_quick_btn.setText("일일 상자런 · 경로 없음")
            self.home_route_hint.setText("이 지역의 기본 일일 상자 후보 경로 없음 · 기존 경로를 찾아보세요.")
            self.daily_quick_btn.setToolTip("선택한 지역에 기본 일일 상자 후보 경로가 없습니다.")
        if not reset_choices:
            self.home_route_hint.setText(self.home_route_hint.text() + "\n기본 리셋런 경로 없음. 공유 경로는 이용할 수 있어요.")

    def open_reset_run(self, *, full_only=False):
        aid = self.preset_area.currentData()
        author, choices = self.reset_run_by_area.get(aid, ("", ()))
        from .public_route_catalog_dialog import _catalog_preference,_saved_index
        from .reset_run_recommendations import load_recommendations
        from .portable_catalog import default_catalog_candidates
        paths=(_saved_index(_catalog_preference()),*default_catalog_candidates())
        rows=[] if full_only else load_recommendations(self.db,aid,paths)
        if rows:
            from .reset_recommendation_dialog import ResetRecommendationDialog
            recommendation=ResetRecommendationDialog(self,area_label(aid,self.db.areas[aid].name),rows)
            if recommendation.exec()!=QDialog.DialogCode.Accepted:return
            if self.preset_area.currentData()!=aid:return
            if not recommendation.legacy:
                rec=recommendation.choice
                if rec is not None:
                    self.open_public_route_catalog(key=rec.key,route_id=rec.entry["route_id"],index_path=str(rec.index_path))
                return
        if not choices:
            return
        from .reset_run_dialog import ResetRunDialog
        region = area_label(aid, self.db.areas[aid].name)
        routes = self.db.routes_by_area[aid]
        segments = [(key, count, routes[key[1]]["strokes"][key[2]]["points_native"])
                    for key, count in choices]
        area=self.db.areas[aid]
        scale=area.projection.scale
        warps=[p for p in self.db.pois_by_area.get(aid,()) if p.category=="teleport"]
        labels={}
        import math
        for key,count,points in segments:
            if not points or not scale:continue
            distance=sum(math.dist(a,b) for a,b in zip(points,points[1:]))/scale
            nearest=min(warps,key=lambda p:math.dist(points[0],(p.native_px,p.native_py))) if warps else None
            name=(nearest.name_ko or nearest.name).split("·")[0] if nearest else "지도 출발점"
            offset=math.dist(points[0],(nearest.native_px,nearest.native_py))/scale if nearest else 0
            prefix=f"{name} 인근" if nearest and offset<=400 else "지도 출발점"
            labels[key]=f"{prefix} · {key[2]+1}구간\n{distance/1000:.2f}km · 비행 약 {distance/480:.1f}분"
        dialog = ResetRunDialog(self, aid, region, author, segments,segment_labels=labels,allow_full=full_only)
        dialog.explanation.setText(dialog.explanation.text()+" 비행 시간은 8m/s 가정, 접근·순간이동 제외.")
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        selected = dialog.selected_key()
        full_key=(aid,choices[0][0][1],None) if full_only and choices else None
        if self.preset_area.currentData() == aid and (selected == full_key and full_key is not None or any(selected == key for key, _ in choices)):
            self.activate_preset(selected)

    def start_daily_quick(self):
        choice = self.daily_quick_choices.get(self.preset_area.currentData())
        if not choice:return
        key=choice[0]
        from .daily_preview_dialog import DailyPreviewDialog
        prior=self.gps.get_snapshot()
        revision=self.db.profile_revision
        existing=self.gps.find_preset_progress(*key)
        dlg=DailyPreviewDialog(self,self.db,key,existing)
        accepted=dlg.exec()==QDialog.DialogCode.Accepted
        dlg.deleteLater()
        if not accepted:return
        if self.preset_area.currentData()!=key[0] or self.db.profile_revision!=revision or self.gps.get_snapshot().gps_version!=prior.gps_version:
            QMessageBox.information(self,"다시 확인","지역·프로필·안내가 변경되었습니다. 미리보기를 다시 열어 주세요.");return
        self.activate_preset(key,replay_completed=bool(existing is not None and existing.completed))

    def _toggle_original_presets(self,aid):
        btn=self._legacy_preset_toggles[aid]
        self._legacy_preset_panels[aid].setVisible(btn.isChecked())
        btn.setText("원본 기본 구간 접기" if btn.isChecked() else "원본 기본 구간 더 보기")

    def _refresh_expanded_presets(self,*_):
        if not hasattr(self,"preset_expand_btn") or not self.preset_expand_btn.isChecked():return
        aid=self.preset_area.currentData()
        layout=self._preset_recommendation_boxes.get(aid)
        if layout is None:return
        while layout.count():
            item=layout.takeAt(0)
            if item.widget() is not None:item.widget().hide();item.widget().deleteLater()
        from .public_route_catalog_dialog import _catalog_preference,_saved_index,_read_preview_map,display_title,_load_workshop_aliases,SOURCES
        from .portable_catalog import default_catalog_candidates
        from .reset_run_recommendations import load_recommendations
        from .reset_recommendation_dialog import route_icon
        rows=load_recommendations(self.db,aid,(_saved_index(_catalog_preference()),*default_catalog_candidates()))
        intro=label("추천 경로 · 목적별로 하나를 고르세요","section")
        layout.addWidget(intro)
        note=label("비행 시간은 8m/s 예시 (날탈 스탯 환산 미확인) · 후보는 수평 50m 기준. 실제 탐지·획득 및 구간 사이 이동 시간은 별도.","quiet")
        note.setWordWrap(True);layout.addWidget(note)
        image=_read_preview_map(aid) if rows else None
        aliases=_load_workshop_aliases()
        for rec in rows:
            line=QFrame();line.setObjectName("workbench_card")
            lr=box(line,horizontal=True,margins=(8,5,8,5),spacing=9)
            preview=button("",partial(self.open_public_route_catalog,key=rec.key,route_id=rec.entry["route_id"],index_path=str(rec.index_path)),"segment")
            preview.setIcon(route_icon(rec,image));preview.setIconSize(QSize(62,62));preview.setMinimumSize(70,70)
            preview.setAccessibleName(rec.label+" 미리보기");lr.addWidget(preview)
            text_widget=QWidget();words=box(text_widget,spacing=3)
            title=button(rec.label+f" · 약 {rec.moving_minutes(8):.0f}분",partial(self.open_public_route_catalog,key=rec.key,route_id=rec.entry["route_id"],index_path=str(rec.index_path)),"segment")
            title.setMinimumHeight(32);title.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
            title.setToolTip(rec.label+" · "+display_title(rec.entry,aliases))
            title.setAccessibleName(title.toolTip());words.addWidget(title)
            stats=label(f"키보 {rec.kibo}/{rec.kibo_total} · 반복 알 {rec.egg}/{rec.egg_total} · 일일 상자 {rec.daily}/{rec.daily_total}","quiet")
            stats.setWordWrap(True);stats.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);words.addWidget(stats)
            source=label(f"{SOURCES.get(rec.entry['source'],rec.entry['source'])} · {display_title(rec.entry,aliases)}","gold")
            source.setTextFormat(Qt.TextFormat.PlainText);source.setWordWrap(True);source.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred);words.addWidget(source)
            lr.addWidget(text_widget,1);layout.addWidget(line)
        if not rows:
            missing=label("현재 로컬 목록에 검증된 대표 추천 경로가 없어요. 원본 구간을 보거나 공유 경로를 찾아보세요.","quiet")
            missing.setWordWrap(True);layout.addWidget(missing)
        daily=self.daily_quick_choices.get(aid)
        if daily:
            daily_btn=button(f"일일 상자런 · 기본 후보 {daily[1]}곳",self.start_daily_quick,"segment")
            daily_btn.setMinimumHeight(36);layout.addWidget(daily_btn)
        more=QWidget();grid=QGridLayout(more);grid.setContentsMargins(0,0,0,0);grid.setSpacing(5)
        for i,(task,caption) in enumerate((("반짝","공유 반짝런"),("알","공유 알런"),("채집","공유 채집런"),("보스","공유 보스런"))):
            btn=button(caption+" 찾기",partial(self._open_task_catalog,task),"segment")
            btn.setMinimumHeight(32);grid.addWidget(btn,i//2,i%2)
        layout.addWidget(more)

    def _open_task_catalog(self,task):
        from .public_route_catalog_dialog import REGIONS
        dialog=self.open_public_route_catalog()
        dialog.reset_filters()
        i=dialog.region.findData(REGIONS.get(self.preset_area.currentData(),""))
        if i>=0:dialog.region.setCurrentIndex(i)
        if task in dialog.task_buttons:dialog.task_buttons[task].click()

    def toggle_route_help(self):
        expanded=self.route_help_btn.isChecked()
        self.home_route_hint.setVisible(expanded)
        self.route_help_btn.setText("경로 안내 접기" if expanded else "경로 안내")

    def toggle_legacy_presets(self):
        expanded = self.preset_expand_btn.isChecked()
        if expanded:self._refresh_expanded_presets()
        self.preset_pages.setVisible(expanded)
        self.preset_expand_btn.setText("스타아틀라스 제공 루트 접기" if expanded else "스타아틀라스 제공 루트")
        self.preset_expand_btn.setAccessibleName(self.preset_expand_btn.text())

    # =========================================================================
    # Tab 1: 图层 (Borderless 2-Col Clickable Layer Tiles + Species/Collect)
    # =========================================================================
    def toggle_overlay_display(self):
        if getattr(self,"_alert_drag_editor",None) is not None:
            QMessageBox.information(self,"게임 표시","알림 위치 편집을 먼저 완료하거나 취소해 주세요.")
            return
        toggle_display(self.db)
        if self.engine is not None:self.engine.displayed_acquisition=None
        self.refresh()

    def _sync_overlay_display_label(self):
        title=display_label(self.db)
        control=getattr(self,"global_visibility_btn",None)
        hub_title="게임 위 표시 복원" if display_hidden(self.db) else "게임 위 표시 잠시 숨기기"
        if control is not None and control.text()!=hub_title:control.setText(hub_title)
        tray=getattr(self,"tray_overlay_display_action",None)
        if tray is not None and tray.text()!=title:tray.setText(title)

    def refresh_game_menu_mode(self):
        tools=self._map_quick_tools
        if tools is None or not tools.global_menu:return
        for mode,btn in getattr(self,"game_menu_mode_buttons",{}).items():btn.setChecked(mode==tools.launcher_mode or (mode=="collapsed" and tools.launcher_mode=="label"))
        action=getattr(self,"tray_game_menu_action",None)
        if action is not None:action.setVisible(tools.launcher_mode=="hidden")

    def open_compact_page(self,page_id):
        # Borrow the existing page contents while the compact dialog is open.
        # The original widgets and their bindings return to the stack on close.
        from .novice_panels import show_adjacent
        dialogs=getattr(self,"_compact_pages",None)
        if dialogs is None:dialogs=self._compact_pages={}
        if page_id in dialogs:
            show_adjacent(dialogs[page_id],self);return dialogs[page_id]
        page=self.page_by_id[page_id]
        pane=page.takeWidget()
        if pane is None:return None
        dlg=QDialog(self,Qt.WindowType.Dialog|Qt.WindowType.WindowCloseButtonHint)
        dlg.setWindowTitle("StarAtlas · "+PAGE_LABELS.get(page_id,page_id))
        layout=box(dlg,margins=(10,10,10,10),spacing=6)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setWidget(pane)
        dlg.scroll=scroll
        layout.addWidget(scroll,1)
        layout.addWidget(button("닫기",dlg.close,"primary"))
        dlg.resize(480,540)
        def restore(_result):
            scroll.takeWidget()
            page.setWidget(pane)
            dialogs.pop(page_id,None)
            dlg.deleteLater()
        dlg.finished.connect(restore)
        dialogs[page_id]=dlg
        show_adjacent(dlg,self)
        return dlg

    def open_display_quick(self):
        from .novice_panels import DisplayQuickPanel,show_adjacent
        panel=getattr(self,"_display_quick",None)
        if panel is None:panel=self._display_quick=DisplayQuickPanel(self)
        panel.sync();show_adjacent(panel,self)

    def open_capture_quick(self):
        from .novice_panels import CaptureQuickPanel,show_adjacent
        panel=getattr(self,"_capture_quick",None)
        if panel is None:panel=self._capture_quick=CaptureQuickPanel(self)
        panel.sync();show_adjacent(panel,self)

    def open_collectible_quick(self):
        from .novice_panels import CollectibleQuickPanel, show_adjacent
        panel=getattr(self,"_collectible_quick",None)
        if panel is None:
            panel=self._collectible_quick=CollectibleQuickPanel(self)
        panel.sync()
        show_adjacent(panel,self)

    def layer_page(self):
        page, col = self.panel(spacing=6)
        btn_core = button(
            "주요 지점",
            partial(self.set_standard_groups, [g["id"] for g in FILTER_GROUPS if g["default_on"] and g["id"] not in ("capturable_kibo", "collect")]),
            "ghost_link",
        )
        btn_all = button(
            "일반 지점 모두",
            partial(self.set_standard_groups,
                    [g["id"] for g in FILTER_GROUPS if g["id"] not in ("capturable_kibo", "collect")]),
            "ghost_link",
        )
        btn_none = button(
            "선택 전체 해제",
            self.clear_all_collectible_filters,
            "ghost_link",
        )
        btn_all.setToolTip("일반 지도 지점을 모두 켭니다. 키보와 채집물 종류는 아래에서 직접 선택합니다.")
        btn_none.setToolTip("일반 지점과 선택한 키보·채집물 종류를 모두 해제합니다.")
        for b in (btn_core, btn_all, btn_none):
            b.setFixedHeight(24)
        col.addLayout(self.page_header("수집요소 표시 설정", ""))
        filter_actions=box(horizontal=True,spacing=6)
        for btn in (btn_core,btn_all,btn_none):filter_actions.addWidget(btn)
        filter_actions.addStretch();col.addLayout(filter_actions)
        map_row=box(horizontal=True,spacing=6)
        note=label("이곳에서 고른 대상은 전체 지도와 게임 큰 지도에 함께 표시돼요.","quiet");note.setWordWrap(True);map_row.addWidget(note,1)
        map_open=button("지도 열기",self.open_native_map,"segment");map_open.setMinimumHeight(30);map_row.addWidget(map_open);col.addLayout(map_row)
        size_btn=button("종류별 아이콘 크기",self.open_marker_sizes,"segment")
        col.addWidget(size_btn)

        areas = box(horizontal=True, spacing=5)
        for aid in (None, *self.db.pois_by_area):
            name = area_label(aid, self.db.areas[aid].name) if aid is not None else "전체 3개 지역"
            chip = button(name, partial(self.select_stats_area, aid), "area")
            chip.setCheckable(True)
            chip.setAutoExclusive(True)
            chip.setChecked(aid is None)
            chip.setFixedHeight(26)
            areas.addWidget(chip, 1)
        col.addLayout(areas)

        from .novice_panels import FILTER_SECTIONS
        from .localization_ko import filter_display_label
        by_id={g["id"]:g for g in FILTER_GROUPS}
        special_groups=[by_id[k] for k in ("capturable_kibo","collect")]
        for section, keys in FILTER_SECTIONS:
            col.addWidget(label(section,"section"))
            group_wrap,grid=wrap_widget(spacing=6)
            for key in keys:
                group=by_id[key]
                asset=QPixmap(str(RAW_APBM_DIR / "maps/poi/icons" / group["icon"])).scaled(
                    36,36,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation)
                asset.setDevicePixelRatio(2)
                tile=LayerTile(filter_display_label(group),asset)
                tile.clicked.connect(partial(self.toggle_group,key))
                self.groups[key]=tile;self.counts[key]=tile.count_label
                grid.addWidget(tile)
            col.addWidget(group_wrap)

        # Species & Collectibles dedicated picker rows
        for group in special_groups:
            key = group["id"]
            p_wrap = QWidget()
            p_wrap.setObjectName("picker_row")
            p_wrap.setFixedHeight(32)
            row = box(p_wrap, horizontal=True, margins=(8, 0, 8, 0), spacing=6)
            icon_lbl = QLabel()
            asset = QPixmap(str(RAW_APBM_DIR / "maps/poi/icons" / group["icon"])).scaled(
                36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            asset.setDevicePixelRatio(2)
            icon_lbl.setPixmap(asset)
            row.addWidget(icon_lbl)
            if key == "capturable_kibo":
                row.addWidget(label("키보", "row_name"))
                row.addStretch()
                self.kibo_status = label("선택 안 함", "quiet")
                self.kibo_reset = button("해제", partial(self.set_option, "selected_kibo_species", []))
                self.kibo_reset.setAccessibleName("키보 종류 필터 초기화")
                self.kibo_reset.setFixedHeight(23)
                self.kibo_pick = button("종류 선택", partial(self.open_native_filter, "kibo"), "primary")
                self.kibo_pick.setFixedHeight(27)
                row.addWidget(self.kibo_status)
                row.addWidget(self.kibo_reset)
                row.addWidget(self.kibo_pick)
            else:
                row.addWidget(label("채집물", "row_name"))
                row.addStretch()
                self.collect_status = label("선택 안 함", "quiet")
                self.collect_mode_btn = button(
                    "개별",
                    lambda: self.set_option(
                        "collect_display_mode",
                        "zones" if self.db.collect_display_mode != "zones" else "points",
                    ),
                )
                self.collect_mode_btn.setAccessibleName("채집물 표시를 개별 지점 또는 밀집 구역으로 전환")
                self.collect_mode_btn.setFixedHeight(23)
                self.collect_reset = button("해제", partial(self.set_option, "selected_collect_items", []))
                self.collect_reset.setAccessibleName("채집물 종류 필터 초기화")
                self.collect_reset.setFixedHeight(23)
                self.collect_pick = button("종류 선택", partial(self.open_native_filter, "collect"), "primary")
                self.collect_pick.setFixedHeight(27)
                row.addWidget(self.collect_status)
                row.addWidget(self.collect_mode_btn)
                row.addWidget(self.collect_reset)
                row.addWidget(self.collect_pick)
            col.addWidget(p_wrap)

        col.addWidget(self.switch_row("hide_done", "완료된 지점 숨기기", "완료 체크한 지점은 지도에 표시하지 않습니다."))
        col.addStretch()
        return page

    # =========================================================================
    # Tab 2: 核销 (Auto-Verification Rules + Undo & Progress Management)
    # =========================================================================
    def verify_page(self):
        page, col = self.panel(spacing=8)
        col.addLayout(self.page_header("수집 현황", "완료 상태 자동 인식 및 로컬 진행 기록 관리"))

        col.addWidget(label("자동 완료 체크 규칙", "section"))
        col.addWidget(self.switch_row("auto_verify_kibo_puzzle", "키보 퍼즐 / 도전 감지", "확실한 완료 표시만 기록", tooltip_text="도전 등 지원 지점의 고유한 완료 체크를 반복 확인할 때만 기록합니다. 퍼즐 아이콘 부재는 완료가 아닙니다."))
        col.addWidget(self.switch_row("auto_verify_chest_wumi", "보물상자 / 우미 후보 감지", "획득 후 직접 체크", tooltip_text="가까이 멈추거나 아이콘이 없어져도 자동 완료하지 않습니다. 획득 후 지도 또는 완료 단축키로 직접 체크하세요."))
        col.addWidget(self.switch_row("auto_verify_astraxiom", "별의 선율 자동 체크", "미니맵 완료 표시 확인", tooltip_text="완료 체크 표시를 반복 확인했을 때만 기록합니다. 인식이 어려우면 지도에서 직접 완료 체크할 수 있어요."))

        col.addSpacing(6)
        col.addWidget(label("수집 현황 관리", "section"))
        self.record_hotkeys = label("", "quiet")
        self.record_hotkeys.setWordWrap(True)
        col.addWidget(self.record_hotkeys)
        progress = box(horizontal=True, spacing=8)
        self.undo = button("최근 완료 체크 취소", self.undo_auto)
        self.reset_daily = button("일일 상자 초기화", self.confirm_reset_daily)
        self.reset_daily.setToolTip("일일 보물상자 기록 초기화")
        self.reset_all_btn = button("전체 기록 초기화", self.confirm_reset_progress, "danger_btn")
        self.reset_all_btn.setToolTip("모든 지도 진행 기록 초기화")
        for b in (self.undo, self.reset_daily):
            b.setFixedHeight(30)
            progress.addWidget(b, 1)
        col.addLayout(progress)
        self.region_import_button = button("지역 탐험 기록 가져오기", self.open_region_import)
        self.region_import_button.setToolTip("게임 지역 탐험 완료 수를 대조하고 전부 완료된 지점만 가져옵니다.")
        col.addWidget(self.region_import_button)
        self.vibe_import_button = button("다른 오버레이 기록 가져오기 · Vibe", self.open_vibe_import)
        self.vibe_import_button.setToolTip("Vibe 완료 기록 JSON의 호환 지점을 검토하고 명시적 동의 후 가져옵니다. 원본은 변경하지 않습니다.")
        col.addWidget(self.vibe_import_button)
        destructive = QWidget()
        danger_row = box(destructive, horizontal=True, spacing=8)
        danger_row.addWidget(label("주의: 모든 지도 진행 기록을 지웁니다.", "quiet"), 1)
        self.reset_all_btn.setFixedHeight(30)
        danger_row.addWidget(self.reset_all_btn)
        col.addWidget(destructive)
        self._advanced_widgets.append(destructive)

        tip = label(
            "안내: 자동 체크는 지원 지점의 완료 표시 관측이며 획득 시점은 확인하지 않습니다. 단축키로 가까운 표시 지점을 직접 체크할 수 있어요. 체크를 취소하면 해당 지점을 벗어나기 전에는 다시 자동 체크하지 않습니다.\n"
            "일일 보물상자 후보 기록은 매일 중국 표준시 04:00(한국 시각 05:00)에 초기화됩니다. 진행 기록을 초기화해도 내 루트와 기능 설정은 유지됩니다.",
            "quiet",
        )
        tip.setWordWrap(True)
        col.addWidget(tip)
        col.addStretch()
        return page

    def _display_option_row(self, key, title, subtitle, preview=None, *, track=True):
        wrap = QWidget()
        wrap.setObjectName("flat_row")
        row = box(wrap, horizontal=True, margins=(6, 5, 6, 5), spacing=9)
        words = box(spacing=2)
        heading = label(title, "row_name")
        heading.setWordWrap(True)
        desc = label(subtitle, "quiet")
        desc.setWordWrap(True)
        words.addWidget(heading)
        words.addWidget(desc)
        row.addLayout(words, 1)
        if preview is not None:
            row.addWidget(preview, 0, Qt.AlignmentFlag.AlignVCenter)
        sw = self.make_switch(key, title, large=True)
        sw.setAccessibleDescription(subtitle)
        sw.setToolTip(subtitle)
        row.addWidget(sw, 0, Qt.AlignmentFlag.AlignVCenter)
        if track:
            self.display_option_descriptions[key] = (desc, subtitle)
            self.display_option_rows[key] = wrap
        return wrap

    # =========================================================================
    # Tab 3: 画面 (In-Game Overlay Display — Map / Character / Sweep Helpers)
    # =========================================================================
    def display_page(self):
        page, page_col = self.panel(spacing=8)
        page_col.addWidget(label("지도 표시 설정", "title"))
        tools=self._map_quick_tools
        if tools is not None and tools.global_menu:
            page_col.addWidget(label("게임 화면 메뉴 표시", "section"))
            menu_row=box(horizontal=True,spacing=6);self.game_menu_mode_buttons={}
            for mode,title in (("named","아이콘+이름"),("icon","아이콘만"),("collapsed","접기"),("hidden","숨기기")):
                btn=button(title,lambda m=mode:(tools.set_launcher_mode(m),self.refresh_game_menu_mode()),"segment")
                btn.setCheckable(True);btn.setMinimumHeight(30);btn.setChecked(tools.launcher_mode==mode)
                btn.setToolTip("게임 메뉴만 변경합니다. 진행 중인 안내와 지도는 유지됩니다.")
                self.game_menu_mode_buttons[mode]=btn;menu_row.addWidget(btn,1)
            page_col.addLayout(menu_row)
        self.display_simple_panel = QWidget()
        simple = box(self.display_simple_panel, spacing=6)
        head = box(horizontal=True, spacing=8)
        head.addWidget(label("표시 프리셋", "section"))
        self.display_preset_status = label("", "quiet")
        self.display_preset_status.setWordWrap(True)
        self.display_preset_status.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.display_preset_status, 1)
        simple.addLayout(head)
        preserved = label("아래 6개 표시를 한 번에 변경 · 찾을 대상, 진행 경로, 완료 기록은 유지", "quiet")
        preserved.setWordWrap(True)
        simple.addWidget(preserved)
        self.display_preset_buttons = {}
        preset_grid = QGridLayout()
        preset_grid.setSpacing(6)
        for i, (key, (title, values, detail)) in enumerate(DISPLAY_PRESETS.items()):
            btn = button(title+"\n"+DISPLAY_PRESET_CAPTIONS[key], partial(self.apply_display_preset,key), "displayChoice")
            btn.setCheckable(True)
            btn.setAccessibleName(title+" 표시 묶음")
            btn.setAccessibleDescription(detail)
            btn.setToolTip(detail)
            btn.setMinimumHeight(50)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
            self.display_preset_buttons[key] = btn
            preset_grid.addWidget(btn, i//2, i%2)
        preset_grid.setColumnStretch(0,1)
        preset_grid.setColumnStretch(1,1)
        simple.addLayout(preset_grid)
        self.display_overlay_hint = label("전체 게임 표시가 꺼져 있습니다. 아래 선택은 유지됩니다.", "gold")
        self.display_overlay_hint.setWordWrap(True)
        simple.addWidget(self.display_overlay_hint)
        self.display_overlay_hint.hide()
        page_col.addWidget(self.display_simple_panel)

        # All six presets' switches remain immediately accessible in both modes.
        page_col.addWidget(label("개별 표시", "section"))
        from .display_settings_preview import lane_preview, radar_preview, toast_example
        self.display_option_rows = {}
        self.display_option_descriptions = {}
        options_grid = QGridLayout()
        options_grid.setHorizontalSpacing(12)
        options_grid.setVerticalSpacing(3)
        for i,(key,title,subtitle) in enumerate(DISPLAY_OPTIONS):
            preview = lane_preview() if key == "minimap_lane_enabled" else radar_preview() if key == "special_kibo_radar_enabled" else None
            options_grid.addWidget(self._display_option_row(key,title,subtitle,preview),i//2,i%2)
        options_grid.setColumnStretch(0,1)
        options_grid.setColumnStretch(1,1)
        page_col.addLayout(options_grid)
        sound_row=box(horizontal=True,spacing=6)
        self.kibo_sound_toggle=button("특수 키보 알림음",self._toggle_kibo_sound,"displayChoice")
        self.kibo_sound_toggle.setCheckable(True)
        self.kibo_sound_toggle.setMinimumHeight(34)
        self.kibo_sound_preview=button("시험음",self._preview_kibo_sound,"segment")
        self.kibo_sound_preview.setMinimumHeight(34)
        self.kibo_sound_status=label("", "quiet");self.kibo_sound_status.setWordWrap(True)
        sound_row.addWidget(self.kibo_sound_toggle,1);sound_row.addWidget(self.kibo_sound_preview)
        page_col.addLayout(sound_row);page_col.addWidget(self.kibo_sound_status)
        self._sync_kibo_sound()

        self.display_advanced_panel = QWidget()
        self._advanced_widgets.append(self.display_advanced_panel)
        page_col.addWidget(self.display_advanced_panel)
        col = box(self.display_advanced_panel, spacing=5)
        col.addWidget(label("표시 세부 조정", "section"))

        self.lane_opacity_slider = slider = QSlider(Qt.Orientation.Horizontal)
        slider.setObjectName("minimap_lane_opacity")
        slider.setAccessibleName("경로 점선 불투명도")
        slider.setToolTip("경로 점선 불투명도 (15%~100%)")
        slider.setRange(15, 100)
        slider.setPageStep(5)
        slider.setMinimumWidth(96)
        self.lane_opacity_value = label("", "quiet")
        self.lane_opacity_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        slider.sliderPressed.connect(self._begin_opacity_drag)
        slider.sliderReleased.connect(self._end_opacity_drag)
        slider.valueChanged.connect(self._preview_opacity)
        opacity_row = box(horizontal=True, spacing=8)
        opacity_row.addWidget(label("경로 점선 불투명도", "row_name"))
        opacity_row.addWidget(slider, 1)
        opacity_row.addWidget(self.lane_opacity_value)
        col.addLayout(opacity_row)

        # The three choices are directly selectable; examples use the existing
        # CPU card rasterizer with fixed fictional data, never live game state.
        toast_group = QWidget()
        toast_col = box(toast_group, spacing=6)
        toast_col.addWidget(label("화면 알림", "section"))
        toast_col.addWidget(label("잠깐 뜨는 발견·완료 알림만 조절", "quiet"))
        choices = QGridLayout()
        choices.setSpacing(6)
        self.toast_display_buttons = {}
        for i,(mode,name,description) in enumerate(TOAST_CHOICES):
            btn = button(name, partial(self.set_toast_display_mode, mode, reveal_example=True), "displayChoice")
            btn.setCheckable(True)
            btn.setAccessibleName(name+" 알림")
            btn.setAccessibleDescription(description)
            btn.setToolTip(description)
            btn.setMinimumHeight(34)
            self.toast_display_buttons[mode] = btn
            choices.addWidget(btn,0,i)
            choices.setColumnStretch(i,1)
        toast_col.addLayout(choices)
        example_frame = self.toast_example_frame = QFrame()
        example_frame.setObjectName("displayExample")
        example_col = box(example_frame, spacing=5, margins=(9,7,9,7))
        example_col.addWidget(label("화면 예시 · 가상 알림", "quiet"))
        self.toast_examples = QStackedWidget()
        self.toast_example_pages = {}
        for mode,name,description in TOAST_CHOICES:
            sample = QWidget()
            sample_col = box(sample, spacing=4)
            sample_col.addWidget(toast_example(mode))
            text = label(description,"quiet")
            text.setWordWrap(True)
            sample_col.addWidget(text)
            sample_col.addStretch()
            self.toast_example_pages[mode] = sample
            self.toast_examples.addWidget(sample)
        example_col.addWidget(self.toast_examples)
        toast_col.addWidget(example_frame)
        page_col.addWidget(toast_group)
        from .alert_layout import layout_for
        self.toast_advanced_controls = QWidget()
        self._advanced_widgets.append(self.toast_advanced_controls)
        toast_controls = box(self.toast_advanced_controls, spacing=5)
        position_row = box(horizontal=True, spacing=8)
        position_row.addWidget(label("알림 위치", "section"), 1)
        self.toast_position_select = combo("알림 위치")
        for title,value in (("기본 위치", (50,9)),("상단 중앙",(50,8)),("오른쪽 위",(95,12)),("왼쪽 아래",(5,65)),("직접 조정",None)):
            self.toast_position_select.addItem(title,value)
        position_row.addWidget(self.toast_position_select)
        custom_btn = button("세부 조정", lambda:self.toast_custom_panel.setVisible(self.toast_custom_panel.isHidden()), "segment")
        position_row.addWidget(custom_btn)
        toast_controls.addLayout(position_row)
        self.toast_custom_panel = QWidget()
        custom = box(self.toast_custom_panel, spacing=5)
        custom.addWidget(label("왼쪽 0% · 오른쪽 100% / 위 0% · 아래 100%", "quiet"))
        self.toast_layout_sliders = {}
        for key,title,lo,hi in (("x","가로 위치",0,100),("y","세로 위치",0,100),
                                ("size","알림 크기",70,150),("opacity","알림 불투명도",30,100)):
            row = box(horizontal=True, spacing=6)
            row.addWidget(label(title), 1)
            s = QSlider(Qt.Orientation.Horizontal)
            s.setAccessibleName(title); s.setRange(lo,hi)
            row.addWidget(s, 2)
            value = label("0%")
            value.setMinimumWidth(42)
            s.valueChanged.connect(lambda n,v=value:v.setText(f"{n}%"))
            row.addWidget(value)
            self.toast_layout_sliders[key]=s
            custom.addLayout(row)
        self.toast_linked_btn = button("발견·완료 위치 함께 이동", lambda:None, "segment")
        self.toast_linked_btn.setCheckable(True)
        custom.addWidget(self.toast_linked_btn)
        self.toast_extra_panel = QWidget()
        extra = box(self.toast_extra_panel, spacing=5)
        for key,title in (("toast_x","완료 알림 가로"),("toast_y","완료 알림 세로")):
            row=box(horizontal=True,spacing=6)
            row.addWidget(label(title),1)
            s=QSlider(Qt.Orientation.Horizontal)
            s.setAccessibleName(title); s.setRange(0,100)
            row.addWidget(s,2)
            value=label("0%"); value.setMinimumWidth(42)
            s.valueChanged.connect(lambda n,v=value:v.setText(f"{n}%"))
            row.addWidget(value); self.toast_layout_sliders[key]=s
            extra.addLayout(row)
        custom.addWidget(self.toast_extra_panel)
        self.toast_preview = QWidget()
        self.toast_preview.setProperty("uiTextSkip",True)
        self.toast_preview.setFixedSize(240,135)
        self.toast_preview.setMinimumWidth(220)
        self.toast_preview.setStyleSheet("background:#17212A;border:1px solid #40525C;border-radius:5px;")
        self.toast_preview_candidate=QLabel("",self.toast_preview)
        self.toast_preview_done=QLabel("",self.toast_preview)
        self.toast_preview_candidate.setAccessibleName("발견 알림 위치")
        self.toast_preview_done.setAccessibleName("완료 알림 위치")
        for chip in (self.toast_preview_candidate,self.toast_preview_done):
            chip.setAlignment(Qt.AlignmentFlag.AlignCenter)
            chip.setStyleSheet("background:#273B45;color:#EAF2F4;border:1px solid #7ED1B4;border-radius:3px;")
        custom.addWidget(self.toast_preview)
        custom.addWidget(label("청록: 발견 · 보라: 완료 (축소 미리보기)", "quiet"))
        self._toast_layout_loading=False
        self._toast_layout_save_timer=QTimer(self,singleShot=True,interval=250)
        self._toast_layout_save_timer.timeout.connect(self._save_toast_layout)
        for slider in self.toast_layout_sliders.values():
            slider.valueChanged.connect(self._preview_toast_layout)
            slider.valueChanged.connect(lambda _,s=slider:self._schedule_toast_layout(s))
            slider.sliderPressed.connect(self._toast_layout_save_timer.stop)
            slider.sliderReleased.connect(self._save_toast_layout)
        self.toast_linked_btn.toggled.connect(self._preview_toast_layout)
        self.toast_linked_btn.clicked.connect(self._save_toast_layout)
        self.toast_linked_btn.toggled.connect(lambda checked:self.toast_extra_panel.setVisible(not checked))
        actions=box(horizontal=True,spacing=6)
        actions.addWidget(button("기본값",self._reset_toast_layout,"segment"))
        self.toast_layout_status=label("게임 위 위치 편집은 끌어 놓으면 저장됩니다.", "quiet")
        self.toast_layout_status.setWordWrap(True)
        custom.addWidget(self.toast_layout_status)
        self.toast_layout_status.setText("슬라이더를 놓거나 위치를 선택하면 자동 저장됩니다.")
        custom.addLayout(actions)
        toast_controls.addWidget(self.toast_custom_panel)
        page_col.addWidget(self.toast_advanced_controls)
        self.toast_advanced_controls.hide()
        self.toast_custom_panel.hide()
        self.toast_position_select.activated[int].connect(self._set_toast_position)
        self._show_toast_layout(layout_for(self.db))
        nearby_row = box(horizontal=True, spacing=8)
        nearby_text = box(spacing=3)
        nearby_text.addWidget(label("근처 발견물 안내", "section"))
        self.nearby_hint_detail = label("", "quiet")
        self.nearby_hint_detail.setWordWrap(True)
        nearby_text.addWidget(self.nearby_hint_detail)
        nearby_row.addLayout(nearby_text, 1)
        self.nearby_hint_buttons={}
        for choice,title in (("brief","잠깐"),("persistent","계속"),("off","끄기")):
            btn=button(title,lambda choice=choice:self.set_nearby_hint_mode(choice),"displayChoice")
            btn.setMinimumHeight(34);btn.setCheckable(True);btn.setAccessibleName("근처 발견물: "+title)
            self.nearby_hint_buttons[choice]=btn;nearby_row.addWidget(btn)
        self.nearby_hint_btn=self.nearby_hint_buttons["brief"]
        page_col.addLayout(nearby_row)
        from PyQt6.QtWidgets import QSpinBox
        self.nearby_time_row=QWidget();time_row=box(self.nearby_time_row,horizontal=True,spacing=6)
        time_row.addWidget(label("잠깐 표시 시간","quiet"));time_row.addStretch(1)
        self.nearby_hint_seconds=QSpinBox();self.nearby_hint_seconds.setRange(1,30);self.nearby_hint_seconds.setSuffix("초")
        self.nearby_hint_seconds.setAccessibleName("근처 발견물 표시 시간")
        self.nearby_hint_seconds.valueChanged.connect(self.set_nearby_hint_seconds);time_row.addWidget(self.nearby_hint_seconds)
        page_col.addWidget(self.nearby_time_row)
        self.nearby_vector_btn=button("미니맵 수집 안내선",self.toggle_nearby_vector,"displayChoice")
        self.nearby_vector_btn.setCheckable(True);self.nearby_vector_btn.setMinimumHeight(32)
        self.nearby_vector_btn.setToolTip("발견한 대상의 지도 위치까지 황금색 점선으로 안내합니다. 루트 안내선과 별개입니다.")
        page_col.addWidget(self.nearby_vector_btn)
        from .collectible_compass import GROUP_LABELS,MAP_MODES,MAP_MODE_LABELS
        self.collectible_ring_btn=button("수집물 방향 원호",self.toggle_collectible_ring,"displayChoice")
        self.collectible_ring_btn.setCheckable(True);self.collectible_ring_btn.setMinimumHeight(34)
        self.collectible_ring_btn.setToolTip("가까운 수집·탐험 지점 1개를 화면 중앙 방향 원호로 표시합니다. 관측과 지도 후보는 구분합니다.")
        self.collectible_ring_btn.setAccessibleName("수집물 방향 원호 켜기 또는 끄기")
        page_col.addWidget(self.collectible_ring_btn)
        ring_note=label("발견: 미니맵 아이콘 확인 · 추정: 지도에 기록된 후보 위치. 실제 출현·획득은 확인하지 않습니다. 획득한 지점은 직접 체크하세요.","quiet");ring_note.setWordWrap(True);page_col.addWidget(ring_note)
        self.collectible_map_mode=combo("수집물 지도 후보 표시")
        self.collectible_map_mode.setAccessibleName("수집물 방향 원호 지도 후보 표시 범위")
        self.collectible_map_mode.setToolTip("관측 전에도 지도에 표시된 선택 종류의 가까운 위치를 안내합니다. 실제 등장이나 획득은 미확인입니다. 알만은 기존 알 선택을 유지합니다.")
        for key in MAP_MODES:self.collectible_map_mode.addItem("지도 후보 · "+MAP_MODE_LABELS[key],key)
        self.collectible_map_mode.currentIndexChanged.connect(self._set_collectible_map_mode)
        page_col.addWidget(self.collectible_map_mode)
        ring_grid=QGridLayout();ring_grid.setSpacing(5);self.collectible_ring_groups={}
        for i,(group,title) in enumerate(GROUP_LABELS.items()):
            btn=button(title,lambda group=group:self.toggle_collectible_ring_group(group),"displayChoice")
            btn.setCheckable(True);btn.setMinimumHeight(34);btn.setAccessibleName("수집물 원호 "+title)
            btn.setToolTip(title+" 방향 원호를 표시합니다. 지도 후보 모드와 지도 표시 필터를 확인하세요.")
            self.collectible_ring_groups[group]=btn;ring_grid.addWidget(btn,i//2,i%2)
        page_col.addLayout(ring_grid)
        self.exploration_preview_btn=button("미니맵 탐험 지점 미리보기",self.toggle_exploration_preview,"displayChoice")
        self.exploration_preview_btn.setCheckable(True);self.exploration_preview_btn.setMinimumHeight(32)
        self.exploration_preview_btn.setToolTip("실제 발견 전에도 지도에 기록된 가까운 미완료 퍼즐·도전 위치를 표시합니다.")
        page_col.addWidget(self.exploration_preview_btn)
        self.refresh_toast_display()

        if is_enabled("free_follow_compass"):
            self.compass_sliders = {}
            sub_wrap = QWidget()
            sub_wrap.setFixedHeight(26)
            sub_row = box(sub_wrap, horizontal=True, margins=(20, 0, 6, 0), spacing=10)
            for key, title, lo, hi, suffix in (
                ("star_compass_radius_scale", "크기", 70, 145, "%"),
                ("star_compass_offset_y", "높이", -140, 140, " px"),
            ):
                sub_row.addWidget(label(title, "quiet"))
                s = QSlider(Qt.Orientation.Horizontal)
                s.setObjectName(key)
                s.setAccessibleName(f"나침반 {title}")
                s.setRange(lo, hi)
                s.setTracking(False)
                s.setFixedHeight(16)
                val = label("", "quiet")
                val.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
                val.setFixedWidth(44)
                s.sliderMoved.connect(lambda n, out=val, unit=suffix: out.setText(f"{n}{unit}"))
                s.valueChanged.connect(
                    lambda n, field=key: self.set_option(
                        field, n / 100 if field == "star_compass_radius_scale" else n
                    )
                )
                self.compass_sliders[key] = (s, val, suffix)
                sub_row.addWidget(s, 1)
                sub_row.addWidget(val)
            col.addWidget(sub_wrap)
            self._advanced_widgets.append(sub_wrap)

        if is_enabled("free_follow_compass"):
            col.addWidget(self._display_option_row("kibo_center_alert_enabled", "특수 키보 화면 중앙 알림", "첫 감지 시 화면 상단에 알림 표시", track=False))

        # Group 3: 跑图辅助 (Auto-hides completely if both optional modules are unplugged)
        has_sweep = is_enabled("sweep_footprint")
        has_quiet = is_enabled("quiet_hud")
        if has_sweep or has_quiet:
            col.addSpacing(3)
            col.addWidget(label("탐색 보조", "section"))
            if has_sweep:
                self.sweep_radius = combo("탐색 반경")
                self.sweep_radius.setObjectName("sweep_footprint_radius_m")
                self.sweep_radius.setFixedSize(76, 24)
                for radius in (50, 100):
                    self.sweep_radius.addItem(f"{radius} m", float(radius))
                self.sweep_radius.activated[int].connect(
                    lambda i: self.set_option("sweep_footprint_radius_m", self.sweep_radius.itemData(i))
                )
                self.clear_sweep = button("이동 기록 초기화", self._clear_sweep, "ghost_link")
                self.clear_sweep.setFixedHeight(24)
                self.clear_sweep.setToolTip("현재 로컬 프로필의 이번 탐색에서 기록한 모든 지역의 이동 기록과 복귀 표시를 지웁니다.")
                col.addWidget(self._display_option_row(
                    "sweep_footprint_enabled", "지나간 곳 색칠",
                    "탐색 이동 기록 표시: 지나간 지역을 자동으로 색칠", track=False))
                sweep_controls = box(horizontal=True, spacing=8, margins=(6,0,6,0))
                sweep_controls.addWidget(label("탐색 반경", "quiet"))
                sweep_controls.addWidget(self.sweep_radius)
                sweep_controls.addStretch()
                sweep_controls.addWidget(self.clear_sweep)
                col.addLayout(sweep_controls)
            if has_quiet:
                col.addWidget(self._display_option_row("quiet_hud_enabled", "상태줄 숨기기", "게임 화면 위쪽 상태 표시줄 숨김", track=False))

        page_col.addStretch()
        return page

    def _sync_kibo_sound(self):
        enabled=getattr(self.db,"special_kibo_sound_enabled",True)
        self.kibo_sound_toggle.setChecked(enabled)
        self.kibo_sound_toggle.setText("특수 키보 알림음 · "+("켜짐" if enabled else "꺼짐"))
        self.kibo_sound_preview.setEnabled(enabled)

    def _toggle_kibo_sound(self):
        try:
            self.db.set_special_kibo_sound_enabled(not self.db.special_kibo_sound_enabled)
            self.kibo_sound_status.setText("설정 저장됨")
        except (OSError,ValueError):
            self.kibo_sound_status.setText("설정 저장 실패 · 이전 설정 유지")
        self._sync_kibo_sound()

    def _preview_kibo_sound(self):
        from .kibo_chime import request_kibo_chime
        if not getattr(self.db,"special_kibo_sound_enabled",True):return
        queued=request_kibo_chime(lambda:self.db.special_kibo_sound_enabled)
        self.kibo_sound_status.setText("시험음 재생 요청됨" if queued else "재생 중이거나 아직 준비되지 않았어요. 잠시 후 다시 눌러 주세요.")

    def set_toast_display_mode(self, mode, *, reveal_example=False):
        if mode not in self.toast_display_buttons:
            return
        try:
            if mode != self.db.toast_display_mode:
                self.db.set_toast_display_mode(mode)
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "화면 알림 저장 실패", meta.display_error_text(str(error)))
        self.refresh_toast_display()
        if reveal_example:
            page = self.page_by_id.get("display")
            if page is not None and page.isVisible():
                page.widget().layout().activate()
                page.ensureWidgetVisible(self.toast_example_frame, 0, 8)

    def refresh_toast_display(self):
        from .toast_display import display_mode
        mode = display_mode(self.db)
        for key, btn in self.toast_display_buttons.items():
            btn.setChecked(key == mode)
        self.toast_examples.setCurrentWidget(self.toast_example_pages[mode])
        selected=getattr(self.db,"nearby_hint_mode","brief" if self.db.nearby_hint_enabled else "off")
        detail=("화면 알림이 꺼져 있어 표시 대기 중" if mode=="off" else
                "도착 또는 완료까지 표시 · 멀어지면 숨김" if selected=="persistent" else
                f"발견 후 {getattr(self.db,'nearby_hint_seconds',3)}초 표시" if selected=="brief" else "발견물 안내 숨김")
        self.nearby_hint_detail.setText(detail)
        for choice,btn in self.nearby_hint_buttons.items():
            btn.setChecked(choice==selected);btn.setEnabled(mode!="off");btn.setToolTip(detail)
        self.nearby_hint_btn.setAccessibleDescription(detail)
        self.nearby_time_row.setVisible(selected=="brief" and mode!="off")
        with QSignalBlocker(self.nearby_hint_seconds):self.nearby_hint_seconds.setValue(getattr(self.db,"nearby_hint_seconds",3))
        self.nearby_vector_btn.setEnabled(True)
        self.nearby_vector_btn.setChecked(getattr(self.db,"nearby_vector_enabled",True))
        self.nearby_vector_btn.setText("미니맵 수집 안내선 · "+("켜짐" if self.nearby_vector_btn.isChecked() else "꺼짐"))
        opt=getattr(self.db,"collectible_compass_options",None)
        if opt is not None:
            self.collectible_ring_btn.setChecked(opt.enabled)
            self.collectible_ring_btn.setText("수집물 방향 원호 · "+("켜짐" if opt.enabled else "꺼짐"))
            with QSignalBlocker(self.collectible_map_mode):self.collectible_map_mode.setCurrentIndex(self.collectible_map_mode.findData(opt.map_mode))
            self.collectible_map_mode.setEnabled(opt.enabled)
            for group,btn in self.collectible_ring_groups.items():
                btn.setChecked(group in opt.groups);btn.setEnabled(opt.enabled)
        self.exploration_preview_btn.setChecked(getattr(self.db,"exploration_preview_enabled",True))
        self.exploration_preview_btn.setText("미니맵 탐험 미리보기 · "+("켜짐" if self.exploration_preview_btn.isChecked() else "꺼짐"))

    def _open_alert_drag(self):
        if display_hidden(self.db):
            QMessageBox.information(self,"알림 위치 편집","게임 표시를 먼저 복원해 주세요.")
            return
        from .alert_drag_editor import AlertDragEditor, read_bound_viewport
        from .alert_layout import layout_for
        if self._alert_drag_editor is not None:
            self._alert_drag_editor.commit()
            return
        snap=self.engine.get_snapshot() if self.engine else None
        hwnd=getattr(snap,"window_hwnd",None) if getattr(snap,"window_found",False) else None
        view=read_bound_viewport(hwnd)
        if view is None:
            QMessageBox.information(self,"알림 위치 편집","게임을 연결하고 한 모니터 안에 표시한 뒤 다시 눌러 주세요.")
            return
        def bound():
            current=self.engine.get_snapshot() if self.engine else None
            capture=getattr(self.engine,"capture",None)
            return bool(getattr(current,"window_found",False) and getattr(current,"window_hwnd",None)==hwnd
                        and (capture is None or (getattr(capture,"last_hwnd",0)==hwnd and capture.binding_current())))
        if self._toast_layout_save_timer.isActive():self._save_toast_layout()
        self._alert_drag_editor=AlertDragEditor(self,view,layout_for(self.db),self._apply_toast_layout,self._close_alert_drag,read_view=read_bound_viewport,binding_valid=bound)
        self.db.set_alert_layout_editing(True)
        self.alert_drag_btn.setText("위치 편집 끝내기")
        self._alert_drag_editor.start()

    def _close_alert_drag(self):
        self._alert_drag_editor=None
        self.db.set_alert_layout_editing(False)
        self.alert_drag_btn.setText("알림 위치 편집")

    def _show_toast_layout(self, layout):
        self._toast_layout_save_timer.stop()
        self._toast_layout_loading=True
        try:
            for key, slider in self.toast_layout_sliders.items():
                slider.setValue(getattr(layout,key))
            self.toast_linked_btn.setChecked(layout.linked)
        finally:self._toast_layout_loading=False
        self.toast_extra_panel.setVisible(not layout.linked)
        pos=(layout.x,layout.y) if layout.linked else None
        idx = next((i for i in range(self.toast_position_select.count()-1) if pos is not None and tuple(self.toast_position_select.itemData(i))==pos),self.toast_position_select.count()-1)
        self.toast_position_select.setCurrentIndex(idx)
        self._preview_toast_layout()

    @staticmethod
    def _toast_preview_size(snap):
        rect=getattr(snap,"viewport_screen_rect",None)
        return tuple(rect[2:]) if getattr(snap,"window_found",False) and rect and len(rect)==4 and rect[2]>=640 and rect[3]>=360 else (1920,1080)

    def _preview_toast_layout(self, *args,snap=None):
        if self._toast_layout_loading:return
        from .alert_layout import AlertLayout, sample_rects
        values={k:s.value() for k,s in self.toast_layout_sliders.items()}
        layout=AlertLayout(linked=self.toast_linked_btn.isChecked(),**values)
        w=max(220,self.toast_preview.width())
        h=self.toast_preview.height()
        # Scale the same physical slot rectangles used by the renderer/editor.
        # Use the last published viewport, not a new capture or native read.
        if snap is None:snap=self.engine.get_snapshot() if self.engine else None
        vw,vh=self._toast_preview_size(snap)
        self._toast_preview_viewport=(vw,vh)
        scale=min(w/vw,h/vh);ox=(w-vw*scale)/2;oy=(h-vh*scale)/2
        for chip,(cx,cy,pw,ph) in zip((self.toast_preview_candidate,self.toast_preview_done),sample_rects(layout,vw,vh)):
            cw=max(1,round(pw*scale));ch=max(1,round(ph*scale))
            chip.setFixedSize(cw,ch)
            chip.move(round(ox+cx*scale),round(oy+cy*scale))
            a=round(255*layout.opacity/100)
            color="55,153,135" if chip is self.toast_preview_candidate else "144,128,192"
            chip.setStyleSheet(f"background:rgba({color},{a});border:1px solid rgba({color},{a});border-radius:1px;")
        self.toast_preview.setToolTip(f"알림 불투명도 {layout.opacity}% (게임에서 적용)")

    def _apply_toast_layout(self, layout):
        from .alert_layout import layout_for
        try:
            self.db.set_toast_layout(layout)
        except (OSError,ValueError) as error:
            self.toast_layout_status.setText("저장 실패 · 마지막 저장 위치 유지")
            self._show_toast_layout(layout_for(self.db))
            return False
        self.toast_layout_status.setText("알림 위치 저장됨")
        self._show_toast_layout(layout_for(self.db))
        return True

    def _set_toast_position(self, index):
        from dataclasses import replace
        from .alert_layout import layout_for
        pos=self.toast_position_select.itemData(index)
        if pos is None:
            self.toast_custom_panel.show()
            return
        if index==0:self._reset_toast_layout()
        else:self._apply_toast_layout(replace(layout_for(self.db),x=pos[0],y=pos[1],linked=True))

    def _schedule_toast_layout(self,slider):
        if not self._toast_layout_loading and not slider.isSliderDown():
            self._toast_layout_save_timer.start()

    def _save_toast_layout(self):
        from .alert_layout import AlertLayout,layout_for
        self._toast_layout_save_timer.stop()
        if self._toast_layout_loading or any(s.isSliderDown() for s in self.toast_layout_sliders.values()):return
        values={k:s.value() for k,s in self.toast_layout_sliders.items()}
        layout=AlertLayout(linked=self.toast_linked_btn.isChecked(),**values)
        if layout!=layout_for(self.db):return self._apply_toast_layout(layout)
        return True

    def _reset_toast_layout(self):
        from .alert_layout import reset_position,layout_for
        self._apply_toast_layout(reset_position(layout_for(self.db)))

    def set_nearby_hint_mode(self,mode):
        try:self.db.set_nearby_hint_mode(mode)
        except (OSError,ValueError) as error:
            QMessageBox.warning(self,"발견 안내 저장 실패",meta.display_error_text(str(error)))
        self.refresh_toast_display()

    def set_nearby_hint_seconds(self,value):
        try:self.db.set_nearby_hint_seconds(value)
        except (OSError,ValueError) as error:QMessageBox.warning(self,"발견 안내 저장 실패",meta.display_error_text(str(error)))
        self.refresh_toast_display()

    def toggle_nearby_vector(self):
        try:self.db.set_nearby_vector_enabled(self.nearby_vector_btn.isChecked())
        except (OSError,ValueError) as error:
            QMessageBox.warning(self,"안내선 설정 저장 실패",meta.display_error_text(str(error)))
        self.refresh_toast_display()

    def toggle_collectible_ring(self):
        self.set_collectible_ring_enabled(self.collectible_ring_btn.isChecked())

    def set_collectible_ring_enabled(self,enabled):
        try:self.db.set_collectible_compass(enabled=enabled)
        except (OSError,ValueError) as error:QMessageBox.warning(self,"수집물 원호 설정 실패",meta.display_error_text(str(error)))
        self.refresh_toast_display()

    def _set_collectible_map_mode(self,*_):
        self.set_collectible_map_mode(self.collectible_map_mode.currentData())

    def set_collectible_map_mode(self,mode):
        try:self.db.set_collectible_compass(map_mode=mode)
        except (OSError,ValueError) as error:QMessageBox.warning(self,'지도 후보 설정 저장 실패',meta.display_error_text(str(error)))
        self.refresh_toast_display()

    def toggle_collectible_ring_group(self,group):
        try:self.db.set_collectible_compass(group=group,visible=self.collectible_ring_groups[group].isChecked())
        except (OSError,ValueError) as error:QMessageBox.warning(self,"수집물 원호 설정 실패",meta.display_error_text(str(error)))
        self.refresh_toast_display()

    def toggle_exploration_preview(self):
        try:self.db.set_exploration_preview_enabled(self.exploration_preview_btn.isChecked())
        except (OSError,ValueError) as error:
            QMessageBox.warning(self,"탐험 미리보기 저장 실패",meta.display_error_text(str(error)))
        self.refresh_toast_display()

    def toggle_nearby_hint(self):
        self.set_nearby_hint_mode("off" if self.db.nearby_hint_enabled else "brief")

    def apply_display_preset(self, key):
        entry = DISPLAY_PRESETS.get(key)
        if entry is None:
            return
        try:
            with self.db.profile_access():
                if self.db.profile_revision != self._displayed_revision:
                    raise ValueError("프로필이 변경되었습니다. 현재 프로필에서 다시 선택해 주세요.")
                self.db.update_filters(**entry[1])
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "표시 설정 저장 실패", meta.display_error_text(str(error)))
        self.last_version = -1
        self.refresh()

    def refresh_display_preset(self, filters):
        active = next((key for key, (_, values, _) in DISPLAY_PRESETS.items()
                       if all(filters.get(field) == value for field, value in values.items())), None)
        panel=getattr(self,"_display_quick",None)
        if panel is not None and panel.isVisible():panel.sync()
        self.display_preset_status.setText("선택: "+DISPLAY_PRESETS[active][0] if active else "선택: 개별 설정")
        for key, btn in self.display_preset_buttons.items():
            btn.setChecked(key == active)
        self.display_overlay_hint.setVisible(not filters.get("overlay_enabled",True))
        from .modules.free_follow_compass import follow_mode
        blockers = {
            "minimap_lane_enabled": ("미니맵 길 안내를 켜야 표시" if not filters.get("overlay_minimap_gps_enabled") else
                                      "자유 탐색 모드에서는 표시하지 않음" if follow_mode(self.db) == "free" else ""),
            "show_routes": "" if filters.get("overlay_bigmap_enabled") else "큰 지도 표시를 켜야 표시",
            "special_kibo_radar_enabled": "" if filters.get("star_compass_enabled") else "화면 중앙 방향 안내를 켜야 표시",
        }
        for key,(desc,base) in self.display_option_descriptions.items():
            blocked = blockers.get(key,"")
            sw = self.switches[key]
            sw.setEnabled(not blocked)
            text = base + ("\n표시 대기: "+blocked if blocked else "")
            if key == "star_compass_enabled" and not filters.get("overlay_minimap_gps_enabled"):
                text += "\n길 안내가 꺼져 있어 경로 방향은 표시하지 않음"
            if desc.text() != text:
                desc.setText(text)
                sw.setToolTip(text)
                sw.setAccessibleDescription(text)
        self.lane_opacity_slider.setEnabled(not blockers["minimap_lane_enabled"] and bool(filters.get("minimap_lane_enabled")))

    # =========================================================================
    # Tab 4: 按键 (Customizable Hotkeys + 2-Col Keycaps + Quick Guide)
    # =========================================================================
    def hotkey_page(self):
        page, col = self.panel(spacing=6)
        self.reset_keys = button("기본값 복원", self.restore_keys)
        self.reset_keys.setFixedHeight(26)
        col.addLayout(self.page_header("단축키", "게임 창 활성 상태에서 사용하는 단축키", (self.reset_keys,)))

        self.key_hint = label("오른쪽 버튼을 눌러 키 입력을 등록하세요. 게임 화면으로 돌아가면 즉시 적용됩니다.", "quiet")
        self.key_hint.setWordWrap(True)
        col.addWidget(self.key_hint)

        col.addWidget(label("게임 중 단축키가 안 될 때", "section"))
        self.hotkey_privilege_status = label("StarAtlas 권한: 확인 전", "row_name")
        self.hotkey_privilege_status.setWordWrap(True)
        col.addWidget(self.hotkey_privilege_status)
        self.hotkey_diagnosis_note = label("일반 권한 실행을 권장합니다.", "quiet")
        self.hotkey_diagnosis_note.setWordWrap(True)
        col.addWidget(self.hotkey_diagnosis_note)
        self.hotkey_registration_status = label("단축키 등록: 확인 전", "quiet")
        self.hotkey_registration_status.setWordWrap(True)
        col.addWidget(self.hotkey_registration_status)
        self.hotkey_check_btn = button("권한·단축키 점검", self.refresh_hotkey_diagnosis, "segment")
        self.hotkey_check_btn.setMinimumHeight(28)
        self.hotkey_check_btn.setToolTip("연결된 대상 창의 실행 권한과 기존 단축키 등록 결과만 확인합니다. 앱을 종료하거나 설정을 바꾸지 않습니다.")
        col.addWidget(self.hotkey_check_btn)

        self.key_buttons = {}
        for field, title in zip(
            DEFAULT_HOTKEYS,
            ("표시된 수집 지점 직접 완료 체크 (30m 이내)", "최근 자동 또는 단축키 완료 체크 취소", "현재 안내 중인 경유 지점 건너뛰기"),
        ):
            row_w = QWidget()
            row_w.setObjectName("flat_row")
            row_w.setFixedHeight(32)
            row = box(row_w, horizontal=True, margins=(6, 0, 6, 0), spacing=8)
            row.addWidget(label(title, "row_name"))
            row.addStretch()
            widget = self.key_buttons[field] = HotkeyButton(self, field)
            widget.setAccessibleName(title)
            row.addWidget(widget)
            col.addWidget(row_w)

        update_key_row=box(horizontal=True,spacing=8)
        update_key_row.addWidget(label("업데이트 단축키","row_name"))
        update_key_row.addStretch()
        self.update_shortcut=QComboBox()
        from .update_hud import UPDATE_SHORTCUTS
        self.update_shortcut.addItems(UPDATE_SHORTCUTS)
        self.update_shortcut.setCurrentText(self.update_preferences.shortcut)
        self.update_shortcut.setAccessibleName("업데이트 단축키")
        self.update_shortcut.setToolTip("새 업데이트가 있을 때만 작동합니다. 다른 오버레이 단축키와 겹치면 다른 키를 표시합니다.")
        self.update_shortcut.currentTextChanged.connect(lambda key:self.set_update_preference("shortcut",key))
        update_key_row.addWidget(self.update_shortcut)
        col.addLayout(update_key_row)
        col.addSpacing(4)
        col.addWidget(label("고정 조작키", "section"))
        kgrid = QGridLayout()
        kgrid.setContentsMargins(6, 0, 6, 0)
        kgrid.setHorizontalSpacing(14)
        kgrid.setVerticalSpacing(4)
        for idx, (hotkey, hint) in enumerate(KEYS):
            cell = box(horizontal=True, spacing=7)
            cell.addWidget(label(hotkey, "cap"), 0, Qt.AlignmentFlag.AlignVCenter)
            cell.addWidget(label(hint, "quiet"))
            cell.addStretch()
            kgrid.addLayout(cell, idx // 2, idx % 2)
        col.addLayout(kgrid)

        col.addSpacing(4)
        col.addWidget(label("빠른 사용 안내", "section"))
        guide = label(
            "• 웹 지도에서 경로 그리기: 트레이의 웹 지도 메뉴로 열고 지점 종류를 필터링하거나 탐색 경로 구간을 선택하세요. 「경로 그리기」를 눌러 지점을 차례대로 추가할 수도 있습니다. 게임 화면으로 돌아가면 미니맵 화살표가 실시간으로 길을 안내합니다.\n"
            "• 게임 화면의 오버레이 조작: M으로 큰 지도를 연 후 F6을 누르면 왼쪽 클릭으로 지점을 추가하고 오른쪽 클릭으로 되돌릴 수 있습니다. F8은 마우스 선택 모드와 레이어 조작 항목을 전환합니다. 지도를 닫으면 클릭 통과 모드로 돌아갑니다.",
            "quiet",
        )
        guide.setWordWrap(True)
        col.addWidget(guide)
        col.addStretch()
        return page

    def refresh_hotkey_diagnosis(self, *, check_target=True):
        from .hotkey_diagnostics import inspect_privileges, describe_privileges, describe_registration
        capture = getattr(self.engine, "capture", None)
        own, target, state = inspect_privileges(capture, check_target=check_target)
        status, note = describe_privileges(own, target, state)
        self.hotkey_privilege_status.setText(("점검 결과 · " if check_target else "") + status)
        self.hotkey_diagnosis_note.setText(note)
        self.hotkey_registration_status.setText(describe_registration(self.hotkeys, self.db.hotkey_bindings()))

    # =========================================================================
    # Tab 5: 档案与窗口 (Multi-Account Profiles + Native / Cloud / Remote Window)
    # =========================================================================
    def profile_page(self):
        page, col = self.panel(spacing=7)
        col.addLayout(self.page_header("프로필", "개인 기록과 설정 관리"))

        col.addWidget(label("로컬 프로필", "section"))
        self.profile_select = combo("프로필 전환")
        self.profile_select.activated[int].connect(
            lambda idx: self.route_action(self.db.switch_profile, self.profile_select.itemData(idx))
        )
        col.addWidget(self.profile_select)

        manage = box(horizontal=True, spacing=6)
        self.create_account = button("새로 만들기", partial(self.edit_profile, False))
        self.rename_account = button("이름 변경", partial(self.edit_profile, True))
        self.delete_account = button("삭제", self.delete_profile, "danger_btn")
        self.delete_account.setToolTip("로컬 프로필 삭제")
        self.export_account = button("내보내기", self.export_profile)
        self.export_account.setToolTip("현재 프로필 내보내기")
        self.import_account = button("가져오기…", self.import_profile)
        self.import_account.setToolTip("프로필 가져오기")
        for b in (self.create_account, self.rename_account, self.export_account, self.import_account, self.delete_account):
            b.setFixedHeight(28)
            manage.addWidget(b)
        col.addLayout(manage)

        self.profile_hint = label("지점 진행 기록과 설정은 프로필별로 저장됩니다. 내 경로는 이 PC의 프로필들이 공통으로 사용합니다.", "quiet")
        self.profile_hint.setWordWrap(True)
        col.addWidget(self.profile_hint)

        col.addStretch()
        return page

    def connection_page(self):
        page, col = self.panel(spacing=7)
        col.addLayout(self.page_header("게임 연결·캡처", "게임 창 선택과 방송 표시 방식은 별개입니다"))
        self.connection_recovery_hint = label("", "gold")
        self.connection_recovery_hint.setWordWrap(True)
        col.addWidget(self.connection_recovery_hint)
        # Capture pipeline is separate from which game window is selected.
        if self.capture_preference is not None:
            from .capture_visibility import mode_label,mode_detail
            col.addWidget(label("캡처 방식 설정 (재시작 적용)", "section"))
            self.capture_visibility_select=QWidget()
            choices=box(self.capture_visibility_select,spacing=4)
            self.capture_choice_buttons={}
            for mode,description in (("pc","평소처럼 직접 플레이할 때. 공유 화면에는 오버레이 숨김 정책 적용."),
                ("moonlight","Lossless Scaling (오리) 사용 시 지도가 안 보이면 선택하세요. Moonlight 원격 프로그램과는 별개이며, 방송·OBS 화면에 오버레이가 보일 수 있습니다.")):
                choice=button(self.capture_mode_short_label(mode),lambda m=mode:self._set_capture_selection(m),"segment")
                choice.setCheckable(True)
                choice.setMinimumHeight(34)
                self.capture_choice_buttons[mode]=choice
                choices.addWidget(choice)
                note=label(description,"quiet");note.setWordWrap(True)
                choices.addWidget(note)
            col.addWidget(self.capture_visibility_select)
            self.capture_visibility_hint=label("","gold")
            self.capture_visibility_hint.setWordWrap(True)
            col.addWidget(self.capture_visibility_hint)
            details=QPushButton("캡처 기술 정보")
            details.setObjectName("segment")
            details.setCursor(Qt.CursorShape.PointingHandCursor)
            details.setCheckable(True)
            col.addWidget(details)
            self.capture_technical_panel=QWidget()
            tech=box(self.capture_technical_panel,spacing=4)
            self.capture_backend_hint=label("실제 캡처: 확인 중","quiet")
            self.capture_backend_hint.setWordWrap(True)
            col.addWidget(self.capture_backend_hint)
            self.capture_visibility_detail=label("","quiet")
            self.capture_visibility_detail.setWordWrap(True)
            tech.addWidget(self.capture_visibility_detail)
            self.capture_technical_panel.hide()
            details.toggled.connect(self.capture_technical_panel.setVisible)
            col.addWidget(self.capture_technical_panel)
            self.capture_restart_btn=button("지금 재시작",self.request_capture_restart,"primary")
            self.capture_restore_btn=button("변경 취소 · 현재 방식 유지",self.restore_capture_mode)
            col.addWidget(self.capture_restart_btn)
            col.addWidget(self.capture_restore_btn)
            self.ls_diagnostic_btn=button("오리 문제 진단",self.toggle_ls_diagnostic)
            col.addWidget(self.ls_diagnostic_btn)
            self.ls_diagnostic_hint=label("","quiet")
            self.ls_diagnostic_hint.setWordWrap(True)
            col.addWidget(self.ls_diagnostic_hint)
            self._refresh_capture_visibility_hint()
        self.hotkey_help_btn = button("단축키가 안 될 때", lambda:self.select_page("hotkeys"), "segment")
        self.hotkey_help_btn.setMinimumHeight(28)
        col.addWidget(self.hotkey_help_btn)
        self.context_help = ContextualHelp(
            self, lambda entry: open_help_target(self, entry),
            lambda entry: help_target(self, entry) is not None,
        )
        col.addWidget(self.context_help)
        col.addWidget(label("대상 게임 창", "section"))
        target_intro = label("이 PC에서 게임하면 자동 인식, 원격·클라우드 창 자체를 인식할 때는 직접 선택하세요.", "quiet")
        target_intro.setWordWrap(True)
        col.addWidget(target_intro)
        modes = box(horizontal=True, spacing=6)
        self.capture_mode = combo("대상 창 선택 방식")
        self.capture_mode.addItem("로컬 자동 인식", "auto")
        self.capture_mode.setItemData(0, "로컬 클라이언트 · 자동 인식", Qt.ItemDataRole.ToolTipRole)
        self.capture_mode.addItem("게임 창 직접 선택", "manual")
        self.capture_mode.setItemData(1, "클라우드 게임 / 원격 데스크톱 · 수동 선택", Qt.ItemDataRole.ToolTipRole)
        self.capture_mode.setToolTip("로컬 클라이언트 자동 인식 또는 클라우드 게임 / 원격 데스크톱 수동 선택")
        self.capture_mode.activated[int].connect(self.select_mode)
        self.capture_mode.currentIndexChanged[int].connect(self._refresh_capture_tools_visibility)
        self.refresh_windows = button("창 목록 새로 고침", self.enumerate_windows)
        self.refresh_windows.setFixedHeight(28)
        self.pick_fg_btn = button("3초 뒤 현재 활성 창 지정", self.start_pick_foreground)
        self.pick_fg_btn.setFixedHeight(28)
        self.pick_fg_btn.setToolTip("전체 화면 원격 데스크톱이나 클라우드 게임에서 다른 창으로 전환할 때 화면이 최소화된다면, 이 버튼을 누른 뒤 바로 전체 화면으로 돌아가세요. 3초 후 활성 창을 대상으로 지정합니다.")
        modes.addWidget(self.capture_mode, 1)
        modes.addWidget(self.refresh_windows)
        col.addLayout(modes)

        self.window_select = combo("클라우드 게임 대상 창 선택")
        self.window_select.activated[int].connect(self.bind_window)
        col.addWidget(self.window_select)
        col.addWidget(self.pick_fg_btn)

        self.capture_hint = label("", "quiet")
        self.capture_hint.setWordWrap(True)
        col.addWidget(self.capture_hint)

        tip = label("클라우드 게임은 1080P 화질 및 지원되는 전체 화면 모드를 권장합니다. 창 목록에 없으면 직접 선택에서 3초 뒤 현재 창 지정을 이용하세요.", "gold")
        tip.setWordWrap(True)
        col.addWidget(tip)
        col.addStretch()

        self._profile_items = self._capture_state = None
        self._pick_fg_remaining = 0
        self._pick_fg_timer = QTimer(self)
        self._pick_fg_timer.setInterval(1000)
        self._pick_fg_timer.timeout.connect(self._tick_pick_foreground)
        self._refresh_capture_tools_visibility()
        return page

    def _refresh_capture_tools_visibility(self, *_):
        # Only reveals an existing manual-control button; never enumerates or captures.
        if not hasattr(self, "pick_fg_btn"):
            return
        manual_choice = self.capture_mode.currentData() == "manual"
        self.pick_fg_btn.setVisible(self._advanced_mode or manual_choice or
                                    bool(getattr(self, "_pick_fg_remaining", 0)))
        if getattr(self, "_recovery_status", None) == "target_missing":
            self._apply_connection_recovery(recovery_plan("target_missing", manual=manual_choice))

    def capture_mode_short_label(self,mode):
        return "WGC 호환" if mode=="moonlight" else ("WGC 일반" if self._capture_win11 else "DXGI 일반")

    def open_capture_settings(self):
        if self._compact_active:return self.open_capture_quick()
        self.select_page("connection")
        page=self.page_by_id["connection"]
        page.verticalScrollBar().setValue(0)
        choice=self.capture_choice_buttons[self.capture_preference.selected_mode]
        choice.setFocus(Qt.FocusReason.OtherFocusReason)
        # The page is itself nested in the short-workarea workspace scroller.
        # Reveal the actual choices, not just the page header.
        def reveal():
            if self._compact_active or self.pages.currentWidget() is not page:return
            page.ensureWidgetVisible(self.capture_visibility_select,0,0)
            self._workspace_scroll.ensureWidgetVisible(choice,0,0)
        reveal()
        QTimer.singleShot(0,reveal)

    def _refresh_capture_visibility_hint(self):
        from .capture_visibility import mode_label,mode_detail
        from .ls_diagnostic import trace
        pref=self.capture_preference
        current=mode_label(pref.session_mode,self._capture_win11)
        next_mode=mode_label(pref.selected_mode,self._capture_win11)
        for mode,choice in self.capture_choice_buttons.items():
            with QSignalBlocker(choice):choice.setChecked(mode==pref.selected_mode)
            suffix=" · 적용 중" if mode==pref.session_mode else " · 재시작 대기" if mode==pref.selected_mode else ""
            choice.setText("WGC 호환 (오리)" if mode=="moonlight" else self.capture_mode_short_label(mode))
            choice.setAccessibleName(mode_label(mode,self._capture_win11)+suffix)
            choice.setToolTip(mode_label(mode,self._capture_win11)+suffix+"\n"+mode_detail(mode,self._capture_win11))
        self.capture_visibility_hint.setText(f"현재 설정: {current}"+(f"\n다음: {next_mode} · 재시작 대기" if pref.restart_required else " · 적용 중"))
        self.capture_visibility_detail.setText(mode_detail(pref.selected_mode,self._capture_win11))
        self.capture_restart_btn.setVisible(pref.restart_required)
        self.capture_restore_btn.setVisible(pref.restart_required)
        self.ls_diagnostic_btn.setText("오리 문제 진단 중지" if trace.enabled else "오리 문제 진단")
        self.ls_diagnostic_btn.setAccessibleName("Lossless Scaling (오리) 문제 진단 중지" if trace.enabled else "Lossless Scaling (오리) 문제 진단")
        self.ls_diagnostic_hint.setText(("진단 켜짐 · " if trace.enabled else "선택 사항 · ")+"Lossless Scaling (오리) 화면 합성 정보만 최대 600회/채널 기록. 이미지·계정 정보 없음, 자동 전송 없음. 진단 로그로 확인할 수 있습니다.")
        if self._compact_home is not None:self._compact_home.sync_capture_controls()

    def toggle_ls_diagnostic(self):
        from .ls_diagnostic import trace
        trace.enabled=not trace.enabled
        self._refresh_capture_visibility_hint()

    def _confirm_capture_restart(self):
        prompt=QMessageBox(self)
        prompt.setWindowTitle("캡처 방식 변경")
        prompt.setText("설정을 저장했어요. StarAtlas만 다시 실행하면 적용됩니다.")
        privacy="방송·원격 화면에 오버레이가 보일 수 있습니다. " if self.capture_preference.selected_mode=="moonlight" else ""
        prompt.setInformativeText(privacy+"게임과 OBS는 그대로 유지됩니다. 안전하게 저장되지 않은 기록이나 편집 창이 있으면 재시작을 보류합니다.")
        now=prompt.addButton("지금 재시작",QMessageBox.ButtonRole.AcceptRole)
        later=prompt.addButton("나중에",QMessageBox.ButtonRole.RejectRole)
        prompt.setDefaultButton(later)
        prompt.setEscapeButton(later)
        prompt.exec()
        return prompt.clickedButton() is now

    def restore_capture_mode(self):
        self._set_capture_selection(self.capture_preference.session_mode,prompt=False)

    def _set_capture_selection(self,mode,*,prompt=True):
        pref=self.capture_preference
        if mode==pref.selected_mode:
            self._refresh_capture_visibility_hint();return
        try:pref.select(mode)
        except (OSError,ValueError):
            self._refresh_capture_visibility_hint()
            self.capture_visibility_hint.setText("설정 저장 실패 · 기존 설정 유지")
            return
        self._refresh_capture_visibility_hint()
        if prompt and pref.restart_required and self._confirm_capture_restart():
            self.request_capture_restart()

    def _capture_restart_blocker(self):
        from .portable_update_controller import pending_restart
        if self._capture_restart_armed or pending_restart():return "이미 재시작을 준비 중입니다."
        controller=self.update_strip.controller
        if controller is not None and controller.snapshot().phase not in ("idle","current","available","blocked","failed","check_failed","base_required"):
            return "업데이트 작업이 끝난 뒤 다시 시도해 주세요."
        if getattr(controller,"_pending",None) is not None:return "준비된 업데이트가 있습니다."
        if QApplication.activeModalWidget() is not None:return "열린 확인 창을 닫아 주세요."
        if self.workshop_sync.busy or self._support_export_busy:return "지도 또는 지원 로그 저장이 끝난 뒤 다시 시도해 주세요."
        for name in ("_route_builder","_route_catalog_dialog","_farm_timer_dialog","_native_route_editor","_alert_drag_editor","release_dialog"):
            widget=getattr(self,name,None)
            if widget is not None and (not hasattr(widget,"isVisible") or widget.isVisible()):
                return "열린 편집·작업 창을 먼저 저장하고 닫아 주세요."
        if getattr(self,"_pick_fg_remaining",0):return "게임 창 선택을 마친 뒤 다시 시도해 주세요."
        if self._toast_layout_loading or any(s.isSliderDown() for s in self.toast_layout_sliders.values()):return "알림 위치 편집을 마쳐 주세요."
        if not self.gps.restart_ready():return "현재 경로의 저장 상태를 확인하지 못했습니다."
        return None

    def request_capture_restart(self):
        if not self.capture_preference.restart_required:return False
        reason=self._capture_restart_blocker()
        if reason is None and self.capture_restart_callback is None:
            reason="현재 실행 방식에서는 자동 재시작을 사용할 수 없습니다. StarAtlas를 완전히 종료한 뒤 같은 프로그램을 다시 실행해 주세요."
        if reason is None:
            try:
                if self._toast_layout_save_timer.isActive() and self._save_toast_layout() is False:
                    raise OSError("alert save")
                self.db.flush_for_capture_restart()
                floating=self._native_map_dialog
                keep_map=bool(floating is not None and getattr(floating,"floating_requested",False))
                if keep_map and floating._save_floating() is not True:raise OSError("map save")
                self._capture_restart_armed=True
                self.capture_restart_callback(self.capture_preference.selected_mode,keep_map)
                if self.quit_application():return True
                reason="창을 안전하게 닫지 못했습니다."
            except (OSError,ValueError,RuntimeError,TypeError):
                reason="저장 또는 자동 재시작 준비에 실패했습니다. 기존 기록은 유지하고, 필요하면 같은 StarAtlas를 수동으로 다시 실행해 주세요."
            finally:
                # Successful quit returns with the arm intact; only cancel
                # on a failed preflight or a veto.
                if reason is not None:
                    self._capture_restart_armed=False
                    if self.capture_restart_cancel is not None:self.capture_restart_cancel()
        QMessageBox.information(self,"재시작 보류",reason+"\n캡처 변경은 다음 실행까지 대기합니다.")
        self._refresh_capture_visibility_hint()
        return False

    # =========================================================================
    # Tab 6: 关于 (Version, Author, Anti-Resale, Privacy & Diagnostics)
    # =========================================================================
    def about_page(self):
        page, col = self.panel(spacing=5)
        self.update_feedback = label("", "quiet")
        col.addLayout(self.page_header("정보", "", (self.update_feedback,)))

        version_wrap,version = wrap_widget(spacing=6)
        self.version_label = label(f"{meta.APP_DISPLAY_NAME} {meta.DISPLAY_VERSION}", "row_name")
        self.version_label.setToolTip(f"엔진 {meta.ENGINE_VERSION}")
        version.addWidget(self.version_label)
        self.changelog_btn = button("업데이트 기록", self.show_release_notes, "update")
        self.changelog_btn.setFixedHeight(25)
        version.addWidget(self.changelog_btn)
        self.update_btn = button("업데이트 확인", self.check_update, "update")
        self.update_btn.setFixedHeight(25)
        version.addWidget(self.update_btn)
        col.addWidget(version_wrap)

        col.addSpacing(2)
        col.addWidget(label("제작자 및 커뮤니티", "section"))
        author_summary=label(f"원작: hikari  ·  {meta.QQ_GROUP_DISPLAY_NAME}", "row_name")
        author_summary.setWordWrap(True)
        col.addWidget(author_summary)
        # Preserve the exact original credit. Some minimal Windows/font
        # configurations lack CJK glyphs; keep the romanized name readable and
        # allow copying the original rather than showing unreadable boxes.
        original_wrap,original_row = wrap_widget(spacing=8)
        installed = set(QFontDatabase.families())
        author_font = next((
            family for family in ("Microsoft YaHei UI", "Microsoft JhengHei UI", "SimSun", "Malgun Gothic")
            if family in installed and all(QFontMetrics(QFont(family)).inFontUcs4(ord(ch))
                                           for ch in meta.AUTHOR_NAME)
        ), None)
        original_author = label(meta.AUTHOR_NAME, "author_original")
        original_author.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        original_author.setToolTip("원작자 공식 표기 · 선택하여 복사할 수 있습니다.")
        original_row.addWidget(original_author)
        if author_font is not None:
            original_author.setStyleSheet(f'font-family: "{author_font}"; font-size: 13px; color: #A9BBC4;')
        original_author.setVisible(author_font is not None)
        copy_original = button("원작자 공식 표기 복사", lambda: QApplication.clipboard().setText(meta.AUTHOR_NAME), "ghost_link")
        copy_original.setToolTip("공식 원작자 이름을 원문 그대로 클립보드에 복사합니다.")
        original_row.addWidget(copy_original)
        col.addWidget(original_wrap)
        col.addWidget(label(meta.KOREAN_TRANSLATION_CREDIT, "quiet"))
        author_wrap,author_actions = wrap_widget(spacing=8)
        bili_btn = button("원작자 Bilibili 홈페이지", lambda: QDesktopServices.openUrl(QUrl(meta.UPSTREAM_AUTHOR_URL)))
        bili_btn.setFixedHeight(27)
        self._copy_qq_btn = button(f"QQ 그룹 번호 복사 {meta.QQ_GROUP_NUMBER}", self._copy_qq_group)
        self._copy_qq_btn.setFixedHeight(27)
        author_actions.addWidget(bili_btn)
        author_actions.addWidget(self._copy_qq_btn)
        col.addWidget(author_wrap)

        warn = label(meta.ANTI_RESALE_NOTICE_KO, "gold")
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #E5B85C; font-weight: bold;")
        col.addWidget(warn)
        col.addWidget(label("비공식 팬 프로젝트 안내", "section"))
        self.fan_project_notice=label(meta.FAN_PROJECT_NOTICE_KO,"quiet")
        self.fan_project_notice.setWordWrap(True)
        self.fan_project_notice.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.fan_project_notice)
        self.fan_project_references=label(meta.FAN_PROJECT_REFERENCES_KO,"quiet")
        self.fan_project_references.setWordWrap(True)
        self.fan_project_references.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.fan_project_references)

        col.addSpacing(2)
        col.addWidget(label("데이터 출처 및 안전 안내", "section"))
        src_lbl = label(meta.DATA_SOURCE_DETAIL_KO, "quiet")
        src_lbl.setWordWrap(True)
        col.addWidget(src_lbl)
        cap_lbl = label(meta.CAPTURE_DETAIL_KO, "quiet")
        cap_lbl.setWordWrap(True)
        col.addWidget(cap_lbl)

        pref = workshop_client.local_access()
        if pref is not None:
            col.addWidget(label("다른 유저의 경로", "section"))
            access_row = box(horizontal=True, spacing=6)
            self.workshop_access_select = combo("온라인 경로 사용")
            self.workshop_access_select.setMinimumWidth(175)
            self.workshop_access_select.addItem("사용 안 함", "off")
            self.workshop_access_select.addItem("다른 유저의 경로만 보기", "public")
            self.workshop_access_select.addItem("내 경로도 공유하기", "share")
            self.workshop_access_select.setToolTip(
                "보기만 허용하면 내 경로나 게임 기록은 보내지 않습니다. 인터넷 주소(IP)와 웹에서 검색한 단어는 서버에 전달될 수 있습니다. 공유를 허용하면 앱 설치 번호와 직접 올린 경로·작성자명이 전달될 수 있습니다."
            )
            self.workshop_access_select.setCurrentIndex(self.workshop_access_select.findData(pref.mode))
            self.workshop_access_hint = label("", "quiet")
            self.workshop_access_hint.setWordWrap(True)
            access_row.addWidget(self.workshop_access_select)
            access_row.addWidget(self.workshop_access_hint, 1)
            col.addLayout(access_row)
            self._refresh_workshop_access_hint()
            self.workshop_access_select.activated[int].connect(self._select_workshop_access)
            self.workshop_startup_refresh=QCheckBox("앱을 켤 때 공유 경로 새로고침")
            self.workshop_startup_refresh.setToolTip("최근 경로 목록 100개만 한 번 받아옵니다. 게임 중 자동 갱신은 하지 않습니다.")
            self.workshop_startup_refresh.setChecked(pref.startup_refresh)
            self.workshop_startup_refresh.setEnabled(pref.effective_mode != "off")
            self.workshop_startup_refresh.toggled.connect(self._set_workshop_startup_refresh)
            col.addWidget(self.workshop_startup_refresh)
            online_btn=button("온라인 공유 경로 열기",self.open_cached_workshop)
            col.addWidget(online_btn)

        col.addSpacing(2)
        update_check = DiagnosticCheck("새 업데이트 자동 확인")
        update_check.setProperty("diagnostic", True)
        update_check.setObjectName("auto_check_update")
        update_check.setCursor(Qt.CursorShape.PointingHandCursor)
        update_check.clicked.connect(partial(self.set_option, "auto_check_update"))
        self.switches["auto_check_update"] = update_check
        update_check.setToolTip(
            "앱을 시작할 때와 실행 중 5분마다 공개 배포 정보만 확인합니다. 체크를 해제하면 자동 확인과 업데이트 알림을 끕니다."
        )
        col.addWidget(update_check)
        from . import preview_channel,build_lineage,portable_update_controller
        self.preview_update=QCheckBox("테스트 업데이트 받기")
        self.preview_update.setAccessibleName("테스트 업데이트 받기")
        preview_root=meta.state_dir().parent
        self.preview_update.setVisible(preview_channel.available(preview_root))
        self.preview_update.setChecked(preview_channel.enabled(preview_root))
        self.preview_update.setToolTip("안정판보다 빠르게 새 기능을 받습니다. 오류가 있을 수 있으며 기록과 설정은 같은 폴더에 유지됩니다.")
        self.preview_update.toggled.connect(self._set_preview_update)
        col.addWidget(self.preview_update)
        info=build_lineage.status(portable_update_controller.installed_root())
        self.update_lineage_hint=label(info["message_ko"],"muted")
        self.update_lineage_hint.setWordWrap(True)
        self.update_lineage_hint.setAccessibleName("업데이트 채널 상태")
        col.addWidget(self.update_lineage_hint)
        self._refresh_preview_update(preview_root)
        modding=button("AI로 직접 개조하기",self.open_modding_guide,"segment")
        modding.setAccessibleName("AI로 직접 개조하기 안내")
        col.addWidget(modding)
        col.addStretch()
        return page

    def open_modding_guide(self):
        from . import build_lineage
        QMessageBox.information(self,"StarAtlas 직접 개조하기",
            build_lineage.NOTICE_KO+"\n\n별도 작업 폴더를 만들고 기존 설치판과 기록을 보존하세요. "
            "원본 변경은 선택해서 병합할 수 있습니다. 자동으로 설치판을 수정하지 않습니다. "
            "소스 또는 배포 폴더의 FORKING.md를 참고하세요.")

    def diagnostics_page(self):
        page, col = self.panel(spacing=7)
        col.addWidget(label("문제 해결·진단", "title"))
        subtitle=label("현재 상태에 맞는 조치를 먼저 확인", "quiet")
        subtitle.setWordWrap(True)
        col.addWidget(subtitle)
        self.diagnostics_recovery_hint = label("", "gold")
        self.diagnostics_recovery_hint.setWordWrap(True)
        col.addWidget(self.diagnostics_recovery_hint)
        self.diagnostics_recovery_btn = button("게임 연결 설정", self.open_diagnostic_recovery, "segment")
        self.diagnostics_recovery_btn.setFixedHeight(28)
        col.addWidget(self.diagnostics_recovery_btn)
        hotkey_help = button("단축키가 안 될 때", lambda:self.select_page("hotkeys"), "segment")
        hotkey_help.setMinimumHeight(28)
        col.addWidget(hotkey_help)
        choices = box(spacing=4)
        for key, title in (
            ("debug_verbose_log", "상세 디버그 로그"),
            ("debug_attach_crops", "인식 이미지 수집 허용"),
            ("debug_rare_events", "특수 키보 진단 기록 허용"),
        ):
            check = DiagnosticCheck(title)
            check.setProperty("diagnostic", True)
            check.setObjectName(key)
            check.setCursor(Qt.CursorShape.PointingHandCursor)
            check.clicked.connect(partial(self.set_option, key))
            if key=="debug_attach_crops":
                check.setToolTip("최근 미니맵·지도 일부를 메모리에만 보관합니다. 지원 로그에는 이미지가 포함되지 않으며, 진단 이미지 내보내기를 직접 선택해야 저장됩니다.")
            if key=="debug_rare_events":
                check.setToolTip("감지 시 아이콘 주변만 저장합니다. 미검출 기록은 최근 5초 미니맵을 버튼을 누를 때만 저장합니다. 전체 화면·자동 전송 없음.")
            self.switches[key] = check
            choices.addWidget(check)
        choices.addStretch()
        advanced_diag = QWidget()
        advanced_diag.setLayout(choices)
        col.addWidget(advanced_diag)
        self._advanced_widgets.append(advanced_diag)
        rare_hint = label("감지 시 아이콘 주변을 저장합니다. 미검출은 아래 버튼으로 최근 5초의 원형 미니맵(초당 최대 4장)을 저장하세요. 두 기록 합계 최대 20건, 10 MiB. 매 실행 허용 필요. 자동 전송 없음.", "quiet")
        rare_hint.setWordWrap(True)
        col.addWidget(rare_hint)
        self._advanced_widgets.append(rare_hint)
        rare_actions = QWidget()
        rare_row = box(rare_actions, horizontal=True, spacing=5)
        rare_row.addWidget(button("키보 기록 폴더 열기", self.open_rare_events, "segment"))
        rare_row.addWidget(button("키보 기록 지우기", self.clear_rare_events, "danger_btn"))
        col.addWidget(rare_actions)
        self.missed_rare_btn=button("이로치 미검출 기록",self.record_missed_rare,"segment")
        self.missed_rare_btn.setMinimumHeight(28)
        self.missed_rare_btn.setToolTip("최근 정상 인식된 원형 미니맵만 저장합니다. 위치 인식이 끊기거나 화면이 바뀌면 자료가 없을 수 있습니다.")
        col.addWidget(self.missed_rare_btn)
        self.missed_rare_status=label("특수 키보 진단 기록을 먼저 허용하세요.","quiet")
        self.missed_rare_status.setWordWrap(True)
        col.addWidget(self.missed_rare_status)
        self._advanced_widgets.extend((self.missed_rare_btn,self.missed_rare_status))
        self._refresh_missed_rare()
        self._advanced_widgets.append(rare_actions)

        logs = box(spacing=4)
        self.export_btn = button("진단 로그 내보내기", self.export_logs)
        self.export_btn.setToolTip("이미지 없이 로컬 ZIP으로 저장합니다. 자동 전송하지 않아요. 기록이 몰리거나 디스크 오류가 나면 누락 건수가 진단 정보에 표시됩니다.")
        self.export_btn.setFixedHeight(28)
        open_log_btn = button("로그 폴더 열기", self.open_logs)
        open_log_btn.setFixedHeight(28)
        logs.addWidget(self.export_btn, 1)
        logs.addWidget(open_log_btn, 1)
        col.addLayout(logs)
        self.export_crops_btn=button("진단 로그 + 인식 이미지 저장",lambda:self.export_logs(include_crops=True),"ghost_link")
        self.export_crops_btn.setToolTip("이미지 수집 허용이 켜진 경우 최근 인식 이미지도 ZIP에 저장합니다. 공유하기 전에 내용을 확인하세요.")
        self.export_crops_btn.setMinimumHeight(28)
        col.addWidget(self.export_crops_btn)
        self._advanced_widgets.append(self.export_crops_btn)
        camera = box(spacing=4)
        start_camera = button("카메라 방향 진단 시작 (10장)", self.start_camera_diagnostic)
        save_camera = button("시점 진단 저장", self.save_camera_diagnostic)
        self._camera_diag_buttons = (start_camera, save_camera)
        for btn in self._camera_diag_buttons:
            btn.setFixedHeight(28)
            btn.setEnabled(getattr(self.engine, "camera_diagnostic", None) is not None)
            camera.addWidget(btn, 1)
        col.addLayout(camera)
        self.camera_auto_status = label("", "quiet")
        self.camera_auto_status.setWordWrap(True)
        self.camera_auto_status.hide()
        self.camera_auto_cancel = button("자동 카메라 진단 취소", self.cancel_camera_auto_diagnostic)
        self.camera_auto_cancel.hide()
        self.camera_auto_cancel.setFixedHeight(28)
        col.addWidget(self.camera_auto_status)
        col.addWidget(self.camera_auto_cancel)
        col.addStretch()
        return page

    def _refresh_workshop_access_hint(self):
        pref = workshop_client.local_access()
        message = {"off": "인터넷 연결 안 함", "public": "다른 유저의 경로만 보기",
                   "share": "내 경로도 직접 공유 가능"}[pref.effective_mode]
        self.workshop_access_hint.setText(message + " · 받아 둔 목록은 계속 볼 수 있어요")
        if hasattr(self,"workshop_startup_refresh"):
            with QSignalBlocker(self.workshop_startup_refresh):
                self.workshop_startup_refresh.setChecked(pref.startup_refresh)
                self.workshop_startup_refresh.setEnabled(pref.effective_mode != "off")

    def _set_workshop_startup_refresh(self, enabled):
        pref=workshop_client.local_access()
        try:pref.select_startup_refresh(enabled)
        except (OSError,ValueError):
            self._refresh_workshop_access_hint()
            self.workshop_access_hint.setText("설정 저장 실패 · 기존 설정 유지")

    def open_cached_workshop(self):
        return self.open_public_route_catalog()

    def _select_workshop_access(self, idx):
        pref = workshop_client.local_access()
        mode = self.workshop_access_select.itemData(idx)
        def restore():
            blocker = QSignalBlocker(self.workshop_access_select)
            self.workshop_access_select.setCurrentIndex(self.workshop_access_select.findData(pref.mode))
            del blocker
        if mode == "public" and pref.mode == "off":
            from .workshop_cache_dialog import confirm_public_access
            if not confirm_public_access(self):
                restore()
                return
        if mode == "share" and pref.mode != "share":
            answer = QMessageBox.question(
                self, "내 루트 공유 허용",
                "내가 만든 루트를 다른 유저에게 공유할 수 있도록 허용할까요?\n"
                "루트는 직접 공유 버튼을 눌러 올립니다. 내 루트를 관리할 때도 앱 설치 번호가 사용될 수 있습니다.\n\n"
                "연결하는 곳: 중국 원본 창작마당 서버\n"
                "전달될 수 있는 정보: 인터넷 주소(IP), 앱 설치 번호, 직접 입력한 작성자명과 공유 루트.\n"
                "보기만 하려면 ‘아니요’를 선택하세요.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                restore()
                return
        try:
            pref.select(mode)
        except (OSError, ValueError):
            restore()
            self.workshop_access_hint.setText("설정 저장 실패 · 기존 설정 유지")
            return
        self._refresh_workshop_access_hint()

    # =========================================================================
    # State Sync & Actions
    # =========================================================================
    def _clear_sweep(self):
        with self.db.profile_access():
            if self.db.profile_revision == self._displayed_revision:
                self.db.clear_footprint()
        self.refresh()

    def _begin_opacity_drag(self):
        self._opacity_drag_revision = self._displayed_revision

    def _end_opacity_drag(self):
        self._opacity_drag_revision = None
        self.last_version = -1
        self.refresh()

    def _preview_opacity(self, percent):
        revision = self._opacity_drag_revision if self._opacity_drag_revision is not None else self._displayed_revision
        if self.db.preview_lane_opacity(percent / 100, revision):
            self.lane_opacity_value.setText(f"{percent}%")
            self._opacity_save.start()
        else:
            self.last_version = -1
            self.refresh()

    def _flush_opacity(self):
        self._opacity_save.stop()
        try:
            self.db.flush_lane_opacity()
        except OSError as error:
            QMessageBox.warning(self, "경로 점선 불투명도 저장 실패", meta.display_error_text(str(error)))

    def make_switch(self, key, title, large=False):
        widget = Switch(title, large)
        widget.setObjectName(key)
        widget.clicked.connect(lambda checked: self.set_option(key, checked))
        self.switches[key] = widget
        return widget

    def open_marker_sizes(self):
        from .marker_size_dialog import MarkerSizeDialog
        current=getattr(self,"_marker_size_dialog",None)
        if current is not None and current.isVisible():
            current.raise_();current.activateWindow();return
        self._marker_size_dialog=MarkerSizeDialog(self.db,self)
        self._marker_size_dialog.show()

    def set_option(self, key, value):
        if key == "debug_rare_events" and value:
            answer = QMessageBox.question(self, "특수 키보 기록 허용",
                "감지 시 아이콘 주변을 저장하고, 미검출 진단을 위해 최근 5초 원형 미니맵을 메모리에 보관할까요? 미검출은 직접 버튼을 눌러야 저장됩니다. 합계 최대 20건, 10 MiB. 자동 전송하지 않습니다. 공유 전 이미지 내용을 확인하세요.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
            if answer != QMessageBox.StandardButton.Yes:
                self.last_version = -1
                self.refresh()
                return
        try:
            with self.db.profile_access():
                if key not in MODULE_DEFAULTS or self._displayed_revision == self.db.profile_revision:
                    self.db.update_filters(**{key: value})
                    if key == "debug_rare_events":
                        from .rare_live_diag import authorize
                        authorize(value)
        except OSError as error:
            QMessageBox.warning(self, "로컬 기록 저장 실패", meta.display_error_text(str(error)))
        self.last_version = -1
        self.refresh()

    def select_stats_area(self, area_id):
        self.stats_area_id = area_id
        self.refresh_counts()

    def refresh_counts(self):
        stats = self.db.stats_summary(self.stats_area_id)
        for key, count in stats["group_counts"].items():
            if key in self.counts:
                self.counts[key].setText(f'{count["done"]:,} / {count["total"]:,}')
        self.undo.setEnabled(bool(stats["recent_auto"]))

    def toggle_group(self, key, checked):
        self.route_action(self.db.set_group_enabled, key, checked)

    def route_action(self, action, *args, **kwargs):
        estimates = getattr(self.engine, "rare_estimates", None)
        old_profile = (self.db.install_id, self.db.active_profile_id) if estimates is not None else None
        succeeded = True
        try:
            action(*args, **kwargs)
        except (OSError, ValueError, IndexError) as error:
            QMessageBox.warning(self, "작업을 완료하지 못했습니다.", meta.display_error_text(str(error)))
            self.last_version = -1
            succeeded = False
        if estimates is not None and old_profile != (self.db.install_id, self.db.active_profile_id):
            estimates.reload_profile()
        self.refresh()
        dialog = getattr(self, "_manual_route_queue_dialog", None)
        if dialog is not None and dialog.isVisible() and dialog.state is not None:
            dialog.run(dialog.refresh)
        return succeeded

    def switch_route(self, index):
        self.route_action(self.gps.switch_route, self.route_select.itemData(index))

    def confirm_delete(self):
        if (
            QMessageBox.question(
                self,
                "현재 경로 삭제",
                f"「{snapshot_route_label(self.gps.get_snapshot())}」의 모든 경유 지점을 삭제할까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.route_action(self.gps.delete_current_route)

    def undo_auto(self):
        try:
            rec = self.db.undo_last_auto()
        except OSError as error:
            QMessageBox.warning(self, "로컬 기록 저장 실패", meta.display_error_text(str(error)))
            return
        if rec and self.engine:
            self.engine.notify_undo(rec["poi_id"])
        self.refresh()

    def confirm_reset_daily(self):
        if (
            QMessageBox.question(
                self,
                "일일 보물상자 기록 초기화",
                "현재 로컬 프로필의 3개 지역 일일 보물상자 기록만 초기화할까요? 다른 진행 기록은 유지됩니다.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.route_action(self.db.reset_daily_chests)

    def open_native_filter(self, kind):
        from .native_filter_picker import edit_native_map_filter
        if edit_native_map_filter(self, self.db, kind, self.stats_area_id):
            self.last_version = -1
            self.refresh()

    def clear_all_collectible_filters(self):
        self.route_action(self.db.update_filters,active_groups=[],selected_kibo_species=[],selected_collect_items=[])

    def set_standard_groups(self, keys):
        # Ordinary category presets must not turn every Kibo/gathering habitat
        # on or silently hide previously selected species.
        try:
            with self.db.profile_access():
                if self.db.profile_revision == self._displayed_revision:
                    state = self.db.get_filter_state()
                    special = [k for k in ("capturable_kibo", "collect") if k in state["active_groups"]]
                    self.db.update_filters(active_groups=list(dict.fromkeys([*keys, *special])))
        except (OSError, ValueError) as error:
            QMessageBox.warning(self, "지도 표시 설정 저장 실패", meta.display_error_text(str(error)))
        self.last_version = -1
        self.refresh()

    def open_region_import(self):
        from .region_import_dialog import RegionImportDialog
        try:
            dialog = RegionImportDialog(self.db, self)
            dialog.exec()
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.warning(self, "지역 탐험 기록 가져오기", str(error))
        self.refresh()

    def _close_route_workspaces(self):
        for dialog in (self._route_builder, self._route_catalog_dialog, self._farm_timer_dialog):
            if dialog is not None and dialog.isVisible() and not dialog.close():
                return False
        return True

    def quit_application(self):
        logging.getLogger(__name__).info("Application quit requested; sender=%s",type(self.sender()).__name__ if self.sender() else "direct")
        floating=self._native_map_dialog
        keep_map=bool(floating is not None and getattr(floating,"floating_requested",False))
        if self._close_route_workspaces():
            editor = self._native_route_editor
            if editor is not None and editor.isVisible() and not editor.close():
                return False
            if floating is not None and (floating.isVisible() or keep_map):
                if not floating.close():
                    return False
            if self._alert_drag_editor is not None:self._alert_drag_editor.cancel()
            if self._toast_layout_save_timer.isActive():self._save_toast_layout()
            self._flush_opacity()
            from .portable_update_controller import pending_restart
            if pending_restart():
                if keep_map:os.environ["AP_UPDATE_RESUME_MAP"]="1"
                else:os.environ.pop("AP_UPDATE_RESUME_MAP",None)
            QApplication.instance().quit()
            return True
        return False

    def open_farm_timer(self):
        if not self._advanced_mode:
            return None
        if self._farm_timer_dialog is not None:
            present_workspace(self._farm_timer_dialog)
            return self._farm_timer_dialog
        from .farm_timer_dialog import FarmTimerDialog
        try:
            dialog=FarmTimerDialog(self.db,self.gps,meta.state_dir()/"farm-timers.json",self)
        except (OSError, ValueError, TypeError, KeyError) as error:
            QMessageBox.warning(self,"반복 런 기록 열기 실패",meta.display_error_text(str(error)))
            return None
        configure_workspace(dialog)
        self._farm_timer_dialog=dialog
        dialog.finished.connect(lambda _r,d=dialog:self._release_farm_timer(d))
        present_workspace(dialog)
        return dialog

    def _release_farm_timer(self, dialog):
        if self._farm_timer_dialog is dialog:
            self._farm_timer_dialog=None
        dialog.deleteLater()

    def open_ai_route_direct(self, *, current_root=None, current_index=None, initial_goal=None):
        if self._route_builder is not None:
            present_workspace(self._route_builder)
            return self._route_builder
        from pathlib import Path
        from . import route_catalog
        from .public_route_catalog_dialog import _catalog_preference,_saved_index,_save_index,_entry_rows
        from .easy_route_dialog import EasyRouteDialog
        root,index=current_root,current_index
        remembered=_saved_index(_catalog_preference())
        from .portable_catalog import default_catalog_index
        base=remembered or default_catalog_index()
        if root is None and base:
            try:
                path=Path(base)
                candidate=route_catalog.read_index(path.parent)
                _entry_rows(candidate,{})
                root,index=path.parent,candidate
            except (OSError,ValueError,TypeError,KeyError,RecursionError):
                pass
        def imported(snapshot):
            self.last_version=-1;self.refresh()
        def saved(path):
            _save_index(_catalog_preference(),str(path))
        dialog=EasyRouteDialog(None,self.db,root,index,gps=self.gps,on_imported=imported,
                               on_saved=saved,on_open_catalog=self.open_public_route_catalog)
        configure_workspace(dialog)
        self._route_builder = dialog
        dialog.finished.connect(lambda _result,d=dialog:self._release_route_builder(d))
        # Initial region only; switching windows must not reset the draft.
        region_index = dialog.region.findData(self.preset_area.currentData())
        if region_index >= 0:
            dialog.region.setCurrentIndex(region_index)
        # Never change a draft already open; this is only for a fresh planner.
        if initial_goal is not None:
            goal_index = dialog.goal.findData(initial_goal)
            if goal_index >= 0:
                dialog.goal.setCurrentIndex(goal_index)
        present_workspace(dialog)
        return dialog

    def _release_route_builder(self, dialog):
        if self._route_builder is dialog:
            self._route_builder=None
        dialog.deleteLater()

    def export_guidance_route(self):
        from .guidance_route_export_dialog import export_guidance_dialog
        export_guidance_dialog(self,self.gps)

    def open_saved_route_catalog(self):
        return self.open_public_route_catalog(mine_only=True)

    def open_public_route_catalog(self, *, mine_only=False, key=None, route_id=None, index_path=None, present=True):
        from .public_route_catalog_dialog import PublicRouteCatalogDialog, _catalog_preference, _saved_index
        def exact_preset_alias(route_id, name):
            record = _PRESET_LABELS_KO.get(route_id)
            return record[2] if record is not None and name == record[0] else name
        def imported(snapshot):
            self.last_version = -1
            self.refresh()
        dialog = self._route_catalog_dialog
        created=dialog is None
        if created:
            dialog=PublicRouteCatalogDialog(None,preset_alias=exact_preset_alias,
                       gps=self.gps,on_imported=imported,db=self.db,mine_only=mine_only,
                       on_open_builder=self.open_ai_route_direct,workshop_sync=self.workshop_sync)
            configure_workspace(dialog)
            self._route_catalog_dialog=dialog
            dialog.finished.connect(lambda _result,d=dialog:self._release_route_catalog(d))
        # Explicit saved/public browsing can select the newest remembered snapshot.
        wanted=index_path or (_saved_index(_catalog_preference()) if mine_only and not created else None)
        try:
            if wanted and str(wanted)!=str(dialog._last_index):
                dialog.open_index(wanted,remember=index_path is None)
            if mine_only:
                dialog.mine_button.setChecked(True)
            elif not route_id:
                dialog.mine_button.setChecked(False)
            if route_id:
                if key is not None:
                    dialog.focus_saved_key(key)
                else:
                    dialog.reset_filters()
                    dialog.search.setText(route_id)
        except (OSError,ValueError,TypeError,KeyError,RecursionError) as error:
            QMessageBox.warning(dialog,"목록 열기 실패",str(error))
        if present:present_workspace(dialog)
        return dialog

    def _release_route_catalog(self, dialog):
        if self._route_catalog_dialog is dialog:
            self._route_catalog_dialog=None
        dialog.deleteLater()

    def open_vibe_import(self):
        from .vibe_import_dialog import VibeImportDialog
        VibeImportDialog(self.db, self).exec()
        self.refresh()

    def confirm_reset_progress(self):
        answer = QMessageBox.question(
            self,
            "모든 지도 진행 기록 초기화",
            "현재 로컬 프로필의 모든 지역 지점 완료 기록, 미완료 표시, 완료 체크 이력을 초기화할까요?\n"
            "이 작업은 되돌릴 수 없습니다. 레이어 설정(수집요소 포함), 기능 스위치, 내 루트는 유지됩니다.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.route_action(self.db.clear_all_progress)

    def restore_keys(self):
        try:
            self.db.update_filters(**DEFAULT_HOTKEYS)
            self.key_hint.setText("단축키 3종을 기본 설정으로 복원했습니다.")
        except OSError as error:
            self.key_hint.setText(meta.display_error_text(str(error)))
        self.refresh()

    def rename_route(self):
        from .modules.route_editing import rename_route
        current = self.gps.get_snapshot()
        value, ok = QInputDialog.getText(self, "경로 이름 변경", "경로 이름(1~30자)", text=current.route_name)
        if ok:
            self.route_action(rename_route, self.gps, value, gps_version=current.gps_version)

    def select_segment(self, index):
        from .modules.route_segments import select_segment
        self.route_action(select_segment, self.gps, self.segment_select.itemData(index), gps_version=self.last_gps)

    def activate_preset(self, key, *, replay_completed=None):
        # Quick daily action is explicitly labelled; a generic preset button
        # asks before replaying a completed route.
        if replay_completed is None:
            existing = self.gps.find_preset_progress(*key)
            replay_completed = False
            if existing is not None and existing.completed:
                if QMessageBox.question(
                    self, "완료한 경로", "이미 완료한 경로입니다. 처음부터 다시 안내할까요?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                ) != QMessageBox.StandardButton.Yes:
                    return
                replay_completed = True
        def activate():
            state = self.gps.load_preset_route(*key, replay_completed=replay_completed)
            if self.engine and state.guidance_active:
                self.engine.push_toast("길 안내 시작", f"{snapshot_route_label(state)} · 다음 {state.active_idx + 1}/{len(state.waypoints)} 장소", kind="gps_step", explicit_action=True)
        self.route_action(activate)

    def edit_profile(self, rename):
        title = "로컬 프로필 이름 변경" if rename else "새 로컬 프로필"
        value, ok = QInputDialog.getText(
            self, title, "프로필 이름(최대 32자)", text=next((item["name"] for item in self.db.list_profiles() if item["id"] == self.db.active_profile_id), "") if rename else ""
        )
        if ok:
            if rename:
                self.route_action(self.db.rename_profile, self.db.active_profile_id, value)
            else:
                self.route_action(self.db.create_profile, value)

    def delete_profile(self):
        if (
            QMessageBox.question(
                self,
                "로컬 프로필 삭제",
                f"정말 「{self.profile_select.currentText()}」의 진행 기록과 설정을 삭제할까요?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Cancel,
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.route_action(self.db.delete_profile, self.db.active_profile_id)

    def export_profile(self):
        path, _ = QFileDialog.getSaveFileName(self, "현재 프로필 내보내기", "StarAtlas 프로필.json", "JSON 프로필 (*.json)")
        if path:
            try:
                self.db.export_profile_bundle(path)
                self.profile_hint.setText("현재 로컬 프로필의 진행 기록과 설정을 내보냈습니다. 파일을 안전하게 보관하세요.")
            except (ValueError, OSError) as error:
                QMessageBox.warning(self, "내보내기 실패", meta.display_error_text(str(error)))

    def import_profile(self):
        path, _ = QFileDialog.getOpenFileName(self, "프로필 가져오기", "", "JSON 프로필 (*.json)")
        if not path:
            return
        dialog = QMessageBox(self)
        dialog.setWindowTitle("프로필 가져오기")
        dialog.setText(f"새 프로필로 가져올까요, 아니면 「{self.profile_select.currentText()}」의 진행 기록과 설정을 덮어쓸까요?\n\n현재 프로필을 덮어써도 저장한 필터 세트와 경로 대기열은 유지됩니다. 백업 파일에 포함된 필터 세트를 복원하려면 새 프로필로 가져오세요.")
        new = dialog.addButton("새 프로필로 가져오기", QMessageBox.ButtonRole.AcceptRole)
        overwrite = dialog.addButton("현재 프로필 덮어쓰기", QMessageBox.ButtonRole.DestructiveRole)
        dialog.addButton(QMessageBox.StandardButton.Cancel)
        dialog.setDefaultButton(new)
        dialog.exec()
        if dialog.clickedButton() in (new, overwrite):
            self.route_action(self.db.import_profile_bundle, path, dialog.clickedButton() == new)

    def sync_profiles(self):
        items = self.db.list_profiles()
        if items != self._profile_items:
            self._profile_items = items
            self.profile_select.clear()
            for item in items:
                self.profile_select.addItem(profile_display_label(item["id"], item["name"]), item["id"])
            self.delete_account.setEnabled(len(items) > 1)
            self.profile_hint.setText("지점 진행 기록과 설정은 프로필별로 저장됩니다. 내 경로는 이 PC의 프로필들이 공통으로 사용합니다.")
        self.profile_select.setCurrentIndex(self.profile_select.findData(self.db.active_profile_id))
        binding = self.db.capture_binding()
        if binding != self._capture_state:
            self._capture_state = binding
            manual = binding[0] == "manual"
            self.capture_mode.setCurrentIndex(int(manual))
            self.refresh_windows.setEnabled(manual)
            self.pick_fg_btn.setEnabled(True)
            self.window_select.setEnabled(manual)
            self.window_select.clear()
            self.window_select.addItem(binding[1] if manual else "게임 클라이언트 자동 선택")
            self.window_select.setToolTip(binding[1] if manual else "")
            self.capture_hint.setText(
                "창이 닫혔거나 제목이 같은 창을 구분할 수 없다면 목록을 새로 고침한 뒤 다시 선택하세요." if manual else "자동 모드는 이 PC의 로컬 게임 창만 인식합니다."
            )

    def select_mode(self, idx):
        self._stop_pick_foreground()
        if idx == 0:
            self._capture_state = None
            self.last_version = -1
            self.route_action(
                partial(
                    self.db.update_filters,
                    capture_mode="auto",
                    capture_target_hwnd=0,
                    capture_target_title="",
                    capture_target_class="",
                )
            )
        else:
            self.enumerate_windows()

    def enumerate_windows(self):
        self.window_select.setEnabled(True)
        self.refresh_windows.setEnabled(True)
        self.window_select.clear()
        self.window_select.addItem("대상 창을 선택하면 적용됩니다…")
        for w in DesktopGameWindowCapture.list_candidate_windows(include_minimized=True):
            tag = "최소화됨 · " if w.get("minimized") else ""
            caption = f"{w['title']}  ·  {tag}{w['width']}×{w['height']}  ·  #{w['hwnd']}"
            self.window_select.addItem(caption, w)
            self.window_select.setItemData(self.window_select.count() - 1, caption, Qt.ItemDataRole.ToolTipRole)
        self.capture_hint.setText(
            "게임 또는 원격 데스크톱 창을 선택하세요. 최소화된 전체 화면 창도 선택할 수 있으며, 해당 화면으로 돌아가면 적용됩니다."
            if self.window_select.count() > 1
            else "선택 가능한 창이 없습니다. 대상 창을 연 뒤 목록을 새로 고침하거나 「3초 뒤 현재 활성 창 지정」을 누르세요."
        )

    def _stop_pick_foreground(self):
        if self._pick_fg_timer.isActive():
            self._pick_fg_timer.stop()
        self._pick_fg_remaining = 0
        self.pick_fg_btn.setText("3초 뒤 현재 활성 창 지정")
        self._refresh_capture_tools_visibility()

    def start_pick_foreground(self):
        if self._pick_fg_timer.isActive():
            self._stop_pick_foreground()
            self.capture_hint.setText("활성 창 지정을 취소했습니다.")
            return
        self._pick_fg_remaining = 3
        self._refresh_capture_tools_visibility()
        self.pick_fg_btn.setText("대상 화면으로 돌아가세요 (3초)")
        self.capture_hint.setText("지금 게임 화면으로 돌아가세요. 3초 후 당시 활성 창을 지정합니다. 취소하려면 같은 버튼을 다시 누르세요.")
        self._pick_fg_timer.start()

    def _tick_pick_foreground(self):
        self._pick_fg_remaining -= 1
        if self._pick_fg_remaining > 0:
            self.pick_fg_btn.setText(f"대상 화면으로 돌아가세요 · {self._pick_fg_remaining}초")
            return
        self._stop_pick_foreground()
        item = DesktopGameWindowCapture.capture_foreground_candidate()
        if not item:
            self.capture_hint.setText("선택 가능한 활성 창을 감지하지 못했습니다(3초 안에 게임 또는 원격 데스크톱 창으로 돌아갔는지 확인하세요).")
            return
        self._apply_manual_capture(item, notify=True)

    def _apply_manual_capture(self, item, *, notify=False):
        previous = self.db.capture_binding()
        self._capture_state = None
        self.last_version = -1
        if not self.route_action(
            self.db.update_filters,
            capture_mode="manual",
            capture_target_hwnd=item["hwnd"],
            capture_target_title=item["title"],
            capture_target_class=item["class_name"],
        ):
            self.capture_hint.setText("창 지정을 저장하지 못했습니다. 기존 설정을 확인하고 다시 시도하세요.")
            return False
        expected = ("manual", item["title"], item["class_name"], item["hwnd"], previous[4])
        if self.db.capture_binding() != expected:
            self.capture_hint.setText("창 지정을 확인하지 못했습니다. 현재 연결 설정을 확인하세요.")
            return False
        if notify and self.engine is not None:
            self.engine.push_toast("대상 창 지정 완료", item["title"], kind="info")
        self.capture_hint.setText(f"지정된 창: {item['title']}")
        return True

    def bind_window(self, idx):
        self._stop_pick_foreground()
        item = self.window_select.itemData(idx)
        if item:
            self._apply_manual_capture(item)

    def _has_unseen_release_notes(self):
        key = meta.release_notes_key()
        return key is not None and self.db.should_show_release_notes(key)

    def _should_schedule_startup_notes(self, override):
        if not self._has_unseen_release_notes():
            return False
        if override is not None:
            return bool(override)
        if os.getenv("AP_DISABLE_RELEASE_NOTES") == "1":
            return False
        app = QApplication.instance()
        platform_name = app.platformName().lower() if app is not None else ""
        if platform_name == "offscreen" or os.getenv("QT_QPA_PLATFORM") == "offscreen":
            return False
        return True

    def _open_release_dialog(self, *, window_title, heading, subtitle, body,
                             mode="history", on_download=None, on_dismiss=None):
        if self.release_dialog is not None:
            self.release_dialog.close()
            self.release_dialog = None
        dialog = ReleaseNotesDialog(
            self,
            window_title=window_title,
            heading=heading,
            subtitle=subtitle,
            body=body,
            mode=mode,
            on_download=on_download,
            on_dismiss=on_dismiss,
        )
        dialog.finished.connect(lambda _code, dlg=dialog: self._clear_release_dialog(dlg))
        self.release_dialog = dialog
        dialog.show()
        dialog.raise_()
        dialog.activateWindow()
        return dialog

    def _clear_release_dialog(self, dialog):
        if self.release_dialog is dialog:
            self.release_dialog = None

    def _mark_current_notes_seen(self):
        self._unread_release_notes=False
        self.sidebar_ver_btn.setText(f"{meta.DISPLAY_VERSION} · 업데이트 기록")
        if self._compact_home is not None:
            self._compact_home.sync_update_preferences()
        try:
            key = meta.release_notes_key()
            if key:
                self.db.mark_release_notes_seen(key)
        except (ValueError, OSError):
            pass

    def _show_startup_release_notes(self):
        if self.release_dialog is not None or not self.isVisible():
            return None
        if not self._has_unseen_release_notes():
            return None
        self._unread_release_notes=True
        self.sidebar_ver_btn.setText(f"{meta.DISPLAY_VERSION} · 새 변경 내역")
        if self._compact_home is not None:
            self._compact_home.sync_update_preferences()

    def show_release_notes(self):
        self.startup_notes_timer.stop()
        history = meta.format_ko_release_history()
        body = ("비공식 팬 프로젝트 안내\n"+meta.FAN_PROJECT_NOTICE_KO+"\n\n"
                +"원작: "+meta.AUTHOR_NAME+"\n"+meta.FAN_PROJECT_REFERENCES_KO+"\n\n"
                +f"한국어판 {meta.DISPLAY_VERSION} 변경 내역\n"+(meta.format_ko_release_notes() or "확인된 한국어판 버전별 변경 내역이 없습니다.")+"\n\n"
                +("한국어판 확인된 다른 버전의 변경 기록 (비공개 시험판 포함)\n"+history+"\n\n" if history else "")
                +"원본 프로젝트 업데이트 기록 (한국어판 변경 이력과 구분)\n"
                +(meta.format_release_notes_ko() or f"{meta.APP_VERSION} 업데이트 설명 없음."))
        on_dismiss = self._mark_current_notes_seen if self._has_unseen_release_notes() else None
        return self._open_release_dialog(
            window_title=f"{meta.APP_DISPLAY_NAME} 업데이트 기록",
            heading=f"업데이트 기록（현재 버전 {meta.DISPLAY_VERSION}）",
            subtitle="한국어판 버전별 안내와 원본 프로젝트 기록을 구분해 표시합니다.",
            body=body,
            mode="history",
            on_dismiss=on_dismiss,
        )

    def _update_strip_geometry(self):
        if self.layout() is not None:
            self.layout().invalidate()
        if getattr(self, "_compact_active", False):
            self._update_compact_minimum()
        self._sync_update_tray()

    def enable_portable_update(self, *, channel_enabled=False):
        from . import portable_update_controller
        from .update_strip import PortableUpdateAdapter
        adapter = PortableUpdateAdapter(self, portable_update_controller, channel_enabled=channel_enabled)
        if not channel_enabled:
            from . import build_lineage
            info=build_lineage.status(portable_update_controller.installed_root())
            self.update_feedback.setText(info["message_ko"])
            self.update_feedback.setWordWrap(True)
            self.preview_update.setVisible(False)
            adapter._publish("blocked",reason="manual_lineage" if info["build_kind"] in ("dev","fork") else "unknown_lineage")
        self.bind_update_controller(adapter)
        if channel_enabled:
            self._refresh_preview_update(portable_update_controller.installed_root())
            self.portable_update_check.start()
            if self.db.auto_check_update:adapter.request_check()
        return adapter

    def _manual_public_root(self):
        import sys
        if getattr(sys,"frozen",False):return None
        import manual_update_public
        return manual_update_public.installed_root(meta.resource_root())

    def enable_manual_public_update(self):
        import manual_update_public as public
        from .manual_public_update_ui import PublicPortableAdapter
        root=self._manual_public_root()
        if root is None:return None
        adapter=PublicPortableAdapter(self,public.Backend(root))
        self.bind_update_controller(adapter)
        self._refresh_preview_update(root)
        if self._compact_home is not None:self._compact_home.sync_update_preferences()
        if adapter.channel_enabled:
            self.portable_update_check.start()
            if self.db.auto_check_update:adapter.request_check()
        return adapter

    def _refresh_preview_update(self,root):
        manual=self._manual_public_root()
        if manual is not None:
            import manual_update_public as public
            self.preview_update.setVisible(True)
            try:
                chosen=public.selection(manual)
                with QSignalBlocker(self.preview_update):
                    self.preview_update.setChecked(chosen.track=="unstable")
                self.preview_update.setEnabled(True)
                info="받을 업데이트: "+("테스트판 (Unstable)" if chosen.track=="unstable" else "안정판 (Stable)")
                info+="\n현재 설치와 기록을 유지하며 더 새로운 호환 버전만 받습니다."
                if not public.configured():info+="\n공개 업데이트 서명 및 배포 채널 승인 대기 중입니다."
                self.update_lineage_hint.setText(info)
            except (OSError,ValueError,TypeError,KeyError):
                self.preview_update.setEnabled(False)
                self.update_lineage_hint.setText("업데이트 채널 선택을 확인할 수 없습니다. 현재 설치와 기록을 유지합니다.")
            return
        from . import preview_channel
        allowed=preview_channel.available(root)
        self.preview_update.setVisible(allowed)
        with QSignalBlocker(self.preview_update):
            self.preview_update.setChecked(allowed and preview_channel.enabled(root))
        if allowed:
            try:self.update_lineage_hint.setText(preview_channel.status_text(root))
            except (OSError,ValueError):
                self.update_lineage_hint.setText("업데이트 채널 설정을 확인할 수 없습니다. 기존 설치와 기록을 유지합니다.")
                self.preview_update.setEnabled(False)
            else:self.preview_update.setEnabled(True)
        self.update_lineage_hint.setToolTip(self.update_lineage_hint.text())

    def _set_preview_update(self,on):
        manual=self._manual_public_root()
        if manual is not None:
            import manual_update_public as public
            try:
                selected=public.selection(manual)
                if on and selected.track!="unstable":
                    answer=QMessageBox.question(self,"테스트 업데이트 받기",
                        "새 기능을 먼저 받지만 오류가 있을 수 있습니다. 같은 설치 폴더와 기록을 사용합니다. 테스트판을 받겠어요?",
                        QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
                    if answer!=QMessageBox.StandardButton.Yes:
                        self._refresh_preview_update(manual);return
                updated=public.set_track(manual,bool(on))
                controller=self.update_strip.controller
                if controller is not None and updated!=selected:controller.channel_changed()
            except (OSError,ValueError,TypeError,KeyError):
                self.preview_update.setToolTip("업데이트 채널 설정을 저장하지 못했습니다.")
            self._refresh_preview_update(manual)
            return
        from . import preview_channel,portable_update_controller
        root=portable_update_controller.installed_root()
        controller=self.update_strip.controller
        phase=controller.snapshot().phase if controller is not None else "idle"
        if root is None or phase in ("restarting","unknown"):
            with QSignalBlocker(self.preview_update):self.preview_update.setChecked(bool(root and preview_channel.enabled(root)))
            return
        try:
            selected=preview_channel.read(root)
            if on and not selected.warned:
                answer=QMessageBox.question(self,"테스트 업데이트 받기",
                    "새 기능을 먼저 받아볼 수 있지만 오류가 있을 수 있어요. 기존 설치, 설정과 진행 기록은 그대로 사용합니다. 테스트 업데이트를 받겠어요?",
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
                if answer!=QMessageBox.StandardButton.Yes:
                    self._refresh_preview_update(root);return
            updated=preview_channel.set_enabled(root,on)
        except (OSError,ValueError):
            self._refresh_preview_update(root)
            self.preview_update.setToolTip("업데이트 채널 설정을 저장하지 못했습니다.")
            return
        self._refresh_preview_update(root)
        if controller is not None and updated!=selected:controller.channel_changed()

    def can_auto_install_update(self):
        if self._manual_public_root() is not None:return False
        if getattr(self,"_capture_restart_armed",False):return False
        if not (self.update_preferences.automatic and self.db.auto_check_update):return False
        # Active runs already persist every cursor/route change atomically.
        # Verify that ordinary storage instead of forcing users to end a run.
        if not self.gps.restart_ready():return False
        if QApplication.activeModalWidget() is not None:return False
        for name in ("_route_builder","_route_catalog_dialog","_farm_timer_dialog",
                     "_native_route_editor","_alert_drag_editor","release_dialog"):
            widget=getattr(self,name,None)
            if widget is not None and (not hasattr(widget,"isVisible") or widget.isVisible()):return False
        return True

    def set_update_preference(self,key,value):
        from dataclasses import replace
        from .update_hud import save_preferences,UPDATE_SHORTCUTS
        if key=="shortcut":
            if value not in UPDATE_SHORTCUTS:return
        elif key in ("automatic","notify"):value=bool(value)
        else:return
        pref=replace(self.update_preferences,**{key:value})
        if key=="automatic" and value and not self.update_preferences.automatic:pref=replace(pref,last_automatic_offer="")
        if save_preferences(self.update_preferences_path,pref):self.update_preferences=pref
        if self._compact_home is not None:self._compact_home.sync_update_preferences()
        shortcut=getattr(self,"update_shortcut",None)
        if shortcut is not None:
            with QSignalBlocker(shortcut):shortcut.setCurrentText(self.update_preferences.shortcut)
        if key=="automatic" and self.update_preferences.automatic:self._maybe_auto_update()

    def remember_update_attempt(self,offer_id):
        from dataclasses import replace
        from .update_hud import save_preferences
        if not isinstance(offer_id,str) or not 0<len(offer_id)<=128:return False
        pref=replace(self.update_preferences,last_automatic_offer=offer_id)
        if not save_preferences(self.update_preferences_path,pref):return False
        self.update_preferences=pref
        return True

    def _maybe_auto_update(self):
        controller=self.update_strip.controller
        if controller is not None and self.update_preferences.automatic:
            request=getattr(controller,"request_auto_update",None)
            if request is not None:request()

    def _periodic_portable_update(self):
        controller=self.update_strip.controller
        if controller is None or not self.db.auto_check_update:return
        if controller.snapshot().phase in ("idle","current","check_failed","blocked"):
            controller.request_check()
        elif controller.snapshot().phase in ("available","retryable"):
            self._maybe_auto_update()

    def bind_update_controller(self, controller):
        """Called only by the local verified updater composition root."""
        self.startup_check.stop()
        self.update_strip.bind(controller)
        controller.changed.connect(self._maybe_auto_update,Qt.ConnectionType.QueuedConnection)
        self._sync_update_tray()

    def _sync_update_tray(self):
        action = getattr(self, "tray_update_action", None)
        if action is not None:
            visible = not self.update_strip.isHidden()
            action.setText("업데이트 내용 및 상태")
            action.setVisible(visible)
            self.tray_update_sep.setVisible(visible)

    def open_update(self):
        self.update_strip.open_details()

    def check_update(self, *, automatic=False):
        if not automatic:
            self.startup_check.stop()
        controller = self.update_strip.controller
        if not automatic and getattr(controller, "manual_checks_when_disabled", False):
            self.update_strip.check()
            return
        if not self.db.auto_check_update:
            if not automatic:
                self.update_feedback.setText("업데이트 확인 꺼짐")
            return
        if self.update_strip.controller is not None:
            if not automatic:
                self.update_strip.check()
            return
        if update_checker.configured_endpoint() is None:
            if not automatic:
                self.update_feedback.setText("확인된 배포 채널 없음")
            return
        if self.download_url:
            if not automatic:
                self.open_update()
            return
        if not automatic:
            self.update_manual = True
            self.update_feedback.setText("업데이트 확인 중…")
        if not self.update_busy:
            self.update_busy = True
            update_checker.start_check(self.db, self.update_results.put, automatic=automatic)

    def show_update_result(self):
        try:
            result = self.update_results.get_nowait()
        except Empty:
            return
        self.update_busy = False
        if self.update_strip.controller is not None:
            self.update_manual = False
            return
        if result.status == "available" and self.db.auto_check_update and update_checker.trusted_release_link(result.download_url) and update_checker.configured_endpoint() is not None:
            self.download_url = result.download_url
            self.available_version = result.version
            self.available_changelog = result.changelog
            self.update_strip.set_legacy_offer(result.version, result.changelog)
            self.update_btn.setText("새 업데이트")
            self.update_btn.setToolTip("업데이트 내용 보기")
            self.update_feedback.clear()
        elif self.update_manual:
            message = {"current": f"최신 버전 사용 중: {meta.DISPLAY_VERSION}", "disabled": "업데이트 확인 꺼짐"}
            self.update_feedback.setText(message.get(result.status, "확인하지 못했습니다. 잠시 후 다시 시도하세요."))
        self.update_manual = False

    def _ensure_native_map(self):
        from .native_map_dialog import NativeMapDialog
        if self._native_map_dialog is None:
            self._native_map_dialog = NativeMapDialog(None, self.db, self.gps, self.engine)
            configure_workspace(self._native_map_dialog)
        self._native_map_dialog.engine = self.engine
        self._native_map_dialog.set_float_overlay_provider(self.floating_overlay_hwnd)
        self._native_map_dialog.set_float_capture_policy(bool(
            self.capture_preference and self.capture_preference.allow_capture))
        return self._native_map_dialog

    def open_native_map(self):
        dialog=self._ensure_native_map()
        if dialog._floating:dialog.leave_floating()
        present_workspace(dialog)

    def _handle_floating_hotkey(self, eligible):
        if eligible():self.toggle_floating_map()

    def toggle_floating_map(self):
        self._resume_float_after_update=False
        dialog=self._ensure_native_map()
        if dialog.floating_requested and dialog._float_suppressed:
            snap=self.engine.get_snapshot() if self.engine else None
            dialog.recover_floating(snap)
        elif dialog.floating_requested:
            dialog.hide_floating()
        else:
            dialog.show_floating(user_requested=True)
            if dialog.isVisible() and self.tray is not None:self.hide()
        logging.getLogger(__name__).info("Floating map toggle handled: visible=%s",dialog.isVisible())

    def open_nearby_map(self):
        self.open_native_map()
        snap = self.engine.get_snapshot() if self.engine else None
        self._native_map_dialog.show_nearby(snap, self.gps.get_snapshot())

    def open_native_route_editor(self):
        from .native_route_editor import NativeRouteEditorDialog
        if self._native_route_editor is None:
            self._native_route_editor = NativeRouteEditorDialog(None, self.db, self.gps, self.engine)
            configure_workspace(self._native_route_editor)
        self._native_route_editor.engine = self.engine
        present_workspace(self._native_route_editor)

    def bind_engine(self, engine):
        """Late startup attachment: refresh engine-dependent controls once."""
        self.engine = engine
        if getattr(self, "_manual_route_queue_dialog", None) is not None:
            engine.on_manual_queue_completed = self.manual_queue_completed.emit
        if self._native_map_dialog is not None:
            self._native_map_dialog.engine = engine
        if self._native_route_editor is not None:
            self._native_route_editor.engine = engine
        available = getattr(engine, "camera_diagnostic", None) is not None
        for button in getattr(self, "_camera_diag_buttons", ()):
            button.setEnabled(available)

    def start_camera_diagnostic(self):
        auto = getattr(self.engine, "camera_auto_diagnostic", None)
        diag = getattr(self.engine, "camera_diagnostic", None)
        if diag is None:
            return
        if diag.sample_summary()[1]:
            QMessageBox.warning(self, "시점 진단",
                                "이전에 수집한 샘플이 있어요. 먼저 시점 진단을 저장해 주세요.")
            return
        QMessageBox.information(self, "카메라 방향 진단",
            "별 나침반을 켜고 게임으로 돌아가세요. 기존 미니맵 인식 샘플만 20초 동안 최대 10장 수집합니다. "
            "카메라를 고정한 채 캐릭터만 방향을 바꿔보세요. 이후 저장을 누르고 선택한 위치에 로컬 ZIP으로 저장하세요.")
        try:
            if auto is None:
                diag.start()
            else:
                auto.start_manual()
        except RuntimeError as error:
            QMessageBox.warning(self, "시점 진단", str(error))

    def save_camera_diagnostic(self):
        auto = getattr(self.engine, "camera_auto_diagnostic", None)
        diag = getattr(self.engine, "camera_diagnostic", None)
        if diag is None:
            return
        count = diag.sample_summary()[1]
        if not count:
            QMessageBox.information(self, "시점 진단", "아직 저장할 샘플이 없어요.")
            return
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)
        restricted = os.environ.get("AP_DIAGNOSTIC_DRIVE","")
        if len(restricted)==2 and restricted[0].isascii() and restricted[0].isalpha() and restricted[1]==":" and os.path.splitdrive(folder)[0].upper()!=restricted.upper():
            folder=restricted+"/"
        suggested = suggested_camera_zip_path(folder)
        path, _ = QFileDialog.getSaveFileName(self, "시점 진단 저장", suggested, "ZIP (*.zip)",
                                              options=QFileDialog.Option.DontConfirmOverwrite)
        if not path:
            return
        try:
            # Validate the selected path before stopping collection. Exclusive
            # creation is still enforced again inside export().
            if diagnostic_zip_path(path).exists():
                raise FileExistsError()
            # A modal dialog can service the auto diagnostic while open. Claim
            # actual remaining samples atomically only after explicit selection.
            count = diag.stop() if auto is None else auto.claim_manual_save()
            if not count:
                message = (auto.status() if auto is not None and auto.state == "saved"
                           else "현재 저장할 샘플이 없어요.")
                QMessageBox.information(self, "시점 진단", message)
                return
            count = diag.export(path)
        except FileExistsError:
            QMessageBox.warning(self, "시점 진단 저장",
                "같은 이름의 파일이 있어 기존 파일을 덮어쓰지 않았어요.\n"
                "수집한 샘플은 그대로 남아 있으니 새 파일 이름으로 다시 저장하세요.")
            return
        except (OSError, ValueError, RuntimeError) as error:
            QMessageBox.warning(self, "시점 진단", str(error))
            return
        QMessageBox.information(self, "시점 진단",
                                f"{count}개 샘플을 로컬에 저장했어요.\n{path}")

    def cancel_camera_auto_diagnostic(self):
        auto = getattr(self.engine, "camera_auto_diagnostic", None)
        if auto is not None:
            auto.cancel()
            self._service_camera_auto_diagnostic()

    def _service_camera_auto_diagnostic(self):
        trace = getattr(self.engine, "camera_scalar_trace", None)
        if trace is not None:
            trace.service()
        anomaly=getattr(self.engine,"camera_anomaly_trace",None)
        if anomaly is not None:
            anomaly.service()
        auto = getattr(self.engine, "camera_auto_diagnostic", None)
        if auto is None or not hasattr(self, "camera_auto_status"):
            return
        # Existing UI refresh only. Automatic ZIP encoding is one-shot and
        # occurs here, never in the vision/capture worker. Do not show a popup.
        auto.service()
        text = auto.status()
        if self.camera_auto_status.text() != text:
            self.camera_auto_status.setText(text)
        if self.camera_auto_status.isHidden():
            self.camera_auto_status.show()
        self.camera_auto_cancel.setVisible(auto.needs_frame)

    def export_support_logs(self):
        """Direct friend/test support action; never include images."""
        self.export_logs(include_crops=False)

    def _support_export_state(self,busy,text):
        self._support_export_busy=busy
        self.export_btn.setEnabled(not busy)
        self.export_btn.setText(text)
        self.export_crops_btn.setEnabled(not busy)
        home=getattr(self,"_compact_home",None)
        if home is not None:
            home.support.setEnabled(not busy)
            home.support.setText("지원 로그 저장 중…" if busy else "지원 로그")

    def export_logs(self, *, include_crops=False):
        if self._support_export_busy:return
        if include_crops:
            session=diagnostics.current()
            if session is None or not session.attach_crops:
                QMessageBox.information(self,"인식 이미지 저장","먼저 인식 이미지 수집 허용을 켜고 다시 시도해 주세요.")
                return
            if QMessageBox.question(self,"인식 이미지 포함","최근 미니맵·지도 이미지가 ZIP에 포함될 수 있습니다. 자동 전송은 하지 않습니다. 저장할까요?",QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)!=QMessageBox.StandardButton.Yes:return
        self._support_export_state(True,"진단 로그 저장 중…")
        try:
            diagnostics.start_support_export(self.support_export_finished.emit,include_crops=include_crops)
        except (OSError,RuntimeError) as error:
            self._finish_support_export(None,error)

    def _finish_support_export(self,path,error):
        if error is not None:
            self._support_export_state(False,"진단 로그 다시 저장")
            if self.tray is not None and not self.isVisible():
                self.tray.showMessage(meta.APP_DISPLAY_NAME,"진단 로그 저장 실패 · 로그 폴더를 확인해 주세요.")
            else:QMessageBox.warning(self,"진단 로그 내보내기 실패",meta.display_error_text(str(error)))
            return
        self._support_export_state(False,"진단 파일 내보내기 완료 ✓")
        if self.tray is not None and not self.isVisible():
            self.tray.showMessage(meta.APP_DISPLAY_NAME,f"내보내기 완료: {path.name}")
        try:diagnostics.reveal_zip(path)
        except OSError:QMessageBox.information(self,"진단 파일 저장 완료",str(path))

    def record_missed_rare(self):
        from .rare_live_diag import request_missed
        request_missed()
        self._refresh_missed_rare()

    def _refresh_missed_rare(self):
        if not hasattr(self,"missed_rare_btn"):return
        from .rare_live_diag import missed_status
        status,count=missed_status()
        enabled=status not in ("disabled","saving")
        if self.missed_rare_btn.isEnabled()!=enabled:self.missed_rare_btn.setEnabled(enabled)
        message={
            "disabled":"특수 키보 진단 기록을 먼저 허용하세요.",
            "saving":"미검출 기록 저장 중…",
            "saved":"미검출 기록 저장 완료 · 키보 기록 폴더에서 확인하세요.",
            "failed":"저장 실패 · 잠시 후 다시 시도하거나 진단 로그를 확인하세요.",
            "unavailable":"저장할 정상 미니맵이 없습니다. 위치 인식 및 화면을 확인하세요.",
            "idle":f"최근 미니맵 {count}장 준비됨" if count else "정상 미니맵 인식 대기 중",
        }[status]
        if self.missed_rare_status.text()!=message:self.missed_rare_status.setText(message)

    def open_rare_events(self):
        from .rare_live_diag import evidence_folder
        try:
            os.startfile(str(evidence_folder()))
        except OSError as error:
            QMessageBox.warning(self, "키보 기록 폴더 열기 실패", meta.display_error_text(str(error)))

    def clear_rare_events(self):
        from .rare_live_diag import clear_events
        answer = QMessageBox.question(self, "키보 기록 지우기", "저장한 특수 키보 진단 기록을 모두 지울까요?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No)
        if answer != QMessageBox.StandardButton.Yes:return
        try:
            clear_events()
        except OSError as error:
            QMessageBox.warning(self, "키보 기록 지우기 실패", meta.display_error_text(str(error)))

    def open_logs(self):
        try:
            diagnostics.open_log_directory()
        except OSError as error:
            QMessageBox.warning(self, "로그 폴더를 열지 못했습니다.", meta.display_error_text(str(error)))

    def _copy_qq_group(self):
        cb = QApplication.clipboard()
        if cb is not None:
            cb.setText(meta.QQ_GROUP_NUMBER)
        if getattr(self, "_copy_qq_btn", None) is not None:
            self._copy_qq_btn.setText("QQ 그룹 번호 복사 완료 ✓")
            QTimer.singleShot(1800, lambda: self._copy_qq_btn.setText(f"QQ 그룹 번호 복사 {meta.QQ_GROUP_NUMBER}"))

    def refresh(self):
        self._sync_overlay_display_label()
        self._service_camera_auto_diagnostic()
        self._refresh_missed_rare()
        self.db.poll_daily_reset()
        version = self.db.state_version
        if version != self.last_version:
            with self.db.profile_access():
                filters = self.db.get_filter_state()
                account_changed = self._displayed_revision != self.db.profile_revision
                self._displayed_revision = self.db.profile_revision
            percent = round(filters["minimap_lane_opacity"] * 100)
            with QSignalBlocker(self.lane_opacity_slider):
                self.lane_opacity_slider.setValue(percent)
            self.lane_opacity_value.setText(f"{percent}%")
            self.sync_profiles()
            self.record_hotkeys.setText(f"게임에서 표시된 수집 지점 완료: {filters['hotkey_mark_nearest']}   ·   최근 체크 취소: {filters['hotkey_undo_mark']}")
            for key, control in self.key_buttons.items():
                if not control.isChecked():
                    control.setText(filters[key])
            session = diagnostics.current()
            if session:
                filters["debug_verbose_log"] = session.verbose
            for key, toggle in self.switches.items():
                if key == "debug_rare_events":
                    from .rare_live_diag import enabled
                    toggle.setChecked(enabled())
                else:
                    toggle.setChecked(filters.get(key, False))
            self.refresh_display_preset(filters)
            self.refresh_toast_display()
            if hasattr(self, "sweep_radius"):
                self.sweep_radius.setCurrentIndex(
                    self.sweep_radius.findData(filters.get("sweep_footprint_radius_m", 50.0))
                )
            if hasattr(self, "follow_buttons"):
                btn = self.follow_buttons[filters.get("gps_follow_mode", "strict")]
                btn.setChecked(True)
                self.follow_detail.setText(btn.toolTip())
                for key, (slider, label_value, suffix) in self.compass_sliders.items():
                    if slider.isSliderDown() and not account_changed:
                        continue
                    n = round(filters.get(key, 1.0) * 100) if suffix == "%" else filters.get(key, 0)
                    with QSignalBlocker(slider):
                        if account_changed:
                            slider.setSliderDown(False)
                        slider.setValue(n)
                    label_value.setText(f"{n}{suffix}")
            self.update_strip.set_allowed(self.db.auto_check_update)
            if not self.db.auto_check_update:
                self.startup_check.stop()
                update_checker.clear_cached_update(self.db)
                self.update_results = SimpleQueue()
                self.update_busy = self.update_manual = False
                self.download_url = ""
                self.available_version = ""
                self.available_changelog = ""
                if self.release_dialog is not None and self.release_dialog.mode == "update_available":
                    self.release_dialog.close()
                self.update_btn.setText("업데이트 확인")
                self.update_btn.setToolTip("")
                self.update_btn.setObjectName("update")
                self.update_btn.style().polish(self.update_btn)
                self.update_feedback.clear()
            for key, toggle in self.groups.items():
                toggle.setChecked(key in filters["active_groups"])
            panel=getattr(self,"_collectible_quick",None)
            if panel is not None:panel.sync(filters)
            species = filters["selected_kibo_species"]
            self.kibo_status.setText(f"선택: {len(species)}종" if species else "선택 안 함")
            self.kibo_status.setToolTip(" / ".join(self.db.kibo_display_label(raw) for raw in species) if species else "키보 선택 버튼으로 보고 싶은 종류를 고르세요.")
            self.kibo_status.setVisible(True)
            self.kibo_reset.setVisible(bool(species))
            collect_items = filters.get("selected_collect_items", [])
            collect_mode = filters.get("collect_display_mode", "points")
            self.collect_status.setText(f"선택: {len(collect_items)}종" if collect_items else "선택 안 함")
            self.collect_status.setToolTip(" / ".join(map_display_label("collect",raw) for raw in collect_items) if collect_items else "채집물 선택 버튼으로 보고 싶은 종류를 고르세요.")
            self.collect_status.setVisible(True)
            self.collect_mode_btn.setText("밀집 구역" if collect_mode == "zones" else "개별")
            self.collect_mode_btn.setToolTip(
                "현재: 밀집 구역(누르면 개별 지점으로 전환)" if collect_mode == "zones" else "현재: 개별 지점(누르면 밀집 구역으로 전환)"
            )
            self.collect_reset.setVisible(bool(collect_items))
            self.refresh_counts()
            self.last_version = version

        self.show_update_result()
        gps = self.gps.get_snapshot()
        if self._auto_was_active and not gps.active:self._maybe_auto_update()
        self._auto_was_active=bool(gps.active)
        self._refresh_guidance_cards(gps)

        self._refresh_daily_status(gps)
        snap = self.engine.get_snapshot() if self.engine else None
        if self.capture_preference is not None:
            backend=self.capture_backend_info().get("mode")
            name={"dxgi_dupl_borderless":"DXGI · 화면 영역 인식","dxgi_recovering":"DXGI 복구 중","wgc_window":"WGC · 게임 창 인식","wgc_vram_borderless":"WGC · 게임 창 인식","window_printwindow":"창 캡처 (PrintWindow)","idle":"대상 창 대기"}.get(backend,"확인 중")
            text="실제 캡처: "+name
            if self.capture_backend_hint.text()!=text:self.capture_backend_hint.setText(text)
        if self.toast_preview.isVisible() and self._toast_preview_size(snap)!=self._toast_preview_viewport:
            self._preview_toast_layout(snap=snap)
        if self._alert_drag_editor is not None:
            self._alert_drag_editor.tick(snap)
        if self._map_quick_tools is not None:
            self._map_quick_tools.refresh(snap)
        scene_tools=getattr(self,"_map_scene_tools",None)
        if scene_tools is not None:
            if self._map_quick_tools.launcher_mode=="hidden":scene_tools.hide()
            else:scene_tools.refresh(snap)
        navigation=getattr(self,"_navigation_hud",None)
        if navigation is not None:navigation.refresh(snap,gps)
        # Keep the setup/recovery UI when no game is connected. Once the game
        # is bound, the tray and in-game launcher are the normal entry points.
        if self._floating_menu_start_pending and getattr(snap,"window_found",False):
            # Never hide the recovery UI just because capture policy succeeded.
            # An actual usable in-game launcher must already be visible.
            quick=self._map_quick_tools
            if quick is not None and quick.button is not None and quick.button.isVisible():
                self._floating_menu_start_pending=False
                if self.tray is not None and self.tray.isVisible() and not (self.release_dialog and self.release_dialog.isVisible()):
                    self.hide()
        if self._resume_float_after_update and getattr(snap,"window_found",False):
            self._resume_float_after_update=False
            if self._native_map_dialog is None or (not self._native_map_dialog.isVisible() and not self._native_map_dialog.floating_requested):
                self._ensure_native_map().show_floating()
        self._refresh_home_region(snap)
        self._refresh_tracking_status(snap, gps, self.gpu_info())
        if self._compact_active:
            self._compact_home.sync(gps)
        dialog = self._native_map_dialog
        if dialog is not None and (dialog.isVisible() or dialog.floating_requested):
            dialog.refresh_existing(snap, gps)
        from .ls_diagnostic import trace,qt_fields
        if trace.enabled:
            import win32gui
            trace.sample("qt",lambda now:qt_fields(self,snap,win32gui))
        editor = self._native_route_editor
        if editor is not None and editor.isVisible():
            editor.refresh_existing(snap, gps)

    def _refresh_guidance_cards(self,gps):
        if gps.gps_version != self.last_gps:
            self.route_select.clear()
            from .route_labels_ko import guidance_history_label
            routes=[(gps.route_id, snapshot_route_label(gps), gps.area_id, gps.active_idx, len(gps.waypoints))]
            routes.extend((r.route_id,runtime_route_label(r.route_id,r.name,r.preset_origin,r.area_id),
                           r.area_id,r.active_idx,len(r.waypoints)) for r in gps.saved_routes)
            labels=[guidance_history_label(name,area,idx,count) for _,name,area,idx,count in routes]
            from collections import Counter
            totals=Counter(labels);seen={}
            for (route_id,name,area,idx,count),full_label in zip(routes,labels):
                # Duplicate labels still retain exact independent route IDs.
                seen[full_label]=seen.get(full_label,0)+1
                label_text=full_label+(f" · 기록 {seen[full_label]}" if totals[full_label]>1 else "")
                self.route_select.addItem(label_text,route_id)
                self.route_select.setItemData(self.route_select.count()-1,label_text,Qt.ItemDataRole.ToolTipRole)
            self.route_select.setToolTip(self.route_select.itemData(0,Qt.ItemDataRole.ToolTipRole) or "")
            has_wp=bool(gps.waypoints)
            recent=gps.saved_routes[-1] if not has_wp and gps.saved_routes else None
            choice=gps.as_saved() if gps.completed else recent
            self._resume_saved_route_id=choice.route_id if choice is not None else None
            self._resume_saved_route_version=gps.gps_version if choice is not None else None
            self._replay_saved_completed=bool(choice is not None and choice.completed)
            # Keep the primary route actions in a stable position. Current
            # guidance and expanded presets follow them.
            # Browsing shared routes is a secondary action even when no route is active.
            if recent is not None:
                self.route_select.setCurrentIndex(self.route_select.findData(recent.route_id))
                self.route_select.setToolTip(self.route_select.currentText())
            self.route_action_panel.setVisible(has_wp or recent is not None)
            self.stop_route_btn.setVisible(has_wp)
            self.stop_route_btn.setText("닫기" if gps.completed else "안내 종료")
            guidance_button_style(self.stop_route_btn,"segment" if gps.completed else "stopGuidance","" if gps.completed else "stop","#FFF0F1")
            self.resume_saved_btn.setVisible(choice is not None)
            self.resume_saved_btn.setText("다시 안내" if self._replay_saved_completed else "이어서 안내")
            self.skip.setVisible(gps.active)
            self.pause_route_btn.setVisible(gps.active)
            repeat_available=bool(getattr(gps,"repeat_available",False) and gps.active)
            repeat_on=bool(getattr(gps,"repeat_enabled",False))
            self.repeat_route_btn.setVisible(repeat_available)
            if hasattr(self,"repeat_row"):self.repeat_row.setVisible(repeat_available)
            self.repeat_route_btn.setChecked(repeat_on)
            self.repeat_route_btn.setText(f"반복 켜짐 · {gps.lap}바퀴째" if repeat_on else "반복 꺼짐")
            self.repeat_route_btn.setAccessibleName("반복 안내 "+("켜짐" if repeat_on else "꺼짐"))
            guidance_button_style(self.repeat_route_btn,"repeatOn" if repeat_on else "repeatOff","repeat","#B4F7DF" if repeat_on else "#D2E0E6")
            if choice is not None:
                self.resume_saved_btn.setToolTip("완료 기록은 유지하고 새 안내를 시작합니다." if choice.completed else "이전 진행 지점부터 안내합니다.")

            self.route_select.setEnabled(bool(gps.waypoints or gps.saved_routes))
            self.guidance_export_btn.setEnabled(bool(gps.waypoints or gps.saved_routes))
            self.restart.setEnabled(has_wp)
            paused = bool(getattr(gps, "paused", False))
            self.skip.setEnabled(getattr(gps, "guidance_active", gps.active) and not gps.at_manual_warp)
            self.pause_route_btn.setEnabled(gps.active)
            self.pause_route_btn.setText("계속 안내" if paused else "일시정지")
            self.replay.setEnabled(has_wp)
            count = len(gps.waypoints)
            if hasattr(self,"guidance_progress"):
                self.guidance_progress.setVisible(has_wp)
                self.guidance_progress.setRange(0,max(1,count))
                self.guidance_progress.setValue(min(gps.active_idx,count))
            if hasattr(self, "rename_btn"):
                self.rename_btn.setEnabled(count > 0)
            status = f"안내 완료 {count}/{count}" if gps.completed else f"안내 진행 {gps.active_idx}/{count}곳 · 다음 {gps.active_idx + 1}번 지점"
            if paused:
                status += " · 안내 일시정지"
            if hasattr(self, "reverse_btn"):
                self.reverse_btn.setEnabled(count >= 2)
                if gps.route_reversed:
                    status += " · 역방향"
            text = f"{snapshot_route_label(gps)}  ·  {status}" if count else "안내 중인 경로 없음"
            if recent is not None:
                text="최근 경로 · "+guidance_history_label(runtime_route_label(recent.route_id,recent.name,recent.preset_origin,recent.area_id),recent.area_id,recent.active_idx,len(recent.waypoints))
            if hasattr(self, "segment_select"):
                self.segment_select.setVisible(gps.active and gps.segmented)
                self.segment_select.clear()
                if gps.segmented:
                    from .modules.route_segments import segment_summaries
                    for section in segment_summaries(gps.waypoints):
                        sid = section["segment_id"]
                        self.segment_select.addItem(f"{sid + 1}번 구간({section['count']}개 지점)", sid)
                    self.segment_select.setCurrentIndex((gps.target or gps.waypoints[-1]).segment_id)
            self.current_route.setText(text)
            self.current_route.setToolTip(text)
            if hasattr(self,"manage_btn"):
                self.manage_btn.setVisible(has_wp or self._advanced_mode)
                self.manage_panel.setVisible((has_wp or self._advanced_mode) and self.manage_btn.isChecked())
            self.delete.setEnabled(has_wp)
            self.last_gps = gps.gps_version
            self.refresh_daily_quick()


    def _refresh_daily_status(self, gps):
        from .daily_route_status import daily_route_summary, daily_area_manual_count
        from .profiles import daily_reset_key
        today = daily_reset_key()
        with self.db.profile_access():
            record_day = self.db.daily_chest_reset_key
            revision = (self.db.profile_revision, self.db.state_version, gps.gps_version, today, record_day)
            if revision == self._daily_status_revision:
                return
            has_route = bool(gps.waypoints) and gps.area_id in self.db.areas
            day_ok = record_day == today
            exact = daily_route_summary(gps,self.db.poi_by_id,self.db.done_map) if has_route and day_ok else None
            manual = daily_area_manual_count(gps.area_id,self.db.poi_by_id,self.db.done_map) if has_route and day_ok else None
            region = area_label(gps.area_id,self.db.areas[gps.area_id].name) if has_route else ""
            daily_visible = "daily_chest" in self.db.active_groups
            undo_key = self.db.hotkey_undo_mark
            mark_key = self.db.hotkey_mark_nearest
        self._daily_status_revision = revision
        self.daily_status_badge.setVisible(has_route)
        if has_route:
            text = (f"{region} · 오늘 일일 상자 직접 체크 {manual}곳" if manual is not None
                    else "오늘 일일 상자 직접 체크 기록 확인 중")
            if exact is not None:
                text += f" (이 경로 {exact[2]}/{exact[3]})"
            self.daily_status_badge.setText(text)
            hint = ("안내 진행은 루트 순서이며 실제 방문·획득을 뜻하지 않습니다. 직접 체크는 안내 지역의 "
                    "일일상자 후보를 지도나 단축키로 직접 기록한 수입니다. 공유 좌표만 있는 경로도 "
                    "지역 체크 수는 별도로 표시합니다. 실제 상자 출현·획득을 확인하는 기능이 아닙니다.")
            if daily_visible:
                hint += f" 표시된 수집 지점 직접 체크 (일일상자 전용 아님): {mark_key} · 최근 단축키 체크 취소: {undo_key}"
            else:
                hint += " 일일 상자 지도 지점과 수집 방향 표시를 켜고, 표시된 지점을 직접 체크하세요."
            self.daily_status_badge.setToolTip(hint)

    def open_tracking_recovery(self):
        plan = self._recovery_plan or recovery_plan("target_missing")
        if self._compact_active:return self.open_compact_page(plan.page)
        self.select_page(plan.page)

    def open_diagnostic_recovery(self):
        plan = self._recovery_plan or recovery_plan("target_missing")
        if self._compact_active:return self.open_compact_page(plan.diagnostic_page)
        self.select_page(plan.diagnostic_page)

    def _apply_connection_recovery(self, plan):
        # Presentation state changes only, on the existing refresh cadence. The
        # CTA navigates to existing pages; it never starts a capture or resets GPS.
        if self._recovery_plan == plan:
            return
        self._recovery_plan = plan
        self.global_connect_btn.setText(plan.button)
        self.global_connect_btn.setToolTip(plan.note)
        for btn, role in ((self.global_connect_btn, "primary" if plan.emphasize else "segment"),
                          (self.global_map_btn, "segment" if plan.emphasize else "primary")):
            if btn.objectName() != role:
                btn.setObjectName(role)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        self.connection_recovery_hint.setText(plan.note)
        self.connection_recovery_hint.setVisible(plan.emphasize or plan.button != "게임 연결")
        self.diagnostics_recovery_hint.setText(plan.note)
        self.diagnostics_recovery_btn.setText(plan.diagnostic_button)

    def _refresh_tracking_status(self, snap, gps, info):
        """Consume an existing snapshot; never request new capture or advance route."""
        bound = bool(snap and snap.window_found)
        manual = self.db.capture_mode == "manual"
        from .tracking_status import display_tracking,camera_tracking_note
        from time import perf_counter
        status = display_tracking(snap, enabled=self.db.overlay_enabled,now=perf_counter(),
                                  route_active=gps.active, route_area=gps.area_id)
        gpu_error = bool(info.get("error"))
        self._recovery_status = "gpu_error" if status != "paused" and gpu_error else status
        manual_choice = manual or (status == "target_missing" and self.capture_mode.currentData() == "manual")
        self._apply_connection_recovery(recovery_plan(status, manual=manual_choice, gpu_error=gpu_error))
        # A green badge means accepted recognition, not merely an existing
        # window; stale, mismatched and error states must not look healthy.
        healthy = status in ("fix", "map") and not gpu_error
        severity="error" if gpu_error and status!="paused" else "warning" if status in ("lost","coast","map_hold","route_mismatch","map_mismatch") else "normal"
        if self.badge.property("bound") != healthy or self.badge.property("severity")!=severity:
            self.badge.setProperty("bound", healthy)
            self.badge.setProperty("severity",severity)
            self.badge.style().unpolish(self.badge);self.badge.style().polish(self.badge)
        # Error tooltip must not survive the next successful state.
        self.heading.setToolTip("")
        if status == "paused":
            self.badge.setText("오버레이 일시정지")
            self.heading.setText("게임 위 표시 설정을 켜면 다시 추적합니다.")
        elif info.get("error"):
            self.badge.setText("오버레이 오류")
            self.heading.setText("게임 위 표시 오류 · 전체 지도는 계속 사용할 수 있습니다.")
            self.heading.setToolTip(meta.display_error_text(str(info["error"])))
        elif status in ("fix", "map"):
            fps = info.get("fps", 0)
            fps_txt = f" · 안내 갱신 {fps:.0f}회/초" if fps else ""
            self.badge.setText(f"{STATUS_LABELS[status]}: {area_label(snap.active_area_id, snap.active_area_name)}")
            note=camera_tracking_note(snap,status,requested=bool(gps.active and
                    not getattr(gps,"paused",False) and getattr(self.db,"star_compass_enabled",True)
                    and getattr(self.db,"overlay_minimap_gps_enabled",True)))
            self.heading.setText((note or ("원격 게임 화면 인식" if manual else "로컬 게임 화면 인식"))+fps_txt)
            if note:self.heading.setToolTip("미니맵 위치와 카메라 방위는 별도로 인식합니다. 위치가 확정되어도 방향은 미확인일 수 있습니다.")
            if status == "map":
                self.heading.setToolTip("큰 지도 위치를 인식했습니다. 미니맵의 내 위치는 아직 확정되지 않았습니다.")
        elif status in ("route_mismatch", "map_mismatch"):
            self.badge.setText(f"{STATUS_LABELS[status]}")
            self.heading.setText("경로는 유지됩니다 · 안내 지역으로 이동하세요.")
        elif status == "coast":
            self.badge.setText("추정 위치 · 실제 위치 미확인")
            self.heading.setText("미니맵 재인식 중 · 경로 유지")
        elif status == "map_hold":
            self.badge.setText("큰 지도 마지막 위치")
            self.heading.setText("지도 재인식 중 · 경로 유지")
        elif bound:
            self.badge.setText("게임 창 연결됨 · 위치 미확인")
            self.heading.setText("미니맵 또는 큰 지도 인식 중 · 경로 유지" if gps.active else "미니맵 또는 큰 지도 인식 중")
        else:
            self.badge.setText("대상 창 대기 중" if manual else "게임 창 대기 중")
            self.heading.setText("클라우드 게임 / 원격 데스크톱 수동 창 지정" if manual else "로컬 게임 창 자동 인식")
        if display_hidden(self.db) and status!="paused":
            self.badge.setText(self.badge.text()+" · 표시 임시 숨김")
