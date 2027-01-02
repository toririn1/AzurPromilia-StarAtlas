"""Standalone recovery presentation source; not a distributed helper.

An independently trusted helper must supply the explicit root and reviewed
archive. No discovery of installations, hashes from the user, or update start.
This module delegates the only mutation to the existing recovery API.
"""
import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode = True

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QApplication, QDialog, QLabel, QPlainTextEdit, QPushButton,
    QVBoxLayout, QHBoxLayout, QMessageBox,
)
import manual_update_recovery as recovery
import manual_update_coordinator as coordinator

TITLES = {
    "unapproved": "현재 버전은 복구 지원 대상이 아닙니다",
    "busy": "앱 또는 복구 도구가 실행 중입니다",
    "unverified": "복구 상태를 확인할 수 없습니다",
    "no-pending": "대기 중인 복구가 없습니다",
    "pre-admission": "새 버전의 시작 시도 전입니다",
    "intent-only": "새 버전의 시작 시도가 기록되었습니다",
    "grant-issued": "새 버전의 시작 권한이 발급되었습니다",
    "child-admitted": "새 버전이 시작 권한을 사용했습니다",
    "ready-interrupted": "시작 확인 후 보관 처리가 중단되었습니다",
    "aborted": "새 버전의 시작이 중단되었거나 실패했습니다",
    "archived-ready": "시작 확인 기록과 백업이 보관되어 있습니다",
    "archived-legacy": "이전 방식의 보관 기록입니다",
    "archived-rollback": "이전 버전 복구 기록이 보관되어 있습니다",
}
NAMES = {"state": "진행 기록·설정·경로", "logs": "진단 로그", "route_catalog": "로컬 경로 카탈로그"}

def format_report(report):
    """Only fixed labels and the trusted API's aggregate counts."""
    rows = report.get("latest_vs_backup")
    lines = ["현재 기록과 업데이트 전 백업 비교", ""]
    if rows is None:
        lines.append("비교 결과 없음 — 기록 일치 또는 복구 성공을 뜻하지 않습니다.")
    else:
        for key, label in NAMES.items():
            d = rows[key]
            lines.append(label)
            lines.append("  현재 폴더: "+("있음" if d["latest_present"] else "없음")
                         +" / 백업 폴더: "+("있음" if d["backup_present"] else "없음"))
            lines.append(f'  현재 {d["latest_bytes"]:,}바이트 / 백업 {d["backup_bytes"]:,}바이트')
            lines.append(f'  동일 파일 {d["unchanged_files"]:,}개 · 추가 {d["added_files"]:,}개')
            lines.append(f'  변경 {d["changed_files"]:,}개 · 현재 없는 파일 {d["missing_files"]:,}개')
            lines.append(f'  추가 폴더 {d["added_dirs"]:,}개 · 현재 없는 폴더 {d["missing_dirs"]:,}개')
            lines.append("  "+("비교 결과 일치" if d["identical"] else "차이 있음 — 현재 기록도 보존해야 합니다."))
            lines.append("")
    if report.get("ready_observation") == "recorded-not-live-proof":
        lines.append("과거 시작 확인 기록이 있습니다. 지금 앱이 실행 중이거나 정상 작동한다는 증거는 아닙니다.")
    lines.append("이 화면은 기록 파일의 내용이 아닌 비교 개수만 표시합니다.")
    return "\n".join(lines)

