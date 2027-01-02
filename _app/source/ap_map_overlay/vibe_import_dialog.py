"""Native user-reviewed local preview and optional explicit import."""
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,QLineEdit,QFileDialog,QTableWidget,QTableWidgetItem,QHeaderView,QMessageBox,QComboBox,QCheckBox)
from PyQt6.QtCore import Qt
from .ai_dialog_theme import apply_ai_theme
from .vibe_import_service import preview_file,apply_confirmed,REASON_LABELS,region_display_label

class VibeImportDialog(QDialog):
    def __init__(self,db,parent=None):
        super().__init__(parent);self.db=db;self.result=None
        apply_ai_theme(self)
        # Native table header colors must not depend on Windows light palette.
        self.setStyleSheet(self.styleSheet() + """
            QTableWidget { background:#192630; color:#EDF3F6; gridline-color:#344752; }
            QHeaderView::section { background:#243742; color:#EDF3F6; border:1px solid #455761; padding:5px; }
            QTableCornerButton::section { background:#243742; border:1px solid #455761; }
        """)
        self.setWindowTitle('다른 오버레이 기록 가져오기 · Vibe');self.resize(790,580)
        layout=QVBoxLayout(self)
        intro=QLabel('Vibe에서 내보낸 완료 기록 JSON과 원본 지도 데이터 폴더를 선택하세요. 좌표·지역·분류·ID가 정확하게 일치하는 지점만 후보가 됩니다. 원본은 변경하지 않습니다.')
        intro.setWordWrap(True);layout.addWidget(intro)
        self.file=QLineEdit(); self.file.setReadOnly(True);self.folder=QLineEdit(); self.folder.setReadOnly(True)
        for name,field,callback in [('완료 기록',self.file,self.choose_file),('Vibe 지도 데이터',self.folder,self.choose_folder)]:
            line=QHBoxLayout();line.addWidget(QLabel(name));line.addWidget(field,1);btn=QPushButton('선택');btn.clicked.connect(callback);line.addWidget(btn);layout.addLayout(line)
        controls=QHBoxLayout();self.preview_button=QPushButton('미리보기');self.preview_button.clicked.connect(self.run_preview);self.preview_button.setEnabled(False);controls.addWidget(self.preview_button)
        self.filter=QComboBox();self.filter.addItem('전체 결과',None);self.filter.currentIndexChanged.connect(self.populate);controls.addWidget(self.filter);layout.addLayout(controls)
        self.summary=QLabel('파일을 선택하면 현재 프로필과 비교할 수 있습니다.');self.summary.setWordWrap(True);layout.addWidget(self.summary)
        self.table=QTableWidget(0,4);self.table.setHorizontalHeaderLabels(['지역','지점 / 대상 ID','원본 ID','결과']);self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers);self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents);self.table.horizontalHeader().setStretchLastSection(True);layout.addWidget(self.table,1)
        notice=QLabel('Vibe의 수동 체크와 자동 체크는 구분되지 않습니다. 가져온 지점은 완료 처리되어 지도에서 숨겨질 수 있으나 게임 내 개별 확인으로 기록되지 않습니다. 기존 프로필은 가져오기 전에 백업합니다.');notice.setWordWrap(True);layout.addWidget(notice)
        self.consent=QCheckBox('바이브에서 체크한 기록을 완료로 가져오기 (게임 내 개별 확인 기록 아님)');self.consent.toggled.connect(self.update_apply);layout.addWidget(self.consent)
        self.apply_button=QPushButton('검토 후보 완료로 가져오기');self.apply_button.setObjectName("aiPrimary");self.apply_button.setEnabled(False);self.apply_button.clicked.connect(self.apply_preview);layout.addWidget(self.apply_button)
        close=QPushButton('닫기');close.clicked.connect(self.reject);layout.addWidget(close)
    def invalidate(self):
        self.result=None;self.consent.setChecked(False);self.apply_button.setEnabled(False);self.table.setRowCount(0);self.filter.clear();self.filter.addItem('전체 결과',None)
        self.summary.setText('파일을 선택한 뒤 미리보기를 실행하세요.');self.preview_button.setEnabled(bool(self.file.text() and self.folder.text()))
    def choose_file(self):
        path,_=QFileDialog.getOpenFileName(self,'Vibe 완료 기록 선택','','JSON (*.json)')
        if path:self.file.setText(path);self.invalidate()
    def choose_folder(self):
        path=QFileDialog.getExistingDirectory(self,'Vibe 지도 데이터 폴더 선택')
        if path:self.folder.setText(path);self.invalidate()
    def run_preview(self):
        self.invalidate()
        try:p=preview_file(self.db,self.file.text(),self.folder.text())
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as exc:
            QMessageBox.warning(self,'미리보기 실패',str(exc));return
        self.result=p; counts=p['counts'];self.summary.setText(' · '.join(f"{REASON_LABELS.get(k,k)} {v}개" for k,v in counts.items()) or '내보낸 완료 기록이 없습니다. 데스크톱과 웹의 저장 공간이 다를 수 있습니다.')
        self.filter.blockSignals(True)
        for k,v in counts.items():self.filter.addItem(f"{REASON_LABELS.get(k,k)} ({v})",k)
        self.filter.blockSignals(False);self.populate();self.update_apply()
    def populate(self,*_):
        if self.result is None:return
        reason=self.filter.currentData();rows=[r for r in self.result['records'] if reason is None or r['reason']==reason]
        self.table.setUpdatesEnabled(False)
        try:
            self.table.setRowCount(len(rows))
            for i,r in enumerate(rows):
                for j,text in enumerate([region_display_label(self.db,r['region']),r['name_ko'] or r['poi_id'] or '—',r['source_id'],REASON_LABELS.get(r['reason'],r['reason'])]):
                    item=QTableWidgetItem(str(text));item.setFlags(item.flags()&~Qt.ItemFlag.ItemIsEditable);self.table.setItem(i,j,item)
        finally:self.table.setUpdatesEnabled(True)

    def update_apply(self,*_):
        self.apply_button.setEnabled(bool(self.result and self.result['counts'].get('review_external_unverified',0) and self.consent.isChecked()))
    def apply_preview(self):
        if not self.result or not self.consent.isChecked():return
        n=self.result['counts'].get('review_external_unverified',0)
        if not n:return
        answer=QMessageBox.question(self,'바이브 완료 기록 가져오기',f'현재 프로필에 Vibe 체크 {n}개를 완료로 가져올까요? 개별 게임 내 확인 기록이 아니며 완료 숨기기/자동 확인 제외에 반영됩니다. 기존 설정과 다른 기록은 유지하고 프로필을 백업합니다.',QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
        if answer!=QMessageBox.StandardButton.Yes:return
        try:r=apply_confirmed(self.db,self.file.text(),self.folder.text(),self.result,accepted=True)
        except (ValueError,OSError,TypeError,KeyError,OverflowError) as error:
            self.invalidate();QMessageBox.warning(self,'가져오기 실패',str(error));return
        self.invalidate();QMessageBox.information(self,'가져오기 완료',f"{r['imported']}개 Vibe 완료를 추가했습니다.\n복원 가능한 기존 프로필 백업: {r['profile_backup']}");self.accept()
