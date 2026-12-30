import unittest
from types import SimpleNamespace as NS
from ap_map_overlay.minimap_visual_hold import MinimapVisualHold

def snap(t=10., **kw):
    return NS(**(dict(window_found=True, mode="overworld", big_map_view=None,
               window_hwnd=7, viewport_screen_rect=(0,0,1920,1080),
               capture_method="dxgi", active_area_id=1, player_known=True,
               minimap_confidence=.7, minimap_cx=150., minimap_cy=120.,
               minimap_ui_scale=1., capture_mono=t) | kw))
def route(**kw):
    return NS(**(dict(paused=False, area_id=1, route_id="A", gps_version=2,
                      active_idx=1, active=True, at_manual_warp=False) | kw))

class Hold(unittest.TestCase):
    def setUp(self):
        self.h = MinimapVisualHold()
        self.g = dict(has_target=True,tx_clip=123.)
        self.assertEqual(self.h.sample(snap(),route(),10.01,enabled=True,new_frame=True),"live")
        self.h.remember(self.g)
    def lose(self,t, r=None, **kw):
        return self.h.sample(snap(t,**(dict(player_known=False,minimap_confidence=0.)|kw)),r or route(),t+.01,enabled=True,new_frame=True)
    def test_freeze_and_recover(self):
        for t in (10.1,10.25,10.5,10.75):
            self.assertEqual(self.lose(t),"hold")
            self.assertIs(self.h.geometry,self.g)
        self.assertEqual(self.h.sample(snap(10.76),route(),10.77,enabled=True,new_frame=True),"live")
    def test_expiry_and_coast(self):
        self.assertEqual(self.lose(10.1,player_known=True),"hold")
        self.assertEqual(self.lose(10.81,player_known=True),"off")
        self.assertIsNone(self.h.geometry)
    def test_context_cut(self):
        for kw,rr in [({"mode":"idle"},route()),({"mode":"big_map"},route()),
            ({"window_found":False},route()),({"window_hwnd":8},route()),
            ({"viewport_screen_rect":(1,0,1920,1080)},route()),
            ({"minimap_cx":160.},route()),({"capture_method":"wgc"},route()),
            ({"active_area_id":2},route(area_id=2)),({},route(gps_version=3)),
            ({},route(route_id="B")),({},route(active_idx=2)),
            ({},route(at_manual_warp=True)),({},route(paused=True))]:
            with self.subTest(kw=kw,rr=rr):
                self.setUp()
                self.assertEqual(self.lose(10.1,rr,**kw),"off")
                self.assertIsNone(self.h.geometry)
    def test_timeout_and_transfer(self):
        self.assertEqual(self.lose(10.1),"hold")
        self.assertEqual(self.h.sample(snap(10.1,player_known=False,minimap_confidence=0),route(),10.36,enabled=True,new_frame=False),"hold")
        self.assertEqual(self.h.sample(snap(10.1),route(),10.61,enabled=True,new_frame=False),"off")
        self.setUp()
        self.h.remember(dict(transferring=True))
        self.assertEqual(self.lose(10.1),"off")
    def test_timeout_cannot_refresh_or_resurrect(self):
        self.assertEqual(self.h.sample(snap(),route(),10.3,enabled=True,new_frame=False),"hold")
        self.assertEqual(self.h.sample(snap(),route(),10.51,enabled=True,new_frame=False),"off")
        self.assertEqual(self.h.sample(snap(10.31),route(),10.32,enabled=True,new_frame=False),"off")
    def test_weak_idle_is_visual_only(self):
        self.assertEqual(self.lose(10.1,mode="idle",minimap_weak_present=True),"hold")
        self.assertIs(self.h.geometry,self.g)
        self.assertEqual(self.lose(10.2,mode="idle",minimap_weak_present=False),"off")
    def test_successful_acquisition_not_wait_start(self):
        self.assertEqual(self.h.sample(snap(9.),route(),10.2,enabled=True,new_frame=True,acquired_mono=10.1),"live")
        self.h.remember(self.g)
        self.assertEqual(self.h.sample(snap(9.),route(),10.7,enabled=True,new_frame=False),"off")
        self.assertTrue(self.h.capture_expired)
    def test_explicit_disable_and_capture_reset(self):
        self.h.reset()
        self.assertEqual(self.lose(10.1),"off")
        self.setUp()
        self.assertEqual(self.h.sample(snap(),route(),10.1,enabled=False,new_frame=True),"off")

    def test_held_render_never_recomputes_and_quiet_label_visible(self):
        from unittest.mock import Mock,patch
        from ap_map_overlay import gpu_overlay_controller as renderer
        self.h.remember(dict(cx=150.,cy=120.,r_clip=85.,free_segments=[(1,2,3,4)],in_disc=False))
        self.assertEqual(self.lose(10.1),"hold")
        gps=Mock()
        ctrl=NS(gps=gps,db=NS(),_minimap_hold=self.h)
        baker=Mock()
        baker.get_label.return_value=(0.,0.,1.,1.,120,22)
        frame=snap(10.1,player_known=False,mm_1080_px_per_native=1.)
        rows=[]
        with patch.object(renderer,"should_hide_passive_hud",return_value=True):
            renderer.D3D11FrameLockedOverlay._append_overworld_minimap_gps_instances(ctrl,baker,frame,1920.,1080.,1.,rows)
        gps.compute_minimap_overlay.assert_not_called()
        baker.get_label.assert_called_once_with("\uc704\uce58 \ud655\uc778 \uc911","gps_rim",11,pill_card=True)
        self.assertEqual(len(rows),2)
        self.assertEqual(rows[0][10],0.)
        self.assertEqual(rows[1][:4],[1,2,3,4])
        self.h.reset();rows=[]
        renderer.D3D11FrameLockedOverlay._append_overworld_minimap_gps_instances(ctrl,baker,frame,1920.,1080.,1.,rows)
        self.assertEqual(rows,[])
    def test_trace_reason_opt_in_and_expiry(self):
        self.assertIsNone(self.h.reason)
        self.h=MinimapVisualHold(trace_enabled=True)
        self.h.sample(snap(),route(),10.01,enabled=True,new_frame=True)
        self.assertEqual(self.h.reason,"fix")
        self.h.remember(self.g)
        self.lose(10.1)
        self.assertEqual(self.h.reason,"holding")
        self.lose(10.81)
        self.assertEqual(self.h.reason,"expired")
    def test_held_gps_compass_renderer_is_display_only(self):
        from unittest.mock import Mock
        from ap_map_overlay import gpu_overlay_controller as renderer
        from ap_map_overlay.star_compass import StarCompassState, CompassTarget
        live=StarCompassState(True,CompassTarget(40,21),CompassTarget(50,11),sound_edge=True,radar_locked=True,rare_heading_pending=True)
        ctrl=NS(_minimap_hold=self.h,_compass_smoother=Mock(),_center_alert=Mock(),_sample_nearby=Mock(),db=NS())
        ctrl._compass_smoother.sample.return_value=live
        ctrl._compass_smoother.update.return_value=StarCompassState()
        render=renderer.D3D11FrameLockedOverlay._sample_hud
        self.assertEqual(render(ctrl,snap(),10.01)[0],live)
        self.assertEqual(self.lose(10.1),"hold")
        held=render(ctrl,snap(10.1,player_known=False),10.11)[0]
        self.assertEqual(held.gps,live.gps)
        self.assertIsNone(held.kibo)
        self.assertFalse(held.sound_edge)
        self.assertFalse(held.rare_heading_pending)
        ctrl._compass_smoother.sample.assert_called_once()
        self.assertEqual(self.h.sample(snap(10.1),route(),10.7,enabled=True,new_frame=False),"off")
        self.assertTrue(render(ctrl,snap(10.1),10.7)[0].is_empty)
        ctrl._compass_smoother.update.assert_called_once()
    def test_hard_clear_active_route_map_and_capture_age(self):
        for kw,rr in [({"mode":"big_map"},route()),({"mode":"idle"},route()),({},route(active=False)),({},route(at_manual_warp=True)),({},route(paused=True))]:
            self.setUp()
            self.assertEqual(self.lose(10.1),"hold")
            self.assertEqual(self.lose(10.2,rr,**kw),"off")
            self.assertIsNone(self.h.geometry)
if __name__ == "__main__": unittest.main()
