"""Owner-opted-in, one-shot camera evidence collected during normal play only."""
from __future__ import annotations

from collections import deque
import logging
import math
import os
from pathlib import Path, PureWindowsPath
import threading
import time

from .camera_diagnostic import MAX_WINDOW_S, diagnostic_zip_path, suggested_camera_zip_path

log = logging.getLogger(__name__)

# Trigger evidence (not camera or position acceptance thresholds). Three
# independent accepted observations, separated in time, with actual movement.
SAMPLE_INTERVAL_S = .10
EVIDENCE_WINDOW_S = 1.5
MIN_MOVEMENT_M = 4.
MIN_MOVEMENT_TIME_S = .25
MIN_MISSING = 3
MAX_AUTO_ZIP_BYTES = 4 * 1024 * 1024


class AutomaticCameraDiagnostic:
    def __init__(self, diagnostic, folder, *, clock=time.perf_counter):
        self.diagnostic = diagnostic
        self.folder = folder
        self.clock = clock
        self._lock = threading.Lock()
        self.state = "waiting" if folder is not None else "invalid_config"
        self.path = None
        self.count = 0
        self.save_ms = None
        self._history = deque(maxlen=16)
        self._context = None
        self._last_frame = None
        self._deadline = 0.

    @property
    def needs_frame(self):
        return self.state in ("waiting", "collecting")

    def _clear_evidence(self):
        self._history.clear()
        self._last_frame = None

    def consider(self, *, context, frame_id, now, position, accepted, sector_deg):
        """Only called from existing frame observation; never captures itself."""
        if not self.needs_frame:
            return False
        with self._lock:
            if self.state == "collecting":
                if context != self._context:
                    # Never mix contexts; already captured evidence may be saved.
                    self.diagnostic.stop()
                return False
            if self.state != "waiting":
                return False
            if context != self._context:
                self._context = context
                self._clear_evidence()
            if not accepted or position is None:
                self._clear_evidence()
                return False
            try:
                x,z=map(float,position)
                now=float(now)
            except (TypeError,ValueError,OverflowError):
                self._clear_evidence()
                return False
            if not all(map(math.isfinite,(x,z,now))):
                self._clear_evidence()
                return False
            if frame_id == self._last_frame:
                return False
            if self._history:
                prev=self._history[-1]
                dt=now-prev[0]
                if dt<=0:
                    self._clear_evidence()
                    return False
                if dt<SAMPLE_INTERVAL_S:
                    return False
                # A teleport/discontinuity is not movement evidence.
                if dt>EVIDENCE_WINDOW_S or math.hypot(x-prev[1],z-prev[2])>max(4.,35.*dt):
                    self._clear_evidence()
            self._last_frame=frame_id
            self._history.append((now,x,z,sector_deg is None))
            while self._history and now-self._history[0][0]>EVIDENCE_WINDOW_S:
                self._history.popleft()
            if len(self._history)<MIN_MISSING:
                return False
            history=list(self._history)
            first=history[0]
            movement=math.hypot(x-first[1],z-first[2])
            path=sum(math.hypot(b[1]-a[1],b[2]-a[2]) for a,b in zip(history,history[1:]))
            if (now-first[0]<MIN_MOVEMENT_TIME_S or movement<MIN_MOVEMENT_M
                    or movement<.65*path or not all(r[3] for r in history[-MIN_MISSING:])):
                return False
            try:
                # Manual diagnostic owns its existing samples and always wins.
                self.diagnostic.start()
            except RuntimeError:
                self.state="cancelled"
                self._clear_evidence()
                return False
            self.state="collecting"
            log.info("Camera automatic diagnostic collecting after accepted movement")
            self._deadline=self.clock()+MAX_WINDOW_S
            self._clear_evidence()
            return True

    def cancel(self):
        """Explicit cancellation/manual override retains collected samples."""
        with self._lock:
            if self.state not in ("waiting","collecting"):
                return
            if self.state=="collecting":
                self.diagnostic.stop()
            self.state="cancelled"
            self._clear_evidence()

    def start_manual(self):
        """Attempt manual start atomically; cancel auto only after success."""
        with self._lock:
            if self.state == "saving":
                raise RuntimeError("자동 진단을 저장 중이에요. 저장이 끝난 뒤 다시 시작해 주세요.")
            self.diagnostic.start()
            if self.state in ("waiting", "collecting"):
                # Do not stop() here: the diagnostic just became manual.
                self.state = "cancelled"
                self._clear_evidence()

    def claim_manual_save(self):
        """Freeze nonempty samples after the user selects an export path.

        The dialog can run a nested event loop: auto saving or collection may
        have changed since the initial count. Never consume an empty ring or
        race an auto export. Once claimed, auto can no longer start or export.
        """
        with self._lock:
            if self.state == "saving" or not self.diagnostic.sample_summary()[1]:
                return 0
            count = self.diagnostic.stop()
            if count and self.state in ("waiting", "collecting"):
                self.state = "cancelled"
                self._clear_evidence()
            return count

    def service(self):
        """Existing UI refresh owns the sole ZIP write, never vision thread."""
        if self.state!="collecting":
            return False
        with self._lock:
            if self.state!="collecting":
                return False
            if self.clock()>=self._deadline:
                self.diagnostic.stop()
            armed,n,paired=self.diagnostic.sample_summary()
            if armed:
                return False
            if not n or not paired:
                self.state="no_pairs"
                self.count=n
                return False
            self.state="saving"
        # No state or vision lock held during compression. Diagnostic export
        # itself releases its sample lock before encoding.
        start=time.perf_counter()
        try:
            path=suggested_camera_zip_path(self.folder)
            count=self.diagnostic.export(path,png_compression=0,max_zip_bytes=MAX_AUTO_ZIP_BYTES)
        except Exception as error:
            # Encoding/IO failure must never crash the existing hub refresh.
            with self._lock:
                self.state="save_failed"
            log.warning("Camera automatic diagnostic save failed (%s); samples retained",type(error).__name__)
            return False
        with self._lock:
            self.path=path
            self.count=count
            self.save_ms=round((time.perf_counter()-start)*1000,2)
            self.state="saved"
        log.info("Camera automatic diagnostic saved: %s (%s samples, %.2f ms UI export)",
                 path,count,self.save_ms)
        return True

    def status(self):
        state=self.state
        if state=="saved":
            return f"자동 카메라 진단 저장 완료 ({self.count}장)\n{self.path}"
        return {
            "waiting":"자동 카메라 진단 대기 중 · 실제 이동 중 시점 인식 누락이 확인되면 1회 수집",
            "collecting":"자동 카메라 진단 수집 중 · 최대 10장, 20초",
            "saving":"자동 카메라 진단 로컬 저장 중",
            "cancelled":"자동 카메라 진단 취소 · 수집된 샘플은 직접 저장 가능",
            "no_pairs":"자동 카메라 진단 종료 · 참조 지도와 짝지은 샘플 없음, 직접 저장 가능",
            "save_failed":"자동 카메라 진단 저장 실패 · 샘플 유지, 직접 저장 가능",
            "invalid_config":"자동 카메라 진단 비활성 · F 드라이브 저장 위치 설정 확인",
        }.get(state,"")


def automatic_camera_from_environment(diagnostic, environ=None):
    env=os.environ if environ is None else environ
    if env.get("AP_CAMERA_AUTODIAG")!="1":
        return None
    # This is deliberately owner-limited. No automatic write elsewhere, and
    # no directory creation. Existing manual diagnostic remains portable.
    folder=None
    if env.get("AP_DIAGNOSTIC_DRIVE","").upper()=="F:":
        try:
            requested=PureWindowsPath(env.get("AP_CAMERA_AUTODIAG_DIR","F:/Temp"))
            if requested.is_absolute() and requested.drive.upper()=="F:":
                checked=diagnostic_zip_path(str(requested/"camera-probe.zip"),allowed_drive="F:")
                parent=Path(checked).parent
                if parent.is_dir():
                    folder=parent
        except (OSError,ValueError,TypeError):
            pass
    if folder is None:
        log.warning("Camera automatic diagnostic not armed: F-only local output does not validate")
    return AutomaticCameraDiagnostic(diagnostic,folder)
