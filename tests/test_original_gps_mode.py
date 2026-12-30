"""Pure original GPS proxy parity and mode isolation."""
import math
import os
import unittest
from dataclasses import replace
from unittest.mock import patch
from ap_map_overlay.star_compass import OriginalGpsHeading, StarCompass, ViewHeading
from ap_map_overlay.gps_router import GpsWaypoint
from test_star_compass import LOCK

class OriginalGpsModeTests(unittest.TestCase):
    def test_upstream_exact_timing_tau_and_wrap(self):
        h=OriginalGpsHeading()
        self.assertEqual(h.update(0,180,0),0)
        self.assertEqual(h.update(None,180,.11),0)
        self.assertFalse(h.actor_proxy)
        value=h.update(None,90,.13)
        self.assertAlmostEqual(value,90*(-math.expm1(-.01/.08)))
        self.assertTrue(h.actor_proxy)
        value2=h.update(350,180,.18)
        delta=(350-value+180)%360-180
        self.assertAlmostEqual(value2,(value+delta*(-math.expm1(-.05/.045)))%360)
        self.assertFalse(h.actor_proxy)
    def test_original_overrides_stable_and_leaves_raw_unmodified(self):
        with patch.dict(os.environ,{"AP_ORIGINAL_GPS_HEADING":"1","AP_STABLE_GPS_HEADING":"1"}):
            tracker=StarCompass()
        self.assertIsNone(tracker.stable_gps)
        self.assertIsNotNone(tracker.original_gps)
        raw=ViewHeading()
        snap=replace(LOCK,frame_id=1,player_heading_deg=90)
        tracker.configure(snap,True,False,0,0)
        wp=GpsWaypoint("test",snap.active_area_id,0,84,0,-84,"test")
        tracker.observe(snap,None,1.,radar_enabled=False)
        raw.update(None,90,1.)
        self.assertEqual(tracker.heading.angle,raw.angle)
        state=tracker.snapshot(snap,wp,1.)
        self.assertTrue(state.actor_proxy_heading)
        self.assertIsNotNone(state.gps)
        self.assertFalse(state.camera_heading_pending)
        self.assertFalse(tracker.snapshot(snap,None,1.).actor_proxy_heading)
        self.assertIsNone(tracker.snapshot(snap,None,1.).gps_map_bearing)
    def test_stable_default_and_rare_requires_raw_camera(self):
        with patch.dict(os.environ,{"AP_ORIGINAL_GPS_HEADING":"0","AP_STABLE_GPS_HEADING":"1"}):
            stable=StarCompass()
        self.assertIsNone(stable.original_gps)
        self.assertIsNotNone(stable.stable_gps)
        with patch.dict(os.environ,{"AP_ORIGINAL_GPS_HEADING":"1","AP_STABLE_GPS_HEADING":"0"}):
            tracker=StarCompass()
        snap=replace(LOCK,frame_id=1,player_heading_deg=90)
        tracker.configure(snap,True,True,0,0)
        with patch.object(tracker.radar,"observe",return_value=False):
            tracker.observe(snap,None,1.,radar_enabled=True)
        wp=GpsWaypoint("test",snap.active_area_id,0,84,0,-84,"test")
        with patch.object(tracker.radar,"position",(123,130)),patch.object(tracker.radar,"opacity",return_value=1.),patch.object(tracker.radar,"lock_alive",return_value=True):
            no_gps=tracker.snapshot(snap,None,1.)
            self.assertIsNone(no_gps.kibo)
            self.assertTrue(no_gps.rare_heading_pending)
            with_gps=tracker.snapshot(snap,wp,1.)
            self.assertIsNotNone(with_gps.gps)
            self.assertIsNone(with_gps.kibo)
            self.assertTrue(with_gps.rare_heading_pending)
if __name__=="__main__":unittest.main()
