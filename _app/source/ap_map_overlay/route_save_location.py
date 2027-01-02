"""On-demand explicit location choice for immutable local route snapshots."""
from pathlib import Path
from PyQt6.QtWidgets import QDialog,QFileDialog,QHBoxLayout,QLabel,QPlainTextEdit,QPushButton,QVBoxLayout
from .ai_dialog_theme import apply_ai_theme

class RouteSaveLocationDialog(QDialog):
    """A remembered catalog suggests a parent; never writes or chooses silently."""
    def __init__(self,parent,folder):
        super().__init__(parent);self.folder=Path(folder);self.choice=None
        self.setWindowTitle("내 경로 저장 위치");apply_ai_theme(self)
        self.resize(460,230)
        layout=QVBoxLayout(self)
        heading=QLabel("현재 경로 목록을 새 복사본으로 저장할까요?")
        heading.setObjectName("aiHeading");heading.setWordWrap(True);layout.addWidget(heading)
        note=QLabel("기존 목록과 현재 안내는 그대로 유지됩니다. 새 폴더에 기존 경로와 방금 만든 경로를 함께 저장합니다.")
        note.setObjectName("aiMuted");note.setWordWrap(True);layout.addWidget(note)
        self.path=QPlainTextEdit(str(self.folder));self.path.setReadOnly(True)
        self.path.setFixedHeight(58);self.path.setToolTip(str(self.folder))
        self.path.setAccessibleName("새 목록이 저장될 상위 폴더")
        layout.addWidget(self.path)
        actions=QHBoxLayout()
        self.keep=QPushButton("이 위치에 저장");self.keep.setObjectName("aiPrimary");self.keep.setDefault(True)
        self.other=QPushButton("다른 폴더…");self.cancel=QPushButton("취소")
        self.keep.clicked.connect(lambda:self._select("current"))
        self.other.clicked.connect(lambda:self._select("other"))
        self.cancel.clicked.connect(self.reject)
        for button in (self.keep,self.other,self.cancel):actions.addWidget(button)
        layout.addLayout(actions)
    def _select(self,choice):
        self.choice=choice;self.accept()

def choose_snapshot_parent(parent,current_root,*,title="내 경로 목록을 저장할 폴더"):
    """First save always asks for a folder; repeat save allows one explicit choice."""
    folder=Path(current_root).parent if current_root is not None else None
    if folder is not None and folder.is_dir():
        dialog=RouteSaveLocationDialog(parent,folder)
        if dialog.exec()!=QDialog.DialogCode.Accepted:return ""
        if dialog.choice=="current":
            if not folder.is_dir():raise ValueError("저장 폴더가 변경되었습니다. 다른 폴더를 선택하세요.")
            return str(folder)
        if dialog.choice!="other":return ""
    return QFileDialog.getExistingDirectory(parent,title,str(folder) if folder and folder.is_dir() else "")
