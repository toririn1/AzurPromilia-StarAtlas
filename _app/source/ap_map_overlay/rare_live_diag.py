"""Opt-in, bounded local rare-alert evidence. No network or full-screen capture."""
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import io
import math
import time
import json
import os
from pathlib import Path
import re
import uuid
import zipfile

import numpy as np

import threading
from . import app_meta
from .rare_rim_proposal import RIM_REJECTIONS

_lock = threading.RLock()
_enabled = False
_consented = False
_generation = 0

def configure(value):
    global _enabled, _generation, _consented
    with _lock:
        if not value:
            _consented = False
        active = bool(value) and _consented
        if _enabled != active:
            _enabled = active
            _generation += 1
            _reset_missed()

def authorize(value):
    """Called only after the user confirms the in-app consent dialog."""
    global _consented
    with _lock:
        _consented = bool(value)
        configure(value)

_NAME = re.compile(r"rare-[0-9]{8}T[0-9]{12}Z-[0-9a-f]{32}\.zip")
MAX_EVENTS = 20
MAX_BYTES = 10 * 1024 * 1024


def enabled():
    return _enabled


@dataclass(frozen=True)
class Job:
    metadata: dict
    samples: tuple
    generation: int


# Separate short-lived RAM ring; the writer's disk lock never blocks capture.
MISSED_SECONDS = 5.
MISSED_INTERVAL = .25
MISSED_FRESH = 1.
MISSED_FRAMES = 20
_ring_lock = threading.RLock()
_ring = deque(maxlen=MISSED_FRAMES)
_ring_context = None
_last_seen = None
_last_frame = None
_mask = None
_request_seq = 0
_pending_missed = None
_missed_result = "idle"

@dataclass(frozen=True)
class MissedRequest:
    request: int
    generation: int

def _clear_ring():
    global _ring_context, _last_seen, _last_frame
    _ring.clear()
    _ring_context = _last_seen = _last_frame = None

def clear_missed():
    with _ring_lock:
        _clear_ring()

def _reset_missed():
    global _pending_missed, _missed_result
    with _ring_lock:
        _clear_ring()
        _pending_missed = None
        _missed_result = "idle"

def _context(snap):
    from .scene_policy import MENU_SCENES
    if (not snap.window_found or not snap.window_hwnd or snap.mode != "overworld"
            or not snap.player_known or not math.isfinite(snap.minimap_confidence)
            or snap.minimap_confidence <= 0 or snap.active_area_id is None
            or snap.scene_evidence in MENU_SCENES):
        return None
    return (snap.window_hwnd, snap.active_area_id, snap.viewport_screen_rect[2:],
            snap.capture_method)

def invalidate_missed(snap):
    if not enabled():return
    with _ring_lock:
        if _ring_context is not None and _context(snap) != _ring_context:
            _clear_ring()

def _expire(now):
    if _last_seen is None or not 0 <= now-_last_seen <= MISSED_FRESH:
        _clear_ring()
    while _ring and now-_ring[0][0] > MISSED_SECONDS:
        _ring.popleft()

def _masked_disk(disk):
    global _mask
    if _mask is None:
        yy, xx = np.ogrid[:246,:246]
        _mask = (xx-123)**2 + (yy-123)**2 > 122**2
    result = np.array(disk,copy=True,order="C")
    result[_mask]=0
    return result

def observe_missed(snap, disk, now, *, atlas_fix):
    """Called only with the detector's existing normalized BGR disk."""
    global _ring_context, _last_seen, _last_frame
    if not enabled():return
    with _ring_lock:
        if not enabled():return
        ctx=_context(snap)
        if (ctx is None or not atlas_fix or not math.isfinite(now)
                or not 0 < snap.capture_mono or not 0 <= now-snap.capture_mono <= .65
                or not isinstance(disk,np.ndarray) or disk.dtype != np.uint8
                or disk.shape != (246,246,3)):
            _clear_ring();return
        _expire(now)
        if ctx != _ring_context:
            _clear_ring();_ring_context=ctx
        if _last_frame == snap.frame_id:return
        _last_seen=now;_last_frame=snap.frame_id
        if _ring and now-_ring[-1][0] < MISSED_INTERVAL:return
        _ring.append((float(now), {"frame":int(snap.frame_id),
            "confidence":round(float(snap.minimap_confidence),4)}, _masked_disk(disk)))

