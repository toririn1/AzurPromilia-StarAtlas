"""First-use UI for explicit legacy record import. No import on dismissal."""
from threading import Event
from pathlib import Path
from PyQt6.QtCore import QThread, pyqtSignal, Qt
from PyQt6.QtWidgets import (QApplication,QDialog,QVBoxLayout,QHBoxLayout,QLabel,
    QPushButton,QFileDialog,QMessageBox,QProgressBar)
import legacy_migration as migration

def message(error):
    if isinstance(error,migration.Rejected):return str(error)
    return "파일을 안전하게 읽거나 저장하지 못했습니다. 권한과 파일 잠금을 확인한 뒤 다시 시도해 주세요. 기존 기록은 변경하지 않았습니다."

class ImportChoice(QDialog):
    def __init__(self,parent=None):
        super().__init__(parent);self.choice="cancel"
        self.setWindowTitle("StarAtlas · 첫 기록 준비")
        layout=QVBoxLayout(self)
        title=QLabel("기존 기록을 가져올까요?");title.setWordWrap(True);layout.addWidget(title)
        text=QLabel("기존 R4 폴더에서 진행 기록과 설정의 사본을 가져옵니다. 기존 폴더는 그대로 둡니다. 새 기록으로 시작하면 이 설치에는 나중에 덮어쓸 수 없습니다.")
        text.setWordWrap(True);layout.addWidget(text)
        for label,value in [("기존 기록 가져오기","import"),("새 기록으로 시작","new"),("취소","cancel")]:
            b=QPushButton(label);b.setAccessibleName(label);b.setAutoDefault(False)
            b.clicked.connect(lambda checked=False,v=value:self.select(v));layout.addWidget(b)
            if value=="cancel":b.setDefault(True)
        self.resize(420,200)
    def select(self,value):
        self.choice=value;self.accept()

class Worker(QThread):
    progress=pyqtSignal(int,int)
    def __init__(self,selected,installed,parent=None):
        super().__init__(parent);self.selected=selected;self.installed=installed
        self.stop_event=Event();self.result=None;self.error=None
    def run(self):
        try:
            self.result=migration.import_records(self.selected,self.installed,consent=True,
                cancel=self.stop_event.is_set,progress=self.progress.emit)
        except Exception as e:self.error=e

class Progress(QDialog):
    def __init__(self,selected,installed,parent=None):
        super().__init__(parent);self.setWindowTitle("기존 기록 가져오기")
        self.worker=Worker(selected,installed,self);self.finished_work=False
        l=QVBoxLayout(self);self.label=QLabel("기록을 복사하고 확인합니다.");self.label.setWordWrap(True);l.addWidget(self.label)
        self.bar=QProgressBar();self.bar.setRange(0,1);l.addWidget(self.bar)
        self.cancel=QPushButton("취소");self.cancel.clicked.connect(self.request_cancel);l.addWidget(self.cancel)
        self.worker.progress.connect(self.advance);self.worker.finished.connect(self.done_work)
        self.resize(400,120)
    def advance(self,n,total):
        self.bar.setRange(0,max(1,total));self.bar.setValue(n)
    def request_cancel(self):
        self.worker.stop_event.set();self.cancel.setEnabled(False)
        self.label.setText("취소를 기다리는 중입니다. 기존 기록은 유지됩니다.")
    def reject(self):
        if self.finished_work:super().reject()
        else:self.request_cancel()
    def closeEvent(self,event):
        if self.finished_work:event.accept()
        else:event.ignore();self.request_cancel()
    def done_work(self):
        self.finished_work=True
        if self.worker.result is not None:self.accept()
        else:super().reject()
    def run(self):
        self.worker.start()
        result=self.exec()
        self.worker.wait()
        return result,self.worker.result,self.worker.error

def offer(installed):
    """Return True only when normal startup may proceed."""
    while True:
        choice=ImportChoice()
        if choice.exec()!=QDialog.DialogCode.Accepted:return False
        if choice.choice=="cancel":return False
        if choice.choice=="new":return True
        selected=QFileDialog.getExistingDirectory(None,"기록을 가져올 기존 R4 폴더 선택",str(Path(installed).parent.parent))
        if not selected:continue
        try:plan=migration.preview(Path(selected),installed)
        except (ValueError,OSError,TypeError,RecursionError,OverflowError) as e:
            QMessageBox.warning(None,"기존 기록 확인",message(e));continue
        answer=QMessageBox.question(None,"가져오기 확인",
            f"진행 기록과 설정 {plan['files']}개 파일을 새 폴더로 복사합니다.\n"
            f"실행 정보·로그 등 {plan['skipped']}개 항목은 제외합니다.\n"
            "기존 StarAtlas를 트레이에서 완전히 종료했는지 확인하세요. 기존 폴더는 변경하지 않습니다.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer!=QMessageBox.StandardButton.Yes:continue
        dialog=Progress(Path(selected),installed)
        _,result,error=dialog.run()
        if result is not None:
            QMessageBox.information(None,"기록 준비 완료","기존 기록의 사본을 확인했습니다. 원본은 그대로 유지됩니다.")
            return True
        if isinstance(error,migration.Cancelled):continue
        QMessageBox.warning(None,"가져오기 중단",message(error))
