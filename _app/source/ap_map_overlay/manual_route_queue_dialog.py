"""Explicit local route queue controls. Closing the dialog never starts a route."""
from dataclasses import replace
from math import isfinite
from time import perf_counter
from uuid import uuid4

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QListWidget, QPushButton,
                             QComboBox, QVBoxLayout, QMessageBox, QScrollArea, QWidget)
from .ai_dialog_theme import apply_ai_theme

from .manual_route_queue import (MAX_ITEMS, accepts_completion, reference, resolve,
                                 start_guidance, store_for)
from .gps_router import WARP_OBSERVATION_MAX_AGE_S
from .tracking_status import classify_tracking


class ManualRouteQueueDialog(QDialog):
    def __init__(self, hub):
        super().__init__(hub)
        self.hub = hub
        self.profile = hub.db.active_profile_id
        self.revision = hub.db.profile_revision
        self.identity = hub.db.install_id
        self.token = None
        self.state = None
        self.store = None
        self.setWindowTitle("여러 경로 이어가기")
        # The old horizontal action row imposed a minimum width larger than
        # a small window. Keep all controls accessible in a vertical viewport.
        self.setMinimumSize(280,220)
        avail=self.screen().availableGeometry()
        self.resize(min(520,avail.width()-20),min(480,avail.height()-30))
        outer=QVBoxLayout(self)
        self.scroll=QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.scroll.setMinimumHeight(60)
        content=QWidget()
        layout=QVBoxLayout(content)
        self.scroll.setWidget(content)
        outer.addWidget(self.scroll,1)
        description = QLabel("기존 미완료 경로를 순서대로 묶습니다. 한 경로가 실제로 완료되면 다음 안내를 직접 시작하세요.")
        description.setWordWrap(True)
        layout.addWidget(description)
        self.routes = QComboBox()
        self.routes.setAccessibleName("추가할 기존 경로")
        self.routes.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.routes.setMinimumContentsLength(8)
        layout.addWidget(self.routes)
        self.add = QPushButton("선택 경로 추가")
        self.add.clicked.connect(lambda: self.run(self.add_route))
        layout.addWidget(self.add)
        self.list = QListWidget()
        self.list.setAccessibleName("이어갈 경로 순서")
        self.list.setMinimumHeight(90)
        self.list.setWordWrap(True)
        layout.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.up = QPushButton("위로")
        self.down = QPushButton("아래로")
        self.remove = QPushButton("제거")
        for button, action in ((self.up, lambda: self.move(-1)),
                               (self.down, lambda: self.move(1)), (self.remove, self.remove_route)):
            button.clicked.connect(lambda _checked=False, fn=action: self.run(fn))
            row.addWidget(button)
        layout.addLayout(row)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.status.setAccessibleName("대기열 상태")
        layout.addWidget(self.status)
        self.start = QPushButton("선택 순서의 안내 시작")
        self.start.clicked.connect(lambda: self.run(self.start_next))
        outer.addWidget(self.start)
        row = QVBoxLayout()
        self.detach = QPushButton("대기열 연결 해제")
        self.detach.clicked.connect(lambda: self.run(self.disconnect_queue))
        self.reset = QPushButton("대기열 처음으로")
        self.reset.clicked.connect(lambda: self.run(self.reset_queue))
        self.reload = QPushButton("새로 확인")
        self.reload.clicked.connect(lambda: self.run(self.refresh))
        for b in (self.detach, self.reset, self.reload):
            row.addWidget(b)
        layout.addLayout(row)
        self.close_btn=QPushButton("닫기")
        self.close_btn.clicked.connect(self.close)
        outer.addWidget(self.close_btn)
        # Never let Return on the selector trigger a default action. Space
        # on a focused button is an explicit keyboard action.
        for button in self.findChildren(QPushButton):
            button.setAutoDefault(False)
            button.setDefault(False)
        apply_ai_theme(self)
        try:
            self.store = store_for(hub.db)
            self.state = self.store.load()
            self.render()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
            self.set_controls()

    def current_profile(self):
        if (self.hub.db.active_profile_id != self.profile
                or self.hub.db.profile_revision != self.revision
                or self.hub.db.install_id != self.identity):
            raise ValueError("프로필이 변경되었습니다. 대기열 창을 다시 여세요.")

    def run(self, action):
        try:
            self.current_profile()
            if self.state is None:
                raise ValueError("대기열 파일을 먼저 확인해 주세요.")
            action()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))

    def save(self, state):
        with self.hub.db.profile_access():
            self.current_profile()
            self.store.save(state)
            self.state = state

    def refresh(self):
        if self.state.phase == "running":
            with self.hub.gps._lock:
                token = getattr(self.hub.gps, "_manual_queue_token", None)
                if not self.token or not token or token[0] != self.token:
                    self.token = None
                    self.save(replace(self.state, phase="rearm"))
        self.render()

    def render(self):
        self.current_profile()
        snap = self.hub.gps.get_snapshot()
        routes = list(snap.saved_routes)
        if snap.waypoints:
            routes.append(snap.as_saved())
        self.routes.clear()
        for route in routes:
            if not route.completed:
                self.routes.addItem(f"{route.name} · 지역 {route.area_id}", reference(route))
        self.list.clear()
        for i, ref in enumerate(self.state.items):
            try:
                name = resolve(snap, ref).name
            except ValueError:
                name = ref.route_id + " · 없거나 변경됨"
            prefix = "완료" if i < self.state.index else "다음" if i == self.state.index else "대기"
            self.list.addItem(f"{i+1}. {prefix} · {name} · 지역 {ref.area}")
        self.status.setText({"idle":"경로를 추가하고 직접 시작하세요.",
                             "running":"현재 경로 완료를 기다립니다. 다음 경로는 자동 시작하지 않습니다.",
                             "ready":"이전 경로 완료 확인. 다음 안내를 직접 시작하세요.",
                             "rearm":"이전 연결을 확인할 수 없습니다. 현재 경로를 확인하고 다시 시작하세요.",
                             "done":"대기열이 끝났습니다."}[self.state.phase])
        self.set_controls()
        if self.state.index < len(self.state.items):
            try:
                resolve(snap, self.state.items[self.state.index])
            except ValueError:
                self.status.setText("다음 경로가 없거나 변경되었습니다. 대기열을 수정한 뒤 직접 시작하세요.")
                self.start.setEnabled(False)

    def set_controls(self):
        valid = self.state is not None
        editable = valid and self.state.phase in ("idle", "ready", "rearm")
        for b in (self.add, self.up, self.down, self.remove):
            b.setEnabled(editable)
        self.start.setEnabled(valid and self.state.phase in ("idle", "ready", "rearm")
                              and self.state.index < len(self.state.items))
        self.detach.setEnabled(valid and self.state.phase == "running")
        self.reset.setEnabled(valid)
        self.reload.setEnabled(valid)

    def edit(self, items):
        self.save(self.state.edit(items))
        self.render()

    def add_route(self):
        ref = self.routes.currentData()
        if ref is None or len(self.state.items) >= MAX_ITEMS:
            raise ValueError("미완료 경로를 최대 8개까지 추가할 수 있습니다.")
        if any(item.route_id == ref.route_id for item in self.state.items):
            raise ValueError("이미 대기열에 있는 경로입니다.")
        self.edit((*self.state.items, ref))

    def move(self, delta):
        i = self.list.currentRow()
        j = i + delta
        items = list(self.state.items)
        if i < self.state.index or j < self.state.index or not 0 <= j < len(items):
            return
        items[i], items[j] = items[j], items[i]
        self.edit(items)
        self.list.setCurrentRow(j)

    def remove_route(self):
        i = self.list.currentRow()
        if i < self.state.index:
            return
        items = list(self.state.items)
        if 0 <= i < len(items):
            items.pop(i)
            self.edit(items)

    def current_area(self):
        if not self.hub.db.overlay_enabled or not self.hub.db.overlay_minimap_gps_enabled:
            raise ValueError("오버레이와 미니맵 경로 안내를 켠 뒤 시작하세요.")
        if self.hub.engine is None:
            raise ValueError("위치 인식이 준비된 뒤 시작하세요.")
        snap = self.hub.engine.get_snapshot()
        cap = getattr(self.hub.engine, "capture", None)
        stamp = getattr(snap, "capture_mono", None)
        if (classify_tracking(snap, enabled=True) != "fix" or not getattr(snap, "window_hwnd", 0)
                or type(stamp) not in (float, int) or not isfinite(stamp)
                or not 0 <= perf_counter() - stamp <= WARP_OBSERVATION_MAX_AGE_S or cap is None
                or cap.last_hwnd != snap.window_hwnd or not cap.binding_current()):
            raise ValueError("현재 게임 위치가 확인된 뒤 다시 시작하세요.")
        return snap.active_area_id

    def start_next(self):
        running = self.state.starting()
        ref = self.state.items[self.state.index]
        area = self.current_area()
        snap = self.hub.gps.get_snapshot()
        resolve(snap, ref)
        if area != ref.area:
            raise ValueError("현재 게임 지역과 다음 경로의 지역이 다릅니다.")
        if snap.active and snap.route_id != ref.route_id:
            raise ValueError("현재 안내를 먼저 종료해 주세요. 진행 기록은 보관됩니다.")
        token = uuid4().hex
        # Persist the conservative running marker first. A crash requires rearm.
        self.save(running)
        try:
            if self.current_area() != area:
                raise ValueError("현재 게임 지역이 변경되었습니다. 다시 확인하세요.")
            start_guidance(self.hub.gps, self.hub.db, ref, version=snap.gps_version,
                           profile=self.profile, revision=self.revision, area=area, token=token)
        except (OSError, ValueError):
            self.save(replace(running, phase="rearm"))
            self.render()
            raise
        self.token = token
        self.render()

    def release_token(self):
        with self.hub.gps._lock:
            token = getattr(self.hub.gps, "_manual_queue_token", None)
            if token and token[0] == self.token:
                self.hub.gps._manual_queue_token = None
        self.token = None

    def disconnect_queue(self):
        self.release_token()
        self.save(replace(self.state, phase="rearm"))
        self.render()

    def reset_queue(self):
        if QMessageBox.question(self, "대기열 처음으로", "대기열 순서만 처음으로 돌릴까요? 실제 안내와 수집 기록은 유지됩니다.") != QMessageBox.StandardButton.Yes:
            return
        self.release_token()
        self.save(self.state.reset())
        self.render()

    def on_completion(self, event):
        try:
            self.current_profile()
            if (self.state is None or not self.token or not isinstance(event, dict)
                    or event.get("manual_queue_token") != self.token):
                return
            snap = self.hub.gps.get_snapshot()
            if not accepts_completion(self.state, event, self.token, self.profile, snap):
                self.token = None
                self.save(replace(self.state, phase="rearm"))
                self.render()
                return
            # No route is started here. Persist before offering the next one.
            next_state = self.state.completed()
            self.token = None
            self.state = replace(self.state, phase="rearm")
            self.save(next_state)
            self.render()
        except (OSError, ValueError) as error:
            self.status.setText(str(error))