def note_missed_rejection(frame_id, reason):
    # Replace, never mutate a dict already referenced by an explicit job.
    # Metadata only; no extra image or sampling and no automatic write.
    if not enabled() or reason not in RIM_REJECTIONS:return
    with _ring_lock:
        if not enabled() or not _ring:return
        stamp,info,crop=_ring[-1]
        if info["frame"] == frame_id:
            _ring[-1]=(stamp,dict(info,rim_rejection=reason,would_reject=True),crop)

def missed_status(now=None):
    if not enabled():return ("disabled",0)
    with _ring_lock:
        _expire(time.perf_counter() if now is None else now)
        return (_missed_result,len(_ring))

def request_missed(now=None):
    """Explicit UI action only. Queue a token, not another copy of frame bytes."""
    global _pending_missed, _missed_result, _request_seq
    if not enabled():return "disabled"
    from . import diagnostics
    with _ring_lock:
        if not enabled():return "disabled"
        now=time.perf_counter() if now is None else now
        _expire(now)
        if _missed_result == "saving":return "saving"
        if not _ring:
            _missed_result="unavailable";return _missed_result
        session=diagnostics.current()
        if session is None or session._closed:
            _missed_result="failed";return _missed_result
        _request_seq+=1
        request=MissedRequest(_request_seq,_generation)
        frames=tuple((round(t-now,4),info,crop) for t,info,crop in _ring)
        _pending_missed=(request, Job({"schema":1,"kind":"missed_detection",
            "user_reported":True,"window_s":MISSED_SECONDS},frames,_generation))
        try:
            session.pending.put_nowait(request)
        except Exception:
            _pending_missed=None;_missed_result="failed";return _missed_result
        _missed_result="saving"
        return _missed_result

def _take_missed(request):
    global _pending_missed
    with _ring_lock:
        if _pending_missed is None or _pending_missed[0] != request:return None
        _,job=_pending_missed;_pending_missed=None
        return job

def _finish_missed(request,result):
    global _missed_result
    with _ring_lock:
        if request.generation==_generation and request.request==_request_seq:
            _missed_result=result

class Samples:
    def __init__(self):
        self.frames = deque(maxlen=3)

    def clear(self):
        self.frames.clear()

    def observe(self, disk, match, frame, now, hits):
        if match is None or disk is None:
            self.clear()
            return
        if hits <= 1:
            self.clear()
        if match.metrics is None or disk.shape[:2] != (246, 246):
            return
        x, y, w, h = match.box
        # Tight, bounded icon-only crop. Never include pixels outside the disk.
        l, t = max(0, x-3), max(0, y-3)
        r, b = min(246, x+w+3, l+64), min(246, y+h+3, t+64)
        if r <= l or b <= t:
            return
        crop = np.array(disk[t:b, l:r, :3], dtype=np.uint8, copy=True, order="C")
        yy, xx = np.ogrid[t:b, l:r]
        crop[(xx-123)**2 + (yy-123)**2 > 122**2] = 0
        variant, tw, th, clipped, iou, recall, corr, visible = match.metrics
        details = dict(frame=int(frame), score=round(match.score, 5),
                       shape_iou=round(float(iou), 5), gold_recall=round(float(recall), 5),
                       color_correlation=round(float(corr), 5), visible_fraction=round(float(visible), 5),
                       clipped=bool(clipped), template_variant=int(variant),
                       template_size=[int(tw), int(th)])
        self.frames.append((float(now), details, crop))

    def trigger(self, episode, frame, now, hits, required, atlas_fix, match_metrics=None):
        if not enabled() or not self.frames:
            self.clear()
            return
        metadata = dict(schema=1, episode=int(episode), trigger_frame=int(frame),
                        hits=int(hits), required_hits=int(required), atlas_fix=bool(atlas_fix),
                        dwell_s=round(float(now)-self.frames[0][0], 4))
        # Shadow only at acquisition, after explicit diagnostic consent.
        # A prediction failure must never prevent the existing evidence job.
        try:
            from .rare_rim_proposal import shadow_prediction
            prediction = shadow_prediction(match_metrics)
            if prediction is not None:
                metadata["rim_shadow"] = dict(prediction,enforced=True,rejected=False)
        except Exception:
            pass
        frames = tuple((round(float(t)-float(now), 4), info, crop)
                       for t, info, crop in self.frames)
        self.clear()
        try:
            from . import diagnostics
            session = diagnostics.current()
            if session is not None and not session._closed:
                session.pending.put_nowait(Job(metadata, frames, _generation))
        except Exception:
            pass  # Evidence is best effort and never changes a detector decision.
        return metadata["dwell_s"]


