"""Independent read-only collectible bearing and settings tests."""
import unittest,math
from types import SimpleNamespace as S
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock
import numpy as np
from ap_map_overlay.collectible_compass import *
from ap_map_overlay.vision_engine import VisionSnapshot
from ap_map_overlay.star_compass import StarCompassState,CompassTarget

def poi(pid,cat,x,z):
    return S(id=pid,area_id=1,category=cat,group_id=("egg" if cat=="egg" else cat),tier="normal",icon_rel="test.png",world_x=x,world_z=z,native_px=x,native_py=z)
def row(p,d,unique=True):
    return {"id":p.id,"state":"active_icon_undone","alert_hits":2,"direction_candidate":unique,"dist_m":d}

class RingTests(unittest.TestCase):
    def setUp(self):
        self.chest=poi("chest","chest",0,-15);self.melody=poi("melody","astraxiom",20,0);self.egg=poi("egg","egg",0,-18)
        self.done=set()
        self.db=S(collectible_compass_options=CollectibleOptions(),star_compass_enabled=True,overlay_enabled=True,auto_verify_chest_wumi=True,auto_verify_astraxiom=True,verified_undone={"chest","melody"},poi_by_id={p.id:p for p in (self.chest,self.melody,self.egg)},is_done=lambda pid:pid in self.done,profile_revision=0,state_version=0,query_visible_pois_indexed=Mock(return_value=(0,[{"id":"egg","group_id":"egg","status":"undone"}],np.array([0.]),np.array([-18.]))))
        self.snap=VisionSnapshot(mode="overworld",window_found=True,window_hwnd=1,viewport_screen_rect=(0,0,1920,1080),active_area_id=1,player_known=True,player_npx=0.,player_npy=0.,player_wx=0.,player_wz=0.,minimap_confidence=.8,capture_mono=10.,frame_id=1,nearby_candidates=(row(self.chest,15),row(self.melody,20)),camera_heading_deg=0.,minimap_ui_scale=1.,mm_1080_px_per_native=1.)
        self.ring=CollectibleCompass()
    def test_confirmed_nearest_and_camera_rotation(self):
        m=self.ring.sample(self.snap,self.db,10.)
        self.assertEqual((m.pid,m.angle_deg,m.label),("chest",0.,"약 15m"))
        self.assertFalse(m.map_only)
        m=self.ring.sample(replace(self.snap,camera_heading_deg=90.,frame_id=2),self.db,10.)
        self.assertEqual(m.angle_deg,-90.)
        self.db.query_visible_pois_indexed.assert_not_called()
    def test_preferred_and_filter(self):
        m=self.ring.sample(self.snap,self.db,10.,preferred="melody")
        self.assertEqual(m.pid,"melody")
        self.db.collectible_compass_options=CollectibleOptions(True,frozenset({"chest"}))
        m=self.ring.sample(self.snap,self.db,10.,preferred="melody")
        self.assertEqual(m.pid,"chest")
    def test_ambiguous_stale_and_completion_no_marker(self):
        s=replace(self.snap,nearby_candidates=(row(self.chest,15,False),))
        self.assertIsNone(self.ring.sample(s,self.db,10.))
        self.assertIsNone(self.ring.sample(replace(self.snap,camera_heading_deg=None),self.db,10.))
        self.assertIsNone(self.ring.sample(self.snap,self.db,10.6))
        self.assertIsNone(self.ring.sample(replace(self.snap,mode="big_map"),self.db,10.))
        self.assertIsNone(self.ring.sample(self.snap,self.db,10.,blocked=True))
        self.assertEqual(self.ring.sample(self.snap,self.db,10.).pid,"chest")
        self.done.add("chest")
        self.assertIsNone(self.ring.sample(self.snap,self.db,10.))
    def test_short_misses_hold_current_bearing_without_rescan(self):
        self.assertEqual(self.ring.sample(self.snap,self.db,10.).pid,"chest")
        self.db.state_version+=1
        missed=replace(self.snap,nearby_candidates=(),camera_heading_deg=90.,frame_id=2,capture_mono=10.1)
        marker=self.ring.sample(missed,self.db,10.1)
        self.assertEqual((marker.pid,marker.angle_deg),("chest",-90.))
        self.assertIsNotNone(self.ring.sample(replace(missed,player_known=False,frame_id=3,capture_mono=10.2),self.db,10.2))
        self.assertIsNone(self.ring.sample(replace(missed,frame_id=4,capture_mono=11.3),self.db,11.3))
        self.db.query_visible_pois_indexed.assert_not_called()
    def test_held_marker_clears_on_done_or_leaving_range(self):
        self.ring.sample(self.snap,self.db,10.)
        self.done.add("chest")
        missed=replace(self.snap,nearby_candidates=(),frame_id=2,capture_mono=10.1)
        self.assertIsNone(self.ring.sample(missed,self.db,10.1))
        self.done.clear()
        self.ring.sample(replace(self.snap,frame_id=3,capture_mono=10.2),self.db,10.2)
        self.assertIsNone(self.ring.sample(replace(missed,frame_id=4,capture_mono=10.3,player_wz=60.,player_npy=60.),self.db,10.3))
    def test_confirmed_vector_keeps_ring_on_same_point(self):
        self.db.collectible_compass_options=CollectibleOptions(True,frozenset({"chest","egg"}))
        missed=replace(self.snap,nearby_candidates=())
        marker=self.ring.sample(missed,self.db,10.,preferred="chest",preferred_confirmed=True)
        self.assertEqual(marker.pid,"chest")
        self.db.query_visible_pois_indexed.assert_not_called()
        self.ring.reset()
        marker=self.ring.sample(missed,self.db,10.,preferred="chest")
        self.assertEqual(marker.pid,"egg")
    def test_egg_map_only_opt_in_bounded_query(self):
        self.db.collectible_compass_options=CollectibleOptions(True,frozenset({"egg"}))
        m=self.ring.sample(self.snap,self.db,10.)
        self.assertEqual(m.pid,"egg");self.assertTrue(m.map_only);self.assertTrue(m.label.startswith("지도"))
        for i in range(2,25):self.ring.sample(replace(self.snap,frame_id=i,capture_mono=10.1),self.db,10.1)
        self.db.query_visible_pois_indexed.assert_called_once()
        self.db.collectible_compass_options=CollectibleOptions(False,frozenset({"egg"}))
        self.assertIsNone(self.ring.sample(self.snap,self.db,10.1))
    def test_layout_avoids_existing_gps_and_radar(self):
        marker=self.ring.sample(self.snap,self.db,10.)
        normal=marker_layout(marker,StarCompassState(),1920,1080)
        near=marker_layout(marker,StarCompassState(True,CompassTarget(0,100),CompassTarget(5,20)),1920,1080)
        self.assertEqual(normal[0],960);self.assertLess(near[1],normal[1]);self.assertLess(near[3],near[1])
    def test_options_atomic_persistence(self):
        with TemporaryDirectory(prefix="ring-test-") as d:
            p=Path(d)/"ring.json"
            self.assertEqual(load_options(p),CollectibleOptions())
            opt=CollectibleOptions(False,frozenset({"wumi","egg"}));save_options(p,opt)
            self.assertEqual(load_options(p),opt)
            self.assertEqual(list(Path(d).iterdir()),[p])

if __name__=="__main__":unittest.main()

