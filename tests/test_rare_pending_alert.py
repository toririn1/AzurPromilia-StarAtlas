import unittest
from dataclasses import replace
from types import SimpleNamespace as S
from ap_map_overlay.feature_modules import override_modules
from ap_map_overlay.modules.free_follow_compass import CenterAlert
from ap_map_overlay.star_compass import CompassTarget, StarCompassState
from ap_map_overlay.vision_engine import VisionSnapshot


class RarePendingAlert(unittest.TestCase):
    def test_confirmed_alert_without_heading_has_no_false_direction_or_repeat(self):
        db=S(kibo_center_alert_enabled=True,overlay_enabled=True,star_compass_enabled=True,
             special_kibo_radar_enabled=True,profile_revision=1,compass_revision=1)
        base=VisionSnapshot(mode="overworld",window_found=True,player_known=True,
                            window_hwnd=7,active_area_id=100000,capture_mono=100.)
        pending=StarCompassState(active=True,radar_locked=True,kibo_acquired_frame=3,rare_heading_pending=True)
        recovered=replace(pending,kibo=CompassTarget(45.,25.),rare_heading_pending=False)
        alert=CenterAlert()
        def frame(now,state=pending):return replace(base,capture_mono=now,star_compass=state)
        with override_modules(free_follow_compass=True):
            self.assertEqual(alert.sample(frame(100.),db,100.),("희귀 키보 발견",1.))
            self.assertIsNone(pending.kibo)
            expiry=alert.fade_at
            directed=alert.sample(frame(101.,recovered),db,101.)
            self.assertIn("25m",directed[0]);self.assertEqual(alert.fade_at,expiry)
            self.assertEqual(alert.sample(frame(101.2),db,101.2)[0],"희귀 키보 발견")
            self.assertEqual(alert.fade_at,expiry)
            self.assertIsNone(alert.sample(frame(103.,recovered),db,103.))
            self.assertIsNone(alert.sample(frame(103.1),db,103.1))
            new=replace(pending,kibo_acquired_frame=8)
            self.assertIsNotNone(alert.sample(frame(104.,new),db,104.))
            self.assertIsNone(alert.sample(frame(104.,new),db,105.))
            self.assertIsNone(alert.sample(frame(105.1,new),db,105.1))
            fresh=replace(new,kibo_acquired_frame=9)
            self.assertIsNotNone(alert.sample(frame(105.2,fresh),db,105.2))
            self.assertIsNone(alert.sample(frame(105.3,StarCompassState()),db,105.3))


if __name__ == "__main__":
    unittest.main()
