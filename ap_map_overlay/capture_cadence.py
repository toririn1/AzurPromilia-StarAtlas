"""Pure optional cadence policy for StarAtlas P1-01 (synthetic only).

No captures, OS calls, sleeps, game access, or route/verify mutations. A caller
must preserve the existing provider/context checks and only supply actual new,
accepted fixes. All timestamps are caller-supplied monotonic seconds.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import hypot, isfinite
from typing import Hashable


class Preset(str, Enum):
    ORIGINAL = "original"
    LIGHT = "light"


class Mode(str, Enum):
    UNKNOWN = "unknown"
    IDLE = "idle"
    OVERWORLD = "overworld"
    BIG_MAP = "big_map"


class Outcome(str, Enum):
    NEW_FRAME = "new_frame"
    TIMEOUT = "timeout"
    STALE = "stale"
    UNAVAILABLE = "unavailable"


class Motion(str, Enum):
    UNKNOWN = "unknown"
    MOVING = "moving"
    STILL = "still"


# Reference only. ORIGINAL always delegates, so the existing controller remains
# the authoritative implementation; this policy never retimes an original run.
ORIGINAL_GPS_S = 0.016
ORIGINAL_OVERWORLD_S = 0.024
ORIGINAL_IDLE_POLL_S = 0.035
ORIGINAL_COMPASS_FRAME_S = 1 / 165


@dataclass(frozen=True, slots=True)
class Consumers:
    gps_active: bool = False
    rare_radar: bool = False
    auto_verify: bool = False
    sweep_footprint: bool = False

    @property
    def active(self) -> bool:
        return self.gps_active or self.rare_radar or self.auto_verify or self.sweep_footprint


@dataclass(frozen=True, slots=True)
class Tick:
    enabled: bool
    bound: bool
    # Caller supplies (hwnd, viewport, profile revision, capture binding, foreground).
    # The exact same context token must remain valid through acquisition.
    context: Hashable | None
    mode: Mode
    consumers: Consumers = Consumers()
    interactive: bool = False
    drawing: bool = False
    render_dirty: bool = False
    animation_due: bool = False
    # Next actual render-tick deadline; caller advances it even if no Present.
    animation_deadline_mono: float | None = None


@dataclass(frozen=True, slots=True)
class Fix:
    """A genuine newly accepted minimap fix, never a coast or cached snapshot."""
    frame_id: int
    area_id: int
    world_x: float
    world_z: float
    heading_deg: float
    confidence: float

    def valid(self) -> bool:
        if not all(isinstance(x, (int, float)) and not isinstance(x, bool)
                   for x in (self.world_x, self.world_z, self.heading_deg, self.confidence)):
            return False
        return (
            isinstance(self.frame_id, int)
            and not isinstance(self.frame_id, bool)
            and self.frame_id >= 0
            and isinstance(self.area_id, int)
            and not isinstance(self.area_id, bool)
            and self.area_id > 0
            and all(isfinite(x) for x in (
                self.world_x, self.world_z, self.heading_deg, self.confidence
            ))
            and 0.0 < self.confidence <= 1.0
        )


@dataclass(frozen=True, slots=True)
class Decision:
    epoch: int
    ticket: int | None
    decided_mono: float
    delegate_original: bool
    capture_due: bool | None
    render_due: bool
    reason: str
    capture_interval_s: float | None
    next_capture_mono: float | None
    wait_s: float | None
    motion: Motion
    guidance_fresh: bool | None
    accepted_fix_receipt_age_s: float | None
    accepted_fix_attempt_age_s: float | None
    context_reset: bool


@dataclass(frozen=True, slots=True)
class Freshness:
    guidance_fresh: bool | None
    accepted_fix_receipt_age_s: float | None
    accepted_fix_attempt_age_s: float | None


@dataclass(frozen=True, slots=True)
class Settings:
    active_s: float = 0.060
    still_s: float = 0.160
    loading_fast_s: float = 0.060
    loading_slow_s: float = 0.160
    loading_grace_s: float = 0.50
    retry_s: float = 0.024
    retry_cap_s: float = 0.032
    retry_floor_s: float = 0.004
    control_poll_s: float = 0.025
    no_target_poll_s: float = ORIGINAL_IDLE_POLL_S
    max_fix_age_s: float = 0.250
    still_dwell_s: float = 0.60
    still_pairs: int = 3
    move_speed_mps: float = 0.80
    still_speed_mps: float = 0.35
    move_heading_deg: float = 5.0
    still_heading_deg: float = 2.0
    max_motion_speed_mps: float = 22.0
    min_motion_dt_s: float = 0.010
    max_motion_dt_s: float = 1.50

    def __post_init__(self) -> None:
        positive = (
            self.active_s, self.still_s, self.loading_fast_s, self.loading_slow_s,
            self.loading_grace_s, self.retry_s, self.retry_cap_s, self.retry_floor_s,
            self.control_poll_s, self.no_target_poll_s, self.max_fix_age_s,
            self.still_dwell_s, self.move_speed_mps, self.still_speed_mps,
            self.move_heading_deg, self.still_heading_deg, self.max_motion_speed_mps,
            self.min_motion_dt_s, self.max_motion_dt_s,
        )
        if not all(isfinite(v) and v > 0 for v in positive):
            raise ValueError("Cadence settings must be finite and positive")
        if not isinstance(self.still_pairs, int) or self.still_pairs < 3:
            raise ValueError("Require at least three stable position pairs")
        if not (self.active_s <= 0.080 and self.still_s <= 0.200
                and self.max_fix_age_s <= 0.250 and self.loading_slow_s <= 0.200):
            raise ValueError("Light cadence exceeds the reviewed latency envelope")
        if not self.retry_floor_s <= self.retry_s <= self.retry_cap_s <= self.active_s:
            raise ValueError("Retry floor/base/cap/active order invalid")
        if not self.retry_floor_s <= self.control_poll_s <= 0.035:
            raise ValueError("Control poll must remain responsive")
        if not self.retry_floor_s <= self.no_target_poll_s <= 0.035:
            raise ValueError("No-target poll remains at most original 35 ms")
        if not (
            self.active_s <= self.still_s < self.max_fix_age_s
            and self.loading_fast_s <= self.loading_slow_s < self.max_fix_age_s
        ):
            raise ValueError("Capture periods must leave a fix-age margin")
        if not self.still_speed_mps < self.move_speed_mps < self.max_motion_speed_mps:
            raise ValueError("Motion hysteresis thresholds invalid")
        if not self.still_heading_deg < self.move_heading_deg <= 180:
            raise ValueError("Heading hysteresis thresholds invalid")
        if not self.min_motion_dt_s < self.max_motion_dt_s:
            raise ValueError("Motion sample time bounds invalid")


@dataclass(frozen=True, slots=True)
class _Accepted:
    fix: Fix
    receipt_mono: float
    attempt_mono: float


def _heading_delta(a: float, b: float) -> float:
    return abs((a - b + 180.0) % 360.0 - 180.0)


def _time(value: float) -> float:
    value = float(value)
    if not isfinite(value) or value < 0:
        raise ValueError("Monotonic timestamp must be finite and non-negative")
    return value


class AdaptiveCadence:
    """Synchronous decision/feedback state machine; default is an exact bypass.

    Call decide before capture, feedback only for actual acquisition attempts.
    The policy returns a render hint but never presents/advances anything.
    On delegated light big-map ticks callers retain original capture/sleep
    semantics and report actual attempts. Original preset ignores feedback.
    """
    def __init__(self, preset: Preset | str = Preset.ORIGINAL,
                 settings: Settings | None = None) -> None:
        self.preset = Preset(preset)
        self.cfg = settings or Settings()
        self._epoch = 0
        self._ticket_seq = 0
        self._issued: int | None = None
        self._last_clock: float | None = None
        self._context: Hashable | None = None
        self._bound = False
        self._mode = Mode.UNKNOWN
        self._mode_entered = 0.0
        self._consumers = Consumers()
        self._interactive = False
        self._drawing = False
        self._next_capture: float | None = None
        self._last_accepted: _Accepted | None = None
        self._last_frame_id: int | None = None
        self._valid_fix = False
        self._motion = Motion.UNKNOWN
        self._stable_since: float | None = None
        self._stable_pairs = 0
        self._failure_streak = 0
        self._force_recovery = False

    def _reset_motion(self) -> None:
        self._motion = Motion.UNKNOWN
        self._stable_since = None
        self._stable_pairs = 0

    def _invalidate(self, now: float) -> None:
        self._epoch += 1
        self._issued = None
        self._next_capture = now
        self._last_accepted = None
        self._last_frame_id = None
        self._valid_fix = False
        self._reset_motion()
        self._failure_streak = 0
        self._force_recovery = False
        self._mode_entered = now

    def _set_mode(self, mode: Mode, now: float) -> None:
        if mode == self._mode:
            return
        self._mode = mode
        self._mode_entered = now
        self._reset_motion()
        # No old accepted position may carry across a scene-mode transition.
        # Keep frame high-water until a context epoch reset to reject replays.
        self._last_accepted = None
        self._valid_fix = False
        self._failure_streak = 0
        self._force_recovery = False

    def _freshness(self, now: float) -> tuple[bool, float | None, float | None]:
        if self._last_accepted is None:
            return False, None, None
        receipt_age = now - self._last_accepted.receipt_mono
        attempt_age = now - self._last_accepted.attempt_mono
        fresh = (
            self._bound and self._mode == Mode.OVERWORLD and self._valid_fix
            and 0.0 <= receipt_age <= self.cfg.max_fix_age_s
            and 0.0 <= attempt_age <= self.cfg.max_fix_age_s
        )
        return fresh, receipt_age, attempt_age

    def guidance_status(self, now: float) -> Freshness:
        """Read-only display status, usable immediately after real feedback.

        No ticket issuance, no state advance, and no claim about producer-frame
        age. The caller may suppress stale directional overlays without changing
        the engine's accepted coordinates or route storage.
        """
        now = _time(now)
        if self.preset == Preset.ORIGINAL:
            return Freshness(None, None, None)
        if self._last_clock is not None and now < self._last_clock:
            return Freshness(False, None, None)
        fresh, receipt_age, attempt_age = self._freshness(now)
        return Freshness(fresh, receipt_age, attempt_age)

    def wait_after_work(self, now: float, *,
                        next_animation_mono: float | None = None,
                        render_dirty: bool = False) -> float | None:
        """Read-only next wait after capture/render; does not issue a ticket.

        Advance animation clock after its tick, even when Present is unchanged.
        Return None for original/frame-locked delegates: use existing wait.
        Return zero only for an actual overdue deadline/dirty render/clock reset.
        The caller owns sleeping and pumping messages.
        """
        now = _time(now)
        if self.preset == Preset.ORIGINAL:
            return None
        if self._last_clock is not None and now < self._last_clock:
            return 0.0
        if not self._bound:
            return 0.0 if render_dirty else self.cfg.no_target_poll_s
        if self._mode == Mode.BIG_MAP or self._interactive or self._drawing:
            return None
        if render_dirty or self._next_capture is None:
            return 0.0
        waits = [self.cfg.control_poll_s, max(0.0, self._next_capture-now)]
        if next_animation_mono is not None:
            waits.append(max(0.0, _time(next_animation_mono)-now))
        return min(waits)

    def _period(self, now: float) -> tuple[float, str]:
        if self._failure_streak:
            step = self.cfg.retry_cap_s if self._failure_streak >= 3 else self.cfg.retry_s
            return step, "capture_retry"
        fresh, receipt_age, _ = self._freshness(now)
        if self._mode == Mode.OVERWORLD and (
            self._force_recovery or (receipt_age is not None and not fresh)
        ):
            return self.cfg.retry_s, "fix_recovery"
        if self._mode in (Mode.IDLE, Mode.UNKNOWN):
            if now - self._mode_entered < self.cfg.loading_grace_s:
                return self.cfg.loading_fast_s, "scene_transition"
            return self.cfg.loading_slow_s, "bound_idle"
        if self._consumers.active:
            return self.cfg.active_s, "active_consumer"
        if self._motion != Motion.STILL or not fresh:
            return self.cfg.active_s, "movement_or_unknown"
        return self.cfg.still_s, "confirmed_still"

    def decide(self, now: float, tick: Tick) -> Decision:
        now = _time(now)
        if self.preset == Preset.ORIGINAL:
            return Decision(
                self._epoch, None, now, True, None,
                False, "original_delegate", None, None, None,
                Motion.UNKNOWN, None, None, None, False,
            )
        mode = Mode(tick.mode)
        valid_bound = bool(tick.enabled and tick.bound)
        if valid_bound and tick.context is None:
            raise ValueError("A bound target requires a capture context token")
        context = tick.context if valid_bound else None
        rewind = self._last_clock is not None and now < self._last_clock
        context_reset = rewind or self._bound != valid_bound or self._context != context
        if context_reset or self._last_clock is None:
            self._invalidate(now)
            self._mode = mode
            # First valid binding is also a new epoch.
            context_reset = True
        elif mode != self._mode:
            self._set_mode(mode, now)
            self._next_capture = now
            self._issued = None
        consumer_wake = tick.consumers.active and not self._consumers.active
        interaction_wake = (
            tick.interactive != self._interactive or tick.drawing != self._drawing
        )
        self._bound = valid_bound
        self._context = context
        self._consumers = tick.consumers
        self._interactive = tick.interactive
        self._drawing = tick.drawing
        self._last_clock = now

        # New scene, binding, or latency-critical demand bypasses an old wait.
        if consumer_wake or interaction_wake:
            self._next_capture = now
            self._issued = None
        fresh, receipt_age, attempt_age = self._freshness(now)
        animation_deadline = (
            _time(tick.animation_deadline_mono) if tick.animation_deadline_mono is not None else None
        )
        render_due = bool(tick.render_dirty or tick.animation_due or context_reset or (
            animation_deadline is not None and animation_deadline <= now + 1e-12
        ))
        if not valid_bound:
            self._issued = None
            self._next_capture = None
            return Decision(
                self._epoch, None, now, False, False, render_due,
                "disabled" if not tick.enabled else "no_target", None, None,
                0.0 if render_due else self.cfg.no_target_poll_s,
                Motion.UNKNOWN, False, None, None, context_reset,
            )
        if mode == Mode.BIG_MAP or tick.interactive or tick.drawing:
            self._ticket_seq += 1
            self._issued = self._ticket_seq
            return Decision(
                self._epoch, self._issued, now, True, None, render_due,
                "frame_locked_delegate", None, None, None, self._motion,
                fresh, receipt_age, attempt_age, context_reset,
            )
        interval, reason = self._period(now)
        # Freshness loss occurring between scheduled samples cannot strand a
        # long still deadline. Pull it in, but never synthesize a new fix.
        if not fresh and receipt_age is not None and self._next_capture is not None:
            self._next_capture = min(self._next_capture, now + self.cfg.retry_s)
        if self._next_capture is None:
            self._next_capture = now
        due = now + 1e-12 >= self._next_capture
        if due:
            self._ticket_seq += 1
            self._issued = self._ticket_seq
        else:
            self._issued = None
        waits = [self.cfg.control_poll_s, max(0.0, self._next_capture - now)]
        if animation_deadline is not None:
            waits.append(max(0.0, animation_deadline - now))
        wait = 0.0 if (due or render_due) else min(waits)
        return Decision(
            self._epoch, self._issued, now, False, due, render_due,
            reason, interval, self._next_capture, wait, self._motion,
            fresh, receipt_age, attempt_age, context_reset,
        )

    def _accept_fix(self, fix: Fix, receipt: float, attempt: float) -> bool:
        if not fix.valid() or (
            self._last_frame_id is not None and fix.frame_id <= self._last_frame_id
        ):
            return False
        previous = self._last_accepted
        self._last_frame_id = fix.frame_id
        if previous is None or fix.area_id != previous.fix.area_id:
            self._reset_motion()
        else:
            dt = receipt - previous.receipt_mono
            if not self.cfg.min_motion_dt_s <= dt <= self.cfg.max_motion_dt_s:
                self._reset_motion()
            else:
                speed = hypot(
                    fix.world_x - previous.fix.world_x,
                    fix.world_z - previous.fix.world_z,
                ) / dt
                turn = _heading_delta(fix.heading_deg, previous.fix.heading_deg)
                if speed > self.cfg.max_motion_speed_mps:
                    # Discontinuity, NOT an authority to declare a teleport or
                    # alter the engine's accepted position or route.
                    self._reset_motion()
                elif speed >= self.cfg.move_speed_mps or turn >= self.cfg.move_heading_deg:
                    self._motion = Motion.MOVING
                    self._stable_since = None
                    self._stable_pairs = 0
                elif speed <= self.cfg.still_speed_mps and turn <= self.cfg.still_heading_deg:
                    if self._stable_since is None:
                        self._stable_since = previous.receipt_mono
                    self._stable_pairs += 1
                    if (
                        self._stable_pairs >= self.cfg.still_pairs
                        and receipt - self._stable_since >= self.cfg.still_dwell_s
                    ):
                        self._motion = Motion.STILL
                else:
                    self._reset_motion()
        self._last_accepted = _Accepted(fix, receipt, attempt)
        self._valid_fix = True
        self._force_recovery = False
        return True

    def record_capture(self, decision: Decision, completed_mono: float,
                       outcome: Outcome | str, *, mode_after: Mode | str | None = None,
                       fix: Fix | None = None) -> bool:
        """Consume an actual attempt ticket; false means feedback discarded.

        A successful new-frame observation need not contain a positive fix.
        Do NOT call this method for cached rendering/cadence skips. Calling with
        an old/reused ticket is rejected, never extending freshness.
        """
        completed = _time(completed_mono)
        result = Outcome(outcome)
        if self.preset == Preset.ORIGINAL:
            return False
        if (
            decision.epoch != self._epoch or decision.ticket is None
            or decision.ticket != self._issued or not self._bound
        ):
            return False
        if completed < decision.decided_mono or (
            self._last_clock is not None and completed < self._last_clock
        ):
            self._invalidate(completed)
            self._last_clock = completed
            return False
        observed_mode = None
        if result == Outcome.NEW_FRAME:
            if mode_after is None:
                raise ValueError("New frame feedback requires observed mode")
            observed_mode = Mode(mode_after)
        self._issued = None
        self._last_clock = completed

        if result == Outcome.NEW_FRAME:
            self._set_mode(observed_mode, completed)
            self._failure_streak = 0
            if self._mode == Mode.OVERWORLD:
                if fix is None or not self._accept_fix(fix, completed, decision.decided_mono):
                    # No novel accepted fix; never refresh its timestamp or
                    # infer motion from a coast/duplicate/invalid position.
                    self._valid_fix = False
                    self._force_recovery = True
                    self._reset_motion()
            else:
                self._valid_fix = False
                self._force_recovery = False
        else:
            self._failure_streak += 1
            # A short true timeout may show the still-fresh previous fix.
            # Stale/unavailable invalidates the guidance immediately.
            self._reset_motion()
            if result in (Outcome.STALE, Outcome.UNAVAILABLE):
                self._valid_fix = False
                self._force_recovery = True

        interval, _ = self._period(completed)
        # Never queue missed periods or issue catch-up bursts after slow work.
        self._next_capture = max(
            decision.decided_mono + interval, completed + self.cfg.retry_floor_s
        )
        return True
