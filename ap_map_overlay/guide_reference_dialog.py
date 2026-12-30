"""Small native setup dialog: two reference files, validated and optionally remembered."""
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QDialog,QFileDialog,QLabel,QCheckBox,QPushButton,QVBoxLayout,QHBoxLayout
from .ai_dialog_theme import apply_ai_theme
from .guide_reference_preferences import load_preferences,validate_reference

LABELS={"guide":"1. \uac00\uc774\ub4dc \uae30\uc900 \uc9c0\ub3c4","atlas":"2. StarAtlas \uae30\uc900 \uc9c0\ub3c4"}
NAMES={"guide":"guide-map-data.json","atlas":"atlas-static-catalog.json"}

class GuideReferenceDialog(QDialog):
    def __init__(self,parent=None,*,preference=None):
        super().__init__(parent)
        apply_ai_theme(self)
        self.setWindowTitle("\uac00\uc774\ub4dc \uacbd\ub85c \uac00\uc838\uc624\uae30 \u00b7 \uae30\uc900 \uc9c0\ub3c4")
        self.setMinimumWidth(460)
        self.refs={}
        self._paths={}
        self.status_labels={}
        self.browse_buttons={}
        saved=load_preferences(preference)
        col=QVBoxLayout(self)
        col.setContentsMargins(18,16,18,16)
        col.setSpacing(10)
        title=QLabel("\uae30\uc900 \uc9c0\ub3c4 \ub450 \ud30c\uc77c\uc744 \ucc98\uc74c \ud55c \ubc88\ub9cc \uc120\ud0dd\ud558\uc138\uc694.")
        title.setObjectName("aiHeading");title.setWordWrap(True)
        col.addWidget(title)
        note=QLabel("\uac00\uc774\ub4dc\uc758 \uc88c\ud45c\ub97c StarAtlas \uc9c0\ub3c4\uc5d0 \ub9de\ucd94\uae30 \uc704\ud574 \ud544\uc694\ud574\uc694. \uc9c0\uc815\ud55c \ub85c\uceec JSON\ub9cc \uc77d\uace0, \ud30c\uc77c \ubcf5\uc0ac\ub098 \uc778\ud130\ub137 \uc5f0\uacb0\uc740 \ud558\uc9c0 \uc54a\uc544\uc694. \ubcf4\uc720\ud558\uace0 \uc788\ub294 \uac80\uc99d\ub41c \ud30c\uc77c\uc774 \uc5c6\ub2e4\uba74 \ubcc0\ud658\ud560 \uc218 \uc5c6\uc2b5\ub2c8\ub2e4.")
        note.setObjectName("aiMuted");note.setWordWrap(True)
        col.addWidget(note)
        for role in LABELS:
            row=QHBoxLayout()
            lab=QLabel(LABELS[role]+"\n"+NAMES[role]);lab.setWordWrap(True)
            row.addWidget(lab,1)
            button=QPushButton("\ud30c\uc77c \uc120\ud0dd")
            button.clicked.connect(lambda checked=False,r=role:self.select_file(r))
            row.addWidget(button)
            self.browse_buttons[role]=button
            col.addLayout(row)
            status=QLabel("\uc544\uc9c1 \uc120\ud0dd\ud558\uc9c0 \uc54a\uc558\uc5b4\uc694.")
            status.setObjectName("aiStatus");status.setWordWrap(True);status.setTextFormat(Qt.TextFormat.PlainText)
            self.status_labels[role]=status
            col.addWidget(status)
        self.remember=QCheckBox("\ub2e4\uc74c\uc5d0\ub3c4 \ud30c\uc77c \uc704\uce58 \uae30\uc5b5\ud558\uae30")
        self.remember.setChecked(bool(saved))
        self.remember.setToolTip("\ud30c\uc77c \uc704\uce58\uc640 \ud574\uc2dc\ub9cc \uc800\uc7a5\ud558\uba70, \ub2e4\uc74c\uc5d0\ub3c4 \ud30c\uc77c\uc744 \ub2e4\uc2dc \uac80\uc99d\ud574\uc694. \uccb4\ud06c\ub97c \ud574\uc81c\ud558\uace0 \uacc4\uc18d\ud558\uba74 \uc774\uc804 \uc124\uc815\uc744 \uc78a\uc5b4\ubc84\ub824\uc694.")
        col.addWidget(self.remember)
        actions=QHBoxLayout();actions.addStretch()
        cancel=QPushButton("\ucde8\uc18c");cancel.clicked.connect(self.reject)
        self.continue_btn=QPushButton("\uacbd\ub85c \ubbf8\ub9ac\ubcf4\uae30");self.continue_btn.setObjectName("aiPrimary")
        self.continue_btn.clicked.connect(self.accept)
        actions.addWidget(cancel);actions.addWidget(self.continue_btn);col.addLayout(actions)
        for role,path in saved.items():self.set_file(role,path)
        self._update_ready()
        self.resize(560,self.sizeHint().height())

    def _update_ready(self):
        self.continue_btn.setEnabled(set(self.refs)==set(LABELS))

    def set_file(self,role,path):
        self.refs.pop(role,None)
        self._paths[role]=str(path)
        lab=self.status_labels[role]
        lab.setToolTip(str(path))
        try:
            ref=validate_reference(role,path)
        except (OSError,ValueError,TypeError,UnicodeError) as exc:
            reason=str(exc) if isinstance(exc,ValueError) else "\ud30c\uc77c\uc744 \ucc3e\uc744 \uc218 \uc5c6\uac70\ub098 \uc77d\uc744 \uc218 \uc5c6\uc5b4\uc694."
            lab.setText("\ub2e4\uc2dc \uc120\ud0dd \ud544\uc694 \u00b7 "+Path(path).name+"\n"+reason)
        else:
            self.refs[role]=ref
            lab.setText("\uac80\uc99d \uc644\ub8cc \u00b7 "+Path(ref.path).name)
        self._update_ready()

    def select_file(self,role):
        current=self._paths.get(role,"")
        start=str(Path(current).parent) if current else ""
        path,_=QFileDialog.getOpenFileName(self,LABELS[role],start,"JSON (*.json)")
        if path:self.set_file(role,path)

    def accept(self):
        if set(self.refs)==set(LABELS):super().accept()


def choose_guide_references(parent):
    dialog=GuideReferenceDialog(parent)
    if dialog.exec()!=QDialog.DialogCode.Accepted:return None
    return dialog.refs,dialog.remember.isChecked()
