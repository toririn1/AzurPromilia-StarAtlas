"""Exact local builder/import bridge, synthetic route and isolated state only."""
import copy
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from ap_map_overlay.database import MapProjection
from ap_map_overlay.easy_route_core import local_route
from ap_map_overlay.gps_router import GpsNavigator,native_point_in_bounds
from ap_map_overlay.exact_route_import import prepare_exact_import,confirm_exact_import
from ap_map_overlay.target_height_cue import local_route_cues,compact_previous_hint
from ap_map_overlay.manual_warp_route import build

class LocalHeightSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(TemporaryDirectory(prefix="static-height-")))
        self.path=self.tmp/"gps.json"
        proj=MapProjection(8192,8192,8192,8192,0,0,0)
        self.area=NS(area_id=100000,projection=proj,boundary_z7=[(10,10),(8000,10),(8000,8000),(10,8000)])
        self.by={}
        for pid,x,y,cat in (("a",0,10,"capturable_kibo"),("b",20,44,"capturable_kibo"),("c",1000,8,"capturable_kibo"),("d",1040,28,"capturable_kibo"),("w",980,8,"teleport")):
            u,v=proj.world_to_pixel(x,0)
            self.by[pid]=NS(id=pid,category=cat,area_id=100000,world_x=x,world_z=0,world_y=y,native_px=u,native_py=v,name=pid,name_ko=pid)
        self.db=NS(areas={100000:self.area},poi_by_id=self.by,pois_by_area={},gps_follow_mode="strict")
        self.gps=GpsNavigator(self.db,self.path)
    def normal(self):
        return local_route(["a","b","c"],100000,"height fixture",self.by,self.area,native_point_in_bounds)
    def activate(self,route):
        token=prepare_exact_import(self.gps,route,allow_manual_warps=True)
        snap,_=confirm_exact_import(self.gps,route,confirmation=token)
        return snap
    def test_session_cache_progress_and_restart(self):
        r=self.normal();s=self.activate(r)
        self.assertTrue(all(w.poi_id is None for w in s.waypoints))
        self.assertIsNone(self.gps.height_cue(s)) # Generic import is unknown.
        before=self.path.read_bytes()
        self.assertTrue(self.gps.remember_local_height_cues(r,s))
        self.assertEqual(before,self.path.read_bytes()) # No progress/state edit.
        self.assertFalse(compact_previous_hint(self.gps.height_cue(s)))
        s2=self.gps.skip_current_waypoint()
        self.assertIs(s.waypoints,s2.waypoints)
        self.assertEqual(compact_previous_hint(self.gps.height_cue(s2)),"이전 지점 ▲34m")
        self.assertEqual(compact_previous_hint(self.gps.height_cue(self.gps.skip_current_waypoint())),"이전 지점 ▼36m")
        restored=GpsNavigator(self.db,self.path)
        self.assertIsNone(restored.height_cue(restored.get_snapshot())) # session only
        self.gps.remove_waypoint(0)
        self.assertIsNone(self.gps.height_cue(self.gps.get_snapshot()))
        self.assertFalse(self.gps.remember_local_height_cues(r,s)) # old tuple no longer current
        self.gps.stop_guidance()
        self.assertIsNone(self.gps.height_cue(self.gps.get_snapshot()))
    def test_mismatch_and_manual_warp_boundary(self):
        r=self.normal();s=self.activate(r)
        bad=copy.deepcopy(r);bad["provenance"]["selected_poi_ids"][1]="d"
        self.assertIsNone(local_route_cues(bad,s,self.by))
        bad=copy.deepcopy(r);bad["strokes"][0]["points"][1][0]+=1
        self.assertIsNone(local_route_cues(bad,s,self.by))
        bad=copy.deepcopy(r);bad["source"]="community"
        self.assertIsNone(local_route_cues(bad,s,self.by))
        planned=build(["a","b","c","d"],100000,"a","warp",self.by,self.area,native_point_in_bounds,
                      confirmed_warp_ids=["w"],manual_warp_from_current=True,penalty=100)
        self.assertEqual(planned["anchor_count"],1)
        route=planned["route"];s=self.activate(route)
        cues=local_route_cues(route,s,self.by)
        self.assertIsNotNone(cues)
        self.assertTrue(self.gps.remember_local_height_cues(route,s))
        warp=next(j for j,p in enumerate(s.waypoints) if p.warp_anchor_id)
        self.assertIsNone(cues[warp])
        self.assertFalse(compact_previous_hint(cues[warp+1]))
        self.assertEqual(compact_previous_hint(cues[warp+2]),"이전 지점 ▲20m")

    def test_actual_builder_start_entrypoint(self):
        from ap_map_overlay.easy_route_dialog import EasyRouteDialog
        from unittest.mock import Mock
        self.db.profile_revision=7
        r=self.normal()
        host=NS(_rec={"ids":["a","b","c"]},gps=self.gps,_current_route=lambda:r,
                _check_profile=lambda:None,_opening_profile_revision=7,
                status=Mock(),on_imported=Mock(),accept=Mock())
        EasyRouteDialog.start_route(host)
        host.accept.assert_called_once();host.on_imported.assert_called_once()
        host.status.setText.assert_not_called()
        self.assertEqual(compact_previous_hint(self.gps.height_cue(self.gps.skip_current_waypoint())),"이전 지점 ▲34m")

    def test_actual_hud_text_and_unknown_hidden(self):
        from PyQt6.QtWidgets import QApplication
        from unittest.mock import patch
        from ap_map_overlay import gpu_overlay_controller as render
        from test_manual_warp_render import Baker
        self.app=QApplication.instance() or QApplication([])
        r=self.normal();s=self.activate(r)
        self.assertTrue(self.gps.remember_local_height_cues(r,s))
        self.gps.skip_current_waypoint()
        ctrl=NS(gps=self.gps,db=NS(overlay_enabled=True))
        snap=NS(player_wx=10.,player_wz=0.,minimap_cx=150.,minimap_cy=120.,minimap_ui_scale=1.)
        with patch.object(render,"classify_tracking",return_value="fix"),patch.object(render,"should_hide_passive_hud",return_value=False):
            b=Baker();rows=[]
            render.D3D11FrameLockedOverlay._append_overworld_indicator(ctrl,b,snap,1920.,1080.,1.,rows)
            self.assertIn("이전 지점 ▲34m",b.calls[0][1]);self.assertEqual(len(rows),1)
            ctrl.gps=GpsNavigator(self.db,self.path)
            b=Baker();rows=[]
            render.D3D11FrameLockedOverlay._append_overworld_indicator(ctrl,b,snap,1920.,1080.,1.,rows)
            self.assertNotIn("이전 지점",b.calls[0][1]);self.assertEqual(len(rows),1)

    def test_repeat_and_height_cache_then_replace_exact_route(self):
        r=self.normal();s=self.activate(r)
        self.assertTrue(self.gps.remember_local_height_cues(r,s))
        rep=self.gps.set_repeat_guidance(True)
        self.assertTrue(rep.repeat_enabled)
        self.assertIs(s.waypoints,rep.waypoints)
        nxt=self.gps.skip_current_waypoint()
        self.assertTrue(nxt.repeat_enabled)
        self.assertEqual(compact_previous_hint(self.gps.height_cue(nxt)),"이전 지점 ▲34m")
        # Session-only repeat metadata must not block the normal exact importer
        # or accidentally preserve a hint from the superseded route.
        replaced=self.activate(r)
        self.assertFalse(replaced.repeat_enabled)
        self.assertNotEqual(nxt.route_id,replaced.route_id)
        self.assertIsNone(self.gps.height_cue(replaced))
        self.assertEqual(replaced.saved_routes[-1].active_idx,nxt.active_idx)
