"""Nonmodal novice panels. All changes use the hub's existing controller."""
from functools import partial
from PyQt6.QtCore import QPoint, Qt, QSignalBlocker
from PyQt6.QtWidgets import (QDialog, QLabel, QPushButton, QCheckBox, QVBoxLayout,
                            QHBoxLayout, QGridLayout, QScrollArea, QWidget, QFrame)
from .desktop_theme import desktop_qss
from .ui_text_scale import register_window
from .database import FILTER_GROUPS
from .localization_ko import filter_display_label

FILTER_SECTIONS = (
    ("수집", ("chest","daily_chest","wumi","astraxiom","egg")),
    ("도전·탐험", ("kibo_puzzle","challenge","explore_misc")),
    ("전투·기타", ("boss","sidequest","teleport")),
)
STANDARD_KEYS = tuple(key for _,keys in FILTER_SECTIONS for key in keys)

PANEL_STYLE = desktop_qss("""
QDialog, QWidget#noviceContent {background:#0E1A22;color:#EAF2F4;}
QLabel {color:#EAF2F4;}
QLabel#panelTitle {font-size:19px;color:@UI_ACCENT@;font-weight:bold;}
QLabel#section {color:@UI_ACCENT@;font-weight:bold;}
QLabel#quiet {color:#A4B7C2;}
QPushButton {background:@UI_BUTTON@;color:#EAF2F4;border:1px solid @UI_BORDER@;border-radius:6px;padding:6px;}
QPushButton:hover {background:@UI_HOVER@;}
QPushButton:focus,QCheckBox:focus {border:1px solid @UI_FOCUS@;}
QPushButton#guideAction {text-align:left;font-weight:bold;}
QPushButton#guideAction:focus {border-color:@UI_FOCUS@;}
QPushButton#primary {background:@UI_ACCENT@;color:@UI_ACCENT_INK@;font-weight:bold;}
QCheckBox {color:#EAF2F4;padding:4px;spacing:7px;}
QCheckBox::indicator {width:18px;height:18px;border:1px solid @UI_BORDER@;border-radius:4px;background:#263945;}
QCheckBox::indicator:checked {background:@UI_ACCENT@;image:url(@UI_CHECK@);}
QScrollArea {background:#0E1A22;border:0;}
QScrollBar:vertical {background:#192630;width:12px;}
QScrollBar::handle:vertical {background:@UI_SCROLL@;min-height:22px;border-radius:4px;}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
""")

def show_adjacent(panel, owner):
    """Prefer right/left of the owner, then fit wholly within its work area."""
    screen=owner.screen()
    if screen is None:return
    area=screen.availableGeometry()
    from .ui_text_scale import current_scale
    scale=current_scale()
    hint=panel.scroll.widget().minimumSizeHint()
    desired_width=max(400 if scale==100 else 460,hint.width()+56,panel.minimumSizeHint().width())
    desired_height=520 if scale==100 else 650
    panel.resize(min(desired_width,max(1,area.width()-24)),
                 min(desired_height,max(1,area.height()-54)))
    panel.scroll.verticalScrollBar().setValue(0)
    panel.scroll.horizontalScrollBar().setValue(0)
    panel.show()
    frame=panel.frameGeometry()
    width,height=frame.width(),frame.height()
    anchor=owner.frameGeometry()
    right=anchor.right()+9
    left=anchor.left()-width-8
    x=right if right+width<=area.right()+1 else left if left>=area.left() else anchor.left()
    x=max(area.left(),min(x,area.right()-width+1))
    y=max(area.top(),min(anchor.top(),area.bottom()-height+1))
    panel.move(QPoint(x,y))
    panel.raise_()
    panel.activateWindow()

def panel_shell(dialog,title,subtitle):
    dialog.setWindowTitle("StarAtlas · "+title)
    dialog.setWindowModality(Qt.WindowModality.NonModal)
    dialog.setStyleSheet(PANEL_STYLE)
    root=QVBoxLayout(dialog);root.setContentsMargins(14,12,14,12);root.setSpacing(8)
    heading=QLabel(title);heading.setObjectName("panelTitle");heading.setWordWrap(True)
    root.addWidget(heading)
    note=QLabel(subtitle);note.setObjectName("quiet");note.setWordWrap(True);root.addWidget(note)
    scroll=QScrollArea();scroll.setWidgetResizable(True);scroll.setFrameShape(QFrame.Shape.NoFrame)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    inner=QWidget();inner.setObjectName("noviceContent");scroll.setWidget(inner)
    body=QVBoxLayout(inner);body.setContentsMargins(0,0,0,0);body.setSpacing(5)
    root.addWidget(scroll,1)
    return root,body,scroll

