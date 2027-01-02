"""Nonmodal presentation only; the trusted updater owns all file/network actions."""
from __future__ import annotations

from .portable_delta import RecoveryRequired
from .portable_update_controller import RejectedRelease
from . import update_error_state as update_errors, preview_channel

from dataclasses import dataclass
import unicodedata
import errno
import hashlib
from threading import Thread, Lock, RLock

from . import app_meta as meta
from PyQt6.QtCore import Qt, pyqtSlot, QObject, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QHBoxLayout


@dataclass(frozen=True)
class UpdateView:
    """Immutable worker snapshot. Revision increases on every state transition.

    offer_id is an opaque identifier validated by the worker, never a URL/path.
    Only available/retryable authorize a user request. No 'installed' state:
    the next process may show its own actual version after successful restart.
    """
    revision: int
    phase: str
    offer_id: str = ""
    version: str = ""
    notes: str = ""
    percent: int | None = None
    reason: str = ""


_BUSY = {"downloading", "verifying", "installing", "restarting", "requesting"}
_PHASES = _BUSY | {"idle", "checking", "current", "available", "retryable", "blocked", "failed", "check_failed", "base_required", "unknown"}
_CAPTIONS = {
    "available": "새 업데이트", "retryable": "재시작 보류",
    "downloading": "다운로드 중", "verifying": "파일 확인 중",
    "installing": "설치 준비 중", "restarting": "재시작 준비 중",
    "requesting": "업데이트 요청 중", "blocked": "업데이트 대기",
    "failed": "업데이트 실패", "unknown": "상태 확인 필요",
    "base_required": "설치 파일 확인 필요", "checking": "업데이트 확인 중", "current": "최신 버전", "check_failed": "업데이트 확인 실패",
    "idle": "",
}

def failure_reason(error):
    """Classify only confirmed OS errors, including wrapped verification errors."""
    seen=set()
    while error is not None and id(error) not in seen and len(seen)<8:
        seen.add(id(error))
        code=getattr(error,"winerror",None)
        if code==740:return "elevation"
        if code in (32,33):return "file_locked"
        if code in (39,112) or getattr(error,"errno",None)==errno.ENOSPC:return "disk_space"
        if code==5 or isinstance(error,PermissionError):return "permission"
        error=error.__cause__
    return ""


def _plain(value, limit):
    if not isinstance(value, str):
        return ""
    return "".join(c for c in value[:limit*4] if c == "\n" or not unicodedata.category(c).startswith("C"))[:limit].strip()


def short_notes(value):
    """Plain text, not remote HTML or a guessed translation."""
    lines = [_plain(line.lstrip("•-# "), 96) for line in _plain(value, 800).splitlines()]
    return "\n".join("• " + line for line in [x for x in lines if x][:3])


