"""Manual warp semantics: private synthetic route, no capture or real game."""
from dataclasses import replace
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from ap_map_overlay.database import MapProjection
from ap_map_overlay.feature_modules import override_modules
from ap_map_overlay.gps_router import GpsNavigator, GpsWaypoint, manual_warp_waypoint
from ap_map_overlay.modules.route_reverse import reverse_waypoints
from ap_map_overlay.modules.route_segments import select_segment
from ap_map_overlay.modules.route_editing import move_waypoint


class ManualWarpTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="warp-gps-")))
        self.path = self.root/"gps.json"
        self.proj = MapProjection(1000, 1000, 500, 500, 0, 0, 0)
        x,y = self.proj.world_to_pixel(100,0)
        p=SimpleNamespace(id="portal",area_id=1,category="teleport",world_x=100.,world_z=0.,
                          native_px=x,native_py=y,name_ko="Warp A",name="Raw")
        self.db=SimpleNamespace(areas={1:SimpleNamespace(projection=self.proj),2:SimpleNamespace(projection=self.proj)},
                                poi_by_id={"portal":p},pois_by_area={},is_done=lambda _:False,
                                gps_follow_mode="strict",minimap_lane_enabled=True)
        self.gps=GpsNavigator(self.db,self.path)
        self.t=100.
        self.enterContext(patch("ap_map_overlay.gps_router.time.perf_counter",lambda:self.t))
        self.anchor=manual_warp_waypoint(self.db,1,"portal",uid="warp",segment_id=1)
        self.points=(self.wp("a",0,0),self.wp("b",30,0),self.anchor,self.wp("c",150,1))
        self.gps._publish(self.points,0)

    def wp(self,uid,x,sid):
        return GpsWaypoint(uid,1,x,0,*self.proj.world_to_pixel(x,0),segment_id=sid)

    def fix(self,x,stamp=None,area=1,**kw):
        return self.gps.update_player_position(area,x,0,observation_mono=stamp,**kw)

    def test_all_modes_barrier(self):
        for mode in ("strict","relaxed","free"):
            for flag in (True,False):
                with self.subTest(mode=mode,segments=flag), override_modules(route_segments=flag,free_follow_compass=True):
                    self.db.gps_follow_mode=mode
                    self.gps.restart_route()
                    self.assertIsNone(self.fix(150))
                    self.assertEqual(self.gps.get_snapshot().active_idx,0)
                    self.gps.set_active_index(1)
                    self.assertIsNotNone(self.fix(30))
                    state=self.gps.get_snapshot()
                    self.assertTrue(state.at_manual_warp)
                    self.assertFalse(state.connected(1))
                    self.assertEqual(state.manual_warp_name,"Warp A")
                    self.assertIsNone(self.fix(130,self.t+.1,arrive_radius_m=1000,done_poi_ids={"portal"}))
                    self.t+=.1
                    self.assertIsNone(self.fix(130,self.t,arrive_radius_m=1000,done_poi_ids={"portal"}))
                    self.assertEqual(self.gps.get_snapshot().active_idx,2)
                    self.t+=.1
                    self.assertIsNotNone(self.fix(100,self.t))
                    self.assertEqual(self.gps.get_snapshot().active_idx,3)
                    self.assertEqual(self.db.gps_follow_mode,mode)

    def test_missing_stale_future_and_replayed(self):
        self.gps.set_active_index(2)
        self.assertIsNone(self.fix(100))
        self.t=100.5
        self.assertIsNone(self.fix(100,100.0))  # before/equal activation
        self.assertIsNone(self.fix(100,100.1))  # newer but stale
        self.assertIsNone(self.fix(100,101.0))  # future
        self.assertIsNone(self.fix(100,100.5,area=2))
        self.assertIsNone(self.fix(115,100.5))
        self.assertIsNone(self.fix(100,100.5))  # duplicate arrival cannot advance
        self.t=100.6
        self.assertIsNotNone(self.fix(100,100.6))

    def _verified_peer(self,x):
        self.db.active_profile_id="default";self.db.profile_revision=1
        peer=SimpleNamespace(id="other",area_id=1,category="teleport",world_x=float(x),world_z=0.)
        self.db.poi_by_id["other"]=peer
        self.db.pois_by_area[1]=[self.db.poi_by_id["portal"],peer]

    def test_verified_warp_20m_fresh_only(self):
        self._verified_peer(200)
        self.gps.set_active_index(2)
        self.t=100.5
        self.assertIsNone(self.fix(119,100.1)) # stale despite distance
        self.assertIsNone(self.fix(119,100.5,area=2))
        self.assertIsNone(self.fix(120.01,100.5)) # outside exactly 20 m
        self.assertIsNone(self.fix(119,100.5)) # reused accepted observation forbidden
        self.t=100.6
        with self.assertLogs("ap_map_overlay.gps_router",level="DEBUG") as logs:
            event=self.fix(120,100.6)
        self.assertEqual(event["event"],"waypoint_reached")
        self.assertEqual(self.gps.get_snapshot().active_idx,3)
        self.assertTrue(any("reason=arrived distance_m=20.0 radius_m=20.0" in msg for msg in logs.output))
        self.assertFalse(any("portal" in msg or "uid" in msg for msg in logs.output))

    def test_warp_close_neighbor_caps_radius(self):
        self._verified_peer(130)
        self.gps.set_active_index(2);self.t=100.1
        self.assertIsNone(self.fix(114,100.1))
        self.t=100.2
        self.assertIsNotNone(self.fix(113.5,100.2))
        self.assertEqual(self.gps.get_snapshot().active_idx,3)

    def test_save_reload_switch_and_disabled_segments(self):
        self.gps.set_active_index(2)
        with override_modules(route_segments=False):
            self.assertFalse(self.gps.get_snapshot().connected(1))
            payload=self.gps.to_api_dict()
            self.assertTrue(payload["at_manual_warp"])
            self.assertEqual(payload["waypoints"][2]["warp_anchor_id"],"portal")
            self.gps.start_new_route("other")
            self.gps.add_waypoint_world(1,10,0)
            rid=self.gps.get_snapshot().saved_routes[0].route_id
            self.gps=GpsNavigator(self.db,self.path)
            self.assertTrue(self.gps.switch_route(rid))
            self.assertTrue(self.gps.get_snapshot().at_manual_warp)
            self.assertEqual(self.gps.get_snapshot().target,self.anchor)
            self.assertIsNone(self.fix(100,self.t))
            self.t+=.1
            self.assertIsNotNone(self.fix(100,self.t))

    def test_fake_static_rejected_atomically(self):
        old=self.path.read_bytes()
        for bad in (replace(self.anchor,warp_anchor_id="fake"),replace(self.anchor,world_x=101),
                    replace(self.anchor,label="forged"),replace(self.anchor,area_id=2)):
            with self.assertRaises(ValueError):
                self.gps._publish((*self.points[:2],bad,self.points[3]),0)
            self.assertEqual(old,self.path.read_bytes())
        with self.assertRaises(ValueError):
            replace(self.anchor,poi_id="portal")
        with self.assertRaises(ValueError):
            manual_warp_waypoint(self.db,2,"portal",uid="bad",segment_id=1)
        payload=json.loads(old)
        payload["waypoints"][2]["warp_anchor_id"]="fake"
        self.path.write_text(json.dumps(payload),encoding="utf8")
        with self.assertRaises(ValueError):
            GpsNavigator(self.db,self.path)

    def test_jump_reverse_and_edit_cannot_skip(self):
        self.assertFalse(self.gps.set_active_index(3))
        self.gps.set_active_index(2)
        self.assertIsNone(self.gps.skip_current_waypoint())
        self.assertIsNone(self.gps.remove_waypoint(2))
        self.assertFalse(self.gps.set_active_index(3))
        with self.assertRaises(ValueError):
            reverse_waypoints(self.points,2)
        with self.assertRaises(ValueError):
            move_waypoint(self.gps,2,*self.proj.world_to_pixel(101,0))
        self.assertEqual(self.gps.get_snapshot().active_idx,2)

    def test_minimap_prompt_no_continuous_geometry(self):
        self.gps.set_active_index(2)
        for mode in ("strict","relaxed","free"):
            self.db.gps_follow_mode=mode
            for flag in (True,False):
                with override_modules(route_segments=flag,free_follow_compass=True):
                    ov=self.gps.compute_minimap_overlay(1,60,0,1920,1080,mm_px_per_native=.1)
                    self.assertTrue(ov["at_manual_warp"])
                    self.assertEqual(ov["warp_name"],"Warp A")
                    self.assertIsNotNone(ov["warp_segment"])
                    self.assertFalse(ov["has_target"])
                    self.assertFalse(ov["lane_dashes"])
                    self.assertIsNone(ov["next_segment"])
                    far=self.gps.compute_minimap_overlay(1,-200,0,1920,1080,mm_px_per_native=1)
                    self.assertIsNone(far["warp_segment"])


if __name__=="__main__":
    unittest.main()
