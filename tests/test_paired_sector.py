"""Paired cone photometry, screen projection and stale observation tests."""
from dataclasses import replace
import os
import unittest
from unittest.mock import patch

import numpy as np

from ap_map_overlay.gps_router import GpsWaypoint
from ap_map_overlay.star_compass import StarCompass, paired_sector_heading, relative_bearing
from ap_map_overlay.star_compass_render import _StarCompassSmoother
from ap_map_overlay.vision_engine import VisionSnapshot


def cone(heading):
    y, x = np.mgrid[:246, :246] - 122.5
    r = np.hypot(x, y)
    az = np.degrees(np.arctan2(x, -y))
    alpha = np.maximum(.26 - .0029 * r, 0)
    alpha[np.abs((az - heading + 180) % 360 - 180) > 50] = 0
    base = np.array([60., 136., 76.])
    return np.uint8(base + (255 - base) * alpha[:, :, None])


class PairedSectorTest(unittest.TestCase):
    def test_wrap_and_quadrants(self):
        for deg in (359, 0, 1, 89, 180, 271):
            got = paired_sector_heading(cone(deg))
            self.assertLessEqual(abs(relative_bearing(got, deg)), 3)

    def test_blank_and_incomplete(self):
        for disk in (None, cone(60)[:123], np.full((246, 246, 3), 170, np.uint8)):
            self.assertIsNone(paired_sector_heading(disk))

    def test_actual_turn_no_actor_proxy_and_expiry(self):
        with patch.dict(os.environ, {"AP_PAIRED_SECTOR": "1"}, clear=True):
            compass = StarCompass()
            render = _StarCompassSmoother()
        snap = VisionSnapshot(mode="overworld", player_known=True, window_found=True,
                              player_heading_deg=180., player_npx=0., player_npy=0.)
        wp = GpsWaypoint("a", snap.active_area_id, 100., 0., 100., 0., "east")
        compass.configure(snap, True, False, 1, 1)
        for i, (t, deg, want) in enumerate(((1., 90, 0.), (1.27, 270, 180.),
                                             (1.35, None, 180.), (1.6, None, None),
                                             (1.8, 0, 90.))):
            snap = replace(snap, frame_id=i, capture_mono=t)
            compass.observe(snap, cone(deg) if deg is not None else None, t,
                            radar_enabled=False, target_key="a")
            state = compass.snapshot(snap, wp, 1., now=t)
            shown = render.update(state, t)
            self.assertFalse(state.actor_proxy_heading)
            self.assertEqual(state.camera_heading_pending, deg is None)
            if want is None:
                self.assertIsNone(shown.gps)
            else:
                self.assertLessEqual(abs(relative_bearing(shown.gps.angle_deg, want)), 3)