def _safe_dir(path):
    if path.is_symlink() or path.is_junction():
        raise OSError("unsafe evidence directory")
    path.mkdir(exist_ok=True)
    if path.is_symlink() or path.is_junction() or not path.is_dir():
        raise OSError("unsafe evidence directory")


def evidence_folder():
    state = app_meta.state_dir().absolute()
    if not state.is_dir() or state.resolve(strict=True) != state:
        raise OSError("unsafe state directory")
    # Reject redirected state ancestors as well as the two managed folders.
    if any(p.is_symlink() or p.is_junction() for p in (state, *state.parents)):
        raise OSError("unsafe state directory")
    logs = state / "logs"
    _safe_dir(logs)
    folder = logs / "rare-events"
    _safe_dir(folder)
    return folder


def _events(folder):
    found = []
    for p in folder.iterdir():
        if _NAME.fullmatch(p.name):
            if p.is_symlink() or p.is_junction() or not p.is_file():
                raise OSError("unsafe evidence file")
            found.append((p.stat().st_mtime_ns, p, p.stat().st_size))
    return sorted(found, key=lambda x: x[0])


def clear_events():
    global _generation
    with _lock:
        _generation += 1
        _reset_missed()
        for _, p, _ in _events(evidence_folder()):
            p.unlink()


class EvidenceFailure(Exception):
    """Only fixed stage and exception categories may enter the runtime log."""
    def __init__(self, stage, error):
        self.stage = stage
        self.kind = next((t.__name__ for t in (OSError, TypeError, ValueError, RuntimeError)
                          if isinstance(error, t)), "OtherError")
        super().__init__(stage, self.kind)


def process_job(job):
    request=job if isinstance(job,MissedRequest) else None
    if request is None and not isinstance(job, Job):
        raise EvidenceFailure("job", TypeError())
    with _lock:
        if not _enabled or job.generation != _generation:
            return False
        if request is not None:
            job=_take_missed(request)
            if job is None:return False
        try:
            try:
                folder = evidence_folder()
            except Exception as error:
                raise EvidenceFailure("path", error) from error
            try:
                _write_job(job, folder)
            except Exception as error:
                raise EvidenceFailure("encode_write", error) from error
        except Exception:
            if request is not None:_finish_missed(request,"failed")
            raise
        if request is not None:_finish_missed(request,"saved")
        return True


def _write_job(job, folder):
    import cv2
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        rows = []
        missed=job.metadata.get("kind")=="missed_detection"
        if missed and not 1 <= len(job.samples) <= MISSED_FRAMES:
            raise ValueError("invalid missed sample count")
        for i, (offset, info, crop) in enumerate(job.samples if missed else job.samples[-3:], 1):
            if missed:
                if (crop.dtype != np.uint8 or crop.shape != (246,246,3)
                        or not -MISSED_SECONDS <= offset <= 0
                        or not (set(info) == {"frame","confidence"} or
                            (set(info) == {"frame","confidence","rim_rejection","would_reject"}
                             and info["rim_rejection"] in RIM_REJECTIONS
                             and info["would_reject"] is True))):
                    raise ValueError("invalid missed disk")
                crop=_masked_disk(crop)
            elif crop.ndim != 3 or crop.shape[0] > 64 or crop.shape[1] > 64 or crop.shape[2] != 3:
                raise ValueError("invalid crop")
            ok, png = cv2.imencode(".png", crop)
            if not ok:
                raise OSError("PNG encode failed")
            name = f"crop_{i}.png"
            z.writestr(name, png.tobytes())
            rows.append(dict(info, offset_s=offset, image=name))
        z.writestr("event.json", json.dumps(dict(job.metadata, samples=rows),
                                          ensure_ascii=False, indent=2).encode("utf-8"))
    raw = data.getvalue()
    if len(raw) > MAX_BYTES:
        raise OSError("event exceeds limit")
    existing = _events(folder)
    total = sum(x[2] for x in existing)
    while existing and (len(existing) >= MAX_EVENTS or total + len(raw) > MAX_BYTES):
        _, old, size = existing.pop(0)
        old.unlink()
        total -= size
    name = datetime.now(timezone.utc).strftime("rare-%Y%m%dT%H%M%S%fZ-") + uuid.uuid4().hex + ".zip"
    dest, temp = folder / name, folder / (name + ".tmp")
    try:
        with temp.open("xb") as f:
            f.write(raw)
        os.replace(temp, dest)
    finally:
        if temp.exists() and not temp.is_symlink():
            temp.unlink()
