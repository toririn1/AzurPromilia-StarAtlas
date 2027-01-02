"""Explicit one-shot local camera evidence; uses only already-normalized minimap disks."""
from __future__ import annotations

from datetime import datetime
import json
import math
from pathlib import Path, PureWindowsPath
import os
import re
import threading
import time
import zipfile

import cv2
import numpy as np

MAX_SAMPLES = 10
MIN_INTERVAL_S = .45
MAX_WINDOW_S = 20.
DISK_SIZE = 246


def _number(x):
    return float(x) if isinstance(x, (int, float)) and math.isfinite(x) else None


def _local_windows_drive(drive):
    """Reject network/unknown devices; permit local fixed/removable/RAM drives."""
    if os.name != "nt":return False
    import ctypes
    return ctypes.windll.kernel32.GetDriveTypeW(drive+"\\") in (2,3,6)


def suggested_camera_zip_path(folder, *, now=None) -> str:
    """Fresh save-dialog suggestion only; export still creates exclusively."""
    stamp = (datetime.now() if now is None else now).strftime("%Y%m%d-%H%M%S")
    parent = Path(folder)
    stem = f"StarAtlas-camera-{stamp}"
    candidate = parent / f"{stem}.zip"
    for number in range(2, 1002):
        if not candidate.exists():
            return str(candidate)
        candidate = parent / f"{stem}-{number}.zip"
    # Path creation remains exclusive even in this very unlikely collision.
    return str(parent / f"{stem}-{time.time_ns()}.zip")


def diagnostic_zip_path(path, *, allowed_drive=None, resolver=None, drive_check=None):
    """Resolve explicit ZIP selection before writing; no UNC, devices or ADS."""
    restricted=os.environ.get("AP_DIAGNOSTIC_DRIVE","") if allowed_drive is None else allowed_drive
    if not isinstance(restricted,str) or restricted and not re.fullmatch(r"[A-Za-z]:",restricted):
        raise ValueError("잘못된 진단 저장 드라이브 설정입니다.")
    def checked(value):
        p=PureWindowsPath(value)
        if (not p.is_absolute() or not re.fullmatch(r"[A-Za-z]:",p.drive) or p.suffix.lower()!=".zip"
                or any(":" in part or PureWindowsPath(part).is_reserved() for part in p.parts[1:])):
            raise ValueError("로컬 드라이브의 절대 ZIP 파일 경로를 선택하세요.")
        if restricted and p.drive.upper()!=restricted.upper():
            raise ValueError(f"선택한 저장 드라이브는 {restricted.upper()}만 허용됩니다.")
        return p
    checked(path)
    resolved=(resolver or (lambda value:Path(value).resolve()))(path)
    final=checked(resolved)
    if not (drive_check or _local_windows_drive)(final.drive.upper()):
        raise ValueError("네트워크 또는 확인되지 않은 드라이브에는 저장할 수 없습니다.")
    return resolved


