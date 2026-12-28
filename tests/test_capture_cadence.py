"""Synthetic-only tests for standalone policy; no GUI, capture, or real game."""
import unittest
from dataclasses import replace
from math import nan

from ap_map_overlay.capture_cadence import (
    AdaptiveCadence, Consumers, Decision, Fix, Mode, Motion, Outcome, Preset,
    Settings, Tick, ORIGINAL_GPS_S, ORIGINAL_OVERWORLD_S,
    ORIGINAL_IDLE_POLL_S, ORIGINAL_COMPASS_FRAME_S,
)


A = (101, (0, 0, 1920, 1080), 1, "auto", True)
B = (202, (0, 0, 1920, 1080), 2, "auto", True)


def bound(*, context=A, mode=Mode.OVERWORLD, consumers=Consumers(), **kw):
    return Tick(True, True, context, mode, consumers, **kw)


def fix(n, x=0.0, z=0.0, heading=0.0, area=100000, score=0.83):
    return Fix(n, area, x, z, heading, score)


def attempt(policy, t, tick, *, outcome=Outcome.NEW_FRAME, f=None,
            after=Mode.OVERWORLD, elapsed=0.0):
    decision = policy.decide(t, tick)
    if decision.delegate_original:
        assert decision.ticket is not None
    else:
        assert decision.capture_due is True, decision
    assert policy.record_capture(
        decision, t + elapsed, outcome,
        mode_after=after if outcome == Outcome.NEW_FRAME else None, fix=f,
    )
    return decision


def synthetic_samples(policy, tick, t0, t1, frame_start=0, position=None):
    """Discrete fake clock; no sleeps, no app calls. Count actual attempts only."""
    now, frame = t0, frame_start
    decisions, times = [], []
    position = position or (lambda t: (0.0, 0.0, 0.0))
    while now <= t1 + 1e-9:
        d = policy.decide(now, tick)
        decisions.append(d)
        if d.capture_due:
            frame += 1
            x, z, heading = position(now)
            times.append(now)
            assert policy.record_capture(
                d, now, Outcome.NEW_FRAME, mode_after=tick.mode,
                fix=fix(frame, x, z, heading) if tick.mode == Mode.OVERWORLD else None,
            )
            # fake clock advances to a new decision, not a real sleep.
            now += 1e-6
        else:
            assert d.wait_s is not None and d.wait_s > 0.0, d
            now += d.wait_s
    return frame, decisions, times


