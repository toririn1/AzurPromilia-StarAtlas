"""Explicit save/apply/rename/delete actions for local map filter sets."""
from PyQt6.QtCore import Qt, QSignalBlocker
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QScrollArea, QWidget, QLabel,
                             QComboBox, QLineEdit, QPushButton, QMessageBox)
from .ai_dialog_theme import apply_ai_theme
from .localization_ko import filter_display_label


class NamedFilterSetsDialog(QDialog):
    def __init__(self, db, parent=None):
        super().__init__(parent)
        from .database import FILTER_GROUPS
        self.db = db
        self.manager = db.filter_sets
        self.labels = {g["id"]: filter_display_label(g) for g in FILTER_GROUPS}
        from .native_filter_picker import filter_rows
        self.names = {key: {r.raw:r.label for r in filter_rows(db,kind)}
                      for key,kind in (("selected_kibo_species","kibo"),("selected_collect_items","collect"))}
        self.revision = db.profile_revision
        self.setWindowTitle("지도 필터 세트")
        apply_ai_theme(self)
        self.setMinimumSize(280, 220)
        avail = self.screen().availableGeometry()
        self.resize(min(440, avail.width()-20), min(540, avail.height()-30))
        outer = QVBoxLayout(self)
        scroll = QScrollArea()
        self.scroll = scroll
        scroll.setWidgetResizable(True)
        content = QWidget()
        col = QVBoxLayout(content)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)
        def label(text=""):
            w = QLabel(text)
            w.setTextFormat(Qt.TextFormat.PlainText)
            w.setWordWrap(True)
            col.addWidget(w)
            return w
        def button(text, callback):
            w = QPushButton(text)
            w.setAutoDefault(False)
            w.clicked.connect(callback)
            col.addWidget(w)
            return w
        label("표시할 종류 조합을 저장합니다. 이 프로필에만 적용되며 경로·완료 기록·검색·표시 방식은 바꾸지 않습니다.")
        self.current = label()
        self.status = label()
        self.status.setAccessibleName("현재 적용 상태")
        self.name = QLineEdit()
        self.name.setMaxLength(32)
        self.name.setPlaceholderText("예: 일일 상자")
        self.name.setAccessibleName("필터 세트 이름")
        col.addWidget(self.name)
        self.save_btn = button("현재 선택 저장", self._save)
        label("저장한 세트 선택")
        self.choice = QComboBox()
        self.choice.setAccessibleName("저장한 필터 세트")
        self.choice.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.choice.setMinimumContentsLength(8)
        col.addWidget(self.choice)
        self.preview = label()
        self.apply_btn = button("선택한 세트 적용", self._apply)
        self.rename_btn = button("입력한 이름으로 변경", self._rename)
        self.delete_btn = button("선택한 세트 삭제", self._delete)
        self.undo_btn = button("마지막 적용 되돌리기", self._undo)
        self.clear_btn = button("적용 표시 지우기", self._clear)
        self.feedback = QLabel()
        self.feedback.setWordWrap(True)
        self.feedback.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self.feedback)
        self.feedback.setAccessibleName("필터 세트 작업 결과")
        self.close_btn = QPushButton("닫기")
        self.close_btn.setAutoDefault(False)
        self.close_btn.clicked.connect(self.accept)
        outer.addWidget(self.close_btn)
        self.choice.currentIndexChanged.connect(self._preview)
        self.refresh()

    def _summary(self, value):
        groups = ", ".join(self.labels.get(k,k) for k in value["active_groups"]) or "없음"
        lines = [f"그룹: {groups}"]
        for key, title in (("selected_kibo_species","키보"),("selected_collect_items","채집물")):
            vals = value[key]
            names = ", ".join(self.names[key].get(raw,raw) for raw in vals[:4]) or "없음"
            if len(vals)>4:
                names += f" 외 {len(vals)-4}종"
            lines.append(f"{title} {len(vals)}종: {names}")
        return "\n".join(lines)

    def refresh(self, selected=None):
        # Never silently adopt a different profile while this dialog is open.
        data = self.manager.view()
        stale = self.revision != data["token"][0]
        if stale:
            for w in (self.save_btn,self.apply_btn,self.rename_btn,self.delete_btn,self.undo_btn,self.clear_btn,self.name,self.choice):
                w.setEnabled(False)
            self.feedback.setText("프로필이 변경되었습니다. 창을 닫고 다시 열어 주세요.")
            return
        self.data = data
        self.current.setText("현재 선택\n"+self._summary(self.data["selection"]))
        self.status.setText("적용 중: "+(self.data["active"] or "직접 선택")+" (이번 실행)")
        selected = selected if selected is not None else self.choice.currentData()
        with QSignalBlocker(self.choice):
            self.choice.clear()
            for row in self.data["records"]:
                self.choice.addItem(row["name"],row["name"])
            i = self.choice.findData(selected)
            self.choice.setCurrentIndex(i if i >= 0 else (0 if self.choice.count() else -1))
        self.save_btn.setEnabled(not stale and not self.data["error"])
        self.undo_btn.setEnabled(not stale and not self.data["error"] and self.data["undo"])
        self.clear_btn.setEnabled(not stale and self.data["active"] is not None)
        self._preview()
        if self.data["error"]:
            self.feedback.setText(self.data["error"])

    def _preview(self, *_):
        row = next((r for r in self.data["records"] if r["name"]==self.choice.currentData()),None)
        valid = row is not None and not any(self.manager.missing(row["filters"]).values())
        stale = self.revision != self.db.profile_revision or bool(self.data["error"])
        self.preview.setText("저장한 세트가 없습니다." if row is None else
                             self._summary(row["filters"])+("\n현재 지도에 없는 종류가 있어 적용할 수 없습니다." if not valid else ""))
        self.apply_btn.setEnabled(not stale and valid)
        self.rename_btn.setEnabled(not stale and row is not None)
        self.delete_btn.setEnabled(not stale and row is not None)

    def _run(self, action, message):
        try:
            with self.db.profile_access():
                if self.revision != self.db.profile_revision:
                    raise ValueError("프로필이 변경되었습니다. 창을 닫고 다시 열어 주세요.")
                self.manager.check(self.data["token"])
                selected = action()
            self.feedback.setText(message)
            self.refresh(selected)
        except (ValueError, OSError) as exc:
            self.feedback.setText(str(exc) if isinstance(exc,ValueError) else
                                  "저장하지 못했습니다. 기존 선택과 기록은 유지됩니다.")
            self.refresh()

    def _save(self):
        self._run(lambda:self.manager.save(self.name.text()),"현재 선택을 저장했습니다.")

    def _apply(self):
        name = self.choice.currentData()
        self._run(lambda:self.manager.apply(name),"선택한 세트를 적용했습니다.")

    def _rename(self):
        old = self.choice.currentData()
        self._run(lambda:self.manager.rename(old,self.name.text()),"이름을 변경했습니다.")

    def _delete(self):
        name = self.choice.currentData()
        if name is not None and QMessageBox.question(self,"세트 삭제","저장한 조합만 삭제할까요? 현재 지도 선택은 그대로 유지됩니다.") == QMessageBox.StandardButton.Yes:
            self._run(lambda:self.manager.delete(name),"저장한 세트를 삭제했습니다.")

    def _undo(self):
        self._run(self.manager.undo,"적용 전 선택으로 되돌렸습니다.")

    def _clear(self):
        self._run(self.manager.clear_active,"현재 선택은 유지하고 적용 표시만 지웠습니다.")
