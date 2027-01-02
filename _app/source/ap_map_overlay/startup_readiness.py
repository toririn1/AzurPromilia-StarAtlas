"""Desktop startup gate: UI-only loading dialog, one CPU preparation job."""
from __future__ import annotations

import time

from PyQt6.QtCore import QEventLoop, QTimer, Qt
from PyQt6.QtWidgets import QDialog, QLabel, QPushButton, QProgressBar, QVBoxLayout, QHBoxLayout
from PyQt6.QtGui import QPixmap, QIcon
from .app_meta import STATIC_DIR
from .ui_text_scale import register_window
from .desktop_theme import desktop_qss

from .vision_engine import StartupPreparationError


class StartupLoadingDialog(QDialog):
    def __init__(self):
        super().__init__(None, Qt.WindowType.Dialog | Qt.WindowType.WindowCloseButtonHint)
        self.setWindowTitle("StarAtlas · 시작 준비")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.setMinimumWidth(350)
        self.setWindowIcon(QIcon(str(STATIC_DIR / "assets" / "lumi_icon.png")))
        self.setObjectName("startupLoading")
        self.setStyleSheet(desktop_qss("""
            QDialog#startupLoading {background:#0E1A22;color:#EAF2F4;}
            QLabel {color:#EAF2F4;}
            QLabel#startupBrand {font-size:22px;font-weight:bold;color:@UI_ACCENT@;}
            QLabel#startupDetail {color:#9BB1BD;}
            QPushButton {background:@UI_BUTTON@;color:#EAF2F4;border:1px solid @UI_BORDER@;border-radius:6px;padding:7px;}
            QPushButton:hover {background:@UI_HOVER@;}
            QPushButton:disabled {color:@UI_DISABLED_INK@;}
            QProgressBar {background:#263945;border:0;border-radius:4px;min-height:8px;max-height:10px;}
            QProgressBar::chunk {background:@UI_ACCENT@;border-radius:4px;}
        """))
        self.cancelled = False
        self._finishing = False
        self._activating = False
        self._loop = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,18,20,18)
        layout.setSpacing(12)
        brand = QHBoxLayout()
        icon = QLabel()
        icon.setPixmap(QPixmap(str(STATIC_DIR / "assets" / "lumi_icon.png")).scaled(42,42,Qt.AspectRatioMode.KeepAspectRatio,Qt.TransformationMode.SmoothTransformation))
        brand.addWidget(icon)
        title=QLabel("StarAtlas");title.setObjectName("startupBrand")
        brand.addWidget(title,1);layout.addLayout(brand)
        self.message = QLabel("지도 인식을 준비하고 있어요.")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.detail = QLabel("준비가 끝나면 제어판이 열립니다. 아직 게임 화면을 인식하지 않습니다.")
        self.detail.setWordWrap(True)
        self.detail.setObjectName("startupDetail")
        layout.addWidget(self.detail)
        self.progress = QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.cancel_button = QPushButton("시작 취소")
        self.cancel_button.clicked.connect(self.reject)
        layout.addWidget(self.cancel_button)
        self.rejected.connect(self._cancel)
        register_window(self)

    def _cancel(self):
        if not self._finishing:
            self.cancelled = True
            if self._loop is not None:
                self._loop.quit()

    def wait_for(self, job, timeout=15.0):
        if self.cancelled:
            return False
        loop = QEventLoop()
        self._loop = loop
        timer = QTimer(self)
        timer.setInterval(40)
        timed_out = False
        def poll():
            nonlocal timed_out
            if self.cancelled or job.finished.is_set():
                loop.quit()
            elif time.monotonic()-job.started >= timeout:
                timed_out = True
                loop.quit()
        timer.timeout.connect(poll)
        try:
            if not job.finished.is_set():
                timer.start()
                loop.exec()
            if self.cancelled:
                return False
            if timed_out or not job.finished.is_set():
                raise StartupPreparationError("지도 준비 시간이 초과되었습니다.")
            return True
        finally:
            timer.stop()
            self._loop = None

    def begin_activation(self):
        # Keep visible feedback through the existing bounded GPU/service
        # activation. Do not allow a second cancel path after engine handoff.
        self._activating = True
        self.message.setText("지도 준비 완료 · 제어판을 시작하고 있어요.")
        self.detail.setText("오버레이와 로컬 서비스를 시작하는 단계입니다. 잠시만 기다려 주세요.")
        self.cancel_button.setEnabled(False)

    def reject(self):
        if not self._activating or self._finishing:
            super().reject()

    def closeEvent(self,event):
        if self._activating and not self._finishing:
            event.ignore()
        else:
            super().closeEvent(event)

    def show_failure(self):
        # The ordinary launcher still sees a nonzero exit and owns recovery.
        # A bounded local message also makes source-run failure understandable.
        self.message.setText("지도 인식 준비에 실패했어요. 기록은 유지됩니다. 다시 실행해 주세요.")
        self.progress.hide()
        self.cancel_button.setEnabled(False)
        if not self.isVisible():
            self.show()
        loop = QEventLoop()
        QTimer.singleShot(1200,loop.quit)
        loop.exec()

    def finish(self):
        self._finishing = True
        self.close()


def prepare_desktop_startup(qt, make_hub, make_engine, make_job):
    """Return an unpublished hub+engine and activation dialog, or None on cancel.

    Only the loading dialog is visible while the worker runs. The hidden hub
    has no periodic/startup tasks, tray registration, capture or server.
    """
    job = make_job()
    dialog = None
    prepared = None
    handed_off = False
    try:
        dialog = StartupLoadingDialog()
        dialog.show()
        qt.processEvents()
        if dialog.cancelled:
            return None
        hub = make_hub()
        if not dialog.wait_for(job):
            return None
        prepared = job.take()
        # Join and restore global OpenCV threading before publishing or
        # constructing any object that can use the prepared index.
        job.close()
        qt.processEvents()
        if dialog.cancelled:
            return None
        dialog.begin_activation()
        qt.processEvents()
        engine = make_engine(prepared)
        handed_off = True
        return hub,engine,dialog
    except StartupPreparationError:
        if dialog is not None:
            dialog.show_failure()
        raise
    finally:
        try:
            job.close()
        finally:
            if dialog is not None and not handed_off:
                dialog.finish()
