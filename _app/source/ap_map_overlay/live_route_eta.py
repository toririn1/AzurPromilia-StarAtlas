"""Pure, event-driven real-time route ETA candidate (stdlib only).

Scope
-----
Consumes the existing *trusted* remaining route distance (metres) on update
events that the overlay already produces (e.g. the 250 ms NavigationHud
service tick / accepted fix), and returns a smoothed integer-minute display
string ``"예상 N분"``. It never changes remaining distance, next-waypoint,
collection progress, or route geometry, and it reads no game/position state.

No timers, threads, sleeps, or I/O of any kind. State is bounded: one
``deque(maxlen=MAX_SAMPLES)`` plus a handful of scalars. Call ``update(...)``
on every existing HUD service tick (even when the observation is stale or the
navigation view is waiting) and ``reset()`` when guidance is stopped, the HUD
is hidden, or the host discards the HUD context.

R1 contract notes (see INTEGRATION_CONTRACT.md)
-----------------------------------------------
* **Stable route identity**: ``route_key`` is a caller-supplied stable
  fingerprint of the actual route content (see ``route_content_key``). It must
  NOT be Beta119's ``state.gps_version``: ``gps_version`` increments on every
  successful ``GpsRouter._publish`` (pause toggle, repeat toggle, rename,
  waypoint advance, lap wrap, edit), so using it would reset ETA warmup on
  normal guidance updates. ``route_version`` remains accepted as a legacy
  alias for the same slot.
* **Duplicate observation stamp**: the 4 Hz HUD can poll again before a new
  capture exists and pass the same ``sample_s`` (``capture_mono``) again. That
  is a harmless no-new-sample tick: it never resets the window, never credits
  movement and ignores any changed ``remaining_m`` for the estimate, while
  ``now_s`` still advances freshness / stop / stale expiry. A strictly older
  stamp is still rejected as ``non_monotonic_sample``.
* **Non-display states**: ``transfer``, ``warp``, ``paused``, ``hidden``,
  ``complete``, unknown ``remaining_m=None`` and every ``stale`` reason return
  ``display_text=None`` / ``minutes=None`` (only ``estimating`` and a
  confirmed short ``stopped`` hold may carry ``"예상 N분"``). A stale state
  therefore NEVER re-displays an old numeric ETA; the HUD must overlay the
  current tick's ``display_text`` onto its card instead of keeping the
  previous value.

Units
-----
* ``now_s`` / ``sample_s``: monotonic seconds (Beta119: ``time.perf_counter()``
  and ``snap.capture_mono``).
* ``remaining_m``: metres of horizontal route distance, matching
  ``GpsSnapshot.remaining_m`` and ``NavigationView.remaining_m`` in Beta119
  (0 .. 1e8, same bound as ``route_eta._number(moving_m, 0, 1e8)``), or
  ``None`` when no trusted remaining distance is available this tick.
* Displayed value is whole minutes only (``"예상 N분"``, N >= 1).

Estimator summary (see INTEGRATION_CONTRACT.md for the full maths)
------------------------------------------------------------------
Forward progress is credited in small buckets (``SPEED_STEP_M``) so that
sub-threshold movement is accumulated rather than discarded, while a bucket
slower than ``MIN_TRUSTED_SPEED_MPS`` is discarded as noise. Credited buckets
advance a *moving-only* clock and a monotone progress counter; the speed is
``window_progress / window_moving_time`` over the most recent
``WINDOW_MOVING_S`` seconds of moving time (ring buffer of ``MAX_SAMPLES``
samples). Because the clock only advances while actually moving, dwelling at a
waypoint never dilutes the speed estimate into an absurd ETA; the ETA is simply
held while the state machine reports ``"stopped"``. Backtracking (remaining
distance increasing) never subtracts progress and never yields negative or NaN
speed. An implausible remaining-distance jump (beyond the Beta119
``MAX_SPEED=45 m/s`` + ``SPEED_SLACK=0.35 m`` continuity envelope) is rejected
as a teleport/discontinuity and restarts the window. Recognition gaps and
non-monotonic observation stamps invalidate the window and return explicit
state instead of polluting the trend. The integer minute display uses a
0.75-minute hysteresis band to stop boundary flicker.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

# --------------------------------------------------------------------------
# Constants (Beta119-aligned values are noted inline)
# --------------------------------------------------------------------------

# Freshness / timing envelopes.
MAX_SAMPLE_AGE_S = 0.65      # navigation_hud.py fresh envelope: 0 <= now - capture_mono <= .65
MAX_GAP_S = 1.5              # sample-to-sample gap treated as a recognition gap (~6 missed 250ms ticks)

# Continuity envelope mirrored from route_navigation.py (Beta119):
#   MAX_SPEED = 45.0  # conservative presentation-only continuity envelope
#   SPEED_SLACK = .35 # position uncertainty, not an additional per-second speed
#   NOISE_M = .12
MAX_SPEED_MPS = 45.0
SPEED_SLACK_M = 0.35
NOISE_M = 0.12

# Input range (route_eta.py validates distances with _number(moving_m, 0, 1e8)).
MAX_REMAINING_M = 1e8

# Windowed speed estimator.
WINDOW_MOVING_S = 8.0        # speed window length in *moving* seconds
MAX_SAMPLES = 40             # bounded ring buffer capacity
SPEED_STEP_M = 0.5           # forward progress bucket before a speed sample is credited
MIN_TRUSTED_SPEED_MPS = 0.5  # bucket speed below this is treated as jitter/noise
MIN_SPEED_SPAN_S = 1.0       # min moving span before status can be "estimating"
MIN_SPEED_PROGRESS_M = 2.0   # min window progress (route_navigation.RUN_MIN_M = 2.0)

# Stop / dwell handling.
STOP_CONFIRM_S = 2.0         # stationary time before status becomes "stopped"
STOP_HOLD_MAX_S = 60.0       # stopped longer than this -> status "stale" (no frozen ETA forever)

# Display anti-jitter.
HYSTERESIS_MINUTES = 0.75    # display integer only moves outside this deadband around the shown value
MIN_DISPLAY_MINUTES = 1

STATUS_INSUFFICIENT = "insufficient_data"
STATUS_ESTIMATING = "estimating"
STATUS_STOPPED = "stopped"
STATUS_STALE = "stale"
STATUS_PAUSED = "paused"
STATUS_COMPLETE = "complete"
STATUS_TRANSFER = "transfer"
STATUS_WARP = "warp"
STATUS_HIDDEN = "hidden"

# Beta119 NavigationView.status values accepted by update(nav_status=...).
NAV_STATUS_NUMERIC = ("on", "off", "approach")
NAV_STATUS_VALUES = frozenset((
    *NAV_STATUS_NUMERIC, "transfer", "warp", "waiting", "paused", "complete",
))


@dataclass(frozen=True, slots=True)
class EtaEstimate:
    """Immutable result of one ``LiveRouteEta.update(...)`` call."""

    status: str
    reason: str = ""
    display_text: str | None = None   # "예상 N분" when displayable, else None
    minutes: int | None = None        # hysteretic whole minutes
    eta_seconds: float | None = None  # remaining_m / speed_mps when available
    speed_mps: float | None = None    # latest valid moving speed
    remaining_m: float | None = None  # validated input echoed back (trusted stored value on duplicate tick)
    progress_m: float = 0.0           # monotone credited forward progress on this route/target
    moving_span_s: float = 0.0        # moving-time span currently in the window
    sample_count: int = 0             # samples in the window (<= MAX_SAMPLES)
    held: bool = False                # True while showing a held ETA during a confirmed stop
    stale_age_s: float | None = None  # observation age when rejected as stale
    duplicate_sample: bool = False    # True when this tick repeated the previous sample stamp


def _number(value, name, lo=None, hi=None):
    """Strict finite numeric validation, matching Beta119's type(...) in (int,float)."""
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"invalid {name}")
    if (lo is not None and value < lo) or (hi is not None and value > hi):
        raise ValueError(f"{name} out of range")
    return float(value)


