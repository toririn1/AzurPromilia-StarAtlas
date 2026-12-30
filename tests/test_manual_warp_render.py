"""Manual warp renderer instance QA; no GPU device, app, capture, or network."""
import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import gpu_overlay_controller as render
from ap_map_overlay.star_compass import CompassTarget, StarCompassState

class Baker:
    def __init__(self):
        self.calls=[]
        self.atlas=SimpleNamespace(entries={})
    def get_label(self,text,style,font,pill_card=False):
        self.calls.append((text,style,font,pill_card))
        return 0.,0.,1.,1.,120,22
    def bake_custom_pill(self,key,image):
        self.calls.append(key)
        return 0.,0.,1.,1.,image.width(),image.height()
    def get_minimap_marker(self,*a):
        raise AssertionError("unexpected non-warp marker")
    def get_gps_waypoint_badge(self,*a):
        raise AssertionError("unexpected warp rim arrow")

class WarpRenderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["warp-render-offscreen"])

    def _minimap(self,segment):
        ov=dict(cx=150.,cy=120.,r_clip=85.,at_manual_warp=True,warp_anchor_id="verified",
                warp_name="연암 산지 성맥 노드",warp_segment=segment,transferring=True,
                # Defensive precedence: even a polluted free-segment input must not draw it.
                free_segments=[(1,2,3,4)],lane_dashes=[(2,3,4,5)])
        snap=SimpleNamespace(player_known=True,active_area_id=100000,player_wx=0.,
                             player_wz=0.,minimap_ui_scale=1.,mm_1080_px_per_native=1.,
                             minimap_cx=150.,minimap_cy=120.,player_heading_deg=0.)
        ctrl=SimpleNamespace(gps=SimpleNamespace(compute_minimap_overlay=lambda *a,**k:ov))
        rows=[];baker=Baker()
        render.D3D11FrameLockedOverlay._append_overworld_minimap_gps_instances(
            ctrl,baker,snap,1920.,1080.,1.,rows)
        self.assertTrue(ctrl._manual_warp_render)
        self.assertEqual(baker.calls,[]) # no duplicate label; action card composed in HUD
        return rows

    def test_local_warp_edge_is_bounded_amber_dashes(self):
        rows=self._minimap((90.,120.,210.,120.))
        self.assertGreater(len(rows),2)
        self.assertLessEqual(len(rows),25)
        for row in rows:
            self.assertEqual(row[4:7],[1.,.71,.29])
            self.assertEqual(row[10],1.)
            self.assertGreater(row[2],row[0])
        self.assertTrue(all(a[2]<b[0] for a,b in zip(rows[:-1],rows[1:])))
        self.assertLessEqual(rows[-1][2],210.)

    def test_offdisc_warp_is_named_prompt_only(self):
        for segment in (None,(150.,120.,250.,120.),(float("nan"),120.,150.,120.)):
            with self.subTest(segment=segment):
                self.assertEqual(len(self._minimap(segment)),0)

    def test_smoothed_gps_arrow_suppressed_but_kibo_preserved(self):
        state=StarCompassState(active=True,gps=CompassTarget(0,12),kibo=CompassTarget(30,27))
        ctrl=SimpleNamespace(_manual_warp_render=True,db=SimpleNamespace(),
                             _center_alert=SimpleNamespace(state=None),_nearby_latch=SimpleNamespace(state=None))
        ctrl._append_nearby_hint=lambda *args:render.D3D11FrameLockedOverlay._append_nearby_hint(ctrl,*args)
        with patch.object(render.follow,"compass_layout",return_value=(1.,0)), patch.object(render,"compass_sprites",side_effect=lambda st,*a: (self.assertIsNone(st.gps),self.assertEqual(st.kibo,state.kibo)) and ()):
            self.assertEqual(list(render.D3D11FrameLockedOverlay._compass_rows(ctrl,Baker(),state,1920,1080)),[])
        self.assertIsNotNone(state.gps)

    def test_real_core_snapshot_local_and_offdisc(self):
        # Reuse the core agent's synthetic static anchor fixture, not gameplay.
        import test_manual_warp_gps as core
        case=core.ManualWarpTests()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.gps.set_active_index(2)
        ctrl=SimpleNamespace(gps=case.gps)
        for player,scale,expect_dash in ((60.,.1,True),(-200.,1.,False)):
            snap=SimpleNamespace(player_known=True,active_area_id=1,player_wx=player,
                                 player_wz=0.,minimap_ui_scale=1.,mm_1080_px_per_native=scale,
                                 minimap_cx=150.,minimap_cy=120.,player_heading_deg=0.)
            rows=[];baker=Baker()
            render.D3D11FrameLockedOverlay._append_overworld_minimap_gps_instances(
                ctrl,baker,snap,1920.,1080.,1.,rows)
            self.assertTrue(ctrl._manual_warp_render)
            self.assertEqual(baker.calls,[])
            self.assertEqual(any(row[10]==1. for row in rows),expect_dash)
            self.assertEqual(case.gps.get_snapshot().active_idx,2)

    def test_named_hud_when_location_unavailable(self):
        gs=SimpleNamespace(active=True,at_manual_warp=True,manual_warp_name="연암 산지 성맥 노드",
                           area_id=100000)
        ctrl=SimpleNamespace(gps=SimpleNamespace(get_snapshot=lambda:gs),
                             db=SimpleNamespace(overlay_enabled=True))
        snap=SimpleNamespace(minimap_cx=0.,minimap_cy=0.,minimap_ui_scale=1.)
        for status in ("fix","unavailable"):
            with self.subTest(status=status), patch.object(render,"should_hide_passive_hud",return_value=False), patch.object(render,"classify_tracking",return_value=status), patch.object(render,"route_tracking_note",return_value="위치 확인 대기"):
                b=Baker(); rows=[]
                render.D3D11FrameLockedOverlay._append_overworld_indicator(ctrl,b,snap,1920.,1080.,1.,rows)
                self.assertEqual(len(rows),1)
                self.assertEqual(b.calls[0][0],"manual_warp_action")
                self.assertEqual(b.calls[0][1],"연암 산지 성맥 노드")
                self.assertGreater(rows[0][2],100)
                self.assertGreater(rows[0][3],40)
                self.assertGreaterEqual(rows[0][0],0)
                self.assertTrue(ctrl._manual_warp_render)

if __name__=="__main__":
    unittest.main()
