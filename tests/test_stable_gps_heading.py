"""Pure heading filter regression; no capture, network or GPU."""
import os
import unittest
from unittest.mock import patch
from ap_map_overlay.star_compass import StableGpsHeading, ViewHeading, stable_gps_enabled

class StableGpsHeadingTests(unittest.TestCase):
    def test_big_jump_requires_three_distinct_and_elapsed(self):
        h = StableGpsHeading()
        h.update_measurement(0, 0)
        for now in (.1, .2, .4, .6):
            h.update_measurement(180, now)
            self.assertFalse(h.sector_visible)
            self.assertEqual(h.last_accepted_measurement, 0)
        h.update_measurement(180, .9)
        self.assertTrue(h.sector_visible)
        self.assertEqual(h.last_accepted_measurement, 180)
    def test_medium_jump_accepts_coherent_persistence(self):
        h = StableGpsHeading()
        h.update_measurement(0, 0)
        for now in (.1, .2):
            h.update_measurement(60, now)
            self.assertFalse(h.sector_visible)
        h.update_measurement(60, .36)
        self.assertTrue(h.sector_visible)
    def test_miss_gap_incoherence_and_raw_unchanged(self):
        h, raw = StableGpsHeading(), ViewHeading()
        for i,(now, deg) in enumerate(((0,0),(.1,160),(.2,161))):
            h.update_measurement(deg, now);raw.update_measurement(deg,now)
        self.assertFalse(h.sector_visible)
        self.assertTrue(raw.sector_visible)
        h.update_measurement(None,.3)
        self.assertEqual(h.pending_count,0)
        h.update_measurement(160,.4)
        h.update_measurement(180,1.)
        self.assertEqual(h.pending_count,1)
        h.update_measurement(130,1.1)
        self.assertEqual(h.pending_count,1)
    def test_default_off_and_ordinary_wrap(self):
        with patch.dict(os.environ,{},clear=True): self.assertFalse(stable_gps_enabled())
        with patch.dict(os.environ,{"AP_STABLE_GPS_HEADING":"1"},clear=True): self.assertTrue(stable_gps_enabled())
        h=StableGpsHeading();h.update_measurement(355,0);h.update_measurement(5,.1)
        self.assertTrue(h.sector_visible)
        self.assertEqual(h.last_accepted_measurement,5)
    def test_no_gps_rare_only_and_changed_target_bearing(self):
        from dataclasses import replace
        from test_star_compass import LOCK
        from ap_map_overlay.star_compass import StarCompass
        from ap_map_overlay.gps_router import GpsWaypoint
        with patch.dict(os.environ,{"AP_STABLE_GPS_HEADING":"1"}):
            tracker=StarCompass()
            snap=replace(LOCK,frame_id=1)
            tracker.configure(snap,True,True,0,0)
            with patch("ap_map_overlay.star_compass.sector_heading",return_value=0.), patch.object(tracker.radar,"observe",return_value=False):
                tracker.observe(snap,object(),1.,radar_enabled=True)
            self.assertIsNone(tracker.snapshot(snap,None,1.).gps_map_bearing)
            with patch.object(tracker.radar,"position",(123,130)), patch.object(tracker.radar,"opacity",return_value=1.), patch.object(tracker.radar,"lock_alive",return_value=True):
                rare=tracker.snapshot(snap,None,1.)
                self.assertIsNotNone(rare.kibo)
                self.assertIsNone(rare.gps_map_bearing)
            one=GpsWaypoint("one",snap.active_area_id,0,84,0,-84,"test")
            two=GpsWaypoint("two",snap.active_area_id,84,0,84,0,"test")
            a=tracker.snapshot(snap,one,1.)
            b=tracker.snapshot(snap,two,1.)
            self.assertNotEqual(a.gps_target_key,b.gps_target_key)
            self.assertNotEqual(a.gps_map_bearing,b.gps_map_bearing)
            self.assertIsNone(tracker.snapshot(snap,one,1.,now=2.).gps_map_bearing)
if __name__=="__main__":unittest.main()