class CadenceTests(unittest.TestCase):
    def test_original_default_exact_delegate(self):
        policy = AdaptiveCadence()
        d = policy.decide(0, bound())
        self.assertTrue(d.delegate_original)
        self.assertIsNone(d.capture_due)
        self.assertIsNone(d.capture_interval_s)
        self.assertIsNone(d.wait_s)
        self.assertIsNone(d.guidance_fresh)
        self.assertFalse(policy.record_capture(d, 0.1, Outcome.TIMEOUT))
        self.assertEqual(ORIGINAL_GPS_S, .016)
        self.assertEqual(ORIGINAL_OVERWORLD_S, .024)
        self.assertEqual(ORIGINAL_IDLE_POLL_S, .035)
        self.assertEqual(ORIGINAL_COMPASS_FRAME_S, 1/165)

    def test_opt_in_active_capture_count(self):
        p = AdaptiveCadence("light")
        tick = bound(consumers=Consumers(gps_active=True))
        _, ds, times = synthetic_samples(p, tick, 0, 1)
        self.assertIn(len(times), range(16, 19))
        self.assertEqual(ds[0].reason, "active_consumer")
        self.assertTrue(all(b-a >= .059999 for a,b in zip(times,times[1:])))

    def test_rare_auto_sweep_are_independent_active_consumers(self):
        for consumers in (
            Consumers(rare_radar=True), Consumers(auto_verify=True),
            Consumers(sweep_footprint=True),
        ):
            p = AdaptiveCadence("light")
            _, ds, times = synthetic_samples(p, bound(consumers=consumers), 0, 1.2)
            self.assertTrue(all(d.capture_interval_s == .060 for d in ds))
            self.assertGreaterEqual(len(times), 20)

    def test_stationary_hysteresis_then_slow(self):
        p = AdaptiveCadence("light")
        _, ds, times = synthetic_samples(p, bound(), 0, 2.0)
        self.assertEqual(ds[0].motion, Motion.UNKNOWN)
        still = [d for d in ds if d.motion == Motion.STILL]
        self.assertTrue(still)
        self.assertGreaterEqual(still[0].decided_mono, .60 - 1e-8)
        self.assertTrue(all(d.capture_interval_s == .160 for d in still))
        late = [t for t in times if t >= 1.0]
        self.assertTrue(all(.159999 <= b-a <= .160001 for a,b in zip(late,late[1:])))

    def test_real_motion_never_treated_as_compass_state(self):
        p = AdaptiveCadence("light")
        _, ds, _ = synthetic_samples(p, bound(), 0, 1.2,
                                      position=lambda t: (2*t, 0.0, 0.0))
        self.assertTrue(any(d.motion == Motion.MOVING for d in ds))
        self.assertFalse(any(d.motion == Motion.STILL for d in ds))

    def test_wrapped_heading_and_stability(self):
        p = AdaptiveCadence("light")
        _, ds, _ = synthetic_samples(
            p, bound(), 0, 1.2,
            position=lambda t: (0.0, 0.0, 359.0 if int(t*100)%2 else 0.0),
        )
        self.assertTrue(any(d.motion == Motion.STILL for d in ds))
        self.assertFalse(any(d.motion == Motion.MOVING for d in ds))

    def test_heading_move_even_without_translation(self):
        p = AdaptiveCadence("light")
        attempt(p, 0, bound(), f=fix(1, heading=350))
        attempt(p, .06, bound(), f=fix(2, heading=10))
        self.assertEqual(p.decide(.061, bound()).motion, Motion.MOVING)

    def test_active_consumer_wakes_old_still_deadline(self):
        p = AdaptiveCadence("light")
        frame, _, times = synthetic_samples(p, bound(), 0, 1.15)
        t = times[-1] + .07
        before = p.decide(t, bound())
        self.assertEqual(before.motion, Motion.STILL)
        self.assertFalse(before.capture_due)
        wake = p.decide(t, bound(consumers=Consumers(rare_radar=True)))
        self.assertTrue(wake.capture_due)
        self.assertEqual(wake.reason, "active_consumer")

    def test_no_capture_when_disabled_or_missing_target(self):
        p = AdaptiveCadence("light")
        d = p.decide(0, Tick(False, True, A, Mode.OVERWORLD))
        self.assertFalse(d.capture_due)
        self.assertEqual(d.reason, "disabled")
        self.assertIsNone(d.ticket)
        self.assertFalse(d.guidance_fresh)
        later = p.decide(.03, Tick(True, False, None, Mode.IDLE))
        self.assertFalse(later.capture_due)
        self.assertEqual(later.wait_s, .035)
        rebound = p.decide(.065, bound())
        self.assertTrue(rebound.capture_due)
        self.assertTrue(rebound.context_reset)

    def test_big_map_and_editing_delegate_original(self):
        p = AdaptiveCadence("light")
        a = p.decide(0, bound(mode=Mode.BIG_MAP))
        self.assertTrue(a.delegate_original)
        self.assertIsNone(a.capture_due)
        self.assertTrue(p.record_capture(a, .004, Outcome.NEW_FRAME, mode_after=Mode.BIG_MAP))
        b = p.decide(.008, bound(mode=Mode.BIG_MAP))
        self.assertTrue(b.delegate_original)
        self.assertIsNone(b.wait_s)
        self.assertTrue(p.record_capture(b, .012, Outcome.NEW_FRAME, mode_after=Mode.OVERWORLD, fix=fix(1)))
        c = p.decide(.013, bound())
        self.assertFalse(c.delegate_original)
        self.assertTrue(c.guidance_fresh)
        self.assertTrue(p.decide(.014, bound(drawing=True)).delegate_original)
        self.assertTrue(p.decide(.015, bound(interactive=True)).delegate_original)

    def test_bound_loading_adaptive_after_grace(self):
        p = AdaptiveCadence("light")
        _, ds, _ = synthetic_samples(p, bound(mode=Mode.IDLE), 0, 1)
        self.assertTrue(any(d.reason == "scene_transition" for d in ds))
        idle = [d for d in ds if d.reason == "bound_idle"]
        self.assertTrue(idle)
        self.assertGreaterEqual(idle[0].decided_mono, .5)
        self.assertTrue(all(d.capture_interval_s == .160 for d in idle))

    def test_lost_fix_does_not_refresh_age(self):
        p = AdaptiveCadence("light")
        attempt(p, 0, bound(), f=fix(1))
        attempt(p, .060, bound(), f=None)
        d = p.decide(.061, bound())
        self.assertFalse(d.guidance_fresh)
        self.assertEqual(d.reason, "fix_recovery")
        self.assertAlmostEqual(d.accepted_fix_receipt_age_s, .061)
        self.assertFalse(d.capture_due)
        attempt(p, .084, bound(), f=fix(2))
        self.assertTrue(p.decide(.085, bound()).guidance_fresh)

    def test_duplicate_and_older_frame_rejected(self):
        p = AdaptiveCadence("light")
        attempt(p, 0, bound(), f=fix(7))
        attempt(p, .06, bound(), f=fix(7, x=1))
        d = p.decide(.06, bound())
        self.assertFalse(d.guidance_fresh)
        self.assertAlmostEqual(d.accepted_fix_receipt_age_s, .06)
        attempt(p,.084,bound(),f=fix(6, x=1.1))
        self.assertFalse(p.decide(.085,bound()).guidance_fresh)
        attempt(p,.108,bound(),f=fix(8,x=1.2))
        self.assertTrue(p.decide(.109,bound()).guidance_fresh)

    def test_coast_or_invalid_confidence_never_used(self):
        p = AdaptiveCadence("light")
        attempt(p, 0, bound(), f=fix(1, score=0))
        d=p.decide(.01,bound())
        self.assertFalse(d.guidance_fresh)
        self.assertIsNone(d.accepted_fix_receipt_age_s)
        attempt(p,.024,bound(),f=fix(2,x=nan))
        self.assertFalse(p.decide(.03,bound()).guidance_fresh)

    def test_teleport_like_discontinuity_resets_motion_without_route_mutation(self):
        p = AdaptiveCadence("light")
        frame, _, times = synthetic_samples(p, bound(), 0, 1.2)
        next_t = times[-1] + .160
        attempt(p, next_t, bound(), f=fix(frame+1,x=200))
        d=p.decide(next_t+.001,bound())
        self.assertEqual(d.motion, Motion.UNKNOWN)
        self.assertEqual(d.capture_interval_s, .060)
        self.assertTrue(d.guidance_fresh)  # engine, not scheduler, owns accepted truth
        attempt(p,next_t+.060,bound(),f=fix(frame+2,x=0,area=101000))
        self.assertEqual(p.decide(next_t+.061,bound()).motion, Motion.UNKNOWN)

    def test_retry_deadlines_bounded_and_no_busy_loop(self):
        p = AdaptiveCadence("light")
        attempt(p, 0, bound(), outcome=Outcome.TIMEOUT)
        d=p.decide(.01,bound())
        self.assertFalse(d.capture_due)
        self.assertEqual(d.capture_interval_s,.024)
        self.assertGreater(d.wait_s,0)
        attempt(p,.024,bound(),outcome=Outcome.UNAVAILABLE)
        attempt(p,.048,bound(),outcome=Outcome.STALE)
        d=p.decide(.049,bound())
        self.assertEqual(d.capture_interval_s,.032)
        self.assertFalse(d.guidance_fresh)
        self.assertFalse(d.capture_due)
        self.assertGreater(d.wait_s,0)
        self.assertTrue(p.decide(.080,bound()).capture_due)

    def test_processing_overrun_has_no_catchup_burst(self):
        p = AdaptiveCadence("light")
        attempt(p,0,bound(),f=fix(1),elapsed=.140)
        d=p.decide(.140,bound())
        self.assertFalse(d.capture_due)
        self.assertAlmostEqual(d.next_capture_mono,.144)
        self.assertGreater(d.wait_s,0)
        self.assertTrue(p.decide(.144,bound()).capture_due)

    def test_receipt_age_vs_attempt_age_long_processing(self):
        p=AdaptiveCadence("light")
        attempt(p,0,bound(),f=fix(1),elapsed=.300)
        d=p.decide(.300,bound())
        self.assertAlmostEqual(d.accepted_fix_receipt_age_s,0)
        self.assertAlmostEqual(d.accepted_fix_attempt_age_s,.300)
        self.assertFalse(d.guidance_fresh)

    def test_true_timeout_ages_existing_fix(self):
        p=AdaptiveCadence("light")
        attempt(p,0,bound(),f=fix(1))
        attempt(p,.06,bound(),outcome=Outcome.TIMEOUT)
        self.assertTrue(p.decide(.07,bound()).guidance_fresh)
        d=p.decide(.251,bound())
        self.assertFalse(d.guidance_fresh)
        self.assertAlmostEqual(d.accepted_fix_receipt_age_s,.251)
        self.assertTrue(d.capture_due)

    def test_rebind_rejects_inflight_ticket(self):
        p=AdaptiveCadence("light")
        first=p.decide(0,bound())
        new=p.decide(.01,bound(context=B))
        self.assertTrue(new.context_reset)
        self.assertGreater(new.epoch,first.epoch)
        self.assertFalse(p.record_capture(first,.02,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,fix=fix(1)))
        self.assertTrue(p.record_capture(new,.02,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,fix=fix(2)))
        self.assertTrue(p.decide(.021,bound(context=B)).guidance_fresh)

    def test_duplicate_ticket_ignored(self):
        p=AdaptiveCadence("light")
        d=attempt(p,0,bound(),f=fix(1))
        self.assertFalse(p.record_capture(d,.01,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,fix=fix(2)))
        self.assertAlmostEqual(p.decide(.01,bound()).accepted_fix_receipt_age_s,.01)

    def test_focus_resize_profile_binding_are_epoch_context(self):
        for b in (
            (101,(0,0,1600,900),1,"auto",True),
            (101,(0,0,1920,1080),2,"auto",True),
            (101,(0,0,1920,1080),1,"manual",True),
            (101,(0,0,1920,1080),1,"auto",False),
        ):
            p=AdaptiveCadence("light")
            a=attempt(p,0,bound(),f=fix(10))
            d=p.decide(.01,bound(context=b))
            self.assertTrue(d.context_reset)
            self.assertTrue(d.capture_due)
            self.assertFalse(d.guidance_fresh)
            self.assertGreater(d.epoch,a.epoch)

    def test_clock_rewind_resets_age_and_epoch(self):
        p=AdaptiveCadence("light")
        old=attempt(p,10,bound(),f=fix(10))
        reset=p.decide(9,bound())
        self.assertTrue(reset.context_reset)
        self.assertGreater(reset.epoch,old.epoch)
        self.assertIsNone(reset.accepted_fix_receipt_age_s)
        self.assertTrue(reset.capture_due)
        self.assertFalse(p.record_capture(old,10.01,Outcome.TIMEOUT))

    def test_render_deadline_independent_with_no_capture(self):
        p=AdaptiveCadence("light")
        attempt(p,0,bound(),f=fix(1))
        d=p.decide(.01,bound(animation_deadline_mono=.016))
        self.assertFalse(d.capture_due)
        self.assertFalse(d.render_due)
        self.assertAlmostEqual(d.wait_s,.006)
        r=p.decide(.016,bound(animation_deadline_mono=.016))
        self.assertTrue(r.render_due)
        self.assertFalse(r.capture_due)
        self.assertIsNone(r.ticket)
        next_r=p.decide(.016,bound(animation_deadline_mono=.022))
        self.assertAlmostEqual(next_r.wait_s,.006)

    def test_render_only_never_creates_attempt_ticket_or_updates_time(self):
        p=AdaptiveCadence("light")
        engine_attempts=0
        route_updates=0
        d=p.decide(0,bound())
        if d.capture_due:
            engine_attempts+=1
            route_updates+=1  # external test double for real accepted fix only
            p.record_capture(d,0,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,fix=fix(1))
        for t in (.005,.010,.015,.020,.025,.030,.035,.040,.045,.050,.055):
            d=p.decide(t,bound(render_dirty=True))
            self.assertTrue(d.render_due)
            self.assertFalse(d.capture_due)
            self.assertIsNone(d.ticket)
            self.assertFalse(p.record_capture(d,t,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,fix=fix(99)))
        self.assertEqual((engine_attempts,route_updates),(1,1))
        self.assertAlmostEqual(p.decide(.056,bound()).accepted_fix_receipt_age_s,.056)

    def test_post_work_wait_and_guidance_are_readonly(self):
        p=AdaptiveCadence("light")
        d=p.decide(0,bound())
        # Pure queries must not invalidate the outstanding attempt.
        self.assertEqual(p.wait_after_work(0),0)
        self.assertFalse(p.guidance_status(0).guidance_fresh)
        self.assertTrue(p.record_capture(d,.005,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,fix=fix(1)))
        status=p.guidance_status(.006)
        self.assertTrue(status.guidance_fresh)
        self.assertAlmostEqual(status.accepted_fix_receipt_age_s,.001)
        self.assertAlmostEqual(status.accepted_fix_attempt_age_s,.006)
        self.assertAlmostEqual(p.wait_after_work(.006,next_animation_mono=.010),.004)
        self.assertEqual(p.wait_after_work(.006,render_dirty=True),0)
        self.assertFalse(p.guidance_status(.251).guidance_fresh)
        self.assertIsNone(AdaptiveCadence().wait_after_work(.5))
        self.assertIsNone(AdaptiveCadence().guidance_status(.5).guidance_fresh)

    def test_context_and_timestamp_validation(self):
        p=AdaptiveCadence("light")
        with self.assertRaises(ValueError):
            p.decide(0,bound(context=None))
        with self.assertRaises(ValueError):
            p.decide(nan,bound())
        with self.assertRaises(ValueError):
            p.decide(-1,bound())

    def test_new_frame_feedback_requires_observed_mode(self):
        p=AdaptiveCadence("light")
        d=p.decide(0,bound())
        with self.assertRaises(ValueError):
            p.record_capture(d,0,Outcome.NEW_FRAME)
        self.assertTrue(p.record_capture(d,0,Outcome.NEW_FRAME,mode_after=Mode.OVERWORLD,fix=fix(1)))

    def test_settings_guardrails(self):
        for settings in (
            {"active_s": .12}, {"still_s": .30}, {"max_fix_age_s": .40},
            {"control_poll_s": .10}, {"retry_floor_s": .05}, {"still_pairs": 1},
            {"still_speed_mps": 1.0}, {"loading_slow_s": nan},
        ):
            with self.subTest(settings=settings):
                with self.assertRaises(ValueError):
                    Settings(**settings)


if __name__ == "__main__":
    unittest.main(verbosity=2)
