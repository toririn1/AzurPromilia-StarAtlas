"""Visual chooser for exact bundled complete-exploration segments; no state writes."""
from __future__ import annotations

import math
from PyQt6.QtCore import QSize, Qt
from PyQt6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt6.QtWidgets import QButtonGroup, QDialog, QHBoxLayout, QLabel, QPushButton, QToolButton, QVBoxLayout
from .ai_dialog_theme import apply_ai_theme
from .public_route_catalog_dialog import _paint_route, _read_preview_map
from .route_catalog import EXTENTS


def segment_icon(area, points, map_image, size=QSize(132,132)):
    """Fixed full-region extent for comparison. Refuse uncertain coordinates."""
    extent=EXTENTS.get(area)
    if not extent or not points or len(points)>2000:
        return QIcon()
    try:
        if any(len(p)!=2 or any(not math.isfinite(v) or not 0<=v<extent for v in p) for p in points):
            return QIcon()
    except (TypeError,ValueError,OverflowError):
        return QIcon()
    route={"strokes":[{"points":points}]}
    raster=QImage(size,QImage.Format.Format_ARGB32_Premultiplied)
    raster.fill(QColor("#10202A"))
    painter=QPainter(raster)
    try:
        # Without a reference map, retain the shared fixed full-area transform;
        # an independently zoomed shape would be misleading for comparison.
        if map_image is None:
            side=min(size.width(),size.height())-14
            x0=(size.width()-side)/2
            y0=(size.height()-side)/2
            from PyQt6.QtCore import QPointF
            from PyQt6.QtGui import QPainterPath,QPen
            def point(p):return QPointF(x0+p[0]*side/extent,y0+p[1]*side/extent)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing,True)
            painter.setPen(QPen(QColor("#7EF5D2"),2))
            path=QPainterPath(point(points[0]))
            for p in points[1:]:path.lineTo(point(p))
            painter.drawPath(path)
            painter.setBrush(QColor("#62D6A5"));painter.drawEllipse(point(points[0]),3,3)
            painter.setBrush(QColor("#F2C46D"));painter.drawEllipse(point(points[-1]),3,3)
        else:
            _paint_route(painter,size.width(),size.height(),route,(0.,0.,float(extent),float(extent)),map_image,compact=True)
    finally:
        painter.end()
    return QIcon(QPixmap.fromImage(raster))


class ResetRunDialog(QDialog):
    def __init__(self,parent,area,region,author,segments,*,segment_labels=None,allow_full=False):
        super().__init__(parent)
        self.setWindowTitle("리셋런 · 전체 탐색 루트")
        self.segments=tuple(segments)
        self.full_selected=False
        layout=QVBoxLayout(self)
        self.intro=QLabel(f"{region} · 전체 탐색 {len(self.segments)}개 구간\n출처 APbetterMap · 원작자 {author or '미표기'}")
        self.intro.setTextFormat(Qt.TextFormat.PlainText)
        self.intro.setWordWrap(True)
        layout.addWidget(self.intro)
        image=_read_preview_map(area)
        self.explanation=QLabel("같은 지역 지도·같은 축척으로 비교하세요. 초록 시작 / 노랑 끝." if image is not None else "지도 이미지 없음 · 같은 축척의 경로 모양만 표시합니다.")
        self.explanation.setWordWrap(True);layout.addWidget(self.explanation)
        row=QHBoxLayout()
        self.group=QButtonGroup(self)
        self.group.setExclusive(True)
        self.choices=[]
        for i,(key,count,points) in enumerate(self.segments):
            button=QToolButton(self)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setIcon(segment_icon(area,points,image))
            button.setIconSize(QSize(132,132))
            button.setText((segment_labels or {}).get(key,f"{key[2]+1}번 구간\n경로점 {count}개"))
            button.setAccessibleName(f"{region} 전체 탐색 {key[2]+1}번 구간 · 원본 경로점 {count}개")
            button.setCheckable(True)
            if button.icon().isNull():
                button.setToolTip("미리보기 좌표 확인 불가 · 원본 구간 안내는 별도 선택")
            self.group.addButton(button,i)
            self.choices.append(button);row.addWidget(button,1)
        layout.addLayout(row)
        self.caveat=QLabel("리셋 후 지역 전체를 훑는 참고 루트입니다. 특수 개체·상자 출현을 보장하지 않습니다. 원본 경로점 수는 수집 대상 수가 아니며 실제 안내 지점 수와 다를 수 있습니다. 기존 다른 안내와 진행은 보관됩니다.")
        self.caveat.setWordWrap(True);layout.addWidget(self.caveat)
        actions=QHBoxLayout();actions.addStretch()
        self.cancel=QPushButton("취소");self.cancel.clicked.connect(self.reject);self.cancel.setDefault(True)
        self.start=QPushButton("선택 구간 안내 시작");self.start.setEnabled(False);self.start.clicked.connect(self._start)
        self.group.idToggled.connect(lambda _id,checked:self.start.setEnabled(self.group.checkedId()>=0))
        actions.addWidget(self.cancel);actions.addWidget(self.start)
        if allow_full and self.segments and all(k[:2]==self.segments[0][0][:2] for k,_,_ in self.segments):
            self.full_start=QPushButton("전체 구간 안내 시작")
            self.full_start.setObjectName("aiPrimary")
            self.full_start.setToolTip("기존 전체 탐색 경로의 모든 구간을 안내합니다. 구간 사이를 임의로 연결하지 않습니다.")
            self.full_start.clicked.connect(self._start_full)
            actions.addWidget(self.full_start)
        layout.addLayout(actions)
        apply_ai_theme(self)
        self.setStyleSheet(self.styleSheet()+"\nQToolButton { background:#1D3642; color:#EAF2F4; border:1px solid #486270; border-radius:4px; padding:4px; } QToolButton:checked { background:#255347; border-color:#7EF5D2; } QToolButton:focus { border-color:#F2C46D; }")
    def selected_key(self):
        if self.full_selected:return (*self.segments[0][0][:2],None)
        idx=self.group.checkedId()
        return self.segments[idx][0] if 0<=idx<len(self.segments) else None
    def _start_full(self):
        self.full_selected=True;self.accept()
    def _start(self):
        if self.selected_key() is not None:self.accept()
