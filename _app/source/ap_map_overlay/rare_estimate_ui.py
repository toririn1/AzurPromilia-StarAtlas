"""Qt bridge and local review UI for rare estimates. No capture or polling."""
from collections import deque
from datetime import datetime
from functools import lru_cache
import threading

from PyQt6.QtCore import QObject, QPointF, QRectF, Qt, pyqtSignal, pyqtSlot
from PyQt6.QtGui import QColor, QImage, QPainter, QPen, QPolygonF
from PyQt6.QtWidgets import (QCheckBox, QDialog, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QMessageBox, QPushButton, QVBoxLayout)

from . import rare_estimates as model

LABELS = {"unknown": "미확인", "true": "실제 이로치", "false": "오인식"}
COLORS = {"unknown": "#FFD373", "true": "#61E8BC", "false": "#A6B0BE"}


@lru_cache(maxsize=3)
def marker_image(status):
    """Original small, local symbol. The diamond denotes an estimate."""
    image = QImage(32, 32, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(0)
    p = QPainter(image)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#18232D"), 3))
    p.setBrush(QColor(COLORS[status]))
    p.drawPolygon(QPolygonF([QPointF(16, 3), QPointF(29, 16),
                            QPointF(16, 29), QPointF(3, 16)]))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#18232D"))
    p.drawEllipse(QPointF(16, 16), 3, 3)
    p.end()
    return image


class RareEstimateBridge(QObject):
    wake = pyqtSignal()
    changed = pyqtSignal()

    def __init__(self, db):
        super().__init__()
        self.db = db
        self._lock = threading.Lock()
        self._pending = deque()
        self._wake_pending = False
        self._key = None
        self._attempted_key = None
        self._records = ()
        self._map_records = ()
        self._visible = True
        self.error = None
        self.wake.connect(self._drain, Qt.ConnectionType.QueuedConnection)
        self.reload_profile()

    def reload_profile(self):
        """Call on the UI thread after an explicit profile switch."""
        attempted = None
        try:
            key = model.profile_key(self.db)
            attempted = key
            records, visible = model.load(model.store_path(self.db, key), self.db.areas)
            error = None
        except (OSError, ValueError) as exc:
            key, records, visible, error = None, (), True, str(exc)
        with self._lock:
            self._key, self._records, self._visible, self.error = key, records, visible, error
            self._attempted_key = attempted
            self._map_records = tuple(r for r in records if r.status != "false")
        self.changed.emit()

    def post(self, key, candidate):
        """Capture-thread entry. Bounded queue, no disk or UI work."""
        with self._lock:
            if len(self._pending) >= 16:
                return False
            self._pending.append((key, candidate))
            wake = not self._wake_pending
            self._wake_pending = True
        if wake:
            self.wake.emit()
        return True

    @pyqtSlot()
    def _drain(self):
        with self._lock:
            pending = tuple(self._pending)
            self._pending.clear()
            self._wake_pending = False
        try:
            current = model.profile_key(self.db)
        except ValueError:
            current = None
        if current != self._attempted_key:
            self.reload_profile()
        for key, candidate in pending:
            if key != self._key:
                continue
            try:
                records, added = model.merge(self._records, candidate, self.db.areas)
                if added:
                    self._commit(records, self._visible)
            except (OSError, ValueError) as exc:
                self.error = str(exc)
                self.changed.emit()

    def snapshot(self):
        """Thread-safe immutable snapshot. Never expose another profile's data."""
        try:
            key = model.profile_key(self.db)
        except ValueError:
            return ()
        with self._lock:
            wake = key != self._attempted_key and not self._wake_pending
            if wake:
                self._wake_pending = True
            records = self._map_records if key == self._key and self._visible else ()
        if wake:
            self.wake.emit()
        return records

    def _commit(self, records, visible):
        key = self._key
        if key is None or key != model.profile_key(self.db):
            raise ValueError("프로필이 변경되었거나 추정 기록을 읽을 수 없습니다.")
        model.save(model.store_path(self.db, key), records, visible)
        with self._lock:
            self._records, self._visible, self.error = records, visible, None
            self._map_records = tuple(r for r in records if r.status != "false")
        self.changed.emit()

    def review(self, record_id, status=None, *, delete=False):
        if not any(r.id == record_id for r in self._records):
            raise ValueError("추정 기록을 찾을 수 없습니다.")
        if not delete and status not in model.STATUSES:
            raise ValueError("판정이 올바르지 않습니다.")
        from dataclasses import replace
        records = tuple(replace(r, status=status) if r.id == record_id else r
                        for r in self._records if not (delete and r.id == record_id))
        self._commit(records, self._visible)

    def set_visible(self, visible):
        self._commit(self._records, bool(visible))


class RareEstimateDialog(QDialog):
    def __init__(self, bridge, parent=None):
        super().__init__(parent)
        self.bridge = bridge
        try:
            key = model.profile_key(bridge.db)
        except ValueError:
            key = None
        if key != bridge._attempted_key:
            bridge.reload_profile()
        self.setWindowTitle("이로치 추정 기록")
        self.resize(470, 380)
        layout = QVBoxLayout(self)
        info = QLabel("마름모는 이로치 추정 위치입니다. 실제 등장이나 수집 완료를 확정하지 않습니다. 오인식으로 표시하면 지도에서 숨깁니다.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.visible = QCheckBox("지도에 이로치 추정 표시")
        layout.addWidget(self.visible)
        self.list = QListWidget()
        layout.addWidget(self.list)
        actions = QHBoxLayout()
        self.buttons = []
        for title, status, delete in (("실제 이로치", "true", False), ("오인식", "false", False),
                                      ("미확인으로", "unknown", False), ("삭제", None, True)):
            button = QPushButton(title)
            button.clicked.connect(lambda checked=False, s=status, d=delete: self._review(s, d))
            actions.addWidget(button)
            self.buttons.append(button)
        layout.addLayout(actions)
        self.message = QLabel()
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        layout.addWidget(close)
        self.visible.toggled.connect(self._visible)
        self.list.currentItemChanged.connect(self._selection)
        bridge.changed.connect(self.refresh)
        self.refresh()

    def refresh(self):
        try:
            current_key = model.profile_key(self.bridge.db)
        except ValueError:
            current_key = None
        if current_key != self.bridge._attempted_key:
            self.bridge.reload_profile()
            return
        selected = self.list.currentItem()
        selected_id = selected.data(Qt.ItemDataRole.UserRole) if selected else None
        self.visible.blockSignals(True)
        self.visible.setChecked(self.bridge._visible)
        self.visible.blockSignals(False)
        self.list.clear()
        for r in reversed(self.bridge._records):
            area = self.bridge.db.areas[r.area]
            name = getattr(area, "name", str(r.area))
            stamp = datetime.fromtimestamp(r.timestamp).strftime("%Y-%m-%d %H:%M")
            item = QListWidgetItem(f"{LABELS[r.status]} · {name} · {stamp} · ({r.x:.0f}, {r.y:.0f})")
            item.setData(Qt.ItemDataRole.UserRole, r.id)
            self.list.addItem(item)
            if r.id == selected_id:
                self.list.setCurrentItem(item)
        if self.list.currentRow() < 0 and self.list.count():
            self.list.setCurrentRow(0)
        self.message.setText(self.bridge.error or f"최대 {model.MAX_RECORDS}개 · 가까운 최근 재감지는 하나로 묶습니다.")
        self._selection()

    def _selection(self, *args):
        for button in self.buttons:
            button.setEnabled(self.list.currentItem() is not None and self.bridge._key is not None)

    def _visible(self, value):
        try:
            self.bridge.set_visible(value)
        except (OSError, ValueError) as exc:
            self.visible.blockSignals(True)
            self.visible.setChecked(self.bridge._visible)
            self.visible.blockSignals(False)
            self.message.setText(str(exc))

    def _review(self, status, delete):
        item = self.list.currentItem()
        if item is None:
            return
        if delete and QMessageBox.question(self, "추정 기록 삭제", "선택한 추정 기록만 삭제할까요?") != QMessageBox.StandardButton.Yes:
            return
        try:
            self.bridge.review(item.data(Qt.ItemDataRole.UserRole), status, delete=delete)
        except (OSError, ValueError) as exc:
            self.message.setText(str(exc))
