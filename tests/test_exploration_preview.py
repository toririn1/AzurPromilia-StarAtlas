from types import SimpleNamespace as S
import numpy as np,unittest
from ap_map_overlay.exploration_preview import ExplorationPreview,preview_rows,MAX_MARKERS
class Preview(unittest.TestCase):
 def setUp(self):
    self.calls=0;self.done={"done"}
    self.rows=[dict(id="puzzle",group_id="kibo_puzzle",npx=20.,npy=0.,status="undone"),
               dict(id="challenge",group_id="challenge",npx=0.,npy=30.,status="undone"),
               dict(id="done",group_id="challenge",npx=12.,npy=0.,status="done"),
               dict(id="outside",group_id="challenge",npx=200.,npy=0.,status="undone"),
               dict(id="irrelevant",group_id="collect",npx=10.,npy=10.,status="undone")]
    self.db=S(overlay_enabled=True,exploration_preview_enabled=True,profile_revision=1,state_version=1,query_visible_pois_indexed=self.query,is_done=self.done.__contains__)
    self.snap=S(mode="overworld",window_found=True,player_known=True,active_area_id=1,window_hwnd=4,viewport_screen_rect=(0,0,1920,1080),minimap_confidence=.85,player_npx=0.,player_npy=0.,minimap_cx=100.,minimap_cy=100.,mm_1080_px_per_native=1.,minimap_ui_scale=1.,capture_mono=10.,frame_id=1,nearby_candidates=())
 def query(self,area):
    self.calls+=1
    return self.db.state_version,self.rows,np.array([r["npx"] for r in self.rows]),np.array([r["npy"] for r in self.rows])
 def test_no_game_icon_required_and_filtered(self):
    f=ExplorationPreview().sample(self.snap,self.db,10.1)
    self.assertEqual([p.pid for p in f.markers],["puzzle","challenge"])
    self.assertGreater(len(preview_rows(f,1920)),len(preview_rows(f,1920,line=False)))
    self.assertTrue(all(row[4:7]==[.79,.66,1.] for row in preview_rows(f,1920)))
 def test_bounded_cached_query(self):
    p=ExplorationPreview()
    for i in range(30):
       self.snap.frame_id+=1;self.snap.capture_mono=10+i*.006
       self.snap.player_npx=i*.1;p.sample(self.snap,self.db,10.01+i*.006)
    self.assertEqual(self.calls,1)
    self.db.state_version+=1;p.sample(self.snap,self.db,10.2)
    self.assertEqual(self.calls,2)
    self.done.add("puzzle");self.snap.frame_id+=1
    f=p.sample(self.snap,self.db,10.21);self.assertNotIn("puzzle",[x.pid for x in f.markers])
 def test_transient_fix_loss_holds_then_hides(self):
    p=ExplorationPreview();f=p.sample(self.snap,self.db,10.1);self.snap.player_known=False
    self.assertEqual(p.sample(self.snap,self.db,10.3).markers,f.markers)
    self.assertIsNone(p.sample(self.snap,self.db,10.9))
 def test_disable_and_no_route_conflict(self):
    p=ExplorationPreview();g=S(get_snapshot=lambda:S(active=True,paused=False))
    f=p.sample(self.snap,self.db,10.1,gps=g);self.assertTrue(p.route_active)
    self.assertLessEqual(len(f.markers),MAX_MARKERS)
    self.db.exploration_preview_enabled=False;self.assertIsNone(p.sample(self.snap,self.db,10.2))