class UpdateStrip(QFrame):
    def __init__(self, parent, geometry_changed, history_read):
        super().__init__(parent)
        self.setObjectName("update_banner")
        self.geometry_changed = geometry_changed
        self._support_callback=getattr(parent,"export_support_logs",None)
        self._support_visible=False
        self.history_read = history_read
        self.controller = None
        self._allowed = True
        self._manual_check = False
        self._view = None
        self._seen_revision = -1
        self._request_revision = None
        self._uncertain = False
        self._legacy = None
        self._history = None
        self._kind = ""
        self._details_key = None
        self._geometry_key = None
        col = QVBoxLayout(self)
        col.setContentsMargins(12, 4, 12, 4)
        col.setSpacing(4)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.title = QLabel()
        self.title.setObjectName("banner_title")
        self.title.setTextFormat(Qt.TextFormat.PlainText)
        self.title.setWordWrap(True)
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        row.addWidget(self.title, 1)
        self.action = QPushButton("업데이트")
        self.action.setObjectName("release")
        self.action.setMinimumHeight(28)
        self.action.setCursor(Qt.CursorShape.PointingHandCursor)
        self.action.setAccessibleName("업데이트 설치 요청")
        self.action.clicked.connect(self._request)
        row.addWidget(self.action)
        self.details = QPushButton("내용")
        self.details.setObjectName("segment")
        self.details.setMinimumHeight(28)
        self.details.setCursor(Qt.CursorShape.PointingHandCursor)
        self.details.setAccessibleName("업데이트 내용 펼치기")
        self.details.clicked.connect(self._details_or_support)
        row.addWidget(self.details)
        col.addLayout(row)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setFixedHeight(80)
        self.notes = QLabel()
        self.notes.setObjectName("banner_summary")
        self.notes.setTextFormat(Qt.TextFormat.PlainText)
        self.notes.setWordWrap(True)
        self.notes.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.notes.setMargin(4)
        self.notes.setAccessibleName("업데이트 내용과 상태")
        self.scroll.viewport().setObjectName("updateNotesViewport")
        self.scroll.setStyleSheet("QScrollArea { background: #29241B; border: 0; } QWidget#updateNotesViewport { background: #29241B; } QLabel#banner_summary { background: #29241B; color: #E5D7B8; }")
        self.scroll.setWidget(self.notes)
        col.addWidget(self.scroll)
        self.scroll.hide()
        self.hide()

    def bind(self, controller):
        """Attach once from the trusted local composition root, on the GUI thread.

        controller.changed: no-argument Qt signal, emitted after thread-safe
        snapshot publication. snapshot() is nonblocking. request_update(offer_id)
        and request_check() enqueue work only; never download on the GUI thread.
        """
        if controller is self.controller:
            return
        if self.controller is not None or controller is None:
            raise ValueError("update controller already bound or missing")
        self.controller = controller
        controller.changed.connect(self.refresh_controller, Qt.ConnectionType.QueuedConnection)
        self.refresh_controller()

    def set_allowed(self, allowed):
        if self._allowed != bool(allowed):
            self._allowed = bool(allowed)
            if not self._allowed:
                self._legacy = None
                self._manual_check = False
            self._render()

    def set_legacy_offer(self, version, notes):
        self._legacy = (_plain(version, 48), short_notes(notes)) if version else None
        self._render()

    def show_history(self, version, notes):
        self._history = (_plain(version, 48), short_notes(notes))
        self._render()

    @pyqtSlot()
    def refresh_controller(self):
        if self.controller is None:
            return
        try:
            view = self.controller.snapshot()
            if (not isinstance(view, UpdateView) or type(view.revision) is not int
                    or view.revision < 0 or view.phase not in _PHASES):
                raise ValueError("invalid updater snapshot")
        except Exception:
            self._uncertain = True
            self._render()
            return
        if view.revision < self._seen_revision:
            return
        if view.revision == self._seen_revision:
            # Same revision cannot silently change an offer or unlock a request.
            return
        self._seen_revision = view.revision
        self._view = view
        self._uncertain = False
        self._render()

    def _manual_allowed(self):
        return self._allowed or (self._manual_check and bool(
            getattr(self.controller, "manual_checks_when_disabled", False)))

    def check(self):
        if (self.controller is None or self._uncertain or
                not (self._allowed or getattr(self.controller, "manual_checks_when_disabled", False))):
            return
        if self._view and self._view.phase in _BUSY | {"checking", "available", "retryable", "unknown"}:
            self.open_details()
            return
        self._manual_check = True
        self._dispatch(getattr(self.controller, "request_manual_check", self.controller.request_check))

    def _dispatch(self, operation):
        # No retry on an ambiguous exception or unchanged snapshot. Only an
        # explicit newer retryable state from the controller unlocks retry.
        self._request_revision = self._seen_revision
        self._uncertain = True
        self._render()
        try:
            operation()
        except Exception:
            pass
        self.refresh_controller()

    def _request(self):
        v = self._view
        if v is not None and v.phase in {"check_failed","failed","base_required"}:
            self.check()
            return
        if (not self._manual_allowed() or self._uncertain or self.controller is None or
                v is None or v.phase not in {"available", "retryable"} or
                self._request_revision == v.revision or not isinstance(v.offer_id, str) or
                not 0 < len(v.offer_id) <= 128):
            return
        self._dispatch(lambda: self.controller.request_update(v.offer_id))

    def _render(self):
        v = self._view
        kind = ""
        title = text = version = ""
        actionable = False
        phase = v.phase if v else "idle"
        # An already requested update remains visible after opt-out; never
        # pretend it stopped or issue a cancellation during a transaction.
        active = phase in _BUSY or self._uncertain
        if self.controller is not None and (self._manual_allowed() or active):
            if self._uncertain:
                kind = "worker"
                title = "상태 확인 필요"
                text = "요청 상태를 확인하지 못했어요. 진행 중일 수 있으니 다시 요청하지 마세요."
            elif phase not in {"idle", "current", "checking"} or self._manual_check:
                kind = "worker"
                title = "저장 공간 부족" if phase=="failed" and v.reason=="disk_space" else "이전 버전 사용 중" if phase=="blocked" and v.reason=="previous_failed" else "테스트 업데이트" if phase=="available" and v.reason=="preview" else "안정판 업데이트 대기" if phase=="current" and v.reason=="waiting_stable" else _CAPTIONS[phase]
                version = _plain(v.version, 48) if v else ""
                percent = v.percent if v else None
                if phase == "downloading" and type(percent) is int and 0 <= percent <= 100:
                    title += f" {percent}%"
                actionable = bool(self._manual_allowed() and phase in {"available", "retryable"}
                                  and isinstance(v.offer_id, str) and 0 < len(v.offer_id) <= 128
                                  and self._request_revision != v.revision)
                if self._manual_allowed() and phase in {"check_failed","failed","base_required"}:
                    actionable = True
                text = {
                    "current": "현재 테스트판을 유지합니다. 더 새로운 호환 안정판이 나오면 업데이트할 수 있어요." if v.reason=="waiting_stable" else "",
                    "available": "업데이트를 누르면 준비가 끝난 뒤 다시 실행합니다." if actionable else "자동 설치를 준비하지 못했어요.",
                    "retryable": "설치 준비가 끝났어요. 다시 시도하면 재시작합니다.",
                    "blocked": "문제가 있었던 업데이트는 건너뛰어요. 새 버전이 나오면 다시 확인합니다." if v.reason=="previous_failed" else "개발·개조판은 공식 업데이트가 꺼져 있습니다. FORKING.md에서 원본 변경을 선택해 적용하세요." if v.reason=="manual_lineage" else "설치본의 공식 계보를 확인할 수 없어 업데이트하지 않습니다. 기존 기록은 유지됩니다." if v.reason=="unknown_lineage" else "공개 업데이트 서명과 배포 채널 승인 대기 중입니다." if v.reason=="public_signing_pending" else "선택한 채널에 더 새로운 검증된 업데이트가 없습니다. 현재 설치와 기록을 유지합니다." if v.reason=="no_signed_offer" else "지금 업데이트할 수 없어요. 기존 설치와 기록은 유지됩니다.",
                    "failed": {
                        "disk_space":"저장 공간이 부족해요. 공간을 확보하고 다시 확인하세요.",
                        "permission":"설치 폴더에 접근할 권한이 없어요. 폴더의 읽기·쓰기 권한을 확인해 주세요. 기존 기록은 유지됩니다.",
                        "file_locked":"다른 프로그램이 설치 파일을 사용 중이에요. 해당 프로그램을 정상 종료한 후 다시 확인하세요.",
                        "elevation":"Windows가 이 실행 파일에 관리자 권한을 요구합니다. StarAtlas를 종료하고 실행 파일을 우클릭해 관리자 권한으로 실행해 주세요.",
                    }.get(v.reason,"업데이트를 마치지 못했어요. 기존 기록은 유지됩니다. 다시 확인해 주세요."),
                    "check_failed": "새 버전을 확인하지 못했어요. 다시 확인할 수 있어요.",
                    "base_required": "현재 설치 파일이 없거나 달라졌어요. 기존 기록은 그대로예요. 지원되는 설치판으로 복구한 뒤 다시 확인하세요.",
                    "unknown": "진행 상태를 확인할 수 없어요. 중복 요청하지 마세요.",
                    "restarting": "재시작을 준비하고 있어요.",
                }.get(phase, "")
                if v and phase in {"available", "retryable"}:
                    text = "\n".join(filter(None, (text, short_notes(v.notes))))
        if not kind and self._allowed and self._legacy and self.controller is None:
            kind = "legacy"
            version, notes = self._legacy
            title = "새 버전 · 설치 준비 전"
            text = "\n".join(filter(None, ("자동 설치는 아직 지원하지 않아요.", notes)))
        if not kind and self._history:
            kind = "history"
            version, text = self._history
            title = "이번 업데이트 내용"
        key = (kind, version)
        if self._details_key != key:
            self._details_key = key
            self.scroll.hide()
        self._kind = kind
        self.title.setText(title)
        self.title.setToolTip(" · ".join(filter(None, (title, version))))
        self.title.setAccessibleName(self.title.toolTip())
        self.notes.setText("\n".join(filter(None, (version, text))) or title)
        self.action.setText("다시 확인" if phase in {"check_failed","failed","base_required"} else "다시 시도" if phase == "retryable" else "업데이트·재시작")
        self.action.setAccessibleName(self.action.text())
        self.action.setToolTip("새 버전을 다시 확인합니다." if phase in {"check_failed","failed","base_required"} else "검증된 업데이트를 준비하고 정상 종료 후 다시 실행하도록 요청합니다.")
        self.action.setEnabled(actionable)
        self.action.setVisible(actionable)
        support=bool(kind=="worker" and phase in {"failed","check_failed","base_required","unknown","blocked"} and callable(self._support_callback))
        self._support_visible=support
        self.details.setText("지원 로그" if support else "내용")
        self.details.setAccessibleName("지원 로그 저장" if support else "업데이트 내용 펼치기")
        self.details.setToolTip(text if support else "업데이트 내용 보기")
        self.details.setVisible(bool(kind))
        self.setVisible(bool(kind and title))
        self._sync_geometry()

    def _details_or_support(self):
        if self._support_visible:
            if callable(self._support_callback):self._support_callback()
            return
        self.open_details()

    def open_details(self):
        if not self._kind:return
        parent=self.parentWidget()
        open_dialog=getattr(parent,"_open_release_dialog",None)
        if not callable(open_dialog):return
        history=self._kind=="history"
        open_dialog(window_title="업데이트 기록" if history else "업데이트 상태",
                    heading=self.title.text(),
                    subtitle="업데이트 기록과 상태를 확인합니다.",
                    body=self.notes.text(),mode="history",
                    on_dismiss=self.history_read if history else None)

    def toggle_details(self):
        self.open_details()

    def _sync_geometry(self):
        expanded = not self.scroll.isHidden()
        if not self._support_visible:
            self.details.setText("접기" if expanded else "내용")
            self.details.setAccessibleName("업데이트 내용 접기" if expanded else "업데이트 내용 펼치기")
        key = (not self.isHidden(), expanded, not self.action.isHidden())
        if key != self._geometry_key:
            self._geometry_key = key
            self.layout().invalidate()
            self.updateGeometry()
            self.geometry_changed()

