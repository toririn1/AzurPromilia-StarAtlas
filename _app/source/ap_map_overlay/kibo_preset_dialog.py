"""Explicit local recommendation picker; no route mutation until confirmed."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,
    QListWidget,QListWidgetItem,QPushButton)
from .ai_dialog_theme import apply_ai_theme
from .kibo_preset_core import BUILTIN_PRESETS,preview

class KiboPresetDialog(QDialog):
    def __init__(self,parent,region,region_name,pois):
        super().__init__(parent)
        self.region=region;self.pois=pois;self.groups=()
        self.rows=()
        self.setWindowTitle("추천 키보");self.resize(560,540)
        apply_ai_theme(self)
        lay=QVBoxLayout(self)
        title=QLabel("추천 키보 · "+region_name);title.setObjectName("aiHeading");lay.addWidget(title)
        row=QHBoxLayout();self.kind=QComboBox();self.kind.addItem("전투 캐릭터","combat");self.kind.addItem("하우징 작업","housing")
        self.preset=QComboBox();row.addWidget(self.kind,1);row.addWidget(self.preset,1);lay.addLayout(row)
        self.condition=QLabel();self.condition.setWordWrap(True);lay.addWidget(self.condition)
        self.acquisition=QComboBox();self.acquisition.addItem("일반 야생","ordinary");self.acquisition.addItem("보스 별도 선택","boss");lay.addWidget(self.acquisition)
        self.items=QListWidget();self.items.setWordWrap(True);lay.addWidget(self.items,1)
        row=QHBoxLayout();self.all_button=QPushButton("가능한 목표 모두 체크");row.addWidget(self.all_button)
        self.none_button=QPushButton("모두 해제");row.addWidget(self.none_button);lay.addLayout(row)
        self.info=QLabel("지도 후보만 추가합니다. 실제 출현이나 특성은 확정되지 않습니다.");self.info.setWordWrap(True);self.info.setObjectName("aiMuted");lay.addWidget(self.info)
        self.source=QLabel();self.source.setWordWrap(True);self.source.setTextFormat(Qt.TextFormat.PlainText)
        self.source.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.source.setObjectName("aiMuted");self.source.hide();lay.addWidget(self.source)
        self.source_button=QPushButton("조건·출처 보기");self.source_button.setCheckable(True);self.source_button.toggled.connect(self.source.setVisible);lay.addWidget(self.source_button)
        row=QHBoxLayout();self.add=QPushButton("체크한 목표 추가");self.add.setObjectName("aiPrimary");row.addWidget(self.add,1)
        cancel=QPushButton("취소");cancel.clicked.connect(self.reject);row.addWidget(cancel);lay.addLayout(row)
        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.preset.currentIndexChanged.connect(self._rebuild)
        self.acquisition.currentIndexChanged.connect(self._rebuild)
        self.items.itemChanged.connect(self._update)
        self.all_button.clicked.connect(lambda:self._check(True))
        self.none_button.clicked.connect(lambda:self._check(False))
        self.add.clicked.connect(self._accept_checked)
        self._kind_changed()

    def _kind_changed(self,*_):
        self.preset.blockSignals(True);self.preset.clear()
        for p in BUILTIN_PRESETS:
            if p.kind==self.kind.currentData():self.preset.addItem(p.title,p)
        self.preset.blockSignals(False);self._rebuild()

    def _rebuild(self,*_):
        p=self.preset.currentData();self.items.blockSignals(True);self.items.clear()
        self.rows=preview(p,self.region,self.pois,acquisition=self.acquisition.currentData()) if p else ()
        for i,r in enumerate(self.rows):
            item=QListWidgetItem(r.candidate.name+" · "+r.status)
            item.setData(Qt.ItemDataRole.UserRole,i);item.setToolTip(r.candidate.note)
            if r.group is not None:
                item.setFlags(item.flags()|Qt.ItemFlag.ItemIsUserCheckable)
                item.setCheckState(Qt.CheckState.Unchecked)
            else:item.setFlags(Qt.ItemFlag.ItemIsEnabled)
            self.items.addItem(item)
        self.items.blockSignals(False)
        self.condition.setText(p.condition if p else "")
        self.source.setText("검토: "+p.reviewed_at+" / "+p.version+"\n"+"\n".join(p.sources) if p else "")
        self._update()

    def _checked(self):
        return tuple(r.group for i,r in enumerate(self.rows) if r.group is not None and
                     self.items.item(i).checkState()==Qt.CheckState.Checked)

    def _check(self,checked):
        self.items.blockSignals(True)
        for i,r in enumerate(self.rows):
            if r.group is not None:self.items.item(i).setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.items.blockSignals(False);self._update()

    def _update(self,*_):
        groups=self._checked()
        self.add.setEnabled(bool(groups))
        self.all_button.setEnabled(any(r.group is not None for r in self.rows))
        self.add.setText(f"체크한 목표 {len(groups)}개 추가" if groups else "체크한 목표 추가")

    def _accept_checked(self):
        self.groups=self._checked()
        if self.groups:self.accept()
