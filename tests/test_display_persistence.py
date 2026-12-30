"""Owner persistence regressions; pure state and actual mocked HUD, no GPU/capture."""
import unittest
from types import SimpleNamespace as NS
from unittest.mock import Mock
from dataclasses import replace
from ap_map_overlay.minimap_visual_hold import MinimapVisualHold
from ap_map_overlay.star_compass import StarCompassState,CompassTarget
from ap_map_overlay.gpu_overlay_controller import D3D11FrameLockedOverlay
from test_minimap_visual_hold import snap,route
from test_star_compass import LOCK

class PersistentDisplayTests(unittest.TestCase):
    def setUp(self):
        self.h=MinimapVisualHold(trace_enabled=True,persistence=True)
        self.g=dict(cx=150.,cy=120.,r_clip=85.,free_segments=[(1,2,3,4)],in_disc=False)
        self.assertEqual(self.h.sample(snap(),route(),10.01,enabled=True,new_frame=True),"live")
        self.h.remember(self.g)
    def sample(self,t, r=None, new=True, **kw):
        return self.h.sample(snap(t,**kw),r or route(),t+.01,enabled=True,new_frame=new)
    def test_unknown_idle_hold_and_search_persistent_until_fix(self):
        for t in (10.1,11.,12.,12.99):
            self.assertEqual(self.sample(t,mode="idle",player_known=False,minimap_confidence=0),"hold")
            self.assertIs(self.h.geometry,self.g)
            self.assertEqual(self.h.last_fix,10.)
        for t in (13.01,14.,25.):
            self.assertEqual(self.sample(t,mode="idle",player_known=False,minimap_confidence=0),"search")
            self.assertIsNone(self.h.geometry)
        self.assertEqual(self.sample(25.1),"live")
        self.assertIsNone(self.h.geometry) # only new renderer can repopulate
    def test_no_capture_age_and_context_changes(self):
        self.assertEqual(self.sample(10.1,new=False),"live")
        self.assertEqual(self.sample(10.5,new=False),"hold")
        self.assertEqual(self.sample(13.05,new=False),"search")
        self.assertEqual(self.sample(14,new=False,mode="big_map"),"off")
        for kw,rr in [({"window_hwnd":8},route()),({"viewport_screen_rect":(1,0,1920,1080)},route()),
                      ({"capture_method":"wgc"},route()),({"minimap_cx":155.},route()),({},route(route_id="B")),
                      ({},route(active_idx=2)),({},route(gps_version=3)),({},route(active=False)),
                      ({},route(paused=True)),({},route(at_manual_warp=True)),({"window_found":False},route())]:
            self.setUp()
            self.assertEqual(self.sample(10.2,rr,mode="idle",player_known=False,**kw),"off")
            self.assertIsNone(self.h.geometry)
    def test_fresh_portal_prompt_still_available_but_never_held(self):
        wp=route(at_manual_warp=True,active_idx=2)
        self.assertEqual(self.sample(10.1,wp),"live")
        self.h.remember(dict(at_manual_warp=True))
        self.assertIsNone(self.h.geometry)
        self.assertEqual(self.sample(10.2,wp,mode="idle",player_known=False),"off")
    def test_actual_hud_frozen_arrow_dim_once_no_rare_or_search_arrow(self):
        active=StarCompassState(True,CompassTarget(40,21),CompassTarget(50,11),sound_edge=True,rare_heading_pending=True)
        ctrl=NS(_minimap_hold=self.h,_compass_smoother=Mock(),_center_alert=Mock(),_sample_nearby=Mock(),db=NS())
        ctrl._compass_smoother.sample.return_value=active
        ctrl._compass_smoother.update.return_value=StarCompassState()
        render=D3D11FrameLockedOverlay._sample_hud
        self.assertEqual(render(ctrl,LOCK,10.01)[0],active)
        for t in (10.1,11.,12.):
            self.sample(t,mode="idle",player_known=False)
            held=render(ctrl,LOCK,t)[0]
            self.assertEqual(held.gps.angle_deg,40)
            self.assertEqual(held.gps.distance_m,21)
            self.assertAlmostEqual(held.gps.opacity,.65)
            self.assertTrue(held.camera_heading_pending)
            self.assertFalse(held.actor_proxy_heading)
            self.assertIsNone(held.kibo)
            self.assertFalse(held.sound_edge)
            self.assertFalse(held.rare_heading_pending)
        self.assertEqual(self.sample(13.1,mode="idle",player_known=False),"search")
        self.assertTrue(render(ctrl,LOCK,13.1)[0].is_empty)
        ctrl._compass_smoother.update.assert_called_once()
    def test_context_reset_never_draws_stale_gps_but_rare_can_be_independent(self):
        old=StarCompassState(True,CompassTarget(40,21),CompassTarget(50,11),gps_target_key=("old",))
        ctrl=NS(_minimap_hold=self.h,_compass_smoother=Mock(),_center_alert=Mock(),_sample_nearby=Mock(),db=NS())
        ctrl._compass_smoother.sample.side_effect=lambda source,db,now:source.star_compass
        self.assertEqual(self.sample(10.2,route(route_id="B"),mode="idle",player_known=False),"off")
        state=D3D11FrameLockedOverlay._sample_hud(ctrl,replace(LOCK,star_compass=old),10.2)[0]
        self.assertIsNone(state.gps)
        self.assertIsNone(state.gps_target_key)
        self.assertEqual(state.kibo,old.kibo)
    def test_new_route_without_fix_keeps_search_status_not_old_geometry(self):
        self.assertEqual(self.sample(10.2,route(route_id="B"),player_known=False,minimap_confidence=0),"search")
        self.assertIsNone(self.h.geometry)
        self.assertEqual(self.sample(10.3,route(route_id="B"),player_known=False,minimap_confidence=0),"search")
        self.assertEqual(self.sample(10.4,route(route_id="B")),"live")
        self.assertIsNone(self.h.geometry)
    def test_first_overworld_miss_retains_status(self):
        self.h.reset()
        self.assertEqual(self.sample(10.2,player_known=False,minimap_confidence=0),"search")
        self.assertIsNone(self.h.geometry)
        self.assertEqual(self.sample(10.3,mode="idle",player_known=False,minimap_confidence=0),"search")
    def test_held_rim_keeps_arrow_not_stale_meters(self):
        self.g=dict(cx=150.,cy=120.,r_clip=85.,minimap_ghost=[],lane_dashes=[],
                    lane_exit_marker=None,has_target=True,tx_clip=235.,ty_clip=120.,
                    dir_x=1.,dir_y=0.,in_disc=False,active_index=3,dist_m=763.,
                    next_segment=None,minimap_upcoming=[],lane_exit_rim=None)
        self.h.remember(self.g)
        self.assertEqual(self.sample(10.2,player_known=False,minimap_confidence=0),"hold")
        gps=Mock();ctrl=NS(gps=gps,db=NS(minimap_lane_opacity=.8),_minimap_hold=self.h)
        baker=Mock();baker.get_label.return_value=(0.,0.,1.,1.,80,20)
        frame=snap(10.2,player_known=False,mm_1080_px_per_native=1.)
        rows=[]
        D3D11FrameLockedOverlay._append_overworld_minimap_gps_instances(ctrl,baker,frame,1920,1080,1.,rows)
        gps.compute_minimap_overlay.assert_not_called()
        self.assertEqual(len(rows),3)
        self.assertIn("?? ??",baker.get_label.call_args.args[0])
        self.assertNotIn("763m",baker.get_label.call_args.args[0])
    def test_search_badge_overrides_quiet_but_no_distance(self):
        from PyQt6.QtWidgets import QApplication
        from test_tracking_status import FakeBaker, BASE
        app=QApplication.instance() or QApplication([])
        r=NS(active=True,area_id=100000,active_idx=0,waypoints=(NS(wx=6.,wz=2.,label="test"),),remaining_m=0,waiting_for_transfer=lambda *a:False)
        db=NS(overlay_enabled=True,auto_verify_kibo_puzzle=False,auto_verify_chest_wumi=False,auto_verify_astraxiom=False,quiet_hud_enabled=True,toast_display_mode="off")
        ctrl=NS(gps=NS(get_snapshot=lambda:r),db=db,_minimap_hold=self.h)
        baker=FakeBaker()
        self.assertEqual(D3D11FrameLockedOverlay._visible_toasts(ctrl,NS(recent_toasts=({"kind":"auto_done","title":"test"},),mode="overworld")),())
        for t,name in ((10.4,"hold"),(13.1,"search")):
            self.assertEqual(self.sample(t,mode="idle",player_known=False),name)
            D3D11FrameLockedOverlay._append_overworld_indicator(ctrl,baker,BASE,1920,1080,1.,[])
            label=baker.keys[-1][1]
            self.assertIn("\uc704\uce58 \ub2e4\uc2dc \ucc3e\ub294 \uc911",label)
            self.assertNotIn("5m",label)
            self.assertEqual(baker.keys[-1][3],"lost")
if __name__=="__main__":unittest.main()