def route_content_key(waypoints):
    """Stable content fingerprint for Beta119-style immutable waypoint tuples.

    Uses only the geometry/connectivity fields of a ``GpsWaypoint`` in order:
    ``(uid, area_id, world_x, world_z, warp_anchor_id, segment_id)``. Any list
    add/remove, reorder/reverse, coordinate, warp-anchor, segment or uid change
    yields a different key (route reset); metadata-only edits such as a label
    or POI rename keep the key, matching the fact that remaining route
    distance and geometry do not change. The key is deterministic and
    comparable, so callers can pass it as ``update(route_key=...)`` every
    tick without using ``state.gps_version``.
    """
    return tuple(
        (
            wp.uid,
            wp.area_id,
            wp.world_x,
            wp.world_z,
            getattr(wp, "warp_anchor_id", None),
            getattr(wp, "segment_id", 0),
        )
        for wp in waypoints
    )


def next_display_minutes(previous, raw_minutes, hysteresis_minutes=HYSTERESIS_MINUTES):
    """Hysteretic whole-minute display with a deadband around the shown value.

    ``candidate`` is round-half-up(raw) floored at 1 minute. The shown value
    only changes when the candidate differs from it *and* the raw value has
    moved at least ``hysteresis_minutes`` away from the currently shown value.
    A large jump (candidate far from previous) therefore still updates at once.
    """
    if type(raw_minutes) not in (int, float) or not math.isfinite(raw_minutes) or raw_minutes <= 0:
        raise ValueError("invalid raw_minutes")
    candidate = max(MIN_DISPLAY_MINUTES, int(math.floor(raw_minutes + 0.5)))
    if previous is None:
        return candidate
    if type(previous) is not int or previous < MIN_DISPLAY_MINUTES:
        raise ValueError("invalid previous minutes")
    if candidate == previous:
        return previous
    if abs(raw_minutes - previous) >= hysteresis_minutes:
        return candidate
    return previous


