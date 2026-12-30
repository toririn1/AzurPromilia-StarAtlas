"""Synthetic opt-in compass continuity checks; no game, capture or real renderer."""
import os
import unittest
from unittest.mock import patch
from ap_map_overlay.star_compass import StableGpsHeading, StarCompassState, CompassTarget
from ap_map_overlay.star_compass_render import _StarCompassSmoother

class CompassContinuityTests(unittest.TestCase):
    def test_mid_guard_missing_jump_and_persistence(self):
        with patch.dict(os.environ,{"AP_STABLE_GPS_MID_GUARD":"1"}):
            h=StableGpsHeading()
        h.update_measurement(0,0)
        h.update_measurement(30,.1)
        self.assertFalse(h.sector_visible)
        h.update_measurement(0,.2)
        self.assertTrue(h.sector_visible)
        h.update_measurement(30,.3)
        h.update_measurement(32,.4)
        self.assertFalse(h.sector_visible)
        h.update_measurement(33,.46)
        self.assertTrue(h.sector_visible)
        self.assertEqual(h.last_accepted_measurement,33)
    def test_mid_guard_gap_and_default_off(self):
        with patch.dict(os.environ,{"AP_STABLE_GPS_MID_GUARD":"1"}):
            h=StableGpsHeading()
        h.update_measurement(0,0)
        h.update_measurement(30,.1)
        h.update_measurement(30,.4)
        self.assertFalse(h.sector_visible)
        self.assertEqual(h.pending_count,1)
        with patch.dict(os.environ,{"AP_STABLE_GPS_MID_GUARD":"0"}):
            raw=StableGpsHeading()
        raw.update_measurement(0,0)
        raw.update_measurement(30,.1)
        self.assertTrue(raw.sector_visible)
    def test_reacquire_slew_same_target_wrap_and_reset(self):
        key=("r","w")
        def state(angle,key=key):
            return StarCompassState(True,CompassTarget(angle,80),gps_target_key=key)
        with patch.dict(os.environ,{"AP_GPS_REACQUIRE_SLEW":"1"}):
            s=_StarCompassSmoother()
        s.update(state(170),0)
        s.update(StarCompassState(camera_heading_pending=True,gps_target_key=key),.1)
        self.assertEqual(s.state.gps.angle_deg,170)
        s.update(state(-100),.5)
        self.assertTrue(s.recovering)
        out=s.update(state(-100),.6)
        self.assertAlmostEqual(out.gps.angle_deg,-172,places=4)
        self.assertTrue(s.recovering)
        different=s.update(state(40,("r","next")), .7)
        self.assertFalse(s.recovering)
        self.assertEqual(different.gps.angle_deg,40)
    def test_ordinary_and_default_reacquire_do_not_slew(self):
        key=("r","w")
        first=StarCompassState(True,CompassTarget(0,80),gps_target_key=key)
        new=StarCompassState(True,CompassTarget(90,80),gps_target_key=key)
        for on in ("0","1"):
            with patch.dict(os.environ,{"AP_GPS_REACQUIRE_SLEW":on}):
                s=_StarCompassSmoother()
            s.update(first,0)
            if on=="0":s.update(StarCompassState(camera_heading_pending=True,gps_target_key=key),.1)
            s.update(new,.2)
            self.assertFalse(s.recovering)
            self.assertGreater(s.update(new,.3).gps.angle_deg,18)
    def test_player_proxy_slew_bounded_grace_and_recovery(self):
        key=("r","w")
        def state(angle,proxy=False,key=key):
            return StarCompassState(True,CompassTarget(angle,80),gps_target_key=key,actor_proxy_heading=proxy)
        with patch.dict(os.environ,{"AP_GPS_PROXY_SLEW":"1","AP_GPS_REACQUIRE_SLEW":"0"}):
            s=_StarCompassSmoother()
        s.update(state(0),0)
        v=s.update(state(90,True),.12)
        self.assertEqual(v.gps.angle_deg,0)
        self.assertAlmostEqual(v.gps.opacity,.82)
        self.assertTrue(s.moving)
        self.assertEqual(s.update(state(90,True),.19).gps.angle_deg,0)
        v=s.update(state(90,True),.21)
        self.assertGreater(v.gps.angle_deg,0)
        self.assertLessEqual(v.gps.angle_deg,4.80001)
        for i in range(22,90):
            v=s.update(state(90,True),i/100)
        self.assertLess(abs(v.gps.angle_deg-90),1)
        v=s.update(state(-90),.90)
        self.assertTrue(s.proxy_release_slew)
        prior=v.gps.angle_deg
        v=s.update(state(-90),.91)
        self.assertLessEqual(abs((v.gps.angle_deg-prior+180)%360-180),2.40001)
        self.assertEqual(v.gps.opacity,1)
        v=s.update(state(35,True,("r","next")),.92)
        self.assertEqual(v.gps.angle_deg,35)
        self.assertFalse(s.proxy_release_slew)
    def test_proxy_slew_normal_camera_identical_and_no_start_freeze(self):
        key=("r","w")
        def state(angle,proxy=False):
            return StarCompassState(True,CompassTarget(angle,80),gps_target_key=key,actor_proxy_heading=proxy)
        trackers=[]
        for on in ("0","1"):
            with patch.dict(os.environ,{"AP_GPS_PROXY_SLEW":on,"AP_GPS_REACQUIRE_SLEW":"0"}):
                trackers.append(_StarCompassSmoother())
        for i in range(35):
            outputs=[s.update(state(0 if i<5 else 90),i*.01) for s in trackers]
            self.assertEqual(*outputs)
        s=trackers[1]
        s.update(StarCompassState(),1)
        self.assertEqual(s.update(state(-90,True),1.1).gps.angle_deg,-90)
        self.assertEqual(s.proxy_grace_until,0)
    def test_proxy_slew_rapid_source_switch_does_not_extend_grace(self):
        with patch.dict(os.environ,{"AP_GPS_PROXY_SLEW":"1"}):
            s=_StarCompassSmoother()
        def state(a,p=False):
            return StarCompassState(True,CompassTarget(a,80),gps_target_key=("r","w"),actor_proxy_heading=p)
        s.update(state(0),0)
        s.update(state(90,True),.12)
        self.assertAlmostEqual(s.proxy_grace_until,.20)
        s.update(state(0),.15)
        s.update(state(90,True),.17)
        self.assertEqual(s.proxy_grace_until,0)
        for i in range(18,80):
            v=s.update(state(90,True),i/100)
        self.assertLess(abs(v.gps.angle_deg-90),1)
    def test_proxy_slew_does_not_slow_small_proxy_turn(self):
        with patch.dict(os.environ,{"AP_GPS_PROXY_SLEW":"1"}):
            s=_StarCompassSmoother()
        def state(a):
            return StarCompassState(True,CompassTarget(a,80),gps_target_key=("r","w"),actor_proxy_heading=True)
        s.update(state(0),0)
        s.update(state(20),.01)
        self.assertGreater(s.update(state(20),.02).gps.angle_deg,0)
        self.assertEqual(s.proxy_grace_until,0)
if __name__=="__main__":unittest.main()
