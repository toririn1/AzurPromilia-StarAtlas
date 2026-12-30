"""Compact view of the existing controller, not a second route/state owner."""
from PyQt6.QtCore import Qt, QSize, QSignalBlocker
from PyQt6.QtWidgets import (QWidget, QFrame, QLabel, QPushButton, QComboBox,
    QProgressBar, QVBoxLayout, QHBoxLayout, QScrollArea, QSizePolicy, QCheckBox)


def _layout(parent=None, horizontal=False, margins=(0,0,0,0), spacing=6):
    cls=QHBoxLayout if horizontal else QVBoxLayout
    result=cls(parent) if parent is not None else cls()
    result.setContentsMargins(*margins)
    result.setSpacing(spacing)
    return result


def _label(text="", role=""):
    w=QLabel(text)
    w.setObjectName(role)
    w.setTextFormat(Qt.TextFormat.PlainText)
    return w


def _button(text, fn, role="segment"):
    w=QPushButton(text)
    w.setObjectName(role)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.setMinimumHeight(28)
    w.clicked.connect(lambda _checked=False:fn())
    return w


class CompactHome(QWidget):
    """Only stable display widgets and commands delegated to the existing hub."""
    def __init__(self, hub, titlebar, icons):
        super().__init__(hub)
        self.hub=hub
        self._size_state=None
        self._sync_key=None
        root=_layout(self,margins=(12,6,12,10),spacing=7)
        bar=titlebar()
        header=_layout(bar,True,spacing=5)
        header.addWidget(_label("StarAtlas","brand"))
        header.addStretch()
        self.manage=_button("관리 화면",hub.open_expanded_management)
        header.addWidget(self.manage)
        if not hub.compat_ui:
            for glyph, name, action in (("−","최소화",hub.showMinimized),("×","창 닫기 (트레이에 유지)",hub.close)):
                b=_button(glyph,action,"chrome")
                b.setAccessibleName(name);b.setToolTip(name);b.setFixedSize(30,28)
                b.setProperty("uiTextKeepGeometry",True)
                header.addWidget(b)
        root.addWidget(bar)
        nav=_layout(horizontal=True)
        self.library=_button("경로 보관함",hub.open_public_route_catalog)
        self.map_btn=_button("전체 지도",hub.open_native_map)
        self.display=_button("표시 설정",lambda:hub.select_page("layers"))
        for b in (self.library,self.map_btn,self.display):
            nav.addWidget(b,1)
        root.addLayout(nav)
        self.status=_label("","quiet")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        row=_layout(horizontal=True)
        row.addWidget(self.status,1)
        self.recover=_button("게임 연결",hub.open_tracking_recovery)
        row.addWidget(self.recover)
        self.overlay=_button("오버레이",lambda:hub.switches["overlay_enabled"].click())
        row.addWidget(self.overlay)
        root.addLayout(row)
        update_row=_layout(horizontal=True,spacing=8)
        update_row.addWidget(_label("업데이트","quiet"))
        self.auto_install=QCheckBox("자동 설치")
        self.auto_install.setToolTip("안내 중에는 기다렸다가 종료 후 자동으로 업데이트합니다.")
        self.auto_install.setAccessibleName("업데이트 자동 설치")
        self.game_update_notice=QCheckBox("게임 알림")
        self.game_update_notice.setToolTip("게임 중 미니맵 옆 업데이트 알림과 단축키를 표시합니다.")
        self.game_update_notice.setAccessibleName("게임 중 업데이트 알림")
        for w in (self.auto_install,self.game_update_notice):
            w.setProperty("updatePreference",True)
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            w.setMinimumHeight(32);update_row.addWidget(w)
        update_row.addStretch()
        root.addLayout(update_row)
        self.sync_update_preferences()
        self.auto_install.toggled.connect(lambda on:hub.set_update_preference("automatic",on))
        self.game_update_notice.toggled.connect(lambda on:hub.set_update_preference("notify",on))
        self.current=QFrame()
        self.current.setObjectName("compactCurrent")
        card=_layout(self.current,margins=(10,8,10,8),spacing=5)
        r=_layout(horizontal=True)
        self.current_kind=_label("","quiet")
        r.addWidget(self.current_kind)
        r.addStretch()
        self.number=_label("","compactNumber")
        r.addWidget(self.number)
        card.addLayout(r)
        self.route_title=_label("","compactRouteTitle")
        self.route_title.setWordWrap(True)
        self.route_title.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        card.addWidget(self.route_title)
        self.progress=QProgressBar()
        self.progress.setObjectName("compactProgress")
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(4)
        self.progress.setAccessibleName("경유지 안내 순서 진행률")
        self.progress.setToolTip("안내 순서이며 실제 방문 또는 획득 개수가 아닙니다.")
        card.addWidget(self.progress)
        r=_layout(horizontal=True)
        self.resume=_button("이어서 안내",hub.resume_saved_guidance,"primary")
        self.pause=_button("일시정지",hub.toggle_route_pause,"primary")
        self.skip=_button("다음",lambda:hub.skip.click())
        self.stop=_button("안내 종료",hub.stop_current_guidance,"stopGuidance")
        for b in (self.resume,self.pause,self.skip,self.stop):r.addWidget(b,1)
        card.addLayout(r)
        root.addWidget(self.current)
        scroll=QScrollArea()
        scroll.setObjectName("compactScroll")
        scroll.viewport().setObjectName("compactViewport")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(96)
        self.scroll=scroll
        inner=QWidget()
        inner.setObjectName("compactContent")
        inner.setMinimumWidth(0)
        scroll.setWidget(inner)
        content=_layout(inner,spacing=3)
        r=_layout(horizontal=True,spacing=5)
        r.addWidget(_label("탐험","section"))
        r.addStretch()
        self.region=QComboBox()
        self.region.setAccessibleName("안내 지역 선택")
        for i in range(hub.preset_area.count()):
            self.region.addItem(hub.preset_area.itemText(i),hub.preset_area.itemData(i))
        self.region.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
        self.region.setMinimumWidth(100)
        self.region.activated[int].connect(self._choose_region)
        r.addWidget(self.region,2)
        self.nearby=_button("주변",hub.open_nearby_map)
        r.addWidget(self.nearby)
        content.addLayout(r)
        self.mismatch=_label("","gold")
        self.mismatch.setWordWrap(True)
        content.addWidget(self.mismatch)
        self.use_region=_button("현재 지역 사용",hub.use_detected_region)
        content.addWidget(self.use_region)
        self.tasks={}
        entries=(("reset","리셋런","전체 경로",hub.reset_run_btn),
                 ("shiny","반짝런","키보 선택",hub.goal_shortcuts["shiny"]),
                 ("daily","일일 상자런","미리보기",hub.daily_quick_btn),
                 ("egg","알런","대상 선택",hub.goal_shortcuts["egg"]),
                 ("collect","서리·채집런","재료 선택",hub.goal_shortcuts["collect"]),
                 ("boss","보스런","보스 선택",hub.goal_shortcuts["boss"]))
        for kind,name,action,source in entries:
            btn=_button("",(lambda:hub.open_reset_run(full_only=True)) if kind=="reset" else source.click,"compactTask")
            btn.setAccessibleName(name)
            btn.setAccessibleDescription(action)
            btn.setMinimumHeight(34)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
            line=_layout(btn,True,(8,4,8,4),7)
            icon=_label()
            icon.setPixmap(icons(kind).pixmap(QSize(19,19)))
            line.addWidget(icon)
            title=_label(name,"compactTaskName")
            line.addWidget(title,1)
            hint=_label(action+"  ›","compactTaskHint")
            line.addWidget(hint)
            for child in (icon,title,hint):
                child.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            content.addWidget(btn)
            self.tasks[kind]=(btn,source,hint,action)
        content.addStretch()
        root.addWidget(scroll,1)
        footer=_layout(horizontal=True,spacing=4)
        self.records=_button("완료 기록",lambda:hub.select_page("records"),"ghost_link")
        self.saved=_button("내 경로",hub.open_saved_route_catalog,"ghost_link")
        self.new=_button("새 경로",hub.open_ai_route_direct,"segment")
        self.support=_button("지원 로그",hub.export_support_logs,"ghost_link")
        self.support.setToolTip("개인정보를 가린 지원 로그 ZIP을 저장하고 파일 위치를 바로 엽니다. 자동 전송하지 않습니다.")
        for b in (self.records,self.saved,self.new,self.support):footer.addWidget(b,1)
        root.addLayout(footer)

    def sync_update_preferences(self):
        pref=self.hub.update_preferences
        with QSignalBlocker(self.auto_install),QSignalBlocker(self.game_update_notice):
            self.auto_install.setChecked(pref.automatic)
            self.game_update_notice.setChecked(pref.notify)

    def _choose_region(self,index):
        source=self.hub.preset_area
        source.setCurrentIndex(source.findData(self.region.itemData(index)))
        self.hub._mark_route_region_explicit()
        self.hub.refresh()

    def sync(self,gps=None):
        h=self.hub
        gps=gps or h.gps.get_snapshot()
        status=getattr(h,"_recovery_status","target_missing")
        self.status.setText(h.badge.text())
        self.status.setToolTip(h.heading.text())
        self.recover.setText(h.global_connect_btn.text())
        self.recover.setToolTip(h.global_connect_btn.toolTip())
        self.overlay.setText("표시 켜짐" if h.switches["overlay_enabled"].isChecked() else "표시 꺼짐")
        # All geometry/route control updates are event-driven by snapshot versions,
        # not repeated work on every existing 250ms hub refresh.
        key=(gps.gps_version,h.db.state_version,status,h.preset_area.currentData(),
             h._detected_route_area,h._region_explicit,h._advanced_mode)
        if key==self._sync_key:
            return
        self._sync_key=key
        with QSignalBlocker(self.region):
            self.region.setCurrentIndex(self.region.findData(h.preset_area.currentData()))
        mismatch=not h.region_mismatch_hint.isHidden()
        self.mismatch.setVisible(mismatch)
        self.use_region.setVisible(mismatch)
        self.mismatch.setText(h.region_mismatch_hint.text())
        for btn,source,hint,action in self.tasks.values():
            btn.setEnabled(source.isEnabled())
            btn.setToolTip(source.toolTip())
            hint.setText((action if source.isEnabled() else "경로 없음")+"  ›")
        has_wp=bool(gps.waypoints)
        recent=gps.saved_routes[-1] if not has_wp and gps.saved_routes else None
        route=gps if has_wp else recent
        self.current.setVisible(route is not None)
        previous_title=self.route_title.text()
        previous_actions=tuple(not b.isHidden() for b in (self.resume,self.pause,self.skip,self.stop))
        if route is not None:
            from .route_labels_ko import route_display_label,snapshot_route_label
            count=len(route.waypoints)
            n=min(route.active_idx,count)
            self.current_kind.setText("안내 완료" if route.completed else
                "최근 경로" if recent is not None else
                "일시정지" if gps.paused else "현재 안내" if status=="fix" else "안내 대기")
            self.route_title.setText(snapshot_route_label(gps) if has_wp else route_display_label(route.route_id,route.name,route.preset_origin,route.area_id))
            self.number.setText(f"{n} / {count} 경유지")
            self.progress.setRange(0,max(1,count));self.progress.setValue(n)
            self.resume.setVisible(not h.resume_saved_btn.isHidden())
            self.resume.setText(h.resume_saved_btn.text())
            self.resume.setEnabled(status not in ("target_missing","gpu_error","paused"))
            self.pause.setVisible(not h.pause_route_btn.isHidden())
            self.pause.setText(h.pause_route_btn.text())
            self.pause.setEnabled(h.pause_route_btn.isEnabled() and
                (not gps.paused or status not in ("target_missing","gpu_error","paused")))
            self.skip.setVisible(not h.skip.isHidden())
            self.skip.setEnabled(h.skip.isEnabled() and status not in ("target_missing","gpu_error","paused"))
            self.stop.setVisible(not h.stop_route_btn.isHidden())
            self.stop.setText(h.stop_route_btn.text())
        # No resize/rebuild on ordinary progress or position updates.
        mode=route is not None
        if mode!=self._size_state:
            self._size_state=mode
            h._fit_compact_home()
        elif mode and h._compact_active:
            actions=tuple(not b.isHidden() for b in (self.resume,self.pause,self.skip,self.stop))
            if previous_title!=self.route_title.text() or previous_actions!=actions:
                h._update_compact_minimum()
