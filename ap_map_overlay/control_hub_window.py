"""Native PyQt6 desktop controller for the shared map database, GPS navigator and visual overlay."""
from __future__ import annotations

import ctypes
from functools import partial
import os
from queue import Empty, SimpleQueue

from PyQt6.QtCore import QEvent, QPointF, QRectF, QSignalBlocker, Qt, QTimer, QUrl
from PyQt6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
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
    QSlider,
    QStackedWidget,
    QSystemTrayIcon,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from . import app_meta as meta, diagnostics, update_checker, workshop_client
from .database import FILTER_GROUPS, RAW_APBM_DIR
from .localization_ko import area_label, category_label
from .route_labels_ko import route_display_label as runtime_route_label, snapshot_route_label
from .feature_modules import is_enabled
from .hotkeys import DEFAULT_HOTKEYS, KEYS as KEY_CODES, normalize_hotkey, skip_with_toast
from .profiles import MODULE_DEFAULTS
from .vision_engine import DesktopGameWindowCapture

# Retained public tuple of the 10 baseline filter switches for bidirectional sync suites.
CORE = (
    ("overlay_bigmap_enabled", "큰 지도 지점 실시간 표시"),
    ("overlay_minimap_gps_enabled", "미니맵 경로 안내 화살표"),
    ("minimap_lane_enabled", "미니맵 경로 가이드선"),
    ("star_compass_enabled", "캐릭터 주변 방향 안내"),
    ("special_kibo_radar_enabled", "특수 키보 방향 알림"),
    ("auto_verify_kibo_puzzle", "키보 퍼즐 / 도전 자동 완료 체크"),
    ("auto_verify_chest_wumi", "보물상자 / 우미 정지 시 자동 완료 체크"),
    ("auto_verify_astraxiom", "별의 선율 통과 시 자동 완료 체크"),
    ("hide_done", "완료된 지점 숨기기"),
    ("show_routes", "기본 탐색 경로 표시"),
)

KEYS = (
    ("M", "큰 지도 자동 추적 켜기/끄기"),
    ("F6", "큰 지도에서 내 경로 그리기"),
    ("F8", "큰 지도 마우스 선택 / 필터"),
    ("F9", "웹 지도 열기"),
    ("R", "첫 지점부터 다시 안내"),
    ("N", "빈 내 경로 만들기"),
    ("Tab", "저장한 내 경로 전환"),
)

TABS = ("경로 안내", "지도 레이어", "완료 체크", "화면", "단축키", "프로필 및 창", "정보")
SIDEBAR_WIDTH = 168
PANEL_INSET = 16
PANEL_WIDTH = 472
DEFAULT_WIDTH = 1000
DEFAULT_HEIGHT = 660
MIN_WIDTH = 920
MIN_HEIGHT = 600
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


def rule(vertical=False):
    item = QFrame()
    item.setObjectName("rule")
    if vertical:
        item.setFixedWidth(1)
    else:
        item.setFixedHeight(1)
    return item



# Display aliases for exact, bundled preset IDs/names only; identity stays raw.
_PRESET_LABELS_KO = {'gzhzr-fls-1-full.apbroute': ('弗利斯 · 完整扫图（3 条）', '전체 탐색', '플리스 성방 · 전체 탐색 (3개 구간)'), 'gzhzr-fls-2-mini.apbroute': ('弗利斯 · 极简扫图（15 条短线）', '간편 탐색', '플리스 성방 · 간편 탐색 (15개 구간)'), 'gzhzr-fls-3-boss.apbroute': ('弗利斯 · 可选 Boss 路线（2 条）', '선택 보스 경로', '플리스 성방 · 선택 보스 경로 (2개 구간)'), 'gzhzr-xysg-1-full.apbroute': ('新芽山谷 · 完整扫图（3 条）', '전체 탐색', '새싹 골짜기 · 전체 탐색 (3개 구간)'), 'gzhzr-xysg-2-mini.apbroute': ('新芽山谷 · 极简扫图（14 条短线）', '간편 탐색', '새싹 골짜기 · 간편 탐색 (14개 구간)'), 'gzhzr-xysg-3-boss.apbroute': ('新芽山谷 · 可选 Boss 路线（2 条）', '선택 보스 경로', '새싹 골짜기 · 선택 보스 경로 (2개 구간)'), 'gzhzr-xysg-4-butterfly-bat.apbroute': ('新芽山谷 · 幻蝶 × 影蝠 定向路线', '나비·박쥐 집중 탐색', '새싹 골짜기 · 나비·박쥐 집중 탐색'), 'daily_chest_100000': ('每日宝箱 · 扫图路线', '일일 보물상자 후보', '새싹 골짜기 · 일일 보물상자 후보'), 'daily_chest_101000': ('每日宝箱 · 扫图路线', '일일 보물상자 후보', '플리스 성방 · 일일 보물상자 후보'), 'daily_chest_200000': ('每日宝箱 · 扫图路线', '일일 보물상자 후보', '샤루루 마을 · 일일 보물상자 후보')}
_GENERATED_PRESET_NAMES_KO = {'预设·弗利斯 · 完整扫图（3 条）': '기본 경로 · 플리스 성방 · 전체 탐색 (3개 구간)', '预设·弗利斯·完整扫图 · 第 1 条': '기본 경로 · 플리스 성방 · 전체 탐색 · 1번 구간', '预设·弗利斯·完整扫图 · 第 2 条': '기본 경로 · 플리스 성방 · 전체 탐색 · 2번 구간', '预设·弗利斯·完整扫图 · 第 3 条': '기본 경로 · 플리스 성방 · 전체 탐색 · 3번 구간', '预设·弗利斯 · 极简扫图（15 条短线）': '기본 경로 · 플리스 성방 · 간편 탐색 (15개 구간)', '预设·弗利斯·极简扫图 · 第 1 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 1번 구간', '预设·弗利斯·极简扫图 · 第 2 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 2번 구간', '预设·弗利斯·极简扫图 · 第 3 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 3번 구간', '预设·弗利斯·极简扫图 · 第 4 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 4번 구간', '预设·弗利斯·极简扫图 · 第 5 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 5번 구간', '预设·弗利斯·极简扫图 · 第 6 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 6번 구간', '预设·弗利斯·极简扫图 · 第 7 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 7번 구간', '预设·弗利斯·极简扫图 · 第 8 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 8번 구간', '预设·弗利斯·极简扫图 · 第 9 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 9번 구간', '预设·弗利斯·极简扫图 · 第 10 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 10번 구간', '预设·弗利斯·极简扫图 · 第 11 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 11번 구간', '预设·弗利斯·极简扫图 · 第 12 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 12번 구간', '预设·弗利斯·极简扫图 · 第 13 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 13번 구간', '预设·弗利斯·极简扫图 · 第 14 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 14번 구간', '预设·弗利斯·极简扫图 · 第 15 条': '기본 경로 · 플리스 성방 · 간편 탐색 · 15번 구간', '预设·弗利斯 · 可选 Boss 路线（2 条）': '기본 경로 · 플리스 성방 · 선택 보스 경로 (2개 구간)', '预设·弗利斯·可选 Boss · B1': '기본 경로 · 플리스 성방 · 선택 보스 경로 · B1', '预设·弗利斯·可选 Boss · B2': '기본 경로 · 플리스 성방 · 선택 보스 경로 · B2', '预设·新芽山谷 · 完整扫图（3 条）': '기본 경로 · 새싹 골짜기 · 전체 탐색 (3개 구간)', '预设·新芽山谷·完整扫图 · 第 1 条': '기본 경로 · 새싹 골짜기 · 전체 탐색 · 1번 구간', '预设·新芽山谷·完整扫图 · 第 2 条': '기본 경로 · 새싹 골짜기 · 전체 탐색 · 2번 구간', '预设·新芽山谷·完整扫图 · 第 3 条': '기본 경로 · 새싹 골짜기 · 전체 탐색 · 3번 구간', '预设·新芽山谷 · 极简扫图（14 条短线）': '기본 경로 · 새싹 골짜기 · 간편 탐색 (14개 구간)', '预设·新芽山谷·极简扫图 · 第 1 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 1번 구간', '预设·新芽山谷·极简扫图 · 第 2 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 2번 구간', '预设·新芽山谷·极简扫图 · 第 3 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 3번 구간', '预设·新芽山谷·极简扫图 · 第 4 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 4번 구간', '预设·新芽山谷·极简扫图 · 第 5 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 5번 구간', '预设·新芽山谷·极简扫图 · 第 6 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 6번 구간', '预设·新芽山谷·极简扫图 · 第 7 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 7번 구간', '预设·新芽山谷·极简扫图 · 第 8 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 8번 구간', '预设·新芽山谷·极简扫图 · 第 9 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 9번 구간', '预设·新芽山谷·极简扫图 · 第 10 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 10번 구간', '预设·新芽山谷·极简扫图 · 第 11 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 11번 구간', '预设·新芽山谷·极简扫图 · 第 12 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 12번 구간', '预设·新芽山谷·极简扫图 · 第 13 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 13번 구간', '预设·新芽山谷·极简扫图 · 第 14 条': '기본 경로 · 새싹 골짜기 · 간편 탐색 · 14번 구간', '预设·新芽山谷 · 可选 Boss 路线（2 条）': '기본 경로 · 새싹 골짜기 · 선택 보스 경로 (2개 구간)', '预设·新芽山谷·可选 Boss · B1': '기본 경로 · 새싹 골짜기 · 선택 보스 경로 · B1', '预设·新芽山谷·可选 Boss · B2': '기본 경로 · 새싹 골짜기 · 선택 보스 경로 · B2', '预设·新芽山谷 · 幻蝶 × 影蝠 定向路线': '기본 경로 · 새싹 골짜기 · 나비·박쥐 집중 탐색', '预设·新芽山谷·幻蝶 × 影蝠 · 第 1 条': '기본 경로 · 새싹 골짜기 · 나비·박쥐 집중 탐색 · 1번 구간', '预设·每日宝箱·扫图 · 新芽山谷': '기본 경로 · 새싹 골짜기 · 일일 보물상자 후보', '预设·每日宝箱·扫图 · 弗利斯城邦': '기본 경로 · 플리스 성방 · 일일 보물상자 후보', '预设·每日宝箱·扫图 · 夏露露村': '기본 경로 · 샤루루 마을 · 일일 보물상자 후보', '预设·每日宝箱 · 扫图路线': '기본 경로 · 일일 보물상자 후보'}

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
        border = GOLD if self.hasFocus() else (MINT if self.isChecked() else QColor("#364954"))
        p.setPen(QPen(border, 1))
        p.setBrush(MINT if self.isChecked() else QColor("#24343D"))
        p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), (h - 2) / 2, (h - 2) / 2)
        p.setBrush(QColor("#F4FFFC") if self.isChecked() else QColor("#9AABB6"))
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