class LiveRouteEta:
    """Pure event-driven ETA tracker. Call ``update`` on existing update events."""

    __slots__ = (
        "_identity", "_hist", "_progress_m", "_move_clock_s",
        "_bucket_progress_m", "_bucket_time_s", "_speed_mps",
        "_displayed_minutes", "_last_sample_s", "_last_now_s",
        "_last_remaining_m", "_last_motion_s",
    )

    def __init__(self):
        self._hist = deque(maxlen=MAX_SAMPLES)
        self.reset()

    # -- lifecycle ---------------------------------------------------------

    def reset(self):
        """Clear every sample, speed, displayed-minute and route identity."""
        self._identity = None
        self._hist.clear()
        self._progress_m = 0.0
        self._move_clock_s = 0.0
        self._bucket_progress_m = 0.0
        self._bucket_time_s = 0.0
        self._speed_mps = None
        self._displayed_minutes = None
        self._last_sample_s = None
        self._last_now_s = None
        self._last_remaining_m = None
        self._last_motion_s = None

    # -- internal helpers --------------------------------------------------

    def _reset_route_motion(self):
        """Full motion reset used on route/target identity change, transfer/warp/hidden and reset()."""
        self._hist.clear()
        self._progress_m = 0.0
        self._move_clock_s = 0.0
        self._bucket_progress_m = 0.0
        self._bucket_time_s = 0.0
        self._speed_mps = None
        self._displayed_minutes = None
        self._last_sample_s = None
        self._last_remaining_m = None
        self._last_motion_s = None

    def _invalidate_sampling(self):
        """Drop the speed window and last sample but keep route identity and shown minutes."""
        self._hist.clear()
        self._bucket_progress_m = 0.0
        self._bucket_time_s = 0.0
        self._speed_mps = None
        self._last_sample_s = None
        self._last_remaining_m = None
        self._last_motion_s = None

    def _start_baseline(self, now_s, sample_s, remaining_m):
        """Open a new window at the current trusted sample (no speed credited yet)."""
        self._hist.clear()
        self._bucket_progress_m = 0.0
        self._bucket_time_s = 0.0
        self._speed_mps = None
        self._last_sample_s = sample_s
        self._last_remaining_m = remaining_m
        self._last_motion_s = now_s
        self._hist.append((sample_s, self._move_clock_s, self._progress_m))

    def _trim_window(self):
        # Keep the window bounded in moving time (and by deque maxlen).
        while len(self._hist) > 2 and (self._hist[-1][1] - self._hist[0][1]) > WINDOW_MOVING_S:
            self._hist.popleft()

    def _window_span(self):
        if len(self._hist) < 2:
            return 0.0
        return self._hist[-1][1] - self._hist[0][1]

    def _recompute_speed(self):
        if len(self._hist) < 2:
            self._speed_mps = None
            return
        span = self._hist[-1][1] - self._hist[0][1]
        progress = self._hist[-1][2] - self._hist[0][2]
        if span >= MIN_SPEED_SPAN_S and progress >= MIN_SPEED_PROGRESS_M and span > 0.0:
            self._speed_mps = min(MAX_SPEED_MPS, progress / span)
        else:
            self._speed_mps = None

    def _update_display(self, eta_seconds):
        raw_minutes = eta_seconds / 60.0
        self._displayed_minutes = next_display_minutes(self._displayed_minutes, raw_minutes)
        return self._displayed_minutes

    def _estimate(self, status, reason, remaining_m, *, eta_seconds=None, display=False,
                  held=False, stale_age_s=None, duplicate_sample=False):
        minutes = self._displayed_minutes if display else None
        display_text = f"예상 {minutes}분" if minutes is not None else None
        return EtaEstimate(
            status=status,
            reason=reason,
            display_text=display_text,
            minutes=minutes,
            eta_seconds=eta_seconds,
            speed_mps=self._speed_mps,
            remaining_m=remaining_m,
            progress_m=self._progress_m,
            moving_span_s=self._window_span(),
            sample_count=len(self._hist),
            held=held,
            stale_age_s=stale_age_s,
            duplicate_sample=duplicate_sample,
        )

    def _duplicate_tick(self, now):
        """Same observation stamp repolled: advance time-based state only.

        No new sample exists, so nothing is appended, no movement is credited
        and the incoming ``remaining_m`` is ignored for the estimate. Freshness
        was already checked against ``now`` by the caller; stop/stale expiry
        below is measured against ``now`` and therefore keeps advancing.
        """
        stored = self._last_remaining_m
        if stored is None:
            return self._estimate(STATUS_STALE, "remaining_unavailable", None, duplicate_sample=True)
        if stored == 0.0:
            return self._estimate(STATUS_COMPLETE, "arrived", stored, eta_seconds=0.0,
                                  duplicate_sample=True)
        since_motion = now - self._last_motion_s if self._last_motion_s is not None else 0.0
        if self._speed_mps is None:
            reason = "stationary_no_motion" if since_motion >= STOP_CONFIRM_S else "warmup"
            return self._estimate(STATUS_INSUFFICIENT, reason, stored, duplicate_sample=True)
        eta_seconds = stored / self._speed_mps
        if since_motion >= STOP_HOLD_MAX_S:
            return self._estimate(STATUS_STALE, "stopped_too_long", stored, duplicate_sample=True)
        if since_motion >= STOP_CONFIRM_S:
            self._update_display(eta_seconds)
            return self._estimate(STATUS_STOPPED, "stationary", stored, eta_seconds=eta_seconds,
                                  display=True, held=True, duplicate_sample=True)
        self._update_display(eta_seconds)
        return self._estimate(STATUS_ESTIMATING, "", stored, eta_seconds=eta_seconds,
                              display=True, duplicate_sample=True)

    # -- public API ----------------------------------------------------------

    def update(self, now_s, remaining_m, *, sample_s=None, route_id=None, area_id=None,
               lap=None, profile=None, target_index=None, route_key=None,
               route_version=None, paused=False, nav_status=None, hidden=False):
        """Consume one navigation HUD service tick and return an EtaEstimate.

        Parameters map directly onto Beta119's NavigationView / GpsSnapshot:
          now_s          time.perf_counter() at the existing 4 Hz HUD service tick.
          remaining_m    trusted remaining route distance in metres
                         (NavigationView.remaining_m, 0 <= x <= 1e8, finite), or
                         None when no trusted remaining distance exists this
                         tick (NavigationView.remaining_m is None while waiting/
                         paused/complete). None returns ``stale`` /
                         ``remaining_unavailable`` (or the explicit state) with
                         no display text.
          sample_s       observation stamp of that remaining value
                         (snap.capture_mono; defaults to now_s). Accepted only if
                         0 <= now_s - sample_s <= MAX_SAMPLE_AGE_S. A stamp
                         equal to the last accepted stamp is a harmless
                         duplicate poll (no reset, no movement credited);
                         a strictly older stamp is ``non_monotonic_sample``.
          route_id / area_id / lap / target_index / profile
                         route identity tuple (Beta119: state.route_id,
                         state.area_id, state.lap, state.active_idx,
                         (db.active_profile_id, db.profile_revision)). Any
                         change resets motion state cleanly for the new
                         route/target.
          route_key      stable route-content fingerprint (see
                         ``route_content_key(state.waypoints)``). MUST NOT be
                         ``state.gps_version`` (that increments on every
                         GpsRouter._publish, including pause/repeat/rename).
                         ``route_version`` is accepted as a legacy alias for
                         this same slot; pass only one of the two.
          paused         True while guidance is paused -> explicit "paused".
          nav_status     Beta119 NavigationView.status this tick ("on", "off",
                         "approach", "transfer", "warp", "waiting", "paused",
                         "complete") or None (= numeric path when remaining_m
                         is given). transfer/warp reset motion and clear the
                         display; waiting is stale/navigation_waiting; paused
                         behaves like paused=True; complete is terminal.
          hidden         True when the HUD card is hidden (NavigationHud.hide):
                         full motion reset and "hidden" with no display text.
        """
        now = _number(now_s, "now_s")
        remaining = None if remaining_m is None else _number(remaining_m, "remaining_m", 0.0, MAX_REMAINING_M)
        if type(paused) is not bool:
            raise ValueError("invalid paused")
        if type(hidden) is not bool:
            raise ValueError("invalid hidden")
        if nav_status is not None and (type(nav_status) is not str or nav_status not in NAV_STATUS_VALUES):
            raise ValueError("invalid nav_status")
        if target_index is not None and (type(target_index) is not int or target_index < 0):
            raise ValueError("invalid target_index")
        if lap is not None and (type(lap) is not int or lap < 1):
            raise ValueError("invalid lap")
        if route_key is not None and route_version is not None:
            raise ValueError("pass only one of route_key / route_version")
        key_slot = route_key if route_key is not None else route_version
        sample = None
        if remaining is not None:
            sample = now if sample_s is None else _number(sample_s, "sample_s")
        elif sample_s is not None:
            _number(sample_s, "sample_s")
        if self._last_now_s is not None and now < self._last_now_s:
            raise ValueError("now_s must be non-decreasing")
        self._last_now_s = now

        # Route / target identity: stale state is never carried across a change.
        identity = (route_id, area_id, lap, profile, target_index, key_slot)
        reason_change = ""
        if self._identity is None:
            self._identity = identity
            self._reset_route_motion()
        elif identity != self._identity:
            old = self._identity
            self._identity = identity
            self._reset_route_motion()
            # Only a pure target_index change is a waypoint advance; any other
            # identity field change (route, area, lap, profile, route_key) is a
            # route-level reset.
            if old[4] != identity[4] and old[:4] == identity[:4] and old[5] == identity[5]:
                reason_change = "target_changed"
            else:
                reason_change = "route_changed"

        # Non-display HUD states: never report a previous numeric ETA.
        if hidden:
            self._reset_route_motion()
            return self._estimate(STATUS_HIDDEN, "hud_hidden", remaining)
        if paused or nav_status == "paused":
            self._invalidate_sampling()
            return self._estimate(STATUS_PAUSED, "guidance_paused", remaining)
        if nav_status == "complete":
            self._reset_route_motion()
            return self._estimate(STATUS_COMPLETE, "arrived", remaining, eta_seconds=0.0)
        if nav_status == "transfer":
            # Segment break / transfer: walking between segments is not part of
            # the measured trend. Reset and hide the number until re-warmed.
            self._reset_route_motion()
            return self._estimate(STATUS_TRANSFER, "segment_transfer", remaining)
        if nav_status == "warp":
            self._reset_route_motion()
            return self._estimate(STATUS_WARP, "manual_warp", remaining)
        if nav_status == "waiting":
            # NavigationView has no fresh observation this tick. Keep the window
            # (a brief capture hiccup should not destroy the trend) but report
            # stale with no display text.
            if self._last_sample_s is not None:
                age = now - self._last_sample_s
                if age > MAX_SAMPLE_AGE_S:
                    return self._estimate(STATUS_STALE, "sample_too_old", remaining, stale_age_s=age)
            if (self._speed_mps is not None and self._last_motion_s is not None
                    and now - self._last_motion_s >= STOP_HOLD_MAX_S):
                return self._estimate(STATUS_STALE, "stopped_too_long", remaining)
            return self._estimate(STATUS_STALE, "navigation_waiting", remaining)

        # Unknown remaining distance with no explicit non-display state.
        if remaining is None:
            return self._estimate(STATUS_STALE, "remaining_unavailable", None)

        # Freshness validation (runtime rejection, not a programming error).
        age = now - sample
        if age < 0.0:
            self._invalidate_sampling()
            return self._estimate(STATUS_STALE, "sample_timestamp_in_future", remaining,
                                  stale_age_s=age)
        if age > MAX_SAMPLE_AGE_S:
            self._invalidate_sampling()
            return self._estimate(STATUS_STALE, "sample_too_old", remaining,
                                  stale_age_s=age)

        # Duplicate observation stamp (same capture_mono repolled): harmless
        # no-new-sample tick. Do not reset the window, do not credit movement;
        # elapsed now_s still drives freshness (above) and stop/stale expiry.
        if self._last_sample_s is not None and sample == self._last_sample_s:
            return self._duplicate_tick(now)

        # Strictly older stamp: a genuinely reordered observation.
        if self._last_sample_s is not None and sample < self._last_sample_s:
            self._invalidate_sampling()
            return self._estimate(STATUS_STALE, "non_monotonic_sample", remaining)

        # Arrived: explicit terminal state, no ETA text is fabricated.
        if remaining == 0.0:
            self._invalidate_sampling()
            self._displayed_minutes = None
            self._last_sample_s = sample
            self._last_remaining_m = 0.0
            self._last_motion_s = now
            return self._estimate(STATUS_COMPLETE, "arrived", remaining, eta_seconds=0.0)

        # First sample after reset/pause/invalidation, or identity change: baseline.
        if self._last_sample_s is None or self._last_remaining_m is None:
            self._start_baseline(now, sample, remaining)
            return self._estimate(STATUS_INSUFFICIENT, reason_change or "warmup", remaining)

        dt = sample - self._last_sample_s

        # Recognition gap: elapsed time contains unknown motion -> restart window.
        if dt > MAX_GAP_S:
            self._start_baseline(now, sample, remaining)
            return self._estimate(STATUS_INSUFFICIENT, "recognition_gap", remaining)

        prev_remaining = self._last_remaining_m
        delta = prev_remaining - remaining  # positive = forward route progress

        # Teleport / implausible jump in either direction: reject, never credit.
        if abs(delta) > MAX_SPEED_MPS * dt + SPEED_SLACK_M:
            self._start_baseline(now, sample, remaining)
            return self._estimate(STATUS_INSUFFICIENT, "jump_rejected", remaining)

        # Normal step.
        self._last_sample_s = sample
        self._last_remaining_m = remaining

        if delta > 0.0:
            self._bucket_progress_m += delta
            self._bucket_time_s += dt
            if self._bucket_progress_m >= SPEED_STEP_M:
                bucket_speed = self._bucket_progress_m / self._bucket_time_s
                if bucket_speed >= MIN_TRUSTED_SPEED_MPS:
                    self._progress_m += self._bucket_progress_m
                    self._move_clock_s += self._bucket_time_s
                    self._hist.append((sample, self._move_clock_s, self._progress_m))
                    self._trim_window()
                    self._recompute_speed()
                    self._last_motion_s = now
                # Credited or discarded as noise, the bucket is consumed.
                self._bucket_progress_m = 0.0
                self._bucket_time_s = 0.0
        elif delta < -NOISE_M:
            # Backtracking: drop pending forward bucket, never credit negative
            # progress or negative speed, but it is still real motion.
            self._bucket_progress_m = 0.0
            self._bucket_time_s = 0.0
            self._last_motion_s = now

        since_motion = now - self._last_motion_s if self._last_motion_s is not None else 0.0

        if self._speed_mps is None:
            reason = "stationary_no_motion" if since_motion >= STOP_CONFIRM_S else "warmup"
            return self._estimate(STATUS_INSUFFICIENT, reason, remaining)

        eta_seconds = remaining / self._speed_mps
        if since_motion >= STOP_HOLD_MAX_S:
            return self._estimate(STATUS_STALE, "stopped_too_long", remaining)
        if since_motion >= STOP_CONFIRM_S:
            self._update_display(eta_seconds)
            return self._estimate(STATUS_STOPPED, "stationary", remaining,
                                  eta_seconds=eta_seconds, display=True, held=True)
        self._update_display(eta_seconds)
        return self._estimate(STATUS_ESTIMATING, "", remaining,
                              eta_seconds=eta_seconds, display=True)
