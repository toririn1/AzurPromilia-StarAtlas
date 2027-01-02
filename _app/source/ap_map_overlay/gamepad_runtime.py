"""Short, foreground-only XInput sessions for the map's nearby list."""
import ctypes as c
from time import perf_counter

from PyQt6.QtCore import QEvent, QObject, QSignalBlocker, QTimer, Qt
from PyQt6.QtWidgets import (QApplication, QComboBox, QDialog, QFormLayout,
                             QHBoxLayout, QLabel, QPushButton)

from .gamepad_navigation import Action, Binding, Context, MAX_AGE, NavigationGate, Report


BUTTONS = {
    1: ("dpad_up", "십자키 위"), 2: ("dpad_down", "십자키 아래"),
    4: ("dpad_left", "십자키 왼쪽"), 8: ("dpad_right", "십자키 오른쪽"),
    256: ("lb", "LB"), 512: ("rb", "RB"),
    4096: ("south", "A"), 8192: ("east", "B"),
    16384: ("west", "X"), 32768: ("north", "Y"),
}


class State(c.Structure):
    # XINPUT_STATE with the XINPUT_GAMEPAD fields inlined.
    _fields_ = [("packet", c.c_uint32), ("buttons", c.c_uint16),
                ("lt", c.c_uint8), ("rt", c.c_uint8),
                ("lx", c.c_int16), ("ly", c.c_int16),
                ("rx", c.c_int16), ("ry", c.c_int16)]


class Reader:
    def __init__(self):
        # LOAD_LIBRARY_SEARCH_SYSTEM32. No fallback to app-local proxy DLLs.
        self.read = c.WinDLL("xinput1_4.dll", winmode=0x800).XInputGetState
        self.read.argtypes = (c.c_uint32, c.POINTER(State))
        self.read.restype = c.c_uint32
        self.foreground = c.WinDLL("user32.dll", winmode=0x800).GetForegroundWindow
        self.foreground.argtypes = ()
        self.foreground.restype = c.c_void_p

    def sample(self, slot):
        state = State()
        if self.read(slot, c.byref(state)) != 0:
            return None
        return state


class PadSetup(QDialog):
    def __init__(self, parent, slot, binding):
        super().__init__(parent)
        self.setWindowTitle("주변 목록 게임패드")
        self.setObjectName("nearbyPadSetup")
        self.setStyleSheet("QDialog#nearbyPadSetup { background: #101a23; }"
                           "QDialog#nearbyPadSetup QLabel { color: #edf5fa; }"
                           "QDialog#nearbyPadSetup QPushButton:disabled { color: #9daeba; }")
        layout = QFormLayout(self)
        layout.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        note = QLabel("XInput 전용 · 이 창에서만 설정을 기억합니다.\n"
                      "게임 입력은 차단되지 않습니다. 백그라운드에서도\n"
                      "게임이 패드를 받으면 사용하지 마세요.\n\n"
                      "시작 후 버튼과 트리거를 모두 놓으세요.\n"
                      "목록을 벗어나거나 2분이 지나면 종료됩니다.")
        note.setMinimumSize(note.sizeHint())
        self.notice = note
        layout.addRow(note)
        self.device = QComboBox()
        self.device.addItem("슬롯 선택", None)
        for i in range(4):
            self.device.addItem(f"XInput {i+1}번", i)
        self.device.setCurrentIndex(0 if slot is None else slot + 1)
        self.device.setAccessibleName("패드 슬롯")
        layout.addRow("패드 슬롯", self.device)
        self.keys = []
        for label, value in zip(("이전 지점", "다음 지점", "선택 지점 지도에서 보기"),
                                (binding.previous, binding.next, binding.review)):
            box = QComboBox()
            box.setAccessibleName(label)
            box.addItem("사용 안 함", "")
            for name, text in BUTTONS.values():
                box.addItem(text, name)
            box.setCurrentIndex(box.findData(value))
            self.keys.append(box)
            layout.addRow(label, box)
        self.hint = QLabel()
        self.hint.setWordWrap(True)
        layout.addRow(self.hint)
        row = QHBoxLayout()
        cancel = QPushButton("사용 안 함")
        cancel.clicked.connect(self.reject)
        self.start = QPushButton("목록 조작 시작")
        cancel.setDefault(True)
        self.start.setAutoDefault(False)
        self.start.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(self.start)
        layout.addRow(row)
        for box in [self.device, *self.keys]:
            box.currentIndexChanged.connect(self.check)
        self.check()
        self.resize(390, self.sizeHint().height())

    def check(self):
        values = [box.currentData() for box in self.keys]
        self.binding = Binding(*values)
        valid = self.device.currentData() is not None and any(values) and self.binding.valid()
        self.start.setEnabled(bool(valid))
        self.hint.setText("목록 이동과 지도 보기만 지원합니다." if valid else
                          "슬롯과 버튼을 선택하세요. 버튼은 중복 지정할 수 없습니다.")


