"""Simple, optional reset-run chooser. No new route persistence or live game input."""
from PyQt6.QtCore import Qt,QSize
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
    QToolButton,QScrollArea,QWidget,QFrame,QDoubleSpinBox,QButtonGroup)
from .ai_dialog_theme import apply_ai_theme
from .public_route_catalog_dialog import display_title,_load_workshop_aliases,_read_preview_map,_paint_route,SOURCES
from .reset_run_recommendations import overlap
from .route_catalog import EXTENTS
from PyQt6.QtGui import QImage,QPainter,QColor,QIcon,QPixmap

DESCRIPTIONS={
 "quick":"짧게 주요 서식지 위주로 확인",
 "normal":"키보 중심의 일반 순회",
 "wide":"시간을 더 써서 넓은 범위 확인",
 "egg":"키보를 찾으며 반복 알 자리도 확인",
 "chest":"키보를 찾으며 일일 상자 후보도 확인",
}

def route_icon(rec,image):
    size=QSize(112,112)
    extent=float(EXTENTS[rec.route["region"]])
    raster=QImage(size,QImage.Format.Format_ARGB32_Premultiplied)
    raster.fill(QColor("#142630"));p=QPainter(raster)
    try:
        _paint_route(p,size.width(),size.height(),rec.route,(0.,0.,extent,extent),image,compact=True)
    finally:p.end()
    return QIcon(QPixmap.fromImage(raster))

class ResetRecommendationDialog(QDialog):
    def __init__(self,parent,region,rows):
        super().__init__(parent)
        self.rows=tuple(rows);self.choice=None;self.legacy=False
        self.setWindowTitle(region+" · 리셋런 추천")
        self.resize(760,690)
        root=QVBoxLayout(self)
        header=QLabel("얼마나 돌아볼까요?");header.setObjectName("aiHeading");root.addWidget(header)
        intro=QLabel("처음이라면 일반 순회부터 시작하세요. 다른 목적에 맞는 대표 경로도 골라뒀어요.")
        intro.setWordWrap(True);root.addWidget(intro)
        assumptions=QHBoxLayout()
        self.speed=QDoubleSpinBox();self.speed.setRange(1,20);self.speed.setDecimals(1);self.speed.setSingleStep(.5);self.speed.setValue(8);self.speed.setSuffix(" m/s")
        assumptions.addWidget(QLabel("예상 수평 이동 속도"));assumptions.addWidget(self.speed);assumptions.addStretch()
        root.addLayout(assumptions)
        self.timing_note=QLabel();self.timing_note.setWordWrap(True);root.addWidget(self.timing_note)
        scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body=QWidget();body.setObjectName("aiContent");layout=QVBoxLayout(body)
        root.addWidget(scroll,1);scroll.setWidget(body)
        image=_read_preview_map(self.rows[0].route["region"]) if self.rows else None
        aliases=_load_workshop_aliases()
        self.buttons=QButtonGroup(self);self.buttons.setExclusive(True)
        self.time_labels=[]
        for i,rec in enumerate(self.rows):
            frame=QFrame();frame.setObjectName("aiCard");line=QHBoxLayout(frame)
            button=QToolButton();button.setIcon(route_icon(rec,image));button.setIconSize(QSize(78,78))
            button.setCheckable(True);button.setToolTip("이 경로 선택")
            button.setAccessibleName(rec.label+" 경로 선택")
            self.buttons.addButton(button,i);line.addWidget(button)
            texts=QVBoxLayout()
            title=QPushButton(rec.label+(" · 처음이라면 추천" if rec.role=="normal" else ""));title.setCheckable(True)
            title.clicked.connect(lambda _checked=False,b=button,t=title:(b.setChecked(True),t.setChecked(True)))
            button.toggled.connect(title.setChecked)
            texts.addWidget(title)
            title.setToolTip(DESCRIPTIONS[rec.role])
            timing=QLabel();timing.setWordWrap(True);texts.addWidget(timing);self.time_labels.append(timing)
            count=QLabel(f"키보 {rec.kibo}/{rec.kibo_total} · 반복 알 {rec.egg}/{rec.egg_total} · 일일 상자 {rec.daily}/{rec.daily_total}")
            count.setWordWrap(True);count.setStyleSheet("color:#A4E3BD;");texts.addWidget(count)
            name=display_title(rec.entry,aliases);author=rec.entry["provenance"].get("author") or "미표기"
            source=SOURCES.get(rec.entry["source"],rec.entry["source"])
            origin=QLabel(f"{source} · {name}");origin.setTextFormat(Qt.TextFormat.PlainText)
            origin.setWordWrap(True);origin.setStyleSheet("color:#E8C982;");texts.addWidget(origin)
            creator=QLabel("원작자 "+author);creator.setTextFormat(Qt.TextFormat.PlainText)
            creator.setWordWrap(True);creator.setStyleSheet("color:#C9B9F2;");texts.addWidget(creator)
            line.addLayout(texts,1);layout.addWidget(frame)
        layout.addStretch()
        self.selection=QLabel("경로를 선택해 주세요.");self.selection.setWordWrap(True);root.addWidget(self.selection)
        foot=QHBoxLayout()
        old=QPushButton("기존 기본 구간 보기");old.clicked.connect(self._old);foot.addWidget(old)
        foot.addStretch()
        close=QPushButton("닫기");close.clicked.connect(self.reject);foot.addWidget(close)
        self.start=QPushButton("선택 경로 미리보기");self.start.setObjectName("aiPrimary");self.start.setEnabled(False)
        self.start.clicked.connect(self._preview);foot.addWidget(self.start);root.addLayout(foot)
        self.buttons.idToggled.connect(self._selected)
        self.speed.valueChanged.connect(self._refresh)
        self._refresh()
        apply_ai_theme(self)
        self.setStyleSheet(self.styleSheet()+"\nQToolButton:checked,QPushButton:checked{background:#255347;border:1px solid #7EF5D2;} QPushButton{text-align:left;} QPushButton#aiPrimary{text-align:center;}")
    def _refresh(self,*_):
        v=self.speed.value()
        self.timing_note.setText(f"8m/s는 예시 이동 속도이며 날탈 스탯 환산은 미확인. 15초에 {v*15:.0f}m 이동(갱신 주기도 가정). 후보는 수평 50m 기준이며 실제 탐지·획득 보장 아님.")
        for rec,label in zip(self.rows,self.time_labels):
            label.setText(f"비행만 약 {rec.moving_minutes(v):.1f}분 · {rec.distance_m/1000:.2f}km · {len(rec.route['strokes'])}구간 (구간 사이 이동·정지 제외)" if len(rec.route["strokes"])>1 else f"비행만 약 {rec.moving_minutes(v):.1f}분 · {rec.distance_m/1000:.2f}km (정지·접근 시간 제외)")
    def _selected(self,*_):
        i=self.buttons.checkedId()
        self.choice=self.rows[i] if 0<=i<len(self.rows) else None
        self.start.setEnabled(self.choice is not None)
        if self.choice is not None:
            base=next((r for r in self.rows if r.role=="normal"),None)
            if base is not None and base is not self.choice:
                m=overlap(base,self.choice)
                self.selection.setText(f"일반 순회와 비교: 키보 후보 {m['kibo']['shared']}곳 중복 · {m['kibo']['additional']}곳 추가. 실제 방문 기록은 아님.")
            else:self.selection.setText("선택한 경로를 미리보고 안내를 시작할 수 있어요.")
    def _old(self):
        self.legacy=True;self.accept()
    def _preview(self):
        if self.choice is not None:self.accept()
