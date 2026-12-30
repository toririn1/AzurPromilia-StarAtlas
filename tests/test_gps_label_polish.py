"""CPU-only actual-source rendering checks; no compositor, game or capture."""
from __future__ import annotations
import ast
import math
from pathlib import Path
from types import SimpleNamespace
from typing import Any
import unittest

from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QFontMetricsF, QImage, QPainter, QPen
from PyQt6.QtWidgets import QApplication

SOURCE = Path(__file__).resolve().parents[1] / "ap_map_overlay" / "gpu_overlay_controller.py"


def _extract_methods(name, methods):
    tree = ast.parse(SOURCE.read_text(encoding="utf8"))
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef)
               and any(isinstance(x, ast.FunctionDef) and x.name == name for x in n.body))
    cls.body = [n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name in methods]
    env = dict(globals(), ko_font=lambda: QFont("Malgun Gothic"),
               VisionSnapshot=object, is_enabled=lambda _: False,
               _append_disc_sprite=lambda rows, sprite, *rest: rows.append(["marker", *sprite]))
    exec(compile(ast.Module(body=[cls], type_ignores=[]), str(SOURCE), "exec"), env)
    return env[cls.name]


class ImageAtlas:
    def __init__(self):
        self.entries = {}
        self.images = {}

    def ensure_qimage(self, key, qimg):
        self.images[key] = qimg
        entry = (0., 0., float(qimg.width()), float(qimg.height()), qimg.width(), qimg.height())
        self.entries[key] = entry
        return entry


class RimTagTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.Baker = _extract_methods("get_label", ("__init__", "clear_on_atlas_reset", "get_label"))
        cls.Renderer = _extract_methods("_append_overworld_minimap_gps_instances",
                                        ("_append_overworld_minimap_gps_instances",))

    def test_opaque_interior_only_microtag(self):
        atlas = ImageAtlas()
        baker = self.Baker(atlas)
        text = "#1 763m"
        old = baker.get_label(text, "gps_rim", 13, True)
        new = baker.get_label(text, "gps_rim_tag", 13, True)
        self.assertEqual(old[4:], new[4:])  # same font dimensions
        img = atlas.images[("lb", text, "gps_rim_tag", 13, True)]
        old_img = atlas.images[("lb", text, "gps_rim", 13, True)]
        self.assertEqual(img.pixelColor(0, 0).alpha(), 0)
        inside = [(x, y) for x in range(8, img.width() - 8)
                  for y in range(4, img.height() - 4)]
        self.assertTrue(inside)
        self.assertEqual({img.pixelColor(x, y).alpha() for x, y in inside}, {255})
        self.assertIn(224, {old_img.pixelColor(x, y).alpha() for x, y in inside})
        # Full-opacity compositing removes all destination influence in the interior.
        self.assertEqual(1.0 - img.pixelColor(inside[0][0], inside[0][1]).alpha() / 255, 0.0)

    def test_eight_directions_arrow_clear_and_tag_final(self):
        for deg in range(0, 360, 45):
            with self.subTest(deg=deg):
                dx, dy = math.cos(math.radians(deg)), math.sin(math.radians(deg))
                cx = cy = 200.
                radius = 120.
                tx, ty = cx + radius * dx, cy + radius * dy
                ov = dict(cx=cx, cy=cy, r_clip=radius, minimap_ghost=[],
                          lane_dashes=[], lane_exit_marker=None, has_target=True,
                          tx_clip=tx, ty_clip=ty, dir_x=dx, dir_y=dy, in_disc=False,
                          active_index=1, dist_m=763., next_segment=None, minimap_upcoming=[],
                          lane_exit_rim=(tx, ty))
                self_obj = SimpleNamespace(gps=SimpleNamespace(compute_minimap_overlay=lambda *a, **k: ov),
                                            db=SimpleNamespace(minimap_lane_opacity=.8))
                snap = SimpleNamespace(player_known=True, minimap_ui_scale=1.,
                                       mm_1080_px_per_native=1., minimap_cx=cx, minimap_cy=cy,
                                       active_area_id=1, player_wx=0., player_wz=0., player_heading_deg=0.)
                calls = []
                baker = SimpleNamespace(get_label=lambda *a, **k: calls.append((a, k)) or
                                         (1., 2., 3., 4., 100, 20),
                                         get_minimap_marker=lambda *a: (10., 20., 30., 40., 9, 9))
                rows = []
                self.Renderer._append_overworld_minimap_gps_instances(self_obj, baker, snap, 800., 600., 1., rows)
                self.assertEqual(len(rows), 4)  # ray, arrow, lane marker, pill; no added instances
                self.assertEqual(rows[0][10], 1.0)
                self.assertEqual(rows[1][10], 2.0)
                self.assertEqual(rows[2][0], "marker")
                self.assertEqual(calls, [(("#1 763m", "gps_rim_tag", 10), {"pill_card": True})])
                self.assertEqual(rows[-1][8], 1.0)
                lx, ly, lw, lh = rows[-1][:4]
                # Project the nearest opaque card edge onto the arrow ray. It
                # must leave enough clearance for arrow plus rounding error.
                card_max = (lx + lw / 2 - tx) * dx + (ly + lh / 2 - ty) * dy
                card_max += (abs(dx) * lw + abs(dy) * lh) / 2
                self.assertLessEqual(card_max, -6.5)


if __name__ == "__main__":
    unittest.main()