class NearbyPad(QObject):
    def __init__(self, dialog, row):
        super().__init__(dialog)
        self.d = dialog
        self.button = QPushButton("게임패드")
        self.button.setAccessibleName("주변 목록 게임패드 설정")
        self.button.setAutoDefault(False)
        self.button.clicked.connect(self.setup)
        row.insertWidget(1, self.button)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.tick)
        self.reader = self.slot = None
        self.binding = Binding()
        self.gate = NavigationGate()
        self.epoch = self.sequence = self.connection = 0
        self.signature = None
        dialog.near_list.installEventFilter(self)
        dialog.installEventFilter(self)
        dialog.near_list.currentItemChanged.connect(self.cut)
        dialog.near_list.model().modelReset.connect(self.cut)

    def cut(self, *_):
        self.epoch += 1
        self.gate.invalidate()

    def eventFilter(self, obj, event):
        lost = (obj is self.d.near_list and event.type() == QEvent.Type.FocusOut)
        if self.reader is not None and (lost or event.type() in (
                QEvent.Type.Hide, QEvent.Type.WindowDeactivate, QEvent.Type.Close)):
            self.stop("목록 조작 종료")
        return False

    def setup(self):
        self.stop()
        dialog = PadSetup(self.d, self.slot, self.binding)
        try:
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.begin(dialog.device.currentData(), dialog.binding)
        finally:
            dialog.deleteLater()

    def begin(self, slot, binding):
        self.stop()
        if (type(slot) is not int or not 0 <= slot < 4 or not binding.valid()
                or not any((binding.previous, binding.next, binding.review))):
            return
        self.slot, self.binding = slot, binding
        try:
            self.reader = Reader()
        except (AttributeError, OSError):
            self.stop("XInput을 사용할 수 없습니다.")
            return
        self.connection += 1
        self.gate.configure(binding)
        self.signature = self.packet = None
        self.started = self.last = perf_counter()
        view = self.d.near_list
        # Keyboard focus can otherwise select the first point before any press.
        with QSignalBlocker(view):
            row = view.currentRow()
            view.setFocus(Qt.FocusReason.MouseFocusReason)
            if row < 0:
                view.setCurrentRow(-1)
        self.button.setText(f"패드 {slot+1} 사용 중")
        self.d.near_feedback.setText("버튼을 모두 놓으세요. 목록 밖을 누르면 종료됩니다.")
        self.timer.start()

    def stop(self, message=""):
        self.timer.stop()
        self.reader = None
        self.cut()
        self.button.setText("게임패드")
        if message:
            self.d.near_feedback.setText(message)

    def focused(self):
        d = self.d
        return (d.isVisible() and not d.isMinimized() and d.isActiveWindow()
                and d.near_list.isVisible() and d.near_list.hasFocus()
                and QApplication.activeModalWidget() in (None, d)
                and QApplication.activePopupWidget() is None
                and self.reader.foreground() == int(d.winId()))

    def selection(self):
        d = self.d
        # Use the existing UI snapshot; do not invoke vision or request capture.
        snap = d._near_snapshot
        if not d._near_live(snap) or not d.near_list.count():
            return None
        if getattr(d.gps, "gps_version", None) != getattr(d._last_gps, "gps_version", None):
            return None
        return (d._near_bound, d._selected, d.near_list.currentRow(), d.near_list.count())

    def tick(self):
        if self.reader is None:
            return
        try:
            self._tick()
        except (OSError, RuntimeError, c.ArgumentError):
            self.stop("패드 연결을 확인하고 다시 시작하세요.")

    def _tick(self):
        stamp = perf_counter()
        if not self.focused() or stamp - self.started >= 120:
            self.stop("목록 조작 종료")
            return
        sig = self.selection()
        if sig != self.signature or stamp - self.last > MAX_AGE:
            self.cut()
        self.signature, self.last = sig, stamp
        epoch = self.epoch
        state = self.reader.sample(self.slot)
        if state is None or (self.packet is not None and state.packet < self.packet):
            self.stop("패드 연결 변경 · 슬롯을 확인하고 다시 시작하세요.")
            return
        self.packet = state.packet
        if self.reader is None or not self.focused():
            self.stop("목록 조작 종료")
            return
        if epoch != self.epoch or sig != self.selection() or perf_counter() - self.started >= 120:
            self.cut()
            return
        if sig is None:
            self.gate.invalidate()
            if self.button.text() != "패드 대기":
                self.button.setText("패드 대기")
            return
        # Unsupported digital buttons and triggers must not arm neutral.
        if state.buttons & ~sum(BUTTONS) or max(state.lt, state.rt) > 30:
            self.cut()
            return
        keys = frozenset(name for bit, (name, _) in BUTTONS.items() if state.buttons & bit)
        context = Context(epoch, f"slot-{self.slot}", self.connection, enabled=True,
                          explicit=True, focused=True, eligible=True, connected=True)
        self.sequence += 1
        action = self.gate.observe(Report(context, self.sequence, stamp, keys), context, perf_counter())
        if self.button.text() == "패드 대기":
            self.button.setText(f"패드 {self.slot+1} 사용 중")
        if action is None:
            return
        d = self.d
        row = d.near_list.currentRow()
        if action is not Action.REVIEW:
            step = -1 if action is Action.PREVIOUS else 1
            if row < 0 and step < 0:
                row = d.near_list.count()
            while True:
                row += step
                candidate = d.near_list.item(row)
                if candidate is None:
                    return
                if (candidate.flags() & Qt.ItemFlag.ItemIsSelectable
                        and candidate.data(Qt.ItemDataRole.UserRole) in d.canvas.markers):
                    break
        item = d.near_list.item(row)
        if item is None:
            return
        pid = item.data(Qt.ItemDataRole.UserRole)
        if pid not in d.canvas.markers:
            return
        if (self.epoch != epoch or not self.focused() or sig != self.selection()
                or perf_counter() - stamp > MAX_AGE or perf_counter() - self.started >= 120):
            self.cut()
            return
        if action is Action.REVIEW:
            if pid == d._selected:
                point = d.canvas.markers[pid][0]
                d.canvas.recenter(point.x(), point.y())
                d.near_feedback.setText("지도에서 선택한 지점의 위치를 확인하세요.")
        else:
            d.near_list.setCurrentRow(row)