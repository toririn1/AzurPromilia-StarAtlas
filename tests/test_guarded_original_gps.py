"""Synthetic GPS-only reverse-burst and actor-proxy regressions. No capture or GPU."""
import os
import unittest
from unittest.mock import patch
from dataclasses import replace
from ap_map_overlay.star_compass import GuardedOriginalGpsHeading, OriginalGpsHeading, StarCompass, relative_bearing
from test_star_compass import LOCK

class GuardedOriginalTests(unittest.TestCase):
    def test_short_false_reverse_raw_does_not_move_straight_actor(self):
        old, guarded = OriginalGpsHeading(), GuardedOriginalGpsHeading()
        baseline=[]; safe=[]
        for i in range(45):
            t=i/45
            raw=180. if 10<=i<=17 else 0.
            baseline.append(abs(relative_bearing(old.update(raw,0.,t),0.)))
            safe.append(abs(relative_bearing(guarded.update(raw,0.,t),0.)))
        self.assertGreater(max(baseline),150.)
        self.assertLess(max(safe),1.)
        self.assertAlmostEqual(guarded.angle,0.)
    def test_real_camera_only_reverse_is_delayed_not_blocked(self):
        h=GuardedOriginalGpsHeading()
        h.update(0.,0.,0.)
        for i in range(1,40):
            t=i/45
            h.update(180.,0.,t)
            if t<.35: self.assertLess(abs(relative_bearing(h.angle,0.)),1.)
        self.assertLess(abs(relative_bearing(h.angle,180.)),10.)
    def test_actor_only_flight_proxy_switch_and_keep(self):
        h=GuardedOriginalGpsHeading()
        h.update(0.,0.,0.)
        for i in range(1,32):
            h.update(None,90.,i/45)
            if i/45<.12: self.assertFalse(h.actor_proxy)
        self.assertTrue(h.actor_proxy)
        self.assertLess(abs(relative_bearing(h.angle,90.)),10.)
        h.update(None,100.,.75)
        self.assertTrue(h.actor_proxy)
        self.assertGreater(h.angle,90.)
    def test_mode_flags_and_context_reset(self):
        with patch.dict(os.environ,{"AP_ORIGINAL_GPS_HEADING":"1","AP_ORIGINAL_GPS_GUARD":"1","AP_STABLE_GPS_HEADING":"0"}):
            tracker=StarCompass()
        snap=replace(LOCK,frame_id=1,player_heading_deg=0)
        tracker.configure(snap,True,False,0,0)
        self.assertIsInstance(tracker.original_gps,GuardedOriginalGpsHeading)
        with patch("ap_map_overlay.star_compass.sector_heading",return_value=0.):
            tracker.observe(snap,object(),1.,radar_enabled=False,target_key=("route","one"))
        with patch("ap_map_overlay.star_compass.sector_heading",return_value=180.):
            tracker.observe(replace(snap,frame_id=2),object(),1.1,radar_enabled=False,target_key=("route","one"))
        self.assertIsNotNone(tracker.original_gps.pending)
        tracker.observe(replace(snap,frame_id=3),None,1.11,radar_enabled=False,target_key=("route","two"))
        self.assertIsNone(tracker.original_gps.pending)
        tracker.observe(replace(snap,frame_id=4,player_wx=100),None,1.2,radar_enabled=False)
        self.assertIsInstance(tracker.original_gps,GuardedOriginalGpsHeading)
        self.assertIsNone(tracker.original_gps.pending)
        with patch.dict(os.environ,{"AP_ORIGINAL_GPS_HEADING":"1","AP_ORIGINAL_GPS_GUARD":"0"}):
            plain=StarCompass()
        self.assertIs(type(plain.original_gps),OriginalGpsHeading)
        with patch.dict(os.environ,{"AP_ORIGINAL_GPS_HEADING":"0","AP_ORIGINAL_GPS_GUARD":"1"}):
            none=StarCompass()
        self.assertIsNone(none.original_gps)
if __name__=="__main__":unittest.main()
