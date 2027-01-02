"""Compact view of the existing controller, not a second route/state owner."""
from PyQt6.QtCore import Qt, QSize, QSignalBlocker, QEvent, QTimer
from PyQt6.QtWidgets import (QWidget, QFrame, QLabel, QPushButton, QComboBox,
    QProgressBar, QVBoxLayout, QHBoxLayout, QBoxLayout, QScrollArea, QSizePolicy, QCheckBox, QGridLayout)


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
        self._responsive_rows=[]
        self._reflowing=False
        self._reflow_key=None
        self._task_columns=2
        root=_layout(self,margins=(10,6,10,8),spacing=5)
        bar=titlebar()
        header=_layout(bar,True,spacing=5)
        left=QWidget();left.setMinimumWidth(65)
        self.history_badge=_button("업데이트 기록",hub.show_release_notes,"compactHistory")
        self.history_badge.setAccessibleName("업데이트 기록 보기")
        self.history_badge.setToolTip("업데이트 기록 보기")
        leftrow=_layout(left,True);leftrow.addWidget(self.history_badge)
        header.addWidget(left)
        self.manage=_button("상세 제어판으로",hub.switch_panel_mode,"panelToDetail")
        self.manage.setMinimumHeight(36)
        self.manage.setAccessibleName("상세 제어판으로")
        self.simple_mode=self.manage
        header.addStretch(1);header.addWidget(self.manage,0,Qt.AlignmentFlag.AlignHCenter);header.addStretch(1)
        chrome=QWidget();chrome.setFixedWidth(65)
        controls=_layout(chrome,True,spacing=5)
        if not hub.compat_ui:
            for glyph,name,action in (("−","최소화",hub.showMinimized),("×","창 닫기 (트레이에 유지)",hub.close)):
                b=_button(glyph,action,"chrome")
                b.setAccessibleName(name);b.setToolTip(name);b.setFixedSize(30,28)
                b.setProperty("uiTextKeepGeometry",True)
                controls.addWidget(b)
        header.addWidget(chrome)
        root.addWidget(bar)
        scroll=QScrollArea()
        scroll.setObjectName("compactScroll")
        scroll.viewport().setObjectName("compactViewport")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumHeight(96)
        self.scroll=scroll
        scroll.viewport().installEventFilter(self)
        scroll.setToolTip("아래 내용은 스크롤하거나 Tab 키로 이동할 수 있습니다.")
        scroll.setAccessibleName("간편 제어판 내용")
        scroll.setAccessibleDescription("아래에 추가 기능이 있으면 스크롤하거나 Tab 키로 이동하세요.")
        scroll.verticalScrollBar().setAccessibleName("간편 제어판 세로 스크롤")
        inner=QWidget();inner.setObjectName("compactContent")
        scroll.setWidget(inner)
        content=_layout(inner,spacing=2)
        root.addWidget(scroll,1)
        nav=_layout(horizontal=True,spacing=4)
        self.library=_button("다른 유저의 공유 루트",hub.open_public_route_catalog,"workshop")
        self.library.setToolTip("다른 유저의 공유 루트를 보고 내 PC의 루트 파일을 가져옵니다.")
        self.provided=_button("스타아틀라스 제공 루트",self._open_provided)
        self.map_btn=_button("전체 지도",hub.open_native_map)
        self.display=_button("수집요소 표시 설정",hub.open_collectible_quick)
        self.display.setToolTip("수집요소를 개별 선택하거나 한 번에 표시·숨깁니다.")
        self.map_display=_button("지도 표시 설정",hub.open_display_quick)
        self.float_map=_button("게임 위 지도 (F9)",hub.toggle_floating_map)
        self.float_map.setAccessibleName("게임 위 지도 열기 또는 숨기기 (F9)")
        self.float_map.setToolTip("F9 키와 같은 동작 · 게임 위에 작은 지도를 열거나 숨깁니다.")
        # Keep all labels readable at 150% without relying on hover text.
        for b in (self.provided,self.library):nav.addWidget(b,1)
        content.addLayout(nav);self._responsive_rows.append(nav)
        maps=_layout(horizontal=True,spacing=4)
        for b in (self.map_btn,self.float_map):maps.addWidget(b,1)
        content.addLayout(maps);self._responsive_rows.append(maps)
        settings=_layout(horizontal=True,spacing=4)
        for b in (self.map_display,self.display):settings.addWidget(b,1)
        content.addLayout(settings);self._responsive_rows.append(settings)
        self.capture_shortcut=None
        self.ls_diagnostic=None
        if hub.capture_preference is not None:
            capture_row=_layout(horizontal=True,spacing=5)
            self.capture_shortcut=_button("캡처 방식",hub.open_capture_settings)
            self.capture_shortcut.setAccessibleName("캡처 방식 설정")
            self.ls_diagnostic=_button("오리 문제 진단",hub.toggle_ls_diagnostic)
            self.ls_diagnostic.setAccessibleName("Lossless Scaling (오리) 문제 진단")
            for w in (self.capture_shortcut,self.ls_diagnostic):capture_row.addWidget(w,1)
            content.addLayout(capture_row);self._responsive_rows.append(capture_row)
            self.sync_capture_controls()
        self.status=_label("","quiet")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Preferred)
        row=_layout(horizontal=True)
        row.addWidget(self.status,1)
        self.recover=_button("게임 연결",hub.open_tracking_recovery)
        row.addWidget(self.recover)
        self.overlay=_button("게임 위 표시 설정",lambda:hub.switches["overlay_enabled"].click())
        row.addWidget(self.overlay)
        content.addLayout(row);self._responsive_rows.append(row)
        update_row=_layout(horizontal=True,spacing=8)
        self.check_update=_button("업데이트 확인",self._check_update,"update")
        self.check_update.setAccessibleName("업데이트 확인")
        self.check_update.setToolTip("새 버전과 현재 업데이트 상태를 확인합니다.")
        update_row.addWidget(self.check_update)
        self.auto_install=QCheckBox("자동 설치")
        self.auto_install.setToolTip("안내 중에도 진행 기록이 안전하게 저장되어 있고 편집·확인 창이 닫혀 있으면 자동으로 업데이트하고 다시 실행합니다. 안전하지 않으면 기다립니다.")
        self.auto_install.setAccessibleName("업데이트 자동 설치")
        self.game_update_notice=QCheckBox("게임 알림")
        self.game_update_notice.setToolTip("게임 중 미니맵 옆 업데이트 알림과 단축키를 표시합니다.")
        self.game_update_notice.setAccessibleName("게임 중 업데이트 알림")
        for w in (self.auto_install,self.game_update_notice):
            w.setProperty("updatePreference",True)
            w.setCursor(Qt.CursorShape.PointingHandCursor)
            w.setMinimumHeight(32);update_row.addWidget(w)
        update_row.addStretch()
        content.addLayout(update_row);self._responsive_rows.append(update_row)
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
        content.addWidget(self.current)
        self._start_offer=False
        self._guide_shown=False
        self._guide=None
        self.start_help=_button("처음 사용하기",self._toggle_start_help,"ghost_link")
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
        task_grid=QGridLayout();task_grid.setContentsMargins(0,0,0,0);task_grid.setHorizontalSpacing(4);task_grid.setVerticalSpacing(2)
        for i,(kind,name,action,source) in enumerate(entries):
            btn=_button(name,(lambda:hub.open_reset_run(full_only=True)) if kind=="reset" else source.click,"segment")
            btn.setIcon(icons(kind));btn.setIconSize(QSize(19,19))
            btn.setAccessibleName(name);btn.setAccessibleDescription(action)
            btn.setMinimumHeight(29)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Preferred)
            hint=_label(action);hint.hide()
            task_grid.addWidget(btn,i//2,i%2)
            self.tasks[kind]=(btn,source,hint,action)
        self._task_grid=task_grid
        task_grid.setColumnStretch(0,1);task_grid.setColumnStretch(1,1)
        content.addLayout(task_grid)
        footer=_layout(horizontal=True,spacing=4)
        self.records=_button("수집 현황",lambda:hub.open_compact_page("records"),"ghost_link")
        self.saved=_button("내 루트",hub.open_saved_route_catalog,"ghost_link")
        self.new=_button("새 루트 만들기",hub.open_ai_route_direct,"segment")
        self.support=_button("지원 로그",hub.export_support_logs,"ghost_link")
        self.support.setToolTip("이미지 없는 지원 로그 ZIP을 로컬에 저장하고 파일 위치를 엽니다. 알려진 민감정보는 가리며 자동 전송하지 않습니다.")
        for b in (self.records,self.saved,self.new):footer.addWidget(b,1)
        content.addLayout(footer);self._responsive_rows.append(footer)
        # Keep the normal exit visible outside the exploration scroll, without
        # squeezing five labels into a narrow footer at larger text scales.
        exit_row=_layout(horizontal=True,spacing=4)
        self.quit_btn=_button("완전히 종료",hub.quit_application,"app_quit")
        self.quit_btn.setAccessibleName("완전히 종료")
        self.quit_btn.setToolTip("숨기기가 아니라 StarAtlas를 완전히 종료합니다.")
        self.quit_btn.setMinimumHeight(38)
        self.quit_btn.setMinimumWidth(110)
        exit_row.addWidget(self.start_help,1)
        exit_row.addWidget(self.support,1)
        exit_row.addWidget(self.quit_btn,0)
        content.addStretch(1)
        root.addLayout(exit_row)
        for control in inner.findChildren(QWidget):
            if control.focusPolicy()!=Qt.FocusPolicy.NoFocus:
                control.installEventFilter(self)

    def _reflow_compact(self,force=False):
        if self._reflowing or not hasattr(self,"_task_grid"):return
        from .ui_text_scale import current_scale
        width=max(1,self.scroll.viewport().width())
        key=(width,current_scale())
        if key==self._reflow_key and not force:return
        self._reflow_key=key
        self._reflowing=True
        try:
            for row in self._responsive_rows:
                widgets=[row.itemAt(i).widget() for i in range(row.count()) if row.itemAt(i).widget() is not None]
                need=sum(w.sizeHint().width() for w in widgets)+max(0,len(widgets)-1)*max(0,row.spacing())
                direction=(QBoxLayout.Direction.TopToBottom if need>width else QBoxLayout.Direction.LeftToRight)
                if row.direction()!=direction:row.setDirection(direction)
            buttons=[v[0] for v in self.tasks.values()]
            need=2*max(b.sizeHint().width() for b in buttons)+4
            columns=2 if need<=width else 1
            if columns!=self._task_columns:
                for b in buttons:self._task_grid.removeWidget(b)
                self._task_grid.setColumnStretch(0,1)
                self._task_grid.setColumnStretch(1,1 if columns==2 else 0)
                for i,b in enumerate(buttons):self._task_grid.addWidget(b,i//columns,i%columns)
                self._task_columns=columns
        finally:self._reflowing=False

    def eventFilter(self,watched,event):
        if watched is self.scroll.viewport() and event.type()==QEvent.Type.Resize:
            self._reflow_compact()
        if event.type()==QEvent.Type.FocusIn and event.reason() in (
                Qt.FocusReason.TabFocusReason,Qt.FocusReason.BacktabFocusReason):
            # Qt may finish its own focus scrolling after FocusIn.
            QTimer.singleShot(0,self._reveal_keyboard_focus)
        return super().eventFilter(watched,event)

    def _reveal_keyboard_focus(self):
        focused=self.focusWidget()
        if focused is not None and self.scroll.widget().isAncestorOf(focused):
            self.scroll.ensureWidgetVisible(focused,0,3)

    def offer_start_help(self):
        self._start_offer=True

    def show_pending_guide(self):
        if self._start_offer and not self._guide_shown and self.hub.isVisible() and self.hub._compact_active:
            self._guide_shown=True
            self._show_guide()

    def _show_guide(self):
        from .novice_panels import FirstUsePanel,show_adjacent
        if self._guide is None:self._guide=FirstUsePanel(self)
        self._guide.sync_keys()
        show_adjacent(self._guide,self.hub)

    def _toggle_start_help(self):
        if self._guide is not None and self._guide.isVisible():self._guide.close()
        else:self._show_guide()

    def _focus_update(self):
        self.scroll.ensureWidgetVisible(self.auto_install)
        self.auto_install.setFocus()

    def _focus_exploration(self):
        self.region.setFocus()
        self.scroll.ensureWidgetVisible(self.region)

    def _open_provided(self):
        dlg=self.hub.open_compact_page("routes")
        if dlg is None:return
        if not self.hub.preset_expand_btn.isChecked():self.hub.preset_expand_btn.click()
        from PyQt6.QtWidgets import QScrollArea
        scroll=dlg.findChild(QScrollArea)
        if scroll is not None:scroll.ensureWidgetVisible(self.hub.preset_expand_btn)

    def sync_capture_controls(self):
        if self.capture_shortcut is None:return
        pref=self.hub.capture_preference
        from .ls_diagnostic import trace
        backend=self.hub.capture_mode_short_label(pref.session_mode)
        self.capture_shortcut.setText("캡처 방식: "+backend+(" · 대기" if pref.restart_required else ""))
        self.capture_shortcut.setToolTip("현재 "+backend+(" · 재시작 대기" if pref.restart_required else "")+" · 클릭하여 캡처 방식 변경")
        self.ls_diagnostic.setText("오리 문제 진단 중지" if trace.enabled else "오리 문제 진단")
        self.ls_diagnostic.setAccessibleName("Lossless Scaling (오리) 문제 진단 중지" if trace.enabled else "Lossless Scaling (오리) 문제 진단")
        self.ls_diagnostic.setToolTip("Lossless Scaling (오리) 화면 합성 상태만 채널당 최대 600회 로컬 로그에 기록합니다. 이미지·계정·자동 전송 없음. 다시 누르면 중지합니다.")
        self._reflow_compact(force=True)

    def _check_update(self):
        self.hub.check_update()
        self.check_update.setToolTip(self.hub.update_feedback.text() or "새 버전 확인")

    def sync_update_preferences(self):
        unread=getattr(self.hub,"_unread_release_notes",False)
        self.history_badge.setText("새 업데이트 기록" if unread else "업데이트 기록")
        self.history_badge.setAccessibleName("새 업데이트 기록 보기" if unread else "업데이트 기록 보기")
        pref=self.hub.update_preferences
        with QSignalBlocker(self.auto_install),QSignalBlocker(self.game_update_notice):
            manual=getattr(self.hub,"_manual_public_root",lambda:None)() is not None
            self.auto_install.setChecked(pref.automatic and not manual)
            self.auto_install.setEnabled(not manual)
            if manual:self.auto_install.setToolTip("새 업데이트는 자동으로 확인할 수 있습니다. 설치 및 재시작 전에는 확인을 받습니다.")
            self.game_update_notice.setChecked(pref.notify)

    def _choose_region(self,index):
        source=self.hub.preset_area
        source.setCurrentIndex(source.findData(self.region.itemData(index)))
        self.hub._mark_route_region_explicit()
        self.hub.refresh()

    def sync(self,gps=None):
        h=self.hub
        self._reflow_compact()
        if self._guide is not None and self._guide.isVisible():self._guide.sync_keys()
        gps=gps or h.gps.get_snapshot()
        status=getattr(h,"_recovery_status","target_missing")
        feedback=h.update_feedback.text()
        short=("확인 중…" if "확인 중" in feedback else "최신 버전" if "최신 버전" in feedback else
               "확인 꺼짐" if "꺼짐" in feedback else "다시 확인" if feedback else "")
        self.check_update.setText("업데이트 · "+short if short else "업데이트 확인")
        self.check_update.setToolTip(feedback or "새 버전과 현재 업데이트 상태를 확인합니다.")
        self.status.setText(h.badge.text())
        self.status.setToolTip(h.heading.text())
        self.recover.setText(h.global_connect_btn.text())
        self.recover.setToolTip(h.global_connect_btn.toolTip())
        enabled=h.switches["overlay_enabled"].isChecked()
        title="게임 위 표시 설정: "+("켜짐" if enabled else "꺼짐")
        if self.overlay.text()!=title:
            self.overlay.setText(title)
            self.overlay.setAccessibleName(title)
            self.overlay.setToolTip("게임 위 표시 사용 설정입니다. 켜짐은 게임 연결이나 실제 표시를 보장하지 않습니다. 클릭하면 "+("끕니다." if enabled else "켭니다."))
            self._reflow_compact(force=True)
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
                "최근 루트" if recent is not None else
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
