"""Local, static assistance: search changes no application or profile state."""
from dataclasses import dataclass
import re
import unicodedata
from PyQt6.QtCore import Qt, QSignalBlocker, QTimer
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QLabel, QPushButton,
                             QLineEdit, QListWidget, QListWidgetItem, QScrollArea)


@dataclass(frozen=True)
class HelpEntry:
    title: str
    words: str
    where: str
    detail: str
    page: str = ""
    target: str = ""
    advanced: bool = False


ENTRIES = (
    HelpEntry("방송·원격 화면에 표시", "OBS 방송 송출 스트리밍 문라이트 moonlight 공유 노란 테두리 캡처 WGC",
              "게임 연결·캡처 › 캡처 방식 설정",
              "원격 화면이나 방송에서 오버레이가 안 보이면 호환 모드를 확인하세요. Windows 10에서 WGC의 노란 테두리는 정상입니다. 변경 시 재시작이 필요합니다.",
              "connection", "capture_visibility_select"),
    HelpEntry("미니맵 화살표", "미니 맵 길 안내 GPS 화살표 방향",
              "지도 표시 설정 › 미니맵 길 안내 (GPS)",
              "경로를 선택하고 위치 인식이 안정되면 다음 경유 지점을 안내합니다.",
              "display", "switch:overlay_minimap_gps_enabled", True),
    HelpEntry("미니맵 경로 점선", "미니 맵 선 가이드 투명도 흐림",
              "지도 표시 설정 › 미니맵 경로 가이드선",
              "점선 표시 여부와 불투명도를 확인하세요. 100%가 가장 진합니다.",
              "display", "switch:minimap_lane_enabled", True),
    HelpEntry("게임 창 인식", "게임 연결 위치 미인식 인식 안됨 못찾음 끊김 원격 창 카메라",
              "게임 연결 › 대상 게임 창",
              "로컬 플레이는 자동 인식, 원격 창 자체를 인식할 때는 직접 선택을 확인하세요. 현재 상태의 해결 안내부터 확인하면 됩니다.",
              "connection", "capture_mode"),
    HelpEntry("화면 밖으로 나간 제어판", "화면밖 화면 밖 사라진 창 모니터 DPI 해상도 오프스크린",
              "작업 표시줄 알림 영역",
              "제어판이 화면 밖으로 나갔다면 알림 영역의 StarAtlas에서 제어판 표시를 선택하세요. 연결된 모니터 작업 영역으로 복구하는 기능이 있습니다."),
    HelpEntry("단축키 변경", "단축 키 키보드 hotkey 설정 키 변경 되돌리기",
              "설정 › 단축키",
              "변경할 단축키의 오른쪽 버튼을 눌러 키를 등록할 수 있습니다. 고정 조작키 안내도 같은 페이지에 있습니다.",
              "hotkeys", "key_hint", True),
    HelpEntry("클릭 통과와 큰 지도 선택", "클릭 통과 마우스 먹힘 포인터 F8 입력 선택",
              "설정 › 단축키",
              "큰 지도에서 F8로 마우스 선택 모드와 필터를 전환합니다. 큰 지도를 닫으면 클릭 통과 모드로 돌아갑니다.",
              "hotkeys", "key_hint", True),
    HelpEntry("오버레이 전체 표시 켜기/끄기", "숨기기 끄기 일시정지 잠깐 정지 전체 오버레이",
              "상단 상태줄 › 오버레이",
              "상단 오버레이 스위치는 큰 지도와 미니맵 오버레이 표시를 끄거나 다시 켭니다. 게임이나 앱을 종료하지 않습니다.",
              "connection", "switch:overlay_enabled"),
    HelpEntry("루트 안내 일시정지", "경로 일시정지 일시 정지 잠깐 쉬기 계속하기 재개",
              "탐험·루트 › 일시정지",
              "현재 경로와 진행 지점은 유지하고 안내만 멈춥니다. 활성 루트가 있을 때 이어서 안내로 재개합니다.",
              "routes", "pause_route_btn"),
    HelpEntry("창 닫기와 프로그램 종료", "종료 닫기 트레이 알림 영역 숨김 백그라운드",
              "작업 표시줄 알림 영역",
              "트레이가 있는 환경에서는 제어판 닫기가 숨기기일 수 있습니다. 알림 영역의 StarAtlas 종료를 선택해야 앱을 종료합니다."),
    HelpEntry("완료된 지점 숨기기", "완료 기록 체크 완료 지점 숨기기 상자 우미",
              "수집요소 표시 설정 › 완료된 지점 숨기기",
              "완료 기록을 지우지 않고 지도 표시에서 제외합니다.",
              "layers", "switch:hide_done"),
)


def _norm(value):
    return "".join(ch for ch in unicodedata.normalize("NFKC", value).casefold()
                   if not ch.isspace() and ch not in "·-›_/")


def search_entries(query):
    """Local bounded substring AND of words, plus exact compact phrase."""
    query = query[:80].strip()
    if not query:
        return ()
    compact = _norm(query)
    if not compact:
        return ()
    terms = [_norm(term) for term in re.split(r"\s+", query) if _norm(term)]
    return tuple(entry for entry in ENTRIES if
                 compact in _norm(entry.title + " " + entry.words + " " + entry.where)
                 or all(term in _norm(entry.title + " " + entry.words + " " + entry.where)
                        for term in terms))[:8]