class RecoveryDialog(QDialog):
    def __init__(self, root, archive, *, transaction=None, parent=None):
        super().__init__(parent)
        self._root = Path(root).absolute()
        self._archive = Path(archive).absolute()
        self._transaction = transaction
        self._report = None
        self._busy = False
        self.outcome = "keep-data"
        self.setWindowTitle("StarAtlas 복구 상태 확인")
        self.setMinimumWidth(360)
        self.resize(510, 560)
        layout = QVBoxLayout(self)
        self.notice = QLabel("복구 도구 후보 · 실제 업데이트 기능은 아직 승인되지 않았습니다.")
        self.notice.setWordWrap(True)
        self.title = QLabel("복구 상태 확인")
        self.title.setWordWrap(True)
        font = self.title.font()
        font.setBold(True)
        font.setPointSize(font.pointSize()+2)
        self.title.setFont(font)
        self.message = QLabel("")
        self.message.setTextFormat(Qt.TextFormat.PlainText)
        self.message.setWordWrap(True)
        self.report_view = QPlainTextEdit()
        self.report_view.setReadOnly(True)
        self.report_view.setAccessibleName("기록과 백업 비교 결과")
        self.report_view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        self.report_view.setMinimumHeight(100)
        self.report_view.setTabChangesFocus(True)
        self.safety = QLabel("최신 기록과 백업을 그대로 보존합니다. 자동 재시작·자동 복구는 실행하지 않습니다.")
        self.safety.setWordWrap(True)
        for widget in (self.notice, self.title, self.message, self.report_view, self.safety):
            layout.addWidget(widget)
        self.rollback = QPushButton("이전 버전으로 복구…")
        self.rollback.setObjectName("rollbackBeforeStart")
        self.rollback.setAutoDefault(False)
        self.rollback.setVisible(False)
        self.rollback.setEnabled(False)
        self.rollback.clicked.connect(self._confirm_rollback)
        layout.addWidget(self.rollback)
        buttons = QHBoxLayout()
        self.refresh = QPushButton("다시 확인")
        self.refresh.setObjectName("refreshRecovery")
        self.refresh.setAutoDefault(False)
        self.refresh.clicked.connect(self.inspect_now)
        self.keep = QPushButton("기록 보존하고 닫기")
        self.keep.setObjectName("keepRecoveryData")
        self.keep.setDefault(True)
        self.keep.clicked.connect(self.accept)
        buttons.addWidget(self.refresh)
        buttons.addStretch(1)
        buttons.addWidget(self.keep)
        layout.addLayout(buttons)
        self.inspect_now()
        self.keep.setFocus(Qt.FocusReason.OtherFocusReason)

    def _show_report(self, result):
        self._report = result
        status = result["status"]
        self.title.setText(TITLES.get(status, TITLES["unverified"]))
        self.message.setText(result["message"])
        selected = f"선택한 폴더: {self._root}\n선택한 ZIP: {self._archive.name}\n"
        if result["transaction"] is not None:
            selected += f'복구 작업 번호: {result["transaction"]}\n'
        self.report_view.setPlainText(format_report(result)+"\n\n"+selected)
        # Defense in depth: only exact pre-admission status and action with
        # a transaction may expose the destructive version-change route.
        allowed = (status == "pre-admission"
                   and result["actions"] == ["keep-data", "rollback-before-start"]
                   and result["transaction"] is not None)
        self.rollback.setVisible(allowed)
        self.rollback.setEnabled(allowed)

    def _fail(self):
        self._report = None
        self.title.setText("복구를 완료했다고 확인할 수 없습니다")
        self.message.setText("현재 기록과 백업을 삭제하거나 덮어쓰지 마세요. 상태를 다시 확인할 수 있습니다.")
        self.report_view.setPlainText("이전 비교 결과는 더 이상 사용할 수 없습니다.\n‘다시 확인’을 눌러 현재 상태를 확인하세요.")
        self.rollback.setVisible(False)
        self.rollback.setEnabled(False)

    def inspect_now(self):
        if self._busy:
            return
        self._busy = True
        self.rollback.setEnabled(False)
        self.refresh.setEnabled(False)
        try:
            result = recovery.inspect(self._root, self._archive, transaction=self._transaction)
            self._show_report(result)
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            self._fail()
        finally:
            self._busy = False
            self.refresh.setEnabled(True)

    def _confirm_rollback(self):
        if self._busy or not self.rollback.isEnabled() or self._report is None:
            return
        result = self._report
        if result["status"] != "pre-admission" or "rollback-before-start" not in result["actions"]:
            return
        ident = result["transaction"]
        box = QMessageBox(self)
        box.setWindowTitle("이전 버전으로 복구할까요?")
        box.setIcon(QMessageBox.Icon.Warning)
        box.setTextFormat(Qt.TextFormat.PlainText)
        box.setText("프로그램을 이전 버전으로 되돌립니다.")
        box.setInformativeText("새 버전 시작 시도 전이고 기존 기록이 일치하는 경우에만 실행됩니다. "
                               "복구 직전에 다시 검증하며, 앱을 시작하거나 기록을 초기화하지 않습니다.")
        box.setDetailedText(f"선택한 폴더: {self._root}\n선택한 ZIP: {self._archive.name}\n복구 작업 번호: {ident}")
        cancel = box.addButton("취소", QMessageBox.ButtonRole.RejectRole)
        confirm = box.addButton("이전 버전으로 복구", QMessageBox.ButtonRole.AcceptRole)
        box.setDefaultButton(cancel)
        box.setEscapeButton(cancel)
        box.exec()
        if box.clickedButton() is not confirm:
            self.keep.setFocus(Qt.FocusReason.OtherFocusReason)
            return
        self._busy = True
        self.rollback.setEnabled(False)
        self.refresh.setEnabled(False)
        self.keep.setEnabled(False)
        try:
            value = recovery.rollback_before_start(self._root, self._archive, ident, consent=True)
            if value != "rolled-back":
                self._fail()
                return
            self.outcome = "rolled-back"
            self._transaction = ident
            self._report = None
            self.title.setText("이전 버전 복구 완료")
            self.message.setText("검증된 이전 버전으로 복구했습니다. 현재 기록과 복구 자료는 보존되어 있습니다. 앱은 시작하지 않았습니다.")
            self.rollback.setVisible(False)
            self.report_view.setPlainText("복구 자료가 보관되었습니다.\n‘다시 확인’을 누르면 읽기 전용으로 보관 상태를 확인합니다.")
        except (OSError, ValueError, TypeError, KeyError, RuntimeError):
            self._fail()
        finally:
            self._busy = False
            self.refresh.setEnabled(True)
            self.keep.setEnabled(True)
            self.keep.setFocus(Qt.FocusReason.OtherFocusReason)

    def reject(self):
        if not self._busy:
            super().reject()

def main(argv=None):
    parser = argparse.ArgumentParser(description="격리된 복구 화면 소스 후보 (실제 업데이트 미승인)")
    parser.add_argument("root", type=Path, help="독립 복구 도구가 지정한 포터블 폴더")
    parser.add_argument("archive", type=Path, help="검토 대상 업데이트 ZIP")
    parser.add_argument("--transaction", help="확인할 보관 작업 번호")
    args = parser.parse_args(argv)
    # No app launch or automatic rollback, including command-line invocation.
    app = QApplication.instance() or QApplication([sys.argv[0]])
    dialog = RecoveryDialog(args.root, args.archive, transaction=args.transaction)
    dialog.exec()
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
