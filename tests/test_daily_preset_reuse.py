"""Continuing an existing preset is not an implicit restart (synthetic only)."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import tempfile
import unittest

from ap_map_overlay.database import MapProjection
from ap_map_overlay.gps_router import GpsNavigator


class DailyPresetReuseTests(unittest.TestCase):
    def setUp(self):
        temp = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="daily-reuse-")))
        self.path = temp / "gps.json"
        proj = MapProjection(1000, 1000, 500, 500, 0, 0, 0)
        area = SimpleNamespace(projection=proj)
        preset = {"name": "Daily", "id": "daily_chest_fixture", "strokes": [
            {"label": "Region", "points_native": [(400, 400), (500, 500), (600, 600)]}
        ]}
        self.db = SimpleNamespace(areas={1:area, 2:area}, routes_by_area={1:[preset],2:[preset]},
                                  pois_by_area={}, poi_by_id={}, is_done=lambda _:False)
        self.nav = GpsNavigator(self.db,self.path)

    def start(self, area=1, **kwargs):
        return self.nav.load_preset_route(area,0,0,**kwargs)

    def test_current_paused_continues_same_route_position_and_geometry(self):
        s = self.start()
        self.nav.set_active_index(1)
        paused = self.nav.set_paused(True)
        before = self.path.read_bytes()
        self.assertEqual(self.nav.find_preset_progress(1,0,0),paused)
        self.assertEqual(self.path.read_bytes(),before)
        resumed = self.start()
        self.assertEqual((resumed.route_id,resumed.active_idx,resumed.waypoints),(s.route_id,1,s.waypoints))
        self.assertTrue(resumed.guidance_active)
        self.assertIs(self.start(),resumed)

    def test_saved_paused_continue_archives_other_route_without_mutation(self):
        first = self.start()
        self.nav.set_active_index(1)
        first_paused = self.nav.set_paused(True)
        other = self.start(2)
        self.nav.set_active_index(1)
        other_paused = self.nav.set_paused(True)
        result = self.start(1)
        self.assertEqual((result.route_id,result.active_idx,result.waypoints),(first.route_id,1,first.waypoints))
        self.assertTrue(result.guidance_active)
        saved = {r.route_id:r for r in result.saved_routes}
        self.assertEqual(saved[other.route_id],other_paused.as_saved())
        self.assertNotIn(first_paused.route_id,saved)

    def test_completed_stays_finished_until_explicit_replay(self):
        first = self.start()
        for _ in first.waypoints:
            self.nav.skip_current_waypoint()
        completed = self.nav.get_snapshot()
        self.assertTrue(completed.completed)
        self.assertIs(self.start(),completed)
        other = self.start(2)
        selected = self.start(1)
        self.assertTrue(selected.completed)
        self.assertEqual(selected.route_id,first.route_id)
        self.assertEqual(selected.waypoints,first.waypoints)
        result = self.start(1,replay_completed=True)
        self.assertEqual((result.route_id,result.active_idx,result.waypoints),(first.route_id,0,first.waypoints))
        self.assertTrue(result.guidance_active)
        self.assertEqual(next(r for r in result.saved_routes if r.route_id==other.route_id),other.as_saved())

    def test_explicit_restart_is_guarded_and_resumes_atomic(self):
        self.start()
        self.nav.set_active_index(1)
        paused = self.nav.set_paused(True)
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            self.nav.restart_route(resume=True,gps_version=paused.gps_version-1)
        self.assertEqual(self.path.read_bytes(),before)
        with patch("ap_map_overlay.gps_router.os.replace",side_effect=OSError("failed write")):
            with self.assertRaises(OSError):
                self.nav.restart_route(resume=True,gps_version=paused.gps_version,route_id=paused.route_id)
        self.assertEqual(self.nav.get_snapshot(),paused)
        self.assertEqual(self.path.read_bytes(),before)
        self.assertTrue(self.nav.restart_route(resume=True,gps_version=paused.gps_version,route_id=paused.route_id))
        self.assertTrue(self.nav.get_snapshot().guidance_active)
        self.assertEqual(self.nav.get_snapshot().active_idx,0)
        # The legacy no-resume method keeps intentional pause semantics.
        self.nav.set_active_index(1); self.nav.set_paused(True)
        self.nav.restart_route()
        self.assertTrue(self.nav.get_snapshot().paused)
        self.assertEqual(self.nav.get_snapshot().active_idx,0)

    def test_continue_preserves_existing_edited_geometry(self):
        original=self.start()
        self.nav.add_waypoint_world(1,80,30)
        modified=self.nav.get_snapshot()
        self.nav.set_active_index(1)
        resumed=self.start()
        self.assertEqual(resumed.waypoints,modified.waypoints)
        self.assertNotEqual(original.waypoints,resumed.waypoints)
        self.assertEqual(resumed.active_idx,1)


if __name__ == "__main__":
    unittest.main()
