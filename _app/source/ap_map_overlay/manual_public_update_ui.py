"""Reuse the existing update strip, worker and normal shutdown UI."""
from PyQt6.QtWidgets import QMessageBox
from .update_strip import PortableUpdateAdapter, failure_reason
import manual_update_public as public

class PublicPortableAdapter(PortableUpdateAdapter):
    # Manual checks and explicit consent remain available when periodic checks are off.
    manual_checks_when_disabled = True
    def __init__(self,hub,backend):
        super().__init__(hub,backend,channel_enabled=public.configured())
        if not self.channel_enabled:self._publish("blocked",reason="public_signing_pending")
    def _record_problem(self,stage,error,offer=None):
        # The legacy frozen updater logs into a different state layout.
        # Do not create its state root or record raw paths/URLs.
        import logging
        logging.getLogger(__name__).warning("Portable %s refused: %s",stage,type(error).__name__)
    def _check(self,epoch):
        offer=None;phase="check_failed";reason=""
        try:
            offer=self.backend.check_available()
            if offer is None:phase="blocked";reason="no_signed_offer"
            else:phase="available";reason="preview" if offer.channel=="preview" else ""
        except Exception as error:
            self._record_problem("check",error)
            reason=failure_reason(error)
            phase="failed" if reason else "check_failed"
        with self._channel_lock:
            if not self._worker_done(epoch):return
            self._offer=offer;self._publish(phase,release=offer,reason=reason)
    def request_check(self, *, manual=False):
        if not self.channel_enabled:
            self._publish("blocked",reason="public_signing_pending");return
        super().request_check(manual=manual)
    def channel_changed(self):
        super().channel_changed()
        if not self.channel_enabled:self._publish("blocked",reason="public_signing_pending")
    def request_auto_update(self):
        # Auto-check and explicit consent, not an unattended swap/restart.
        return
    def request_update(self,offer_id,*,automatic=False):
        if automatic:return
        view=self.snapshot()
        if view.phase not in ("available","retryable") or view.offer_id!=offer_id or self._offer is None:return
        label="테스트판 (Unstable)" if self._offer.new.track=="unstable" else "안정판 (Stable)"
        answer=QMessageBox.question(self.hub,"StarAtlas 업데이트",
            f"{label} {self._offer.tag}으로 업데이트할까요?\n\n"
            "검증된 파일을 받은 뒤 앱을 정상 종료하고 다시 실행합니다. 진행 기록·설정·경로와 기존 백업은 유지합니다. "
            "정상 종료가 취소되거나 검증이 실패하면 설치를 변경하지 않습니다.",
            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,QMessageBox.StandardButton.No)
        if answer==QMessageBox.StandardButton.Yes:
            super().request_update(offer_id,automatic=False)
        elif self.snapshot().revision==view.revision:
            self._publish(view.phase,release=self._offer,reason=view.reason)