class ContextualHelp(QWidget):
    """Collapsed, optional help on existing Help > Game connection page."""
    def __init__(self, parent, open_target, target_available):
        super().__init__(parent)
        self._open_target = open_target
        self._target_available = target_available
        self._selected = None
        col = QVBoxLayout(self)
        col.setContentsMargins(0, 0, 0, 0)
        self.toggle = QPushButton("사용법 · 설정 찾기")
        self.toggle.setCheckable(True)
        self.toggle.setAccessibleName("빠른 사용 도움말 및 설정 찾기 열기")
        col.addWidget(self.toggle)
        self.panel = QWidget(self)
        inner = QVBoxLayout(self.panel)
        inner.setContentsMargins(4, 4, 4, 4)
        steps = QLabel("1. 게임 연결·캡처에서 현재 인식 상태 확인\n2. 탐험·루트에서 안내할 루트 선택 또는 새 루트 만들기\n3. 지도 표시 설정 또는 수집요소 표시 설정에서 필요한 표시 선택")
        steps.setWordWrap(True)
        inner.addWidget(steps)
        distinction = QLabel("제어판 닫기(트레이가 있는 경우)는 숨김 · 일시정지는 루트 안내만 정지 · 오버레이 끄기는 큰 지도와 미니맵 표시 끄기 · 게임 위 화면 숨기기는 인식과 기록 유지 · 완전히 종료는 앱 종료")
        distinction.setWordWrap(True)
        inner.addWidget(distinction)
        self.query = QLineEdit()
        self.query.setMaxLength(80)
        self.query.setAccessibleName("설정 검색")
        self.query.setPlaceholderText("예: 방송, 노란 테두리, 미니맵, 화면 밖, 단축키")
        inner.addWidget(self.query)
        self.results = QListWidget()
        # Native platform palettes must not produce a white list inside the dark hub.
        self.results.setStyleSheet(
            "QListWidget { background:#13232D; color:#EAF2F4; border:1px solid #38505E; border-radius:4px; }"
            "QListWidget::item { padding:4px 8px; }"
            "QListWidget::item:selected { background:#2D7569; color:#FFFFFF; }"
        )
        self.results.setAccessibleName("설정 검색 결과")
        self.results.setMaximumHeight(108)
        self.results.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        inner.addWidget(self.results)
        self.detail = QLabel("검색어를 입력하세요. 검색만으로 설정이 변경되지 않습니다.")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        inner.addWidget(self.detail)
        self.jump = QPushButton("설정 위치 열기")
        self.jump.setEnabled(False)
        inner.addWidget(self.jump)
        col.addWidget(self.panel)
        self.panel.hide()
        self.toggle.toggled.connect(self._toggle_panel)
        self.query.textChanged.connect(self._search)
        self.results.currentItemChanged.connect(self._select)
        self.jump.clicked.connect(self._jump)

    def _toggle_panel(self, visible):
        self.panel.setVisible(visible)
        if visible:
            # One explicit expand, one deferred layout/focus action; no polling.
            QTimer.singleShot(0, self._focus_panel)

    def _focus_panel(self):
        if not self.panel.isVisible():
            return
        self.query.setFocus(Qt.FocusReason.OtherFocusReason)
        parent = self.parentWidget()
        while parent is not None and not isinstance(parent, QScrollArea):
            parent = parent.parentWidget()
        if parent is not None:
            parent.ensureWidgetVisible(self.jump, 8, 12)

    def _search(self, query):
        entries = search_entries(query)
        blocker = QSignalBlocker(self.results)
        self.results.clear()
        for entry in entries:
            item = QListWidgetItem(entry.title)
            item.setData(Qt.ItemDataRole.UserRole, entry)
            self.results.addItem(item)
        del blocker
        self.results.setCurrentRow(0 if entries else -1)
        if not entries:
            self._select(None, None)
            self.detail.setText("다른 말로 검색해 보세요." if query.strip()
                                else "검색어를 입력하세요. 검색만으로 설정이 변경되지 않습니다.")

    def _select(self, item, _previous):
        self._selected = item.data(Qt.ItemDataRole.UserRole) if item is not None else None
        entry = self._selected
        if entry is None:
            self.jump.setEnabled(False)
            return
        available = bool(entry.target and self._target_available(entry))
        self.detail.setText(entry.where + "\n" + entry.detail
                            + ("\n이 환경에서는 해당 설정이 제공되지 않습니다."
                               if entry.target and not available else ""))
        self.jump.setEnabled(available)

    def _jump(self):
        if self._selected is not None and self._target_available(self._selected):
            self._open_target(self._selected)

def help_target(hub, entry):
    """Resolve only a declared existing control. No arbitrary query attribute lookup."""
    if entry not in ENTRIES or not entry.target:
        return None
    # page_by_id is populated after builders return; this is only called on demand.
    if entry.page not in hub.page_by_id:
        return None
    if entry.target.startswith("switch:"):
        return hub.switches.get(entry.target.removeprefix("switch:"))
    return getattr(hub, entry.target, None)


def open_help_target(hub, entry):
    target = help_target(hub, entry)
    if target is None:
        return False
    # Mode switch is a view-only action and exposes hidden advanced controls.
    if entry.advanced and not hub._advanced_mode:
        hub.mode_select.setCurrentIndex(1)
    hub.select_page(entry.page)
    page = hub.page_by_id[entry.page]
    from PyQt6.QtWidgets import QScrollArea
    if isinstance(page, QScrollArea) and page.widget().isAncestorOf(target):
        page.ensureWidgetVisible(target, 8, 20)
    # Focus without activation or edit. For read-only labels/disabled controls,
    # focus the containing page so the user can still scroll.
    if target.isEnabled() and target.focusPolicy() != Qt.FocusPolicy.NoFocus:
        target.setFocus(Qt.FocusReason.OtherFocusReason)
    else:
        page.setFocus(Qt.FocusReason.OtherFocusReason)
    return True
