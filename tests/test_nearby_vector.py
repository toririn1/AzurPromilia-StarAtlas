from types import SimpleNamespace as S
from dataclasses import replace
import unittest
from ap_map_overlay.nearby_vector import update_guide,vector_rows
class Vector(unittest.TestCase):
 def setUp(self):
    self.done=set(); self.poi=S(id='x',area_id=1,native_px=120.,native_py=-30.)
    self.db=S(nearby_vector_enabled=True,nearby_hint_enabled=True,overlay_enabled=True,poi_by_id={'x':self.poi},is_done=self.done.__contains__)
    self.state=S(hint=S(poi_id='x',map_octant=2),opacity=1.)
    self.snap=S(window_found=True,mode='overworld',player_known=True,capture_mono=10.,minimap_confidence=.85,window_hwnd=7,active_area_id=1,viewport_screen_rect=(0,0,1920,1080),frame_id=1,minimap_cx=145.,minimap_cy=123.,mm_1080_px_per_native=1.,minimap_ui_scale=1.,player_npx=0.,player_npy=0.,player_heading_deg=180.)
 def test_clip_and_camera_independent(self):
    v=update_guide(None,self.snap,self.state,self.db,10.1);self.assertEqual(v.length,79);self.assertTrue(v.clipped)
    self.snap.player_heading_deg=0.;self.assertEqual(v,update_guide(None,self.snap,self.state,self.db,10.1))
    rows=vector_rows(v,1920,1.,10.1);self.assertLessEqual(len(rows),13);self.assertEqual(rows[-1][10],2.)
 def test_vector_remains_visible_when_discovery_popup_disabled(self):
    self.db.nearby_hint_enabled=False
    v=update_guide(None,self.snap,self.state,self.db,10.1)
    self.assertIsNotNone(v);self.assertGreater(len(vector_rows(v,1920,1.,10.1)),0)
 def test_unconfirmed_or_stale_never_invents(self):
    self.state.hint.map_octant=None;self.assertIsNone(update_guide(None,self.snap,self.state,self.db,10.1));self.state.hint.map_octant=2
    v=update_guide(None,self.snap,self.state,self.db,10.1);self.snap.player_known=False
    self.assertEqual(update_guide(v,self.snap,self.state,self.db,10.6),v)
    self.assertIsNone(update_guide(v,self.snap,self.state,self.db,11.7))
    self.snap.player_known=True;self.done.add('x');self.assertIsNone(update_guide(v,self.snap,self.state,self.db,10.2))
 def test_area_or_setting_change_removes_vector(self):
    v=update_guide(None,self.snap,self.state,self.db,10.1);self.snap.active_area_id=2;self.assertIsNone(update_guide(v,self.snap,self.state,self.db,10.2));self.snap.active_area_id=1;self.db.nearby_vector_enabled=False;self.assertIsNone(update_guide(v,self.snap,self.state,self.db,10.2))
 def test_unknown_area_during_single_tracking_miss_preserves_line(self):
    v=update_guide(None,self.snap,self.state,self.db,10.1);self.snap.player_known=False;self.snap.active_area_id=0
    self.assertEqual(update_guide(v,self.snap,self.state,self.db,10.4),v)
 def test_later_confirmed_point_allows_vector_without_guessed_heading(self):
    self.state.hint.map_octant=None;self.snap.nearby_candidates=({"id":"x","state":"active_icon_undone","alert_hits":2,"direction_candidate":True,"dist_m":40.},)
    self.assertIsNotNone(update_guide(None,self.snap,self.state,self.db,10.1))
    self.snap.nearby_candidates=(dict(self.snap.nearby_candidates[0],direction_candidate=False),)
    self.assertIsNone(update_guide(None,self.snap,self.state,self.db,10.1))
 def test_preference_saved_without_progress_changes(self):
    import tempfile
    from pathlib import Path
    from ap_map_overlay.database import MapDatabase
    with tempfile.TemporaryDirectory(prefix="vector-mode-") as folder:
        f=Path(folder)/"progress.json";db=MapDatabase(state_file=f);before=f.read_bytes()
        db.set_nearby_vector_enabled(False);self.assertFalse(MapDatabase(state_file=f).nearby_vector_enabled)
        db.set_nearby_vector_enabled(True);self.assertTrue(MapDatabase(state_file=f).nearby_vector_enabled)
        self.assertEqual(before,f.read_bytes())