def button(text,callback,role=""):
    b=QPushButton(text);b.setObjectName(role);b.setMinimumHeight(32)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.clicked.connect(lambda checked=False:callback())
    return b

class CollectibleQuickPanel(QDialog):
    def __init__(self,hub):
        super().__init__(hub,Qt.WindowType.Dialog|Qt.WindowType.WindowCloseButtonHint)
        self.hub=hub
        root,body,self.scroll=panel_shell(self,"수집요소 표시 설정","전체 지도와 게임 위 지도에 즉시 적용됩니다. 수집 기록은 유지됩니다.")
        row=QHBoxLayout()
        self.all_on=button("일반 지점 모두 켜기",lambda:hub.set_standard_groups(STANDARD_KEYS))
        self.all_off=button("모두 끄기",hub.clear_all_collectible_filters)
        self.all_off.setToolTip("일반 지점과 키보·채집물 종류 선택을 모두 해제합니다.")
        self.all_on.setToolTip("일반 지점을 모두 켭니다. 키보·채집물은 선택한 종류를 유지합니다.")
        row.addWidget(self.all_on,1);row.addWidget(self.all_off,1);body.addLayout(row)
        self.checks={}
        labels={g["id"]:filter_display_label(g) for g in FILTER_GROUPS}
        for title,keys in FILTER_SECTIONS:
            l=QLabel(title);l.setObjectName("section");body.addWidget(l)
            grid=QGridLayout();grid.setHorizontalSpacing(6);grid.setVerticalSpacing(2)
            for i,key in enumerate(keys):
                cb=QCheckBox(labels[key]);cb.setAccessibleName(labels[key]);cb.setMinimumHeight(29)
                cb.clicked.connect(partial(hub.toggle_group,key))
                self.checks[key]=cb;grid.addWidget(cb,i//2,i%2)
            body.addLayout(grid)
        row=QHBoxLayout()
        self.kibo=button("키보 종류 선택",partial(hub.open_native_filter,"kibo"))
        self.collect=button("채집물 종류 선택",partial(hub.open_native_filter,"collect"))
        row.addWidget(self.kibo,1);row.addWidget(self.collect,1)
        body.addLayout(row)
        self.hide_done=QCheckBox("완료된 지점 숨기기")
        self.hide_done.clicked.connect(lambda on:hub.set_option("hide_done",on))
        body.addWidget(self.hide_done);body.addStretch()
        row=QHBoxLayout()
        self.detail=button("상세 설정",self.open_detail)
        row.addWidget(self.detail,1);row.addWidget(button("닫기",self.close,"primary"),1)
        root.addLayout(row)
        register_window(self)
        self.resize(420,520)
        self.sync()

    def open_detail(self):
        self.close();self.hub.open_expanded_management();self.hub.select_page("layers")

    def sync(self,filters=None):
        if filters is None:filters=self.hub.db.get_filter_state()
        for key,cb in self.checks.items():
            with QSignalBlocker(cb):cb.setChecked(key in filters["active_groups"])
        with QSignalBlocker(self.hide_done):self.hide_done.setChecked(filters["hide_done"])
        self.kibo.setText(f'키보 종류 ({len(filters["selected_kibo_species"])})')
        self.collect.setText(f'채집물 종류 ({len(filters["selected_collect_items"])})')

class FirstUsePanel(QDialog):
    def __init__(self,home):
        super().__init__(home.hub,Qt.WindowType.Dialog|Qt.WindowType.WindowCloseButtonHint)
        self.home=home
        hub=home.hub
        root,body,self.scroll=panel_shell(self,"처음 사용하기","필요한 기능만 골라 사용하세요. 언제든 간편 제어판에서 다시 열 수 있습니다.")
        self.notes=[];self.actions=[]
        for title,text,action in (
            ("1  게임 연결","필드에서 게임 연결 상태와 게임 위 표시 설정을 확인하세요.",hub.open_tracking_recovery),
            ("2  루트 골라 시작하기","스타아틀라스 제공 루트나 다른 유저의 공유 루트를 선택해 안내를 시작하세요.",home._open_provided),
            ("3  게임 위 지도","F9로 게임 위 지도를 열고 닫습니다.",home.float_map.click),
            ("4  완료·취소 단축키","",lambda:hub.open_compact_page("hotkeys")),
            ("5  업데이트","간편 제어판에서 자동 설치와 게임 알림을 각각 선택하세요.",home._focus_update),
        ):
            b=button(title+"  ›",lambda fn=action:self.navigate(fn),"guideAction")
            b.setAccessibleName(title+" 열기")
            b.setToolTip("누르면 해당 기능으로 이동합니다.")
            self.actions.append(b);body.addWidget(b)
            note=QLabel(text);note.setObjectName("quiet");note.setWordWrap(True)
            body.addWidget(note);self.notes.append(note)
        tray_note=QLabel("창을 닫으면 트레이로 숨깁니다(트레이 사용 시). 완전히 종료하려면 간편 또는 상세 제어판의 ‘완전히 종료’ 버튼을 누르세요.")
        tray_note.setObjectName("quiet");tray_note.setWordWrap(True);body.addWidget(tray_note)
        body.addStretch()
        self.skip=button("건너뛰기 · 다시 표시 안 함",self.dismiss)
        root.addWidget(self.skip)
        root.addWidget(button("닫기",self.close,"primary"))
        register_window(self)
        self.resize(370,510)
        self.sync_keys()

    def sync_keys(self):
        db=self.home.hub.db
        self.notes[3].setText(f"지원 지점은 자동 체크됩니다. 직접 완료: {db.hotkey_mark_nearest} · 최근 체크 취소: {db.hotkey_undo_mark}")

    def navigate(self,action):
        self.close();self.home.hub.activateWindow();action()

    def dismiss(self):
        from .first_use import dismiss
        if dismiss(self.home.hub.db.state_file.parent):
            self.home._start_offer=False
            self.close()
        else:
            self.skip.setText("저장 실패 · 다시 시도")
            self.skip.setToolTip("안내를 닫을 수 있으며 다시 표시하지 않으려면 재시도하세요.")

class DisplayQuickPanel(QDialog):
    def __init__(self,hub):
        super().__init__(hub,Qt.WindowType.Dialog|Qt.WindowType.WindowCloseButtonHint)
        self.hub=hub
        from .control_hub_window import DISPLAY_PRESETS,DISPLAY_OPTIONS
        root,body,self.scroll=panel_shell(self,"지도 표시 설정","표시만 바뀝니다. 수집 기록과 진행 중인 경로는 유지됩니다.")
        self.presets={}
        for key,(title,_values,detail) in DISPLAY_PRESETS.items():
            b=button(title,lambda k=key:self.choose(k),"primary")
            b.setToolTip(detail);body.addWidget(b);self.presets[key]=b
        self.checks={}
        for key,title,detail in DISPLAY_OPTIONS:
            b=QCheckBox(title);b.setToolTip(detail);b.setMinimumHeight(30)
            b.clicked.connect(lambda on,k=key:self.change(k,on))
            body.addWidget(b);self.checks[key]=b
        body.addStretch()
        actions=QHBoxLayout()
        actions.addWidget(button("상세 지도 설정",self.open_detail))
        actions.addWidget(button("닫기",self.close,"primary"))
        root.addLayout(actions)
        register_window(self);self.resize(420,520);self.sync()

    def open_detail(self):
        self.close()
        self.hub.open_expanded_management()
        self.hub.select_page("display")

    def choose(self,key):
        self.hub.apply_display_preset(key);self.sync()

    def change(self,key,on):
        self.hub.set_option(key,on);self.sync()

    def sync(self):
        filters=self.hub.db.get_filter_state()
        for key,b in self.checks.items():
            with QSignalBlocker(b):b.setChecked(bool(filters.get(key)))


class CaptureQuickPanel(QDialog):
    def __init__(self,hub):
        super().__init__(hub,Qt.WindowType.Dialog|Qt.WindowType.WindowCloseButtonHint)
        self.hub=hub
        root,body,self.scroll=panel_shell(self,"캡처 방식","변경은 StarAtlas 재시작 후 적용됩니다.")
        self.choices={}
        for mode,title,detail in (
            ("pc","일반 플레이","방송·원격 화면에서 오버레이를 숨깁니다."),
            ("moonlight","오리 호환","Lossless Scaling 사용 시 선택하세요. 방송 화면에 오버레이가 보일 수 있습니다.")):
            b=button(title,lambda m=mode:self.choose(m),"primary")
            body.addWidget(b);self.choices[mode]=b
            note=QLabel(detail);note.setWordWrap(True);body.addWidget(note)
        body.addStretch();root.addWidget(button("닫기",self.close,"primary"))
        register_window(self);self.resize(410,360);self.sync()

    def choose(self,mode):
        self.hub._set_capture_selection(mode);self.sync()

    def sync(self):
        for mode,b in self.choices.items():
            b.setText(("✓ " if self.hub.capture_preference.selected_mode==mode else "")+
                      ("일반 플레이" if mode=="pc" else "오리 호환"))