class CameraDiagnostic:
    def __init__(self, clock=time.perf_counter):
        self._clock = clock
        self._lock = threading.Lock()
        self._armed = False
        self._samples = []
        self._deadline = self._started = self._next = 0.
        self._last_frame = None
        self._last_capture = None
        self._mask = None

    @property
    def armed(self):
        # Fast false path: no clocks, locks, or image work in ordinary use.
        return self._armed

    def start(self):
        with self._lock:
            now = self._clock()
            if self._armed and now <= self._deadline:
                raise RuntimeError("이미 카메라 진단을 수집 중이에요.")
            if self._samples:
                raise RuntimeError("이전에 수집한 샘플이 있어요. 먼저 시점 진단을 저장해 주세요.")
            self._started, self._deadline, self._next = now, now + MAX_WINDOW_S, now
            self._last_frame = self._last_capture = None
            y, x = np.ogrid[:DISK_SIZE, :DISK_SIZE]
            self._mask = (x - 122.5) ** 2 + (y - 122.5) ** 2 > 121.5 ** 2
            self._armed = True

    def stop(self):
        with self._lock:
            self._armed = False
            return len(self._samples)

    def observe(self, *, disk, frame_id, capture_mono, actor_deg, sector_deg, filtered_deg,
                center, unit, viewport_size, source_size, confidence, reference_factory=None):
        if not self._armed:
            return False
        with self._lock:
            now = self._clock()
            if not self._armed or now > self._deadline:
                self._armed = False
                return False
            stamp = _number(capture_mono)
            if (stamp is None or stamp < self._started or stamp > now
                    or now < self._next or frame_id == self._last_frame
                    or (self._last_capture is not None and stamp <= self._last_capture)):
                return False
            self._next = now + MIN_INTERVAL_S
            self._last_frame, self._last_capture = frame_id, stamp
            image = None
            if (isinstance(disk, np.ndarray) and disk.dtype == np.uint8 and disk.ndim == 3
                    and disk.shape[:2] == (DISK_SIZE, DISK_SIZE) and disk.shape[2] >= 3):
                image = disk[:, :, :3].copy()
                image[self._mask] = 0
            row = {
                "sample": len(self._samples) + 1,
                "frame_id": int(frame_id),
                "capture_elapsed_s": stamp - self._started,
                "processing_elapsed_s": now - stamp,
                "actor_deg": _number(actor_deg),
                "sector_deg": _number(sector_deg),
                "filtered_deg": _number(filtered_deg),
                "disk_present": image is not None,
                "center_px": [_number(x) for x in center],
                "ui_scale": _number(unit),
                "viewport_size": [int(x) for x in viewport_size],
                "source_size": [int(x) for x in source_size],
                "minimap_confidence": _number(confidence),
            }
            reference = None
            if reference_factory is not None:
                # Called only for admitted diagnostic samples, never on ordinary
                # frames or those rejected by the timing/cap gates.
                reason = "no_disk"
                if image is not None:
                    try:
                        patch, reason = reference_factory()
                        if (isinstance(patch, np.ndarray) and patch.dtype == np.uint8
                                and patch.shape == (DISK_SIZE, DISK_SIZE, 3)
                                and reason == "registered"):
                            reference = patch.copy()
                            reference[self._mask] = 0
                        elif reason == "registered":
                            reason = "invalid_reference"
                    except Exception:
                        # Diagnostic failure must not affect live recognition.
                        reason = "reference_error"
                row["reference_present"] = reference is not None
                row["reference_status"] = (reason if reason in (
                    "registered", "no_disk", "no_current_fix", "no_reference_atlas",
                    "invalid_geometry", "incomplete_source_crop", "reference_out_of_bounds",
                    "invalid_reference", "reference_error") else "reference_error")
            self._samples.append((row, image, reference))
            if len(self._samples) >= MAX_SAMPLES:
                self._armed = False
            return True

    def sample_summary(self):
        # Bounded metadata only; used by opt-in auto diagnostic on existing UI refresh.
        with self._lock:
            return self._armed, len(self._samples), sum(reference is not None for _, _, reference in self._samples)

    def export(self, path, *, png_compression=1, max_zip_bytes=None):
        if png_compression not in (0, 1):
            raise ValueError("Unsupported diagnostic PNG compression")
        if max_zip_bytes is not None and (type(max_zip_bytes) is not int or max_zip_bytes <= 65536):
            raise ValueError("Invalid diagnostic ZIP size cap")
        # Default is portable and explicitly chosen; owner trial may restrict a
        # drive using AP_DIAGNOSTIC_DRIVE without hardcoding any personal path.
        path = diagnostic_zip_path(path)
        with self._lock:
            self._armed = False
            samples = tuple(self._samples)
        if not samples:
            raise ValueError("No camera samples captured")
        created = False
        payload_bytes = 0
        try:
            with zipfile.ZipFile(path, "x", compression=zipfile.ZIP_STORED) as z:
                created = True
                rows = []
                for row, image, reference in samples:
                    row = dict(row)
                    if image is not None:
                        ok, data = cv2.imencode(".png", image, [cv2.IMWRITE_PNG_COMPRESSION, png_compression])
                        if not ok:
                            raise OSError("Could not encode normalized minimap")
                        name = f"minimap-{row['sample']:02d}.png"
                        payload_bytes += data.nbytes
                        # Reserve ample room for the fixed 21-entry ZIP headers
                        # and numeric JSON, and never keep a file over the cap.
                        if max_zip_bytes is not None and payload_bytes > max_zip_bytes - 65536:
                            raise OSError("Diagnostic ZIP size cap exceeded")
                        z.writestr(name, data.tobytes())
                        row["image_file"] = name
                    if reference is not None:
                        ok, data = cv2.imencode(".png", reference, [cv2.IMWRITE_PNG_COMPRESSION, png_compression])
                        if not ok:
                            raise OSError("Could not encode registered reference")
                        name = f"reference-{row['sample']:02d}.png"
                        payload_bytes += data.nbytes
                        # Reserve ample room for the fixed 21-entry ZIP headers
                        # and numeric JSON, and never keep a file over the cap.
                        if max_zip_bytes is not None and payload_bytes > max_zip_bytes - 65536:
                            raise OSError("Diagnostic ZIP size cap exceeded")
                        z.writestr(name, data.tobytes())
                        row["reference_file"] = name
                    rows.append(row)
                schema = "staratlas-camera-evidence-v2" if any("reference_present" in r for r in rows) else "staratlas-camera-evidence-v1"
                z.writestr("camera.json", json.dumps({"schema": schema,
                    "normalized_disk_size": DISK_SIZE, "samples": rows}, allow_nan=False, indent=2))
            if max_zip_bytes is not None and path.stat().st_size > max_zip_bytes:
                raise OSError("Diagnostic ZIP size cap exceeded")
        except Exception:
            if created:
                path.unlink(missing_ok=True)
            raise
        with self._lock:
            self._samples.clear()
        return len(samples)