class PortableUpdateAdapter(QObject):
    """GUI adapter for the portable updater. No network until explicitly enabled
    by the trusted composition root; source/flat layouts cannot be armed.
    """
    changed = pyqtSignal()
    _prepared = pyqtSignal(object)
    _channel_recheck = pyqtSignal()

    def __init__(self, hub, backend, *, channel_enabled=False):
        super().__init__(hub)
        self.hub = hub
        self.backend = backend
        self.channel_enabled = bool(channel_enabled)
        self._lock = Lock()
        self._channel_lock=RLock()
        self._channel_epoch=0
        self._worker_active=False
        self._view = UpdateView(0, "idle")
        self._offer = None
        self._pending = None
        self._automatic = False
        self._auto_attempted = getattr(getattr(hub,"update_preferences",None),"last_automatic_offer",None)
        self._auto_deferred = False
        self._prepared.connect(self._finish, Qt.ConnectionType.QueuedConnection)
        self._channel_recheck.connect(self._recheck_channel, Qt.ConnectionType.QueuedConnection)

    def snapshot(self):
        with self._lock:
            return self._view

    def _publish(self, phase, *, release=None, percent=None, reason=""):
        offer_id=""
        if release:
            epoch=getattr(release,"selection_epoch","default")
            offer_id=release.tag+":"+release.archive_sha256[:32] if epoch=="default" else "channel:"+hashlib.sha256((release.tag+":"+release.archive_sha256+":"+epoch).encode("ascii")).hexdigest()
        with self._lock:
            old = self._view
            self._view = UpdateView(old.revision + 1, phase,
                offer_id,
                meta.release_display_version(release.tag) if release else "",
                "\n".join(release.notes) if release else "", percent, reason)
        self.changed.emit()

    def channel_changed(self):
        """Invalidate cached and queued offers, without starting a second worker."""
        with self._channel_lock:
            self._channel_epoch+=1
            self._offer=None;self._auto_deferred=False
            if self._pending is not None:self.backend.cancel_restart()
            self._pending=None
            if self._worker_active:return
            self._publish("idle")
        self._recheck_channel()

    @pyqtSlot()
    def _recheck_channel(self):
        if self.snapshot().phase=="idle" and self.channel_enabled and self.hub.db.auto_check_update:
            self.request_check()

    def request_manual_check(self):
        return self.request_check(manual=True)

    def request_check(self, *, manual=False):
        with self._channel_lock:
            if self._worker_active or self.snapshot().phase in _BUSY | {"checking", "unknown"}:
                return
            if not self.channel_enabled or (not self.hub.db.auto_check_update and not
                    (manual and getattr(self, "manual_checks_when_disabled", False))):
                previous=self.snapshot()
                self._publish("blocked",reason=previous.reason if previous.reason in ("manual_lineage","unknown_lineage") else "")
                return
            if self._pending is not None:
                self._publish("retryable", release=self._offer)
                return
            self._offer=None;self._worker_active=True
            epoch=self._channel_epoch
            self._publish("checking")
            Thread(target=self._check,args=(epoch,),name="staratlas-update-check",daemon=True).start()

    def _record_problem(self,stage,error,offer=None):
        try:root=self.backend.installed_root()
        except Exception:root=None
        update_errors.record(root,stage,"failed",target=offer,error=error)

    def _worker_done(self,epoch):
        # Called while holding _channel_lock. No second network/download task
        # runs until the old operation has returned.
        self._worker_active=False
        if epoch==self._channel_epoch:return True
        self._publish("idle")
        self._channel_recheck.emit()
        return False

    def _check(self,epoch):
        phase="check_failed";offer=None;reason=""
        try:
            root=getattr(self.backend,"checked_installed_root",self.backend.installed_root)()
            if root is None:phase="blocked"
            else:
                offer=self.backend.check_available()
                phase="available" if offer else "current"
                reason="preview" if offer and getattr(offer,"channel","stable")=="preview" else ""
                if offer is None and preview_channel.available(root):
                    try:
                        if preview_channel.read(root).channel=="stable" and preview_channel.installed_channel(root)=="preview":
                            reason="waiting_stable"
                    except (OSError,ValueError):pass
        except RejectedRelease:
            phase="blocked";reason="previous_failed"
        except RecoveryRequired as error:
            self._record_problem("check",error)
            reason=failure_reason(error)
            phase="failed" if reason else "base_required"
        except preview_channel.ChannelChanged:
            phase="check_failed";reason="channel_changed"
        except Exception as error:
            self._record_problem("check",error)
            reason=failure_reason(error)
            if reason:phase="failed"
        with self._channel_lock:
            if not self._worker_done(epoch):return
            self._offer=offer
            self._publish(phase,release=offer,reason=reason)

    def request_auto_update(self):
        view=self.snapshot()
        if view.phase not in ("available","retryable"):return
        if not self.hub.can_auto_install_update():return
        attempted=getattr(getattr(self.hub,"update_preferences",None),"last_automatic_offer",self._auto_attempted)
        if view.phase=="available" and view.offer_id and view.offer_id!=attempted:
            self.request_update(view.offer_id,automatic=True)
        elif view.phase=="retryable" and self._auto_deferred and self._pending is not None:
            self.request_update(view.offer_id,automatic=True)

    def request_update(self, offer_id, *, automatic=False):
        if getattr(self.hub,"_capture_restart_armed",False):return
        if automatic and not self.hub.can_auto_install_update():return
        view = self.snapshot()
        offer = self._offer
        # A simultaneous HUD/home click can arrive after the first one.
        # Ignore duplicates and stale offer ids; never replace a busy view.
        if view.phase not in {"available","retryable"} or offer is None or offer_id!=view.offer_id:return
        if not self.channel_enabled or (not self.hub.db.auto_check_update and not
                (not automatic and getattr(self, "manual_checks_when_disabled", False))):
            self._publish("blocked")
            return
        self._automatic=automatic
        self._auto_deferred=False
        if automatic:
            remember=getattr(self.hub,"remember_update_attempt",None)
            if remember is not None and not remember(offer_id):return
            self._auto_attempted=offer_id
        if self._pending is not None:
            self._publish("installing", release=offer)
            self._finish((self._pending,self._channel_epoch))
            return
        with self._channel_lock:
            if self._worker_active:return
            self._worker_active=True;epoch=self._channel_epoch
            self._publish("downloading", release=offer)
            Thread(target=self._prepare,args=(offer,epoch),name="staratlas-update-prepare",daemon=True).start()

    def _prepare(self,offer,epoch):
        last=-1;pending=None;phase="failed";reason="prepare_failed"
        def progress(n,total):
            nonlocal last
            with self._channel_lock:
                if epoch!=self._channel_epoch:raise preview_channel.ChannelChanged("channel changed during download")
                if type(n) is int and type(total) is int and 0<=n<=total and total>0:
                    percent=n*100//total
                    if percent!=last:
                        last=percent
                        self._publish("verifying" if percent==100 else "downloading",release=offer,percent=percent)
        try:
            from .portable_cleanup import background_io
            with background_io():pending=self.backend.prepare_update(offer,progress=progress)
            phase="installing";reason=""
        except RejectedRelease:
            phase="blocked";reason="previous_failed"
        except RecoveryRequired as error:
            self._record_problem("prepare",error,offer)
            reason=failure_reason(error)
            phase="failed" if reason else "base_required"
        except preview_channel.ChannelChanged:
            phase="check_failed";reason="channel_changed"
        except Exception as error:
            self._record_problem("prepare",error,offer)
            no_space=(isinstance(error,OSError) and (error.errno==errno.ENOSPC or getattr(error,"winerror",None)==112)) or str(error)=="not enough free space"
            reason="disk_space" if no_space else failure_reason(error) or "prepare_failed"
        with self._channel_lock:
            if not self._worker_done(epoch):return
            self._publish(phase,release=offer,reason=reason)
            if pending is not None:self._prepared.emit((pending,epoch))

    @pyqtSlot(object)
    def _finish(self,result):
        pending,epoch=result
        if epoch!=self._channel_epoch:return
        # Only the GUI thread may ask existing workspace shutdown guards.
        self._pending = pending
        if not self.hub.db.auto_check_update and (
                self._automatic or not getattr(self, "manual_checks_when_disabled", False)):
            self._publish("blocked", release=self._offer)
            return
        if self._automatic and not self.hub.can_auto_install_update():
            self._auto_deferred=True
            self._publish("retryable",release=self._offer)
            return
        armed = False
        try:
            self.backend.arm_restart(pending)
            armed = True
            self._publish("restarting", release=self._offer)
            if self.hub.quit_application() is True:
                return
        except preview_channel.ChannelChanged:
            self._pending=None;self._offer=None
            self._publish("check_failed",reason="channel_changed")
            return
        except Exception:
            if not armed:
                self._publish("unknown", release=self._offer)
                return
        try:
            self.backend.cancel_restart()
        except Exception:
            self._publish("unknown", release=self._offer)
            return
        self._publish("retryable", release=self._offer)
