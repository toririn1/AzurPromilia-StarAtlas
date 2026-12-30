"""The mint badge mask must not remove navigable water."""
import unittest
from unittest.mock import patch
import cv2
import numpy as np

from ap_map_overlay.vision_engine import VisionEngine


class WaterMaskTests(unittest.TestCase):
    def test_badge_beside_river(self):
        mm = np.full((137, 137, 3), 80, np.uint8)
        mint = (200, 210, 60)
        mm[5:132, 30:39] = mint
        mm[57:64, 99:106] = mint
        with patch.object(cv2, "inpaint", wraps=cv2.inpaint) as fill:
            VisionEngine.__new__(VisionEngine)._prepare_clean_minimap_query(mm)
        mask = fill.call_args.args[1]
        self.assertFalse(mask[:, 30:39].any())
        self.assertTrue(mask[60, 102])

    def test_arrow_search_scale_is_not_hud_scale(self):
        from ap_map_overlay import vision_engine as ve
        frame = np.zeros((398, 429, 4), np.uint8)
        small, large = 2360 / 1920., 1640 / 1080.
        for x, y, expected in [(178.68, 152.03, small), (221., 188., large), (310., 245., large)]:
            with patch.object(ve, "_probe_minimap_arrow_at", return_value=None), \
                 patch.object(ve, "_wide_search_minimap_arrow", side_effect=[None, (82., x, y, large)]):
                hit = ve.locate_minimap_player_arrow(frame, full_size=(2360, 1640))
                self.assertEqual(hit, (82., x, y, expected))

    def test_standard_arrow_is_not_dragged_by_gold_terrain_or_hint(self):
        from ap_map_overlay import vision_engine as ve
        frame = np.zeros((320, 360, 3), np.uint8)
        crop = frame[105:142, 127:164]
        crop[:] = (30, 152, 212)
        crop[9:28, 9:28][ve._MINIMAP_CHEVRONS[45]] = (30, 182, 255)
        loc = ve.locate_minimap_player_arrow(frame, (1920, 1200), hint=(148., 124., 1.))
        self.assertIsNotNone(loc)
        self.assertEqual(loc[1:], (145.5, 123.5, 1.))
        self.assertLessEqual(abs(loc[0] - 90), 6)
        crop[:] = (30, 152, 212)
        self.assertIsNone(ve.locate_minimap_player_arrow(frame, (1920, 1200)))

    def test_dim_arrow_retains_legacy_probe(self):
        from ap_map_overlay import vision_engine as ve
        frame = np.zeros((320, 360, 3), np.uint8)
        frame[114:133, 136:155][ve._MINIMAP_CHEVRONS[45]] = (30, 152, 212)
        self.assertIsNotNone(ve.locate_minimap_player_arrow(frame, (1920, 1080)))

    def test_retry_coverage_and_reset(self):
        from types import SimpleNamespace
        eng = VisionEngine.__new__(VisionEngine)
        eng._mm_area_id = eng._mm_scale = eng._snapshot = None
        eng._mm_wx = eng._mm_wz = eng._cold_scale_cursor = 0
        eng._preferred_overworld_area_id = lambda snap: 101000
        proj = SimpleNamespace(scale=1., pixel_to_world=lambda x, y: (x, y))
        eng.db = SimpleNamespace(areas={101000: SimpleNamespace(projection=proj)})
        eng._atlas_terrain_cold = {101000: (np.zeros((128, 128), np.float32), .5)}
        eng._atlas_terrain = {101000: np.zeros((256, 256), np.float32)}
        eng._atlas_ratio = {101000: 1.}
        eng._local_minimap_step = lambda *args, **kwargs: None
        sizes = []
        def match(tile, query, method):
            sizes.append((len(tile), len(query)))
            return np.zeros((16, 16), np.float32)
        with patch.object(cv2, "matchTemplate", side_effect=match):
            for i in range(14):
                n = len(sizes)
                self.assertIsNone(eng._cold_start_minimap_search(np.ones((137, 137), np.float32)))
                self.assertEqual(len(sizes) - n, 1 if i >= 3 and i % 2 else 4)
        self.assertEqual({q for t, q in sizes if t == 256},
                         {round(137 * .58 * m) for m in (1., 1.12, 1.20, .74, .83, 1.24)})
        eng._commit_minimap_fix(101000, 1., 2., 1., .8, 42.)
        self.assertEqual(eng._cold_scale_cursor, 0)
