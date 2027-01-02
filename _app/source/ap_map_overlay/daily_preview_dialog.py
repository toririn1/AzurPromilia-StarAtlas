"""Preview the existing exact daily preset before changing GPS state."""
import math
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton
from .public_route_catalog_dialog import RouteSketch
from .ai_dialog_theme import apply_ai_theme
from .route_catalog import NATIVE

class DailyPreviewDialog(QDialog):
    def __init__(self,parent,db,key,existing=None):
        super().__init__(parent)
        aid,index,stroke=key;area=db.areas[aid]
        points=db.routes_by_area[aid][index]["strokes"][stroke]["points_native"]
        self.setWindowTitle("일일 상자런 미리보기");self.resize(720,620)
        apply_ai_theme(self);layout=QVBoxLayout(self)
        from .localization_ko import area_label
        heading=QLabel(area_label(aid,area.name)+f" · 상자 후보 {len(points)}곳");heading.setObjectName("aiHeading");layout.addWidget(heading)
        distance=sum(math.dist(a,b) for a,b in zip(points,points[1:]))/area.projection.scale
        note=QLabel(f"기본 경로 · {distance/1000:.2f}km · 8m/s 가정 비행 약 {distance/480:.1f}분\n정적 후보 위치이며 상자 출현·획득은 보장하지 않습니다. 접근·정지 시간 제외.")
        note.setWordWrap(True);layout.addWidget(note)
        self.sketch=RouteSketch()
        route={"region":aid,"coord_frame":NATIVE,"strokes":[{"points":points}]}
        entry={"region":aid,"coord_frame":NATIVE,"vertices":len(points),"warnings":[]}
        self.sketch.set_route(route,entry)
        # Render the exact ordered chest waypoints, not a corridor estimate.
        from .native_map_dialog import _near_icon,_small_icon
        from PyQt6.QtGui import QImage
        import numpy as np
        st=db.routes_by_area[aid][index]["strokes"][stroke]
        markers=[];labels=[]
        for i,(x,y) in enumerate(points):
            ids=st.get("poi_ids",[])
            p=db.poi_by_id.get(ids[i]) if i<len(ids) else None
            im=_small_icon(_near_icon(db,p)) if p is not None else None
            markers.append((x,y,im));labels.append(f"{i+1}번 상자 후보")
        self.sketch._markers=tuple(markers);self.sketch._marker_labels=tuple(labels)
        self.sketch._marker_coords=np.asarray([(x,y) for x,y,_ in markers],dtype=float).reshape(-1,2)
        layout.addWidget(self.sketch,1)
        row=QHBoxLayout()
        for title,callback in (("−",lambda:self.sketch.zoom(1.25)),("+",lambda:self.sketch.zoom(.8)),("전체 보기",self.sketch.fit)):
            btn=QPushButton(title);btn.setMinimumHeight(30);btn.clicked.connect(callback);row.addWidget(btn)
        row.addStretch();layout.addLayout(row)
        if existing is not None:
            hint=QLabel("이전 안내 기록: "+("완료 · 처음부터 다시 안내" if existing.completed else f"{existing.active_idx}/{len(existing.waypoints)}곳 진행 · 기존 기록 이어서 안내"))
            hint.setWordWrap(True);layout.addWidget(hint)
        foot=QHBoxLayout();foot.addStretch()
        cancel=QPushButton("취소");cancel.clicked.connect(self.reject);cancel.setDefault(True);foot.addWidget(cancel)
        self.start=QPushButton("다시 안내" if existing is not None and existing.completed else "이어서 안내" if existing is not None else "안내 시작")
        self.start.setObjectName("aiPrimary");self.start.clicked.connect(self.accept);foot.addWidget(self.start);layout.addLayout(foot)