STYLE = """
QWidget {
    font-family: "Pretendard Variable", "Pretendard", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 14px;
    color: #EAF2F4;
}
QLabel { background: transparent; }
QLabel#brand { font-size: 15px; font-weight: bold; color: #EAF2F4; }
QLabel#title { font-family: "NanumSquareRound", "Pretendard Variable", "Pretendard", "Malgun Gothic", sans-serif; font-size: 21px; font-weight: 700; color: #EAF2F4; }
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
    font-family: "Pretendard Variable", "Pretendard", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-weight: normal;
    padding: 2px 7px;
    text-align: left;
}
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
    font-family: "Pretendard Variable", "Pretendard", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI", sans-serif;
    color: #EAF2F4;
}
QPushButton, QComboBox {
    color: #EAF2F4;
    background: #17262F;
    border: 1px solid #24343D;
    border-radius: 6px;
    padding: 3px 9px;
}
QPushButton { font-family: "NanumSquareRound", "Pretendard Variable", "Pretendard", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI", sans-serif; font-size: 14px; font-weight: 700; }
QPushButton:hover, QComboBox:hover {
    background: #1F323E;
    border-color: #385560;
}
QPushButton:focus, QComboBox:focus { border-color: #E5B85C; }
QPushButton:disabled, QComboBox:disabled {
    color: #5E737D;
    background: rgba(23, 38, 47, 110);
    border-color: rgba(36, 52, 61, 120);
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
QPushButton#danger_btn {
    background: transparent;
    border: 1px solid rgba(242, 119, 122, 85);
    color: #F2777A;
}
QPushButton#danger_btn:hover {
    background: rgba(242, 119, 122, 30);
    border-color: #F2777A;
}
QPushButton#danger_btn:disabled {
    color: #5E737D;
    border-color: rgba(36, 52, 61, 120);
    background: transparent;
}
QPushButton#record {
    font-family: "Pretendard Variable", "Pretendard", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI", sans-serif;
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
    color: #8FA3AD;
}
QPushButton#segment:hover {
    background: #1F323E;
    color: #EAF2F4;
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
    font-weight: 700;
}
QPushButton#nav:hover {
    background: rgba(255, 255, 255, 10);
    color: #EAF2F4;
}
QPushButton#nav:checked {
    background: rgba(74, 242, 194, 30);
    border-left: 3px solid #4AF2C2;
    color: #EAF2F4;
    font-weight: bold;
}
QPushButton#primary {
    background: #4AF2C2;
    color: #08221B;
    border: 0;
    border-radius: 6px;
    padding: 9px 10px;
    font-weight: bold;
}
QPushButton#primary:hover { background: #74F7D1; }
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
    font-family: "Pretendard Variable", "Pretendard", "Malgun Gothic", "Microsoft YaHei UI", "Segoe UI", sans-serif;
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
    background: #4AF2C2;
    border-color: #4AF2C2;
}
QCheckBox[diagnostic="true"]::indicator:focus { border-color: #E5B85C; }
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
"""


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
    def __init__(self, db, engine, gps, *, web_port=18765, gpu_info=None, tray_enabled=True,
                 show_startup_notes=None, compat_ui=False, on_restore_normal_ui=None,
                 capture_preference=None):
        # Use Qt.WindowType.Dialog (wtype=3) on a parentless QWidget so Qt 6's
        # qwindows.dll calcPosition (which checks w->type() == Qt::Window == 1)
        # skips Direct3DCreate9 / d3d9on12 probing on Intel Xe iGPUs while keeping
        # identical frameless translucent appearance, taskbar entry and minimize support.
        if compat_ui:
            flags = (
                Qt.WindowType.Dialog
                | Qt.WindowType.WindowMinimizeButtonHint
                | Qt.WindowType.WindowCloseButtonHint
                | Qt.WindowType.WindowSystemMenuHint
            )
        else:
            flags = (
                Qt.WindowType.Dialog
                | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowMinimizeButtonHint
                | Qt.WindowType.WindowSystemMenuHint
            )
        super().__init__(None, flags)
        self.db, self.engine, self.gps = db, engine, gps
        self.capture_preference = capture_preference
        self.compat_ui = bool(compat_ui)
        self.web_url = QUrl(f"http://127.0.0.1:{web_port}/")
        self.workshop_url = QUrl(f"http://127.0.0.1:{web_port}/?tab=workshop")
        self.gpu_info = gpu_info or (lambda: {})
        if self.compat_ui:
            self.setAutoFillBackground(True)
        else:
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setWindowTitle(meta.APP_NAME)
        lumi = QPixmap(str(meta.STATIC_DIR / "assets" / "lumi_icon.png"))
        self.setWindowIcon(QIcon(lumi))
        self.resize(DEFAULT_WIDTH, DEFAULT_HEIGHT)
        self.setMinimumSize(MIN_WIDTH, MIN_HEIGHT)
        self.setStyleSheet(STYLE)
        self.background = QPixmap(str(meta.STATIC_DIR / "assets" / "sifria_bg.jpg"))

        self.switches, self.groups, self.counts = {}, {}, {}
        self.stats_area_id = None
        self.nav = []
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
        self.startup_check = QTimer(self, singleShot=True, interval=update_checker.STARTUP_DELAY_MS)
        self.startup_check.setTimerType(Qt.TimerType.PreciseTimer)
        self.startup_check.timeout.connect(partial(self.check_update, automatic=True))
        self.startup_notes_timer = QTimer(self, singleShot=True, interval=STARTUP_NOTES_DELAY_MS)
        self.startup_notes_timer.timeout.connect(self._show_startup_release_notes)

        root = box(self, margins=(1, 1, 1, 1))

        # 1. Window Chrome Bar (30px)
        bar = TitleBar()
        bar.setFixedHeight(30)
        top = box(bar, True, (14, 0, 6, 0), 8)
        top.addStretch()
        self.pin_btn = button("항상 위", self.toggle_pin, "pin")
        self.pin_btn.setCheckable(True)
        self.pin_btn.setToolTip("StarAtlas 제어판을 항상 위에 표시합니다(테두리 없는 창 모드에서 게임 화면 위로 조작 가능).")
        self.pin_btn.setFixedHeight(22)
        top.addWidget(self.pin_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        if not self.compat_ui:
            for glyph, name, action in (("−", "최소화", self.showMinimized), ("×", "닫기", self.close)):
                control = button(glyph, action, "chrome")
                control.setAccessibleName(name)
                control.setToolTip(name)
                control.setFixedSize(40, 28)
                top.addWidget(control)
        root.addWidget(bar)
        root.addWidget(rule())

        # 2. Body: Left Scene Sidebar (168px) + Right Workspace
        body = box(horizontal=True)
        root.addLayout(body, 1)

        sidebar = QFrame()
        sidebar.setObjectName("sidebar")
        sidebar.setFixedWidth(SIDEBAR_WIDTH)
        self.sidebar = sidebar
        side = box(sidebar, margins=(12, 16, 12, 12), spacing=3)

        brand = box(horizontal=True, spacing=8)
        icon = QLabel()
        icon.setFixedSize(34, 34)
        pixels = round(34 * max(2, self.devicePixelRatioF()))
        brand_pixmap = lumi.scaled(
            pixels, pixels, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        brand_pixmap.setDevicePixelRatio(pixels / 34)
        icon.setPixmap(brand_pixmap)
        brand.addWidget(icon)
        brand_lbl = label(meta.APP_DISPLAY_NAME, "brand")
        brand_lbl.setWordWrap(True)
        brand.addWidget(brand_lbl, 1)
        side.addLayout(brand)
        self.sidebar_ver_btn = button(f"{meta.APP_VERSION} · 업데이트 기록", self.show_release_notes, "ver_pill")
        self.sidebar_ver_btn.setToolTip("내장된 버전별 업데이트 기록 보기")
        self.sidebar_ver_btn.setFixedHeight(22)
        side.addWidget(self.sidebar_ver_btn)
        side.addSpacing(8)

        self.pages = QStackedWidget()
        for idx, name in enumerate(TABS):
            nav_btn = button(name, partial(self.select_tab, idx), "nav")
            nav_btn.setAccessibleName(name)
            nav_btn.setCheckable(True)
            nav_btn.setFixedHeight(34)
            self.nav.append(nav_btn)
            side.addWidget(nav_btn)
            if idx == 3:
                side.addSpacing(12)

        side.addStretch()
        open_atlas = button("웹 지도 열기", lambda: QDesktopServices.openUrl(self.web_url), "primary")
        open_atlas.setToolTip("브라우저에서 고해상도 지도를 엽니다. 자유롭게 확대·축소하고 기본 경로 구간을 선택하거나 GPS 경로를 직접 그릴 수 있습니다(F9).")
        side.addWidget(open_atlas)
        open_workshop = button("공유 경로 창작마당 ↗", lambda: QDesktopServices.openUrl(self.workshop_url), "workshop")
        open_workshop.setToolTip("온라인 창작마당에서 인기 탐색 경로를 살펴보거나 직접 그린 경로를 업로드해 공유할 수 있습니다.")
        side.addWidget(open_workshop)
        body.addWidget(sidebar)

        main = box()
        body.addLayout(main, 1)

        # 3. Persistent Global Status Bar (46px) — accessible from every tab
        status_frame = QFrame()
        status_frame.setObjectName("status_bar")
        status_frame.setFixedHeight(46)
        status_outer = box(status_frame, horizontal=True, margins=(PANEL_INSET, 0, 0, 0))
        status_pane = QWidget()
        status_pane.setFixedWidth(PANEL_WIDTH)
        status_row = box(status_pane, horizontal=True, spacing=8)
        self.badge = label("", "badge")
        self.heading = label("", "signal")
        self.signal = self.heading  # Unified compact status readout
        status_row.addWidget(self.badge)
        status_row.addWidget(self.heading, 1)
        self.update_chip = button("새 버전 알림", self.open_update, "release")
        self.update_chip.setFixedHeight(24)
        self.update_chip.hide()
        status_row.addWidget(self.update_chip)
        status_row.addWidget(label("오버레이", "quiet"))
        status_row.addWidget(self.make_switch("overlay_enabled", "큰 지도와 미니맵 오버레이를 한 번에 일시정지하거나 다시 켭니다.", True))
        status_outer.addWidget(status_pane)
        status_outer.addStretch()
        main.addWidget(status_frame)

        # 3b. High-Visibility New Version Banner (expands automatically when an update is found)
        self.update_banner = QFrame()
        self.update_banner.setObjectName("update_banner")
        self.update_banner.setFixedHeight(30)
        banner_outer = box(self.update_banner, horizontal=True, margins=(PANEL_INSET, 0, 12, 0), spacing=8)
        self.banner_title = label("", "banner_title")
        self.banner_summary = label("", "banner_summary")
        self.banner_cta = button("업데이트 내용 및 다운로드 →", self.open_update, "banner_cta")
        self.banner_cta.setFixedHeight(22)
        self.banner_dismiss_btn = button("×", self.update_banner.hide, "banner_close")
        self.banner_dismiss_btn.setToolTip("알림 배너를 숨깁니다(오른쪽 위 새 버전 버튼은 유지됩니다).")
        self.banner_dismiss_btn.setFixedSize(22, 22)
        banner_outer.addWidget(self.banner_title)
        banner_outer.addWidget(self.banner_summary, 1)
        banner_outer.addWidget(self.banner_cta)
        banner_outer.addWidget(self.banner_dismiss_btn)
        self.update_banner.hide()
        main.addWidget(self.update_banner)

        main.addWidget(self.pages, 1)
        main.addWidget(rule())

        foot = box(horizontal=True, margins=(14, 0, 14, 0))
        foot.addWidget(label(f"제작자: {meta.AUTHOR_NAME}  ·  무료 오픈소스 · 재판매 금지", "gold"))
        foot.addStretch()
        foot.addWidget(label(meta.DATA_SOURCE_SUMMARY_KO, "quiet"))
        footer = QWidget()
        footer.setFixedHeight(28)
        footer.setLayout(foot)
        main.addWidget(footer)

        for build in (
            self.navigation_page,
            self.layer_page,
            self.verify_page,
            self.display_page,
            self.hotkey_page,
            self.profile_page,
            self.about_page,
        ):
            self.pages.addWidget(build())

        self.select_tab(0)
        self.refresh()
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.refresh)
        self.timer.start()
        if update_checker.automatic_check_enabled(db):
            self.startup_check.start()
        if self._should_schedule_startup_notes(show_startup_notes):
            self.startup_notes_timer.start()

        self.tray = None
        self._tray_shown = False
        self._on_restore_normal_ui = on_restore_normal_ui
        if tray_enabled:
            try:
                if QSystemTrayIcon.isSystemTrayAvailable():
                    self.tray = QSystemTrayIcon(self.windowIcon(), self)
                    self.tray.setToolTip(meta.APP_DISPLAY_NAME)
                    self.tray_menu = QMenu(self)
                    self.tray_update_action = self.tray_menu.addAction("★ 새 버전 출시", self._open_update_from_tray)
                    self.tray_update_action.setVisible(False)
                    self.tray_update_sep = self.tray_menu.addSeparator()
                    self.tray_update_sep.setVisible(False)
                    self.tray_menu.addAction("제어판 표시", self.restore)
                    self.tray_menu.addAction("웹 지도 열기", lambda: QDesktopServices.openUrl(self.web_url))
                    self.tray_menu.addAction("공유 경로 창작마당", lambda: QDesktopServices.openUrl(self.workshop_url))
                    self.tray_menu.addSeparator()
                    self.tray_menu.addAction("진단 로그 내보내기", self.export_logs)
                    self.tray_menu.addAction("로그 폴더 열기", self.open_logs)
                    if self.compat_ui and self._on_restore_normal_ui is not None:
                        self.tray_menu.addSeparator()
                        self.tray_menu.addAction("기본 UI 렌더링 복원(다음 실행부터)", self._restore_normal_ui_mode)
                    self.tray_menu.addSeparator()
                    self.tray_menu.addAction("StarAtlas 종료", QApplication.instance().quit)
                    self.tray.setContextMenu(self.tray_menu)
                    self.tray.activated.connect(
                        lambda reason: self.restore()
                        if reason == QSystemTrayIcon.ActivationReason.Trigger
                        else None
                    )
            except Exception:
                self.tray = None

    def showEvent(self, event):
        super().showEvent(event)
        if self.tray is not None and not self._tray_shown:
            self._tray_shown = True
            try:
                self.tray.show()
            except Exception:
                self.tray = None

    def _restore_normal_ui_mode(self):
        if self._on_restore_normal_ui is not None:
            self._on_restore_normal_ui()
            QMessageBox.information(self, meta.APP_DISPLAY_NAME, "UI 호환성 설정을 초기화했습니다. 다음 StarAtlas 실행 시 기본 렌더링 방식으로 돌아갑니다.")

    @property
    def hotkeys(self):
        return getattr(self, "_launcher_filter", None)

    @hotkeys.setter
    def hotkeys(self, launcher_filter):
        self._launcher_filter = launcher_filter
        ctypes.windll.user32.UnregisterHotKey(None, 0xA103)

    def closeEvent(self, event):
        self._flush_opacity()
        if self.tray is not None:
            self.hide()
            event.ignore()
        else:
            self.startup_check.stop()
            self.startup_notes_timer.stop()
            if self.release_dialog is not None:
                self.release_dialog.close()
            event.accept()

    def restore(self):
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def _open_update_from_tray(self):
        self.restore()
        self.open_update()

    def toggle_pin(self):
        pinned = self.pin_btn.isChecked()
        self.pin_btn.setText("항상 위 켜짐" if pinned else "항상 위")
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

        scene = QRectF(self.pages.rect())
        scene.moveTopLeft(QPointF(self.pages.mapTo(self, self.pages.rect().topLeft())))
        art_left = scene.left() + PANEL_INSET + PANEL_WIDTH
        if (
            not self.background.isNull()
            and self.background.width() > 0
            and self.background.height() > 0
            and scene.width() > 0
            and scene.height() > 0
        ):
            aspect = self.background.width() / self.background.height()
            art_height = max(scene.height(), (scene.right() - art_left) / 0.50 / aspect)
            art_width = art_height * aspect
            if art_width > 1 and art_height > 1:
                dest = QRectF(
                    art_left - 0.42 * art_width,
                    scene.center().y() - art_height / 2,
                    art_width,
                    art_height,
                )
                p.save()
                p.setClipRect(scene, Qt.ClipOperation.IntersectClip)
                p.drawPixmap(dest, self.background, QRectF(self.background.rect()))
                edge = QLinearGradient(0, scene.top(), 0, scene.bottom())
                for pos, opacity in ((0.0, 95), (0.08, 0), (0.92, 0), (1.0, 110)):
                    edge.setColorAt(pos, QColor(14, 26, 34, opacity))
                p.fillRect(scene, edge)
                p.restore()
        if scene.width() > 0 and scene.height() > 0:
            grad = QLinearGradient(scene.left(), 0, art_left + 44, 0)
            for x, alpha in ((0.0, 254), (0.78, 248), (0.90, 212), (0.96, 88), (1.0, 0)):
                grad.setColorAt(x, QColor(14, 26, 34, alpha))
            p.fillRect(scene, grad)

        p.setPen(QPen(QColor("#24343D"), 1))
        if path is not None:
            p.drawPath(path)
        else:
            p.drawRect(r)

    def select_tab(self, index):
        self.pages.setCurrentIndex(index)
        for i, nav_btn in enumerate(self.nav):
            nav_btn.setChecked(i == index)

    def panel(self, spacing=6):
        page = QWidget()
        layout = box(page, True, (PANEL_INSET, 12, 0, 10))
        pane = QWidget()
        pane.setFixedWidth(PANEL_WIDTH)
        layout.addWidget(pane)
        layout.addStretch()
        return page, box(pane, spacing=spacing)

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
        page, col = self.panel(spacing=5)

        self.preset_area = combo("안내 지역 선택")
        self.preset_area.setFixedWidth(136)
        catalog_button = button("공유 경로 목록", self.open_public_route_catalog)
        catalog_button.setToolTip("로컬 index.json을 열어 공유 경로를 검색하고 미리봅니다. 안내 시작은 별도 확인합니다.")
        col.addLayout(self.page_header("경로 안내", "미니맵으로 경로 안내", (catalog_button, self.preset_area,), tooltip_text="경로를 선택하고 미니맵 화살표를 따라가세요"))

        self.preset_pages = QStackedWidget()
        self.preset_buttons = {}
        for aid, routes in self.db.routes_by_area.items():
            if not routes:
                continue
            self.preset_area.addItem(area_label(aid, self.db.areas[aid].name), aid)
            panel = QWidget()
            group = box(panel, spacing=4)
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
                    if daily:
                        text = f"일일 보물상자 후보 · {len(stroke['points_native'])}개 지점 · 안내 시작 →"
                    elif len(strokes) == 1:
                        text = title
                    elif len(strokes) <= 3:
                        text = f"{text}번 경로"
                    key = (aid, index, i)
                    btn = button(text, partial(self.activate_preset, key), "daily" if daily else "segment")
                    stroke_label = area_label(aid, str(stroke["label"])) if daily else stroke["label"]
                    btn.setToolTip(f"{preset_full_label} · {stroke_label}\n일일 보물상자 후보 {len(stroke['points_native'])}개 지점(중국 시각 04:00 무작위 갱신)" if daily else f"{preset_full_label} · {stroke_label}")
                    btn.setAccessibleName(btn.toolTip())
                    btn.setFixedHeight(32 if daily else 27)
                    self.preset_buttons[key] = btn
                    grid.addWidget(btn, i // 8, i % 8)
                group.addLayout(grid)
            group.addStretch()
            self.preset_pages.addWidget(panel)
        self.preset_area.currentIndexChanged[int].connect(self.preset_pages.setCurrentIndex)
        col.addWidget(self.preset_pages, 1)

        # Active route & Self-built routes unified control block
        now_head = box(horizontal=True, spacing=8)
        now_head.addWidget(label("현재 안내 및 내 경로", "section"))
        now_head.addStretch()
        web_draw_btn = button(
            "웹 지도에서 경로 편집 ↗",
            lambda: QDesktopServices.openUrl(self.web_url.resolved(QUrl("?guide=gps"))),
            "ghost_link",
        )
        web_draw_btn.setFixedHeight(22)
        now_head.addWidget(web_draw_btn)
        col.addLayout(now_head)

        current = box(horizontal=True, spacing=6)
        self.current_route = label("", "route_now")
        self.current_route.setTextFormat(Qt.TextFormat.PlainText)
        current.addWidget(self.current_route, 1)
        if is_enabled("route_segments"):
            self.segment_select = combo("경로 구간 전환")
            self.segment_select.setFixedWidth(138)
            self.segment_select.activated[int].connect(self.select_segment)
            self.segment_select.hide()
            current.addWidget(self.segment_select)
        col.addLayout(current)

        picker_line = box(horizontal=True, spacing=8)
        picker_line.addWidget(label("내 경로", "quiet"))
        self.route_select = combo("내 경로 전환")
        self.route_select.activated[int].connect(self.switch_route)
        picker_line.addWidget(self.route_select, 1)
        col.addLayout(picker_line)

        actions = box(horizontal=True, spacing=5)
        self.skip = button("건너뛰기", lambda: self.route_action(skip_with_toast, self.gps, self.engine))
        self.skip.setToolTip("현재 경유 지점 건너뛰기")
        self.restart = button("다시 안내", partial(self.route_action, self.gps.restart_route))
        self.restart.setToolTip("현재 경로 처음부터 안내")
        self.replay = self.restart
        for b in (self.skip, self.restart):
            b.setFixedHeight(28)
            actions.addWidget(b)
        if is_enabled("route_reverse"):
            from .modules.route_reverse import reverse_route_state
            self.reverse_btn = button("역방향", partial(self.route_action, reverse_route_state, self.gps))
            self.reverse_btn.setToolTip("전체 경로의 순서를 뒤집고 새 첫 지점부터 안내합니다.")
            self.reverse_btn.setFixedHeight(28)
            actions.addWidget(self.reverse_btn)
        if is_enabled("route_editing"):
            self.rename_btn = button("이름 변경", self.rename_route)
            self.rename_btn.setFixedHeight(28)
            actions.addWidget(self.rename_btn)
        self.new_route_btn = button("새 경로", partial(self.route_action, self.gps.start_new_route))
        self.new_route_btn.setFixedHeight(28)
        actions.addWidget(self.new_route_btn)
        actions.addStretch()
        self.delete = button("경로 삭제", self.confirm_delete, "danger_btn")
        self.delete.setToolTip("현재 경로 삭제")
        self.delete.setFixedHeight(28)
        actions.addWidget(self.delete)
        col.addLayout(actions)

        if is_enabled("free_follow_compass"):
            follow_row = box(horizontal=True, spacing=6)
            follow_row.addWidget(label("경유 지점 도달 판정", "row_name"))
            self.follow_detail = label("", "quiet")
            follow_row.addWidget(self.follow_detail)
            follow_row.addStretch()
            self.follow_buttons = {}
            descriptions = (
                ("strict", "정밀", "정밀 도달 · 10.5 m"),
                ("relaxed", "여유", "여유 도달 · 32 m"),
                ("free", "자유", "자유 탐색 · 전체 경로 계속 표시"),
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
            col.addLayout(follow_row)

        return page

    # =========================================================================
    # Tab 1: 图层 (Borderless 2-Col Clickable Layer Tiles + Species/Collect)
    # =========================================================================
    def layer_page(self):
        page, col = self.panel(spacing=6)

        btn_core = button(
            "주요 탐색",
            partial(self.set_option, "active_groups", [g["id"] for g in FILTER_GROUPS if g["default_on"]]),
            "ghost_link",
        )
        btn_all = button(
            "모두 켜기",
            partial(
                self.set_option,
                "active_groups",
                [g["id"] for g in FILTER_GROUPS if g["id"] not in ("capturable_kibo", "collect")],
            ),
            "ghost_link",
        )
        btn_none = button(
            "모두 끄기",
            lambda: self.route_action(
                self.db.update_filters, active_groups=[], selected_kibo_species=[], selected_collect_items=[]
            ),
            "ghost_link",
        )
        for b in (btn_core, btn_all, btn_none):
            b.setFixedHeight(24)
        col.addLayout(self.page_header("지도 레이어", "퀘스트·갱신 지점 포함", (btn_core, btn_all, btn_none), tooltip_text="퀘스트 지점과 갱신 가능한 지점 포함"))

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

        grid = QGridLayout()
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(4)
        grid.setContentsMargins(0, 2, 0, 2)

        slot = 0
        special_groups = []
        for group in FILTER_GROUPS:
            key = group["id"]
            if key in ("capturable_kibo", "collect"):
                special_groups.append(group)
                continue
            asset = QPixmap(str(RAW_APBM_DIR / "maps/poi/icons" / group["icon"])).scaled(
                36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
            asset.setDevicePixelRatio(2)
            tile = LayerTile(category_label(group["label"]), asset)
            tile.clicked.connect(partial(self.toggle_group, key))
            self.groups[key] = tile
            self.counts[key] = tile.count_label
            grid.addWidget(tile, slot // 2, slot % 2)
            slot += 1
        col.addLayout(grid)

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
                row.addWidget(label("키보 종류별 표시", "row_name"))
                row.addStretch()
                self.kibo_status = label("선택 안 함", "quiet")
                self.kibo_reset = button("선택 해제", partial(self.set_option, "selected_kibo_species", []))
                self.kibo_reset.setAccessibleName("키보 종류 필터 초기화")
                self.kibo_reset.setFixedHeight(23)
                self.kibo_pick = button("웹 지도에서 선택 ↗", lambda: QDesktopServices.openUrl(self.web_url), "ghost_link")
                self.kibo_pick.setFixedHeight(23)
                row.addWidget(self.kibo_status)
                row.addWidget(self.kibo_reset)
                row.addWidget(self.kibo_pick)
            else:
                row.addWidget(label("채집물 종류별 표시", "row_name"))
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
                self.collect_reset = button("선택 해제", partial(self.set_option, "selected_collect_items", []))
                self.collect_reset.setAccessibleName("채집물 종류 필터 초기화")
                self.collect_reset.setFixedHeight(23)
                self.collect_pick = button("웹 지도에서 선택 ↗", lambda: QDesktopServices.openUrl(self.web_url), "ghost_link")
                self.collect_pick.setFixedHeight(23)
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
        col.addLayout(self.page_header("완료 체크", "완료 상태 자동 인식 및 로컬 진행 기록 관리"))

        col.addWidget(label("자동 완료 체크 규칙", "section"))
        col.addWidget(self.switch_row("auto_verify_kibo_puzzle", "키보 퍼즐 / 도전 자동 체크", "완료 지점에서 벗어나면 체크", tooltip_text="키보 퍼즐 / 도전 자동 완료 체크: 완료 후 해당 지점 주변을 벗어나면 자동으로 체크합니다."))
        col.addWidget(self.switch_row("auto_verify_chest_wumi", "보물상자 / 우미 자동 체크", "가까이 멈춰 열면 체크", tooltip_text="보물상자 / 우미 자동 체크: 가까이 다가가 멈춘 뒤 열면 자동으로 체크합니다."))
        col.addWidget(self.switch_row("auto_verify_astraxiom", "별의 선율 자동 체크", "통과 시 반응이 없으면 체크", tooltip_text="별의 선율 자동 체크: 가까이 지나갈 때 반응이 없으면 수집 완료로 기록합니다."))

        col.addSpacing(6)
        col.addWidget(label("완료 체크 기록 및 진행 초기화", "section"))
        progress = box(horizontal=True, spacing=8)
        self.undo = button("최근 완료 체크 취소", self.undo_auto)
        self.reset_daily = button("일일 상자 초기화", self.confirm_reset_daily)
        self.reset_daily.setToolTip("일일 보물상자 기록 초기화")
        self.reset_all_btn = button("전체 기록 초기화", self.confirm_reset_progress, "danger_btn")
        self.reset_all_btn.setToolTip("모든 지도 진행 기록 초기화")
        for b in (self.undo, self.reset_daily, self.reset_all_btn):
            b.setFixedHeight(30)
            progress.addWidget(b, 1)
        col.addLayout(progress)
        self.region_import_button = button("지역 탐험 기록 가져오기", self.open_region_import)
        self.region_import_button.setToolTip("게임 지역 탐험 완료 수를 대조하고 전부 완료된 지점만 가져옵니다.")
        col.addWidget(self.region_import_button)
        self.vibe_import_button = button("다른 오버레이 기록 가져오기 · Vibe", self.open_vibe_import)
        self.vibe_import_button.setToolTip("Vibe 완료 기록 JSON의 호환 지점을 검토하고 명시적 동의 후 가져옵니다. 원본은 변경하지 않습니다.")
        col.addWidget(self.vibe_import_button)

        tip = label(
            "안내: 자동 또는 단축키 완료 체크는 켜진 레이어의 미완료 지점에만 적용됩니다. 체크를 취소하면 해당 지점을 벗어나기 전에는 다시 자동 체크하지 않습니다.\n"
            "도구의 일일 보물상자 후보 기록은 매일 중국 표준시 04:00(한국 시각 05:00)에 자동으로 비워집니다. 진행 기록을 초기화해도 내 경로와 기능 설정은 유지됩니다.",
            "quiet",
        )
        tip.setWordWrap(True)
        col.addWidget(tip)
        col.addStretch()
        return page

    # =========================================================================
    # Tab 3: 画面 (In-Game Overlay Display — Map / Character / Sweep Helpers)
    # =========================================================================
    def display_page(self):
        page, col = self.panel(spacing=3)
        col.addLayout(self.page_header("화면", "게임 화면에 표시할 오버레이 알림과 길 안내 레이어를 설정합니다."))

        # Group 1: 地图显示
        col.addWidget(label("지도 표시", "section"))
        col.addWidget(self.switch_row("overlay_bigmap_enabled", "큰 지도 지점 실시간 표시", "M 키로 선택 지점 표시", tooltip_text="M 키로 큰 지도를 열면 선택한 필터의 지점을 표시합니다."))
        col.addWidget(self.switch_row("overlay_minimap_gps_enabled", "미니맵 경로 안내 화살표", "다음 경유 지점 안내", tooltip_text="왼쪽 위 미니맵의 화살표로 다음 경유 지점을 안내합니다."))

        self.lane_opacity_slider = slider = QSlider(Qt.Orientation.Horizontal)
        slider.setObjectName("minimap_lane_opacity")
        slider.setAccessibleName("경로 점선 투명도")
        slider.setToolTip("경로 점선의 투명도(15%~100%)")
        slider.setRange(15, 100)
        slider.setPageStep(5)
        slider.setFixedSize(96, 16)
        self.lane_opacity_value = label("", "quiet")
        self.lane_opacity_value.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.lane_opacity_value.setFixedWidth(36)
        slider.sliderPressed.connect(self._begin_opacity_drag)
        slider.sliderReleased.connect(self._end_opacity_drag)
        slider.valueChanged.connect(self._preview_opacity)
        col.addWidget(
            self.switch_row(
                "minimap_lane_enabled",
                "미니맵 경로 가이드선",
                "평행 경로 점선",
                extra_widgets=(slider, self.lane_opacity_value),
                tooltip_text="미니맵에 평행한 경로 점선 표시",
            )
        )
        col.addWidget(self.switch_row("show_routes", "기본 탐색 경로 표시", "큰 지도에 기본 탐색 경로를 표시합니다."))

        # Group 2: 周身引导
        col.addSpacing(3)
        col.addWidget(label("캐릭터 주변 안내", "section"))
        col.addWidget(self.switch_row("star_compass_enabled", "캐릭터 주변 방향 안내", "캐릭터 주변에 방향 안내 고리를 표시합니다."))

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

        kibo_row = self.switch_row("special_kibo_radar_enabled", "특수 키보 방향 알림", "방향·거리 표시 및 알림음", tooltip_text="특수 키보의 방향과 거리를 표시하고 작은 알림음을 재생합니다.")
        self.switches["special_kibo_radar_enabled"].setToolTip("위치 인식이 안정되면 키보의 방향과 거리를 표시하고 최초 감지 시 작은 알림음을 재생합니다.")
        col.addWidget(kibo_row)

        if is_enabled("free_follow_compass"):
            col.addWidget(self.switch_row("kibo_center_alert_enabled", "특수 키보 화면 중앙 알림", "최초 감지 시 화면 상단에 알림을 표시합니다."))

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
                col.addWidget(
                    self.switch_row(
                        "sweep_footprint_enabled",
                        "이동 기록 표시",
                        "지나간 곳 색칠",
                        extra_widgets=(self.sweep_radius, self.clear_sweep),
                        tooltip_text="탐색 이동 기록 표시: 지나간 지역을 자동으로 색칠합니다.",
                    )
                )
            if has_quiet:
                col.addWidget(self.switch_row("quiet_hud_enabled", "간결한 HUD", "화면 위쪽 가장자리의 상태 표시줄을 숨깁니다."))

        col.addStretch()
        return page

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

        self.key_buttons = {}
        for field, title in zip(
            DEFAULT_HOTKEYS,
            ("30m 이내의 가장 가까운 지점 완료 체크", "최근 자동 또는 단축키 완료 체크 취소", "현재 안내 중인 경유 지점 건너뛰기"),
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
            "• 웹 지도에서 경로 그리기: F9로 웹 지도를 열고 지점 종류를 필터링하거나 탐색 경로 구간을 선택하세요. 「경로 그리기」를 눌러 지점을 차례대로 추가할 수도 있습니다. 게임 화면으로 돌아가면 미니맵 화살표가 실시간으로 길을 안내합니다.\n"
            "• 게임 화면의 오버레이 조작: M으로 큰 지도를 연 후 F6을 누르면 왼쪽 클릭으로 지점을 추가하고 오른쪽 클릭으로 되돌릴 수 있습니다. F8은 마우스 선택 모드와 레이어 조작 항목을 전환합니다. 지도를 닫으면 클릭 통과 모드로 돌아갑니다.",
            "quiet",
        )
        guide.setWordWrap(True)
        col.addWidget(guide)
        col.addStretch()
        return page

    # =========================================================================
    # Tab 5: 档案与窗口 (Multi-Account Profiles + Native / Cloud / Remote Window)
    # =========================================================================
    def profile_page(self):
        page, col = self.panel(spacing=7)
        col.addLayout(self.page_header("프로필 및 창", "로컬 프로필별 기록 관리 및 대상 게임 창 선택"))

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

        col.addSpacing(6)
        col.addWidget(label("대상 창(로컬 클라이언트 / 클라우드 게임 / 원격 데스크톱)", "section"))
        modes = box(horizontal=True, spacing=6)
        self.capture_mode = combo("대상 창 선택 방식")
        self.capture_mode.addItem("로컬 자동 인식", "auto")
        self.capture_mode.setItemData(0, "로컬 클라이언트 · 자동 인식", Qt.ItemDataRole.ToolTipRole)
        self.capture_mode.addItem("원격 수동 선택", "manual")
        self.capture_mode.setItemData(1, "클라우드 게임 / 원격 데스크톱 · 수동 선택", Qt.ItemDataRole.ToolTipRole)
        self.capture_mode.setToolTip("로컬 클라이언트 자동 인식 또는 클라우드 게임 / 원격 데스크톱 수동 선택")
        self.capture_mode.activated[int].connect(self.select_mode)
        self.refresh_windows = button("창 목록 새로 고침", self.enumerate_windows)
        self.refresh_windows.setFixedHeight(28)
        self.pick_fg_btn = button("3초 뒤 현재 활성 창 지정", self.start_pick_foreground)
        self.pick_fg_btn.setFixedHeight(28)
        self.pick_fg_btn.setToolTip("전체 화면 원격 데스크톱이나 클라우드 게임에서 다른 창으로 전환할 때 화면이 최소화된다면, 이 버튼을 누른 뒤 바로 전체 화면으로 돌아가세요. 3초 후 활성 창을 대상으로 지정합니다.")
        modes.addWidget(self.capture_mode, 1)
        modes.addWidget(self.refresh_windows)
        modes.addWidget(self.pick_fg_btn)
        col.addLayout(modes)

        self.window_select = combo("클라우드 게임 대상 창 선택")
        self.window_select.activated[int].connect(self.bind_window)
        col.addWidget(self.window_select)

        self.capture_hint = label("", "quiet")
        self.capture_hint.setWordWrap(True)
        col.addWidget(self.capture_hint)

        # Local screen-sharing policy; not the account's target-window binding.
        if self.capture_preference is not None:
            col.addWidget(label("화면 공유 방식 (이 PC)", "section"))
            share_row = box(spacing=3)
            self.capture_visibility_select = combo("화면 공유 방식")
            self.capture_visibility_select.addItem("일반 PC용 (DXGI)", "pc")
            self.capture_visibility_select.addItem("원격 제어 · 오버레이가 안 보일 때 (WGC)", "moonlight")
            self.capture_visibility_select.setMinimumWidth(140)
            self.capture_visibility_select.setItemData(
                0, "일반 PC에서 직접 플레이할 때 권장합니다. Windows 10은 DXGI, Windows 11은 WGC를 사용하며 오버레이는 화면 공유에서 제외됩니다.",
                Qt.ItemDataRole.ToolTipRole,
            )
            self.capture_visibility_select.setItemData(
                1, "원격 제어·화면 공유에서 오버레이가 안 보일 때 선택하세요. WGC로 게임 창을 인식합니다. Windows 10의 노란 테두리는 정상입니다.",
                Qt.ItemDataRole.ToolTipRole,
            )
            self.capture_visibility_select.setToolTip(
                "일반 PC에서 직접 플레이하거나 원격 화면에 오버레이가 보이지 않을 때 선택하세요. 설정은 이 PC에 저장되며 변경 후 재시작이 필요합니다."
            )
            self.capture_visibility_select.setCurrentIndex(
                self.capture_visibility_select.findData(self.capture_preference.selected_mode)
            )
            self.capture_visibility_hint = label("", "quiet")
            self.capture_visibility_hint.setWordWrap(True)
            share_row.addWidget(self.capture_visibility_select)
            share_row.addWidget(self.capture_visibility_hint)
            col.addLayout(share_row)
            self._refresh_capture_visibility_hint()
            self.capture_visibility_select.activated[int].connect(self._select_capture_visibility)

        tip = label("안내: 클라우드 게임은 1080P 화질과 F11 전체 화면을 권장합니다. 전체 화면 원격 데스크톱은 「3초 뒤 현재 활성 창 지정」을 사용할 수 있습니다.", "gold")
        tip.setWordWrap(True)
        col.addWidget(tip)
        col.addStretch()

        self._profile_items = self._capture_state = None
        self._pick_fg_remaining = 0
        self._pick_fg_timer = QTimer(self)
        self._pick_fg_timer.setInterval(1000)
        self._pick_fg_timer.timeout.connect(self._tick_pick_foreground)
        return page

    def _refresh_capture_visibility_hint(self):
        pref = self.capture_preference
        current = "원격 제어·화면 공유용 (WGC)" if pref.allow_capture else "일반 PC용 (DXGI)"
        text = f"현재: {current}"
        if pref.restart_required:
            text += " · 변경 후 재시작 필요"
        if pref.explicit_mode is not None:
            text += " · 실행 옵션 우선 적용 중; 일반 실행 시 저장 설정 적용"
        self.capture_visibility_hint.setText(text)

    def _select_capture_visibility(self, idx):
        pref = self.capture_preference
        mode = self.capture_visibility_select.itemData(idx)
        try:
            pref.select(mode)
        except (OSError, ValueError):
            blocker = QSignalBlocker(self.capture_visibility_select)
            self.capture_visibility_select.setCurrentIndex(
                self.capture_visibility_select.findData(pref.selected_mode)
            )
            del blocker
            self.capture_visibility_hint.setText("설정 저장 실패 · 기존 설정 유지")
            return
        self._refresh_capture_visibility_hint()

    # =========================================================================
    # Tab 6: 关于 (Version, Author, Anti-Resale, Privacy & Diagnostics)
    # =========================================================================
    def about_page(self):
        page, col = self.panel(spacing=5)
        self.update_feedback = label("", "quiet")
        col.addLayout(self.page_header("정보", "", (self.update_feedback,)))

        version = box(horizontal=True, spacing=6)
        self.version_label = label(f"{meta.APP_DISPLAY_NAME} {meta.APP_VERSION}", "row_name")
        self.version_label.setToolTip(f"엔진 {meta.ENGINE_VERSION}")
        version.addWidget(self.version_label)
        version.addStretch()
        self.changelog_btn = button("업데이트 기록", self.show_release_notes, "update")
        self.changelog_btn.setFixedHeight(25)
        version.addWidget(self.changelog_btn)
        self.update_btn = button("업데이트 확인", self.check_update, "update")
        self.update_btn.setFixedHeight(25)
        version.addWidget(self.update_btn)
        col.addLayout(version)

        col.addSpacing(2)
        col.addWidget(label("제작자 및 커뮤니티", "section"))
        col.addWidget(label(f"{meta.AUTHOR_NAME}  ·  {meta.QQ_GROUP_DISPLAY_NAME}", "quiet"))
        col.addWidget(label(meta.KOREAN_TRANSLATION_CREDIT, "quiet"))
        author_actions = box(horizontal=True, spacing=8)
        bili_btn = button("Bilibili 홈페이지", lambda: QDesktopServices.openUrl(QUrl(meta.RELEASE_URL)))
        bili_btn.setFixedHeight(27)
        self._copy_qq_btn = button(f"QQ 그룹 번호 복사 {meta.QQ_GROUP_NUMBER}", self._copy_qq_group)
        self._copy_qq_btn.setFixedHeight(27)
        author_actions.addWidget(bili_btn, 1)
        author_actions.addWidget(self._copy_qq_btn, 1)
        col.addLayout(author_actions)

        warn = label(meta.ANTI_RESALE_NOTICE_KO, "gold")
        warn.setWordWrap(True)
        warn.setStyleSheet("color: #E5B85C; font-weight: bold;")
        col.addWidget(warn)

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
            col.addWidget(label("공유 경로 창작마당 접근", "section"))
            access_row = box(horizontal=True, spacing=6)
            self.workshop_access_select = combo("공유 경로 창작마당 접근")
            self.workshop_access_select.setMinimumWidth(175)
            self.workshop_access_select.addItem("사용 안 함", "off")
            self.workshop_access_select.addItem("공개 경로 열람", "public")
            self.workshop_access_select.addItem("내 경로 공유 허용", "share")
            self.workshop_access_select.setToolTip(
                "공개 열람은 IP와 검색어가 서버에 전달됩니다. 공유 허용은 설치 식별자와 직접 공유한 경로 정보를 보냅니다."
            )
            self.workshop_access_select.setCurrentIndex(self.workshop_access_select.findData(pref.mode))
            self.workshop_access_hint = label("", "quiet")
            self.workshop_access_hint.setWordWrap(True)
            access_row.addWidget(self.workshop_access_select)
            access_row.addWidget(self.workshop_access_hint, 1)
            col.addLayout(access_row)
            self._refresh_workshop_access_hint()
            self.workshop_access_select.activated[int].connect(self._select_workshop_access)

        col.addSpacing(2)
        col.addWidget(label("문제 진단 및 로그", "section"))
        choices = box(horizontal=True, spacing=8)
        for key, title in (
            ("debug_verbose_log", "상세 디버그 로그"),
            ("debug_attach_crops", "비식별 인식 이미지 첨부"),
            ("auto_check_update", "시작 시 업데이트 확인"),
        ):
            check = DiagnosticCheck(title)
            check.setProperty("diagnostic", True)
            check.setObjectName(key)
            check.setCursor(Qt.CursorShape.PointingHandCursor)
            check.clicked.connect(partial(self.set_option, key))
            self.switches[key] = check
            choices.addWidget(check)
        choices.addStretch()
        self.switches["auto_check_update"].setToolTip(
            "실행 후 새 버전을 알리기 위해 버전 확인 서비스에 버전 번호와 이 PC에서 생성한 무작위 익명 식별 번호만 보냅니다. 체크를 해제하면 업데이트 확인을 끕니다."
        )
        col.addLayout(choices)

        logs = box(horizontal=True, spacing=8)
        self.export_btn = button("진단 로그 내보내기", self.export_logs)
        self.export_btn.setFixedHeight(28)
        open_log_btn = button("로그 폴더 열기", self.open_logs)
        open_log_btn.setFixedHeight(28)
        logs.addWidget(self.export_btn, 1)
        logs.addWidget(open_log_btn, 1)
        col.addLayout(logs)
        col.addStretch()
        return page

    def _refresh_workshop_access_hint(self):
        pref = workshop_client.local_access()
        message = {"off": "외부 연결 차단", "public": "열람만 · 식별자 전송 안 함",
                   "share": "직접 공유 허용 · 식별자 전송 가능"}[pref.effective_mode]
        self.workshop_access_hint.setText(message + " · 웹 지도 새로고침")

    def _select_workshop_access(self, idx):
        pref = workshop_client.local_access()
        mode = self.workshop_access_select.itemData(idx)
        def restore():
            blocker = QSignalBlocker(self.workshop_access_select)
            self.workshop_access_select.setCurrentIndex(self.workshop_access_select.findData(pref.mode))
            del blocker
        if mode == "share" and pref.mode != "share":
            answer = QMessageBox.question(
                self, "내 경로 공유 허용",
                "원본 제작자의 서버로 설치 식별자, 직접 입력한 작성자명 및 공유할 경로가 전송될 수 있습니다. "
                "공유·내 경로 관리 메뉴가 활성화됩니다. 허용하시겠습니까?",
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
            QMessageBox.warning(self, "경로 점선 투명도 저장 실패", meta.display_error_text(str(error)))

    def make_switch(self, key, title, large=False):
        widget = Switch(title, large)
        widget.setObjectName(key)
        widget.clicked.connect(lambda checked: self.set_option(key, checked))
        self.switches[key] = widget
        return widget

    def set_option(self, key, value):
        try:
            with self.db.profile_access():
                if key not in MODULE_DEFAULTS or self._displayed_revision == self.db.profile_revision:
                    self.db.update_filters(**{key: value})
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
        try:
            action(*args, **kwargs)
        except (OSError, ValueError, IndexError) as error:
            QMessageBox.warning(self, "작업을 완료하지 못했습니다.", meta.display_error_text(str(error)))
            self.last_version = -1
        self.refresh()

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

    def open_region_import(self):
        from .region_import_dialog import RegionImportDialog
        try:
            dialog = RegionImportDialog(self.db, self)
            dialog.exec()
        except (OSError, ValueError, TypeError) as error:
            QMessageBox.warning(self, "지역 탐험 기록 가져오기", str(error))
        self.refresh()

    def open_public_route_catalog(self):
        from .public_route_catalog_dialog import PublicRouteCatalogDialog
        def exact_preset_alias(route_id, name):
            record = _PRESET_LABELS_KO.get(route_id)
            return record[2] if record is not None and name == record[0] else name
        def imported(snapshot):
            self.last_version = -1
            self.refresh()
        dialog = PublicRouteCatalogDialog(self, preset_alias=exact_preset_alias,
                                          gps=self.gps, on_imported=imported)
        dialog.exec()

    def open_vibe_import(self):
        from .vibe_import_dialog import VibeImportDialog
        VibeImportDialog(self.db, self).exec()
        self.refresh()

    def confirm_reset_progress(self):
        answer = QMessageBox.question(
            self,
            "모든 지도 진행 기록 초기화",
            "현재 로컬 프로필의 모든 지역 지점 완료 기록, 미완료 표시, 완료 체크 이력을 초기화할까요?\n"
            "이 작업은 되돌릴 수 없습니다. 레이어 설정, 기능 스위치, 내 경로는 유지됩니다.",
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

    def activate_preset(self, key):
        def activate():
            state = self.gps.load_preset_route(*key)
            if self.engine:
                self.engine.push_toast("길 안내 시작", f"{snapshot_route_label(state)} · {len(state.waypoints)}개 지점", kind="gps_step")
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
        dialog.setText(f"새 프로필로 가져올까요, 아니면 「{self.profile_select.currentText()}」의 진행 기록과 설정을 덮어쓸까요?")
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

    def start_pick_foreground(self):
        if self._pick_fg_timer.isActive():
            self._stop_pick_foreground()
            self.capture_hint.setText("활성 창 지정을 취소했습니다.")
            return
        self._pick_fg_remaining = 3
        self.pick_fg_btn.setText("대상 화면으로 돌아가세요 (3초)")
        self.capture_hint.setText("지금 전체 화면 원격 데스크톱 또는 클라우드 게임으로 돌아가세요. 3초 후 당시 활성 창을 지정합니다…")
        self._pick_fg_timer.start()

    def _tick_pick_foreground(self):
        self._pick_fg_remaining -= 1
        if self._pick_fg_remaining > 0:
            self.pick_fg_btn.setText(f"대상 화면으로 돌아가세요 · {self._pick_fg_remaining}s")
            return
        self._stop_pick_foreground()
        item = DesktopGameWindowCapture.capture_foreground_candidate()
        if not item:
            self.capture_hint.setText("선택 가능한 활성 창을 감지하지 못했습니다(3초 안에 게임 또는 원격 데스크톱 창으로 돌아갔는지 확인하세요).")
            return
        self._capture_state = None
        self.last_version = -1
        self.route_action(
            partial(
                self.db.update_filters,
                capture_mode="manual",
                capture_target_hwnd=item["hwnd"],
                capture_target_title=item["title"],
                capture_target_class=item["class_name"],
            )
        )
        if self.engine is not None:
            self.engine.push_toast("대상 창 지정 완료", item["title"], kind="info")
        self.capture_hint.setText(f"지정된 창: {item['title']}")

    def bind_window(self, idx):
        self._stop_pick_foreground()
        item = self.window_select.itemData(idx)
        if item:
            self._capture_state = None
            self.last_version = -1
            self.route_action(
                partial(
                    self.db.update_filters,
                    capture_mode="manual",
                    capture_target_hwnd=item["hwnd"],
                    capture_target_title=item["title"],
                    capture_target_class=item["class_name"],
                )
            )

    def _should_schedule_startup_notes(self, override):
        if not self.db.should_show_release_notes(meta.APP_VERSION):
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
        try:
            self.db.mark_release_notes_seen(meta.APP_VERSION)
        except (ValueError, OSError):
            pass

    def _show_startup_release_notes(self):
        if self.release_dialog is not None or not self.isVisible():
            return None
        if not self.db.should_show_release_notes(meta.APP_VERSION):
            return None
        entry = meta.get_release_note_ko(meta.APP_VERSION)
        body = meta.format_release_notes_ko(version=meta.APP_VERSION, include_header=False) or meta.format_release_notes_ko()
        subtitle = ""
        if entry:
            parts = [str(entry.get("date", "")).strip(), str(entry.get("title", "")).strip()]
            subtitle = " · ".join(p for p in parts if p)
        return self._open_release_dialog(
            window_title=f"{meta.APP_DISPLAY_NAME} {meta.APP_VERSION} 업데이트 안내",
            heading=f"{meta.APP_DISPLAY_NAME} 업데이트 완료: {meta.APP_VERSION}",
            subtitle=subtitle,
            body=body,
            mode="whats_new",
            on_dismiss=self._mark_current_notes_seen,
        )

    def show_release_notes(self):
        self.startup_notes_timer.stop()
        body = meta.format_release_notes_ko() or f"{meta.APP_VERSION} 업데이트 설명 없음."
        on_dismiss = self._mark_current_notes_seen if self.db.should_show_release_notes(meta.APP_VERSION) else None
        return self._open_release_dialog(
            window_title=f"{meta.APP_DISPLAY_NAME} 업데이트 기록",
            heading=f"업데이트 기록（현재 버전 {meta.APP_VERSION}）",
            subtitle="내장된 업데이트 기록을 최신 버전부터 표시합니다.",
            body=body,
            mode="history",
            on_dismiss=on_dismiss,
        )

    def _open_download_url(self):
        if self.download_url and self.db.auto_check_update:
            QDesktopServices.openUrl(QUrl(self.download_url))

    def show_update_available_dialog(self):
        if not (self.download_url and self.db.auto_check_update):
            return None
        version = self.available_version or "새 버전"
        body = self.available_changelog or "새 버전이 출시되었습니다. 아래 「다운로드 페이지 열기」에서 최신 배포본을 받으세요."
        return self._open_release_dialog(
            window_title=f"새 버전 출시: {version}",
            heading=f"새 버전 출시: {version}",
            subtitle=f"현재 버전 {meta.APP_VERSION}",
            body=body,
            mode="update_available",
            on_download=self._open_download_url,
        )

    def open_update(self):
        return self.show_update_available_dialog()

    def check_update(self, *, automatic=False):
        if not automatic:
            self.startup_check.stop()
        if not self.db.auto_check_update:
            if not automatic:
                self.update_feedback.setText("업데이트 확인 꺼짐")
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
        if result.status == "available" and self.db.auto_check_update:
            self.download_url = result.download_url
            self.available_version = result.version
            self.available_changelog = result.changelog
            caption = f"새 버전 출시: {result.version}"
            text_width = (
                PANEL_WIDTH
                - self.version_label.sizeHint().width()
                - self.changelog_btn.sizeHint().width()
                - 36
            )
            self.update_btn.setText(
                self.update_btn.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight, text_width)
            )
            self.update_btn.setObjectName("release")
            self.update_btn.setToolTip(caption)
            self.update_btn.style().polish(self.update_btn)
            self.update_chip.setText(f"★ 새 버전 {result.version}")
            self.update_chip.setToolTip(f"{caption} · 업데이트 내용 및 다운로드 보기")
            self.update_chip.show()
            first_note = next(
                (ln.lstrip("•- ").strip() for ln in (result.changelog or "").splitlines() if ln.strip()),
                "오른쪽 버튼에서 업데이트 설명을 확인하고 배포본을 받으세요.",
            )
            self.banner_title.setText(f"★ 새 버전 출시: {result.version}")
            self.banner_summary.setText(
                self.banner_summary.fontMetrics().elidedText(first_note, Qt.TextElideMode.ElideRight, 260)
            )
            self.banner_summary.setToolTip(first_note)
            self.update_banner.show()
            if len(self.nav) > 6:
                self.nav[6].setText("정보   ● 새 버전")
            if getattr(self, "tray_update_action", None) is not None:
                self.tray_update_action.setText(f"★ 새 버전 출시: {result.version} (내용 및 다운로드)")
                self.tray_update_action.setVisible(True)
                self.tray_update_sep.setVisible(True)
            self.update_feedback.clear()
        elif self.update_manual:
            message = {"current": f"최신 버전 사용 중: {meta.APP_VERSION}", "disabled": "업데이트 확인 꺼짐"}
            self.update_feedback.setText(message.get(result.status, "확인하지 못했습니다. 잠시 후 다시 시도하세요."))
        self.update_manual = False

    def export_logs(self):
        try:
            path = diagnostics.export_diagnostics_zip()
        except (OSError, RuntimeError) as error:
            QMessageBox.warning(self, "진단 로그 내보내기 실패", meta.display_error_text(str(error)))
            return
        self.export_btn.setText("진단 파일 내보내기 완료 ✓")
        QTimer.singleShot(2400, lambda: self.export_btn.setText("진단 로그 내보내기"))
        if self.tray is not None and not self.isVisible():
            self.tray.showMessage(meta.APP_DISPLAY_NAME, f"내보내기 완료: {path.name}")
        try:
            diagnostics.reveal_zip(path)
        except OSError:
            QMessageBox.information(self, "진단 파일 저장 완료", str(path))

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
            for key, control in self.key_buttons.items():
                if not control.isChecked():
                    control.setText(filters[key])
            session = diagnostics.current()
            if session:
                filters["debug_verbose_log"] = session.verbose
            for key, toggle in self.switches.items():
                toggle.setChecked(filters.get(key, False))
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
                self.update_chip.setText("새 버전 알림")
                self.update_chip.hide()
                self.update_banner.hide()
                if len(self.nav) > 6:
                    self.nav[6].setText(TABS[6])
                if getattr(self, "tray_update_action", None) is not None:
                    self.tray_update_action.setVisible(False)
                    self.tray_update_sep.setVisible(False)
                self.update_btn.setText("업데이트 확인")
                self.update_btn.setToolTip("")
                self.update_btn.setObjectName("update")
                self.update_btn.style().polish(self.update_btn)
                self.update_feedback.clear()
            for key, toggle in self.groups.items():
                toggle.setChecked(key in filters["active_groups"])
            species = filters["selected_kibo_species"]
            self.kibo_status.setText(f"선택: {len(species)}종" if species else "선택 안 함")
            self.kibo_status.setToolTip(" / ".join(self.db.kibo_display_label(raw) for raw in species) if species else "웹 지도에서 키보 종류를 선택하세요.")
            self.kibo_status.setVisible(True)
            self.kibo_reset.setVisible(bool(species))
            collect_items = filters.get("selected_collect_items", [])
            collect_mode = filters.get("collect_display_mode", "points")
            self.collect_status.setText(f"선택: {len(collect_items)}종" if collect_items else "선택 안 함")
            self.collect_status.setToolTip("、".join(collect_items) if collect_items else "웹 지도에서 채집물 종류를 선택하세요.")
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
        if gps.gps_version != self.last_gps:
            self.route_select.clear()
            routes = [(gps.route_id, snapshot_route_label(gps), len(gps.waypoints), gps.route_name)]
            routes.extend((r.route_id, runtime_route_label(r.route_id, r.name, r.preset_origin, r.area_id), len(r.waypoints), r.name) for r in gps.saved_routes)
            for route_id, name, count, raw_name in routes:
                # Compact translated bundled presets only. User-entered names are unchanged.
                compact = name.removeprefix("기본 경로 · ") if name != raw_name else name
                full_label = f"{name} · {count}개 지점"
                self.route_select.addItem(f"{compact} · {count}개 지점", route_id)
                self.route_select.setItemData(self.route_select.count() - 1, full_label, Qt.ItemDataRole.ToolTipRole)
            self.route_select.setToolTip(self.route_select.itemData(0, Qt.ItemDataRole.ToolTipRole) or "")
            has_wp = bool(gps.waypoints)
            self.restart.setEnabled(has_wp)
            self.skip.setEnabled(gps.active)
            self.replay.setEnabled(has_wp)
            count = len(gps.waypoints)
            if hasattr(self, "rename_btn"):
                self.rename_btn.setEnabled(count > 0)
            status = "완료" if gps.completed else f"진행: {gps.active_idx + 1}/{count} 지점"
            if hasattr(self, "reverse_btn"):
                self.reverse_btn.setEnabled(count >= 2)
                if gps.route_reversed:
                    status += " · 역방향"
            text = f"{snapshot_route_label(gps)}  ·  {status}" if count else "안내 중인 경로가 없습니다. 위에서 기본 경로나 내 경로를 선택하세요."
            width = PANEL_WIDTH - 16
            if hasattr(self, "segment_select"):
                self.segment_select.setVisible(gps.segmented)
                self.segment_select.clear()
                if gps.segmented:
                    from .modules.route_segments import segment_summaries
                    for section in segment_summaries(gps.waypoints):
                        sid = section["segment_id"]
                        self.segment_select.addItem(f"{sid + 1}번 구간({section['count']}개 지점)", sid)
                    self.segment_select.setCurrentIndex((gps.target or gps.waypoints[-1]).segment_id)
                    width -= self.segment_select.width() + 8
            self.current_route.setText(
                self.current_route.fontMetrics().elidedText(text, Qt.TextElideMode.ElideMiddle, width)
            )
            self.current_route.setToolTip(text)
            self.delete.setEnabled(has_wp)
            self.last_gps = gps.gps_version

        snap = self.engine.get_snapshot() if self.engine else None
        info = self.gpu_info()
        bound = bool(snap and snap.window_found)
        locked = bound and (snap.big_map_view is not None or snap.player_known)
        manual = self.db.capture_mode == "manual"

        if self.badge.property("bound") != bound:
            self.badge.setProperty("bound", bound)
            self.badge.style().polish(self.badge)

        if not self.db.overlay_enabled:
            self.badge.setText("◌ 오버레이 일시정지")
            self.heading.setText("오른쪽 전체 스위치를 켜면 다시 추적합니다.")
        elif info.get("error"):
            self.badge.setText("◌ 오버레이 오류")
            self.heading.setText("GPU 오버레이가 시작되지 않았습니다 · 웹 지도는 계속 사용할 수 있습니다.")
            self.heading.setToolTip(meta.display_error_text(str(info["error"])))
        elif locked:
            fps = info.get("fps", 0)
            fps_txt = f" · {fps:.0f} FPS" if fps else ""
            self.badge.setText(f"● 지역 인식 완료: {area_label(snap.active_area_id, snap.active_area_name)}")
            self.heading.setText(("원격 데스크톱 / 클라우드 게임 추적 중" if manual else "로컬 클라이언트 · 165Hz 실시간 추적") + fps_txt)
        elif bound:
            self.badge.setText("● 게임 창 연결됨")
            self.heading.setText("원격 데스크톱 / 클라우드 게임 창 지정됨 · 지도 화면 대기" if manual else "로컬 클라이언트 창 지정됨 · 지도 인식 중")
        else:
            self.badge.setText("◌ 대상 창 대기 중" if manual else "◌ 게임 창 대기 중")
            self.heading.setText("클라우드 게임 / 원격 데스크톱 수동 창 지정" if manual else "로컬 클라이언트 자동 인식 · D3D11 165Hz")
