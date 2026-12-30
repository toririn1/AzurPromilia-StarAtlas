"""Compact optional farming timer; open only from the advanced route page."""
from PyQt6.QtCore import QTimer,Qt,QEvent
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QFormLayout,QLabel,
                             QPushButton,QComboBox,QSpinBox,QWidget)
from .farm_timer import TimerStore,choices,timer_status
from .ai_dialog_theme import apply_ai_theme

def _clock(seconds):
    h,r=divmod(seconds,3600);m,s=divmod(r,60)
    return f"{h}:{m:02}:{s:02}" if h else f"{m:02}:{s:02}"

def _plain(text):
    lbl=QLabel(text)
    lbl.setTextFormat(Qt.TextFormat.PlainText);lbl.setWordWrap(True)
    return lbl

class FarmTimerDialog(QDialog):
    def __init__(self,db,gps,path,parent=None):
        super().__init__(parent)
        self.db,self.gps=db,gps
        self.store=TimerStore(path)
        self.snapshot=gps.get_snapshot()
        self.profile=(db.active_profile_id,db.profile_revision)
        self.rows=choices(db,self.snapshot)
        self.setWindowTitle("반복 런 기록")
        self.setMinimumWidth(340);self.resize(420,200)
        col=QVBoxLayout(self);col.setSpacing(9)
        col.addWidget(_plain("직접 처치하거나 포획한 지점을 선택해 기록하세요. 안내 진행도와 별개입니다."))
        self.target=QComboBox()
        self.target.setMaxVisibleItems(12)
        for t,label,_ in self.rows:self.target.addItem(label,t)
        if not self.rows:
            self.target.addItem("기록 가능한 경로 지점 없음")
        col.addWidget(self.target)
        self.status=_plain("")
        self.status.setStyleSheet("font-weight:600;")
        col.addWidget(self.status)
        line=QHBoxLayout()
        self.kill=QPushButton("처치 기록");self.capture=QPushButton("포획 기록")
        self.kill.clicked.connect(lambda:self.record("kill"))
        self.capture.clicked.connect(lambda:self.record("capture"))
        line.addWidget(self.kill);line.addWidget(self.capture);col.addLayout(line)
        line=QHBoxLayout()
        self.settings=QPushButton("시간 설정 ▸");self.settings.setCheckable(True)
        self.undo=QPushButton("기록 취소");self.reset=QPushButton("초기화")
        self.undo.clicked.connect(lambda:self.mutate("undo"));self.reset.clicked.connect(lambda:self.mutate("reset"))
        for b in (self.settings,self.undo,self.reset):line.addWidget(b)
        col.addLayout(line)
        self.panel=QWidget();form=QFormLayout(self.panel);form.setContentsMargins(0,0,0,0)
        self.spins={}
        for action,name in (("kill","처치 후 확인"),("capture","포획 후 확인")):
            spin=QSpinBox();spin.setRange(0,1440);spin.setSpecialValueText("미설정");spin.setSuffix("분")
            form.addRow(name,spin);self.spins[action]=spin
        self.community=QPushButton("일반 무리 처치 참고값 10분 적용")
        self.community.setToolTip("커뮤니티 관측값입니다. 실제 재등장이나 포획 쿨다운을 보장하지 않습니다.")
        form.addRow(self.community)
        form.addRow(_plain("시간은 다음 기록부터 적용됩니다. 미설정이면 경과 시간만 표시합니다."))
        col.addWidget(self.panel);self.panel.hide()
        self.settings.toggled.connect(self._toggle_settings)
        self.community.clicked.connect(self._community)
        self.spins["kill"].valueChanged.connect(self._manual_duration)
        self.error=_plain("");self.error.hide();col.addWidget(self.error)
        self.community_selected=False
        self.target.currentIndexChanged.connect(self._select)
        # Explicitly select the last reached/current point; user must press Record.
        cursor=getattr(self.snapshot,"active_idx",0)
        default=next((j for j,(_,_,i) in enumerate(self.rows) if i==max(0,cursor-1)),0)
        self.target.setCurrentIndex(default)
        self._select()
        self.tick=QTimer(self,interval=1000)
        self.tick.timeout.connect(self.refresh)
        apply_ai_theme(self)
    def _toggle_settings(self,on):
        self.panel.setVisible(on);self.settings.setText("시간 설정 ▾" if on else "시간 설정 ▸")
        self.adjustSize()
    def _target(self):
        i=self.target.currentIndex()
        return self.rows[i][0] if 0<=i<len(self.rows) else None
    def _profile_ok(self):
        return self.profile==(self.db.active_profile_id,self.db.profile_revision)
    def _action_target(self):
        target=self._target()
        if target is None or not self._profile_ok():
            raise ValueError("프로필 또는 지점이 변경되었습니다. 창을 다시 열어 주세요.")
        now=self.gps.get_snapshot()
        if now.route_id!=self.snapshot.route_id or target not in {t for t,_,_ in choices(self.db,now)}:
            raise ValueError("경로가 변경되었습니다. 창을 다시 열어 주세요.")
        return target
    def _select(self,*_):
        t=self._target();self.community_selected=False
        for action,spin in self.spins.items():
            p=self.store.preference(t,action) if t is not None else {"seconds":None,"source":"unknown"}
            spin.blockSignals(True);spin.setValue((p["seconds"] or 0)//60);spin.blockSignals(False)
            if action=="kill":self.community_selected=p["source"]=="community"
        self.community.setVisible(t is not None and t.kind=="habitat")
        self.error.hide()
        self.refresh()
    def _manual_duration(self,*_):
        self.community_selected=False
    def _community(self):
        if self._target() is not None and self._target().kind=="habitat":
            self.spins["kill"].setValue(10);self.community_selected=True
    def _failure(self,error):
        self.error.setText("저장/기록 실패: "+str(error)[:170]);self.error.show()
    def record(self,action):
        try:
            target=self._action_target()
            seconds=self.spins[action].value()*60 or None
            source=("unknown" if seconds is None else
                    "community" if action=="kill" and self.community_selected and seconds==600 else "manual")
            self.store.record(target,action,seconds,source)
        except (OSError,ValueError,TypeError,KeyError) as error:
            self._failure(error);return
        self.error.hide();self.refresh()
    def mutate(self,action):
        try:
            target=self._action_target()
            # One-level undo covers both reset and a new record.
            if action=="undo":self.store.undo(target)
            elif action=="reset":self.store.reset(target)
        except (OSError,ValueError,TypeError,KeyError) as error:
            self._failure(error);return
        self.error.hide();self.refresh()
    def refresh(self):
        t=self._target();ok=t is not None and self._profile_ok()
        self.kill.setEnabled(ok);self.capture.setEnabled(ok);self.settings.setEnabled(ok)
        rec=self.store.current(t) if ok else None
        self.reset.setEnabled(rec is not None)
        self.undo.setEnabled(ok and self.store.can_undo(t))
        if not ok:
            text="경로 지점을 선택할 수 없습니다." if t is None else "프로필이 변경되었습니다. 창을 다시 열어 주세요."
        elif rec is None:text="아직 기록 없음"
        else:
            kind="처치" if rec.action=="kill" else "포획"
            state,elapsed,remain=timer_status(rec)
            basis="커뮤니티 참고" if rec.source=="community" else "내 설정"
            if state=="clock":text="시계가 변경되었습니다. 직접 확인해 주세요."
            elif state=="elapsed":text=f"{kind} 기록 · {_clock(elapsed)} 경과 (시간 미설정)"
            elif state=="waiting":text=f"{kind} 기록 · {_clock(remain)} 뒤 확인 ({basis})"
            else:text=f"{kind} 기록 · 확인 가능 ({basis}, 재등장 미확인)"
        if self.status.text()!=text:self.status.setText(text)
    def showEvent(self,event):
        super().showEvent(event);self.refresh();self._sync_tick()
    def hideEvent(self,event):
        self.tick.stop();super().hideEvent(event)
    def changeEvent(self,event):
        super().changeEvent(event)
        if event.type()==QEvent.Type.WindowStateChange and hasattr(self,"tick"):
            self._sync_tick()
    def _sync_tick(self):
        if self.isVisible() and not self.isMinimized():self.tick.start()
        else:self.tick.stop()
