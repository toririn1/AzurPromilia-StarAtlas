"""Native read-only preview and explicitly confirmed regional aggregate import dialog."""
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QComboBox,QSpinBox,
                             QWidget,QFormLayout,QCheckBox,QPushButton,QTextEdit,QMessageBox)
from .regional_import_service import CATEGORY_LABELS, available_regions, preview, apply_confirmed
from .localization_ko import area_label
from .ai_dialog_theme import apply_ai_theme

class RegionImportDialog(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        apply_ai_theme(self)
        self.db=db; self.current_preview=None; self.rows={}
        self.setWindowTitle("지역 탐험 기록 가져오기")
        self.setMinimumWidth(570)
        layout=QVBoxLayout(self)
        intro=QLabel("게임의 탐험 완료 화면에 나온 완료 수 / 전체 수를 입력하세요. 전부 완료된 일회성 지점만 기록합니다. 부분 완료·0개·강적·시설·키보 스타링크는 개별 완료 처리하지 않습니다.")
        intro.setWordWrap(True);layout.addWidget(intro)
        self.region=QComboBox()
        self.regions=available_regions(db)
        for r in self.regions:
            area=db.areas[r["area_id"]]
            self.region.addItem(f'{area_label(r["area_id"],area.name)} · {r["name"]}',r)
        layout.addWidget(self.region)
        self.source=QLabel();self.source.setWordWrap(True);layout.addWidget(self.source)
        self.rows_host=QWidget();self.form=QFormLayout(self.rows_host);layout.addWidget(self.rows_host)
        self.confirm_counts=QCheckBox("게임 화면과 지역·분류·전체 개수가 일치함을 확인했습니다.")
        self.confirm_inference=QCheckBox("게임 버전 미확인 · 지역 완료 개수 기반 추정 적용에 동의합니다.")
        for check in (self.confirm_counts,self.confirm_inference):
            check.setToolTip(check.text());layout.addWidget(check);check.toggled.connect(self.invalidate)
        self.result=QTextEdit();self.result.setReadOnly(True);self.result.setMinimumHeight(130)
        layout.addWidget(self.result)
        buttons=QHBoxLayout();self.preview_button=QPushButton("미리보기");self.apply_button=QPushButton("완료 지점 적용")
        self.apply_button.setObjectName("aiPrimary")
        self.close_button=QPushButton("닫기")
        for b in (self.preview_button,self.apply_button,self.close_button):buttons.addWidget(b)
        layout.addLayout(buttons)
        self.preview_button.clicked.connect(self.show_preview);self.apply_button.clicked.connect(self.apply_preview)
        self.close_button.clicked.connect(self.reject);self.region.currentIndexChanged.connect(self.rebuild)
        self.rebuild()
    def invalidate(self,*_):
        self.current_preview=None
        self.apply_button.setEnabled(False)
        self.result.setPlainText("입력 내용이 변경되었습니다. 미리보기를 다시 실행하세요.")
    def rebuild(self,*_):
        while self.form.rowCount():self.form.removeRow(0)
        self.rows={}
        self.confirm_counts.setChecked(False);self.confirm_inference.setChecked(False)
        r=self.region.currentData()
        if not r:
            self.source.setText("지역 탐험 데이터가 없습니다.");self.preview_button.setEnabled(False);self.invalidate();return
        self.source.setText("로컬 지도 자료 SHA256: "+r["goal_table_sha256"][:16]+"… · 한국 서버 공식 버전 일치 여부 미검증")
        for cat,total in r["groups"].items():
            w=QWidget();h=QHBoxLayout(w);h.setContentsMargins(0,0,0,0)
            completed=QSpinBox();overall=QSpinBox()
            for spin in (completed,overall):
                spin.setRange(-1,10000);spin.setSpecialValueText("입력");spin.setValue(-1)
                spin.valueChanged.connect(self.invalidate)
            h.addWidget(completed);h.addWidget(QLabel("/"));h.addWidget(overall);h.addWidget(QLabel(f"로컬 전체 {total}"))
            self.form.addRow(CATEGORY_LABELS.get(cat,f"기타 분류 ({cat})"),w)
            self.rows[cat]=(completed,overall)
        self.preview_button.setEnabled(True);self.invalidate()
    def show_preview(self):
        r=self.region.currentData()
        if not r:return
        counts={cat:[a.value(),b.value()] for cat,(a,b) in self.rows.items() if a.value()>=0 and b.value()>=0}
        try:
            p=preview(self.db,r["area_id"],r["region_id"],counts,self.confirm_counts.isChecked(),self.confirm_inference.isChecked())
        except (ValueError,OSError,TypeError) as error:
            self.invalidate();QMessageBox.warning(self,"미리보기 실패",str(error));return
        self.current_preview=p
        text=[]
        text.append("전체 개수 비교: "+("일치" if p["all_denominators_match"] else "미입력 또는 불일치"))
        for row in p["plan"]["results"]:
            cat=CATEGORY_LABELS.get(row["category"],"기타 분류")
            observed=row["observed"]
            status=row["status"]
            detail={"held":"보류 (전체 개수·식별값·기존 기록 충돌 등)","aggregate_only":"집계만 기록 가능 · 개별 위치 변경 없음",
                    "rejected":"입력 오류","version_review_required":"근거 검토 필요","review_ready":"검토 가능"}.get(status,"보류")
            n=row.get("candidate_count",0)
            text.append(f"{cat} {observed[0]}/{observed[1]} · {detail}"+(f" · 후보 {n}" if n else ""))
        done=p["plan"]["state_counts"].get("candidate_done",0)
        zero=p["plan"]["state_counts"].get("candidate_not_completed",0)
        text.append(f"새 완료 후보 {done}개 · 미완료 참고 {zero}개 (미적용)")
        if not p["eligible_apply"]:text.append("적용 불가: 전체 대조·두 항목 동의와 충돌 없는 새 완료 지점이 필요합니다.")
        else:text.append("적용 시 현재 프로필을 백업한 뒤 새 완료 후보만 저장합니다.")
        self.result.setPlainText("\n".join(text));self.apply_button.setEnabled(p["eligible_apply"])
    def apply_preview(self):
        p=self.current_preview
        if not p or not p.get("eligible_apply"):return
        n=p["plan"]["state_counts"].get("candidate_done",0)
        answer=QMessageBox.question(self,"지역 탐험 기록 적용",f"현재 프로필에 새 완료 지점 {n}개를 기록할까요? 이 기록은 개별 관측이 아닌 지역 집계 근거이며, 적용 전에 백업합니다.",
                                   QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,QMessageBox.StandardButton.Cancel)
        if answer!=QMessageBox.StandardButton.Yes:return
        try:r=apply_confirmed(self.db,p)
        except (ValueError,OSError,TypeError) as error:
            self.invalidate();QMessageBox.warning(self,"적용 실패",str(error));return
        self.invalidate()
        QMessageBox.information(self,"적용 완료",f"{r['imported']}개 완료 지점을 추가했습니다.\n프로필 가져오기로 복구 가능한 백업: {r['profile_backup']}")
        self.accept()
