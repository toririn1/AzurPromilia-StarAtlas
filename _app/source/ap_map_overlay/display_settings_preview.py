"""Static display-settings examples. CPU Qt raster only; no live state or GPU engine."""
import logging
from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import QPointF, Qt
from PyQt6.QtGui import QColor, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QLabel, QVBoxLayout, QWidget

from .semantic_alert import semantic_event
from .toast_display import alert_metrics, card_lines, offer_event, select_events


def lane_preview():
    """Schematic: solid GPS guide between two parallel departure boundaries."""
    pix = QPixmap(128, 80)
    pix.setDevicePixelRatio(2)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(QPen(QColor("#526773"), 1))
    p.setBrush(QColor("#17262F"))
    p.drawRoundedRect(1, 1, 62, 38, 5, 5)
    p.setPen(QPen(QColor("#D2E0E6"), 1.4, Qt.PenStyle.DashLine))
    for x in (20, 44):
        p.drawLine(QPointF(x, 5), QPointF(x, 35))
    p.setPen(QPen(QColor("#82CDB9"), 2))
    p.drawLine(QPointF(32, 34), QPointF(32, 7))
    p.drawLine(QPointF(32, 7), QPointF(28, 12))
    p.drawLine(QPointF(32, 7), QPointF(36, 12))
    p.end()
    view = QLabel()
    view.setPixmap(pix)
    view.setAccessibleName("실선 길 안내와 양옆 평행 점선의 개념도")
    view.setToolTip("실선: 다음 지점 길 안내 / 점선: 경로 이탈 안내")
    return view


def radar_preview():
    """Show the already bundled matching template, not an official species ID."""
    path = Path(__file__).resolve().parent / "static" / "assets" / "special_kibo_compass.png"
    view = QLabel()
    pix = QPixmap(str(path))
    if not pix.isNull():
        pix = pix.scaled(64, 64, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
        pix.setDevicePixelRatio(2)
        view.setPixmap(pix)
    view.setAccessibleName("현재 감지하는 미니맵 아이콘의 템플릿")
    view.setToolTip("이 모양의 미니맵 아이콘을 감지합니다. 개별 종이나 알을 식별하지 않습니다.")
    return view


class _PreviewBaker:
    """Minimal in-memory adapter for the production CPU card rasterizer."""
    def __init__(self):
        self.atlas = SimpleNamespace(entries={})
        self.images = []

    def bake_custom_pill(self, key, image):
        self.images.append(image)
        entry = (0., 0., 1., 1., image.width(), image.height())
        self.atlas.entries[key] = entry
        return entry


class _ToastExample(QWidget):
    """Populate only on first visibility; the controller can start without GPU imports."""
    def __init__(self, mode):
        super().__init__()
        self.mode = mode
        self._built = False
        self.cards = QVBoxLayout(self)
        self.cards.setContentsMargins(0, 0, 0, 0)
        self.cards.setSpacing(3)
        self.cards.setAlignment(Qt.AlignmentFlag.AlignTop)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._built:
            self._built = True
            self._populate()

    def _populate(self):
        events = (
            {"kind": "gps_step", "title": "다음 지점"},
            {"kind": "auto_done", "title": "완료: 보물상자", "item_name": "보물상자",
             "category": "chest", "distance_m": 12.0},
        )
        # Replay the synthetic sequence through the actual one-slot reducer.
        # Preview must not promise two simultaneous ordinary notifications.
        active = []
        for t, event in enumerate(events, start=1):
            example = dict(event, created_mono=float(t), ts=float(t))
            active = offer_event(active, example, self.mode, mono_now=float(t), wall_now=float(t), ttl=4.5)
        selected = select_events(active, self.mode)
        if not selected:
            empty = QLabel("알림 카드 없음")
            empty.setObjectName("quiet")
            empty.setMinimumHeight(44)
            self.cards.addWidget(empty)
            return

        # Reuse the actual CPU card paint function, never an overlay instance.
        # The optional preview must not prevent normal/compat controller use.
        try:
            from .gpu_overlay_controller import D3D11FrameLockedOverlay
            dpr = self.devicePixelRatioF()
            metrics = alert_metrics(round(1920*dpr), round(1080*dpr), dpr)
            baker = _PreviewBaker()
            fixture = SimpleNamespace(auto_history=(), done_map={})
            rasters = []
            for event in reversed(selected):
                semantic = semantic_event(event, fixture, self.mode)
                lines = card_lines(event, "brief") if semantic is None else (semantic[0],)
                D3D11FrameLockedOverlay._alert_card_sprite(
                    baker, lines, event["kind"], metrics, semantic=semantic)
                pix = QPixmap.fromImage(baker.images[-1])
                pix.setDevicePixelRatio(dpr)
                description = " · ".join(x for x in
                    (semantic[0], semantic[1], semantic[4]) if x) if semantic else lines[0]
                rasters.append((pix,description))
        except Exception as error:
            logging.getLogger(__name__).warning("Display settings card preview unavailable: %s", type(error).__name__)
            fallback = QLabel("카드 이미지 예시를 표시할 수 없습니다. 아래 설명을 참고하세요.")
            fallback.setObjectName("quiet")
            fallback.setWordWrap(True)
            self.cards.addWidget(fallback)
            return
        for pix,description in rasters:
            card = QLabel()
            card.setObjectName("toastExampleCard")
            card.setPixmap(pix)
            card.setAccessibleName(description)
            self.cards.addWidget(card, 0, Qt.AlignmentFlag.AlignLeft)


def toast_example(mode):
    """Static hypothetical sequence passed through the same live event reducer."""
    return _ToastExample(mode)
