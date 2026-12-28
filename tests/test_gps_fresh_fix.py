"""Fresh-fix GPS behavior; mocked CV, no capture or native rendering."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator
from ap_map_overlay.vision_engine import VisionEngine


class GpsFreshFixTests(unittest.TestCase):
    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.db = MapDatabase(state_file=folder / "state.json")
        self.db.update_filters(active_groups=[], auto_check_update=False)
        self.gps = GpsNavigator(self.db, folder / "gps.json")
        with patch.object(VisionEngine, "_init_atlases"):
            self.engine = VisionEngine(self.db, self.gps)

    def test_cpu_and_gpu_coast_break_approach_without_advancing_or_verifying(self):
        area = 100000
        engine, gps, db = self.engine, self.gps, self.db
        db.update_filters(overlay_enabled=True, overlay_minimap_gps_enabled=True)
        proj = db.areas[area].projection
        wx, wz = proj.pixel_to_world(4200., 3900.)
        gps.add_waypoint_world(area, wx, wz)
        gps.add_waypoint_world(area, wx + 100., wz)
        raw = np.zeros((300, 320, 3), np.uint8)
        self.enterContext(patch("ap_map_overlay.vision_engine.locate_minimap_player_arrow",
                                return_value=(0., 145., 123., 1.)))
        track = self.enterContext(patch.object(engine, "_track_overworld_minimap"))
        verify = self.enterContext(patch.object(engine, "_run_minimap_auto_verifier", return_value=[]))
        self.enterContext(patch.object(engine, "_observe_compass"))
        coast = self.enterContext(patch.object(engine, "_coasted_overworld_pose",
                                return_value=(area, wx, wz, 4200., 3900., 4200., 3900.)))

        def frame(stamp, fix, gpu):
            track.return_value = fix
            kwargs = dict(screen_rect=(0, 0, 1920, 1080), capture_mono=stamp)
            return (engine.process_gpu_frame(raw[:, :, 0], raw, **kwargs) if gpu
                    else engine.process_frame(raw, **kwargs))

        # Both providers encounter a blind interval of only 33 ms, below the
        # maximum allowed gap. Even a short known loss breaks the approach.
        frame(100.0, (area, wx, wz + 16, .8), False)
        self.assertEqual(gps.get_snapshot().active_idx, 0)
        before = verify.call_count
        snap = frame(100.033, None, True)
        self.assertTrue(snap.player_known)
        self.assertEqual(snap.minimap_confidence, 0.)
        self.assertEqual(verify.call_count, before)
        self.assertEqual(gps.get_snapshot().active_idx, 0)
        frame(100.066, (area, wx + 25, wz + 16, .8), True)
        self.assertEqual(gps.get_snapshot().active_idx, 0)

        # A second lost observation comes through CPU fallback.
        frame(100.100, (area, wx, wz + 16, .8), True)
        before = verify.call_count
        snap = frame(100.133, None, False)
        self.assertEqual(snap.minimap_confidence, 0.)
        self.assertEqual(verify.call_count, before)
        frame(100.166, (area, wx + 25, wz + 16, .8), False)
        self.assertEqual(gps.get_snapshot().active_idx, 0)
        self.assertEqual(coast.call_count, 2)

        # A genuine new fix inside the arrival circle still advances once.
        frame(100.200, (area, wx, wz, .8), True)
        self.assertEqual(gps.get_snapshot().active_idx, 1)


if __name__ == "__main__":
    import unittest
    unittest.main(verbosity=2)
