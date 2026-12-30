"""Synthetic route-only pause, no game or capture."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from ap_map_overlay.database import MapProjection
from ap_map_overlay.feature_modules import override_modules
from ap_map_overlay.gps_router import GpsNavigator, GpsWaypoint, manual_warp_waypoint


class RoutePauseTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="route-pause-")))
        self.path=self.root/"gps.json"
        self.proj=MapProjection(1000,1000,500,500,0,0,0)
        self.db=SimpleNamespace(areas={1:SimpleNamespace(projection=self.proj)},
                               pois_by_area={},poi_by_id={},is_done=lambda _:False,
                               gps_follow_mode="strict",minimap_lane_enabled=True)
        self.gps=GpsNavigator(self.db,self.path)
        self.clock=100.
        self.enterContext(patch("ap_map_overlay.gps_router.time.perf_counter",lambda:self.clock))
        self.gps.add_waypoint_world(1,0,0)
        self.gps.add_waypoint_world(1,100,0)

    def fix(self,x,z=0.,stamp=None,area=1):
        return self.gps.update_player_position(area,x,z,observation_mono=stamp)

    def test_pause_all_modes_no_write_no_advancement(self):
        for mode in ("strict","relaxed","free"):
            self.db.gps_follow_mode=mode
            with override_modules(free_follow_compass=True):
                self.gps.restart_route()
                p=self.gps.set_paused(True)
                route=p.route_id
                frozen=self.path.read_bytes()
                self.assertTrue(p.active)
                self.assertFalse(p.guidance_active)
                self.assertTrue(self.gps.to_api_dict()["paused"])
                self.assertIsNone(self.fix(0,stamp=self.clock))
                self.assertIsNone(self.fix(100,stamp=self.clock))
                self.assertIsNone(self.gps.skip_current_waypoint())
                self.assertIsNone(self.gps.compute_minimap_overlay(1,0,0,1920,1080))
                self.assertIs(self.gps.set_paused(True),p)
                self.assertEqual(self.path.read_bytes(),frozen)
                self.assertEqual(self.gps.get_snapshot().route_id,route)
                self.gps.set_paused(False)
                self.clock+=.1
                self.assertIsNotNone(self.fix(0,stamp=self.clock))

    def test_resume_requires_explicit_fresh_new_fix(self):
        self.gps.set_paused(True)
        self.clock=110.
        self.gps.set_paused(False)
        self.assertIsNone(self.fix(0))
        self.assertIsNone(self.fix(0,stamp=109.99))
        self.assertIsNone(self.fix(0,stamp=110.))
        self.assertIsNone(self.fix(0,stamp=110.1))
        self.clock=110.5
        self.assertIsNone(self.fix(0,stamp=110.1))
        self.assertIsNone(self.fix(0,stamp=110.5,area=2))
        self.assertIsNotNone(self.fix(0,stamp=110.5))
        self.assertIsNone(self.fix(100,stamp=110.5))
        self.clock=110.6
        self.assertIsNotNone(self.fix(100,stamp=110.6))
        self.assertTrue(self.gps.get_snapshot().completed)

    def test_approach_cleared_after_pause_and_slow_gap(self):
        self.assertIsNone(self.fix(0,16))
        self.gps.set_paused(True)
        self.gps.set_paused(False)
        self.clock+=.1
        self.assertIsNone(self.fix(25,16,stamp=self.clock))
        self.assertEqual(self.gps.get_snapshot().active_idx,0)
        self.clock+=.1
        self.assertIsNone(self.fix(0,16,stamp=self.clock))
        self.clock+=1.
        self.assertIsNone(self.fix(25,16,stamp=self.clock))
        self.assertEqual(self.gps.get_snapshot().active_idx,0)

    def test_persisted_pause_switch_restart_and_new_route(self):
        self.gps.set_active_index(1)
        p=self.gps.set_paused(True)
        self.gps=GpsNavigator(self.db,self.path)
        self.assertEqual(self.gps.get_snapshot(),p)
        self.gps.start_new_route("other")
        self.assertFalse(self.gps.get_snapshot().paused)
        self.gps.add_waypoint_world(1,5,5)
        self.assertTrue(self.gps.switch_route(p.route_id))
        self.assertTrue(self.gps.get_snapshot().paused)
        self.assertEqual(self.gps.get_snapshot().active_idx,1)
        self.gps.restart_route()
        self.assertTrue(self.gps.get_snapshot().paused)
        self.assertEqual(self.gps.get_snapshot().active_idx,0)
        self.assertIsNone(self.fix(0))
        self.gps.clear_route()
        self.assertFalse(self.gps.get_snapshot().paused)

    def test_warp_barrier_is_not_bypassed_by_pause(self):
        x,y=self.proj.world_to_pixel(100,0)
        self.db.poi_by_id["warp"]=SimpleNamespace(id="warp",area_id=1,category="teleport",
            world_x=100.,world_z=0.,native_px=x,native_py=y,name_ko="Warp",name="Raw")
        warp=manual_warp_waypoint(self.db,1,"warp",uid="w",segment_id=1)
        a=self.gps.get_snapshot().waypoints[0]
        b=GpsWaypoint("b",1,150,0,*self.proj.world_to_pixel(150,0),segment_id=1)
        self.gps._publish((a,warp,b),1)
        self.gps.set_paused(True)
        self.clock+=.1
        self.assertIsNone(self.fix(100,stamp=self.clock))
        self.assertFalse(self.gps.set_active_index(2))
        self.gps.set_paused(False)
        self.assertIsNone(self.fix(100,stamp=self.clock))
        self.clock+=.1
        self.assertIsNone(self.fix(150,stamp=self.clock))
        self.clock+=.1
        self.assertIsNotNone(self.fix(100,stamp=self.clock))
        self.assertEqual(self.gps.get_snapshot().active_idx,2)

    def test_stop_archives_exact_progress_and_resumes_only_explicitly(self):
        self.gps.set_active_index(1)
        state=self.gps.set_paused(True)
        stopped=self.gps.stop_guidance(gps_version=state.gps_version,route_id=state.route_id)
        self.assertFalse(stopped.active)
        self.assertFalse(stopped.guidance_active)
        self.assertEqual(stopped.waypoints,())
        self.assertEqual(stopped.saved_routes[-1],state.as_saved())
        self.assertEqual(stopped.saved_routes[:-1],state.saved_routes)
        frozen=self.path.read_bytes()
        self.assertIsNone(self.fix(100,stamp=self.clock))
        self.assertIsNone(self.gps.skip_current_waypoint())
        self.assertIsNone(self.gps.compute_minimap_overlay(1,0,0,1920,1080))
        self.assertEqual(self.path.read_bytes(),frozen)
        self.gps=GpsNavigator(self.db,self.path)
        self.assertEqual(self.gps.get_snapshot(),stopped)
        new=self.gps.resume_saved_guidance(state.route_id,gps_version=stopped.gps_version)
        self.assertEqual(new.waypoints,state.waypoints)
        self.assertEqual(new.active_idx,state.active_idx)
        self.assertEqual(new.route_id,state.route_id)
        self.assertTrue(new.guidance_active)
        self.assertIsNone(self.fix(100,stamp=self.clock))
        self.clock+=.1
        self.assertIsNotNone(self.fix(100,stamp=self.clock))
        self.assertTrue(self.gps.get_snapshot().completed)
        completed=self.gps.get_snapshot()
        self.assertFalse(completed.guidance_active)
        self.assertIsNone(self.gps.compute_minimap_overlay(1,0,0,1920,1080))
        closed=self.gps.stop_guidance(gps_version=completed.gps_version,route_id=completed.route_id)
        self.assertEqual(closed.saved_routes[-1],completed.as_saved())
        self.assertFalse(closed.waypoints)
        with self.assertRaises(ValueError):
            self.gps.resume_saved_guidance(completed.route_id)
        self.assertEqual(self.gps.get_snapshot(),closed)

    def test_stop_failure_stale_guard_and_no_alternate_switch(self):
        self.gps.start_new_route("other")
        self.gps.add_waypoint_world(1,5,5)
        old=self.gps.get_snapshot()
        before=self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.gps.stop_guidance(gps_version=old.gps_version-1)
        with patch("ap_map_overlay.gps_router.os.replace",side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.gps.stop_guidance(route_id=old.route_id)
        self.assertIs(self.gps.get_snapshot(),old)
        self.assertEqual(self.path.read_bytes(),before)
        stopped=self.gps.stop_guidance()
        self.assertEqual(stopped.saved_routes,old.saved_routes+(old.as_saved(),))
        self.assertFalse(stopped.waypoints)
        self.assertIs(self.gps.stop_guidance(),stopped)

    def test_revision_and_atomic_failure(self):
        old=self.gps.get_snapshot()
        before=self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.gps.set_paused(True,gps_version=old.gps_version-1)
        with self.assertRaises(ValueError):
            self.gps.set_paused(True,route_id="wrong")
        with self.assertRaises(ValueError):
            self.gps.set_paused("true")
        with patch("ap_map_overlay.gps_router.os.replace",side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.gps.set_paused(True)
        self.assertIs(self.gps.get_snapshot(),old)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertFalse(self.gps.get_snapshot().paused)


if __name__=="__main__":
    unittest.main()
