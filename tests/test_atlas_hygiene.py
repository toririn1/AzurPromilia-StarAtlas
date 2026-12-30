"""CPU-only real atlas uploader and compass glyph tests; no GPU/capture."""
from __future__ import annotations
import ast
import ctypes
from ctypes import wintypes
from functools import lru_cache
import math
import os
from pathlib import Path
from typing import Any
import unittest

import numpy as np
from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QFontInfo, QFontMetricsF, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "ap_map_overlay"


def extract_atlas():
    source = MODULE / "d3d11_compositor.py"
    tree = ast.parse(source.read_text(encoding="utf8"))
    box = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "D3D11_BOX")
    atlas = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "GpuSpriteAtlas")
    atlas.body = [n for n in atlas.body if isinstance(n, ast.FunctionDef)
                  and n.name in ("reset", "ensure_qimage", "ensure_dynamic_qimage", "_upload_image")]
    env = dict(globals())
    exec(compile(ast.Module(body=[box, atlas], type_ignores=[]), str(source), "exec"), env)
    return env["GpuSpriteAtlas"], env["D3D11_BOX"]


def extract_glyph():
    font_src = MODULE / "font_ko.py"
    font_tree = ast.parse(font_src.read_text(encoding="utf8"))
    font_nodes = [n for n in font_tree.body if
                  (isinstance(n, ast.FunctionDef) and n.name == "ko_font")
                  or (isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "FONT_FAMILIES" for t in n.targets))]
    env = dict(globals())
    exec(compile(ast.Module(body=font_nodes, type_ignores=[]), str(font_src), "exec"), env)
    source = MODULE / "star_compass_render.py"
    tree = ast.parse(source.read_text(encoding="utf8"))
    nodes = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("_canvas", "_glyph")]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(source), "exec"), env)
    return env["_glyph"], env["ko_font"]


def pixels(image):
    ptr = image.constBits()
    ptr.setsize(image.sizeInBytes())
    return np.ndarray((image.height(), image.width(), 4), dtype=np.uint8, buffer=ptr,
                      strides=(image.bytesPerLine(), 4, 1)).copy()


def sample(texture, u, v):
    """Exact texel-center linear interpolation used by atlas UV sampling."""
    x, y = u - .5, v - .5
    ix, iy = math.floor(x), math.floor(y)
    fx, fy = x - ix, y - iy
    return ((1 - fx) * (1 - fy) * texture[iy, ix]
            + fx * (1 - fy) * texture[iy, ix + 1]
            + (1 - fx) * fy * texture[iy + 1, ix]
            + fx * fy * texture[iy + 1, ix + 1])


class AtlasUploadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.Atlas, cls.Box = extract_atlas()
        glyph, font = extract_glyph()
        cls.glyph = staticmethod(glyph)
        font_path = Path(os.environ.get("STARATLAS_TEST_FONT_PATH",
                            str(MODULE / "static" / "assets" / "fonts" / "PretendardVariable.ttf")))
        cls.font_loaded = False
        if font_path.is_file():
            font_id = QFontDatabase.addApplicationFont(str(font_path))
            cls.font_loaded = font_id >= 0 and "Pretendard Variable" in QFontDatabase.applicationFontFamilies(font_id)
            f = font()
            f.setPixelSize(24)
            cls.font_loaded = cls.font_loaded and QFontInfo(f).family() == "Pretendard Variable"
        if "STARATLAS_TEST_FONT_PATH" in os.environ:
            assert cls.font_loaded, "bundled Pretendard font was not loaded"

    def setup_atlas(self, size=128):
        box_type = self.Box
        class FakeGPU:
            def __init__(self):
                self.ctx = None
                # Simulate old allocated atlas pixels after a reset/repack.
                self.texture = np.empty((size, size, 4), dtype=np.uint8)
                self.texture[:] = [15, 20, 10, 255]
                self.calls = []

            def _UpdateSubresource(self, ctx, tex, slot, box_ptr, data_ptr, pitch, depth):
                box = ctypes.cast(box_ptr, ctypes.POINTER(box_type)).contents
                x, y, r, b = box.left, box.top, box.right, box.bottom
                assert 0 <= x < r <= size and 0 <= y < b <= size
                assert pitch >= (r - x) * 4
                raw = ctypes.string_at(data_ptr, pitch * (b - y))
                im = np.ndarray((b-y, r-x, 4), dtype=np.uint8, buffer=raw,
                                strides=(pitch, 4, 1))
                self.texture[y:b, x:r] = im
                self.calls.append((x,y,r,b,pitch))

        atlas = self.Atlas.__new__(self.Atlas)
        atlas.gpu = FakeGPU()
        atlas.tex = None
        atlas.size = size
        atlas.epoch = 0
        atlas.reset()
        return atlas

    def test_actual_compass_space_gutter_fractional_and_integer(self):
        atlas = self.setup_atlas()
        im, adv = self.glyph(" ", 24, False)
        data = pixels(im)
        self.assertGreater(adv, 0)
        self.assertFalse(np.any(data))
        old = atlas.gpu.texture.copy()
        u0, v0, u1, v1, w, h = atlas.ensure_qimage("space", im)
        old[int(v0):int(v1), int(u0):int(u1)] = data  # original unpadded upload
        # Integer pixel center is unaffected; fractional sampling near every edge
        # previously exposes stale alpha even on a completely empty space glyph.
        self.assertEqual(sample(old, u0 + .5, v0 + .5)[3], 0.)
        self.assertGreater(sample(old, u0 + .1, v0 + 1.5)[3], 0.)
        self.assertGreater(sample(old, u1 - .1, v1 - .1)[3], 0.)
        for u,v in [(u0+.1,v0+1.5),(u1-.1,v1-.1),(u0+.5,v0+.5),(u0+.1,v0+.1)]:
            self.assertEqual(sample(atlas.gpu.texture, u, v)[3], 0.)
        self.assertEqual(atlas.gpu.calls, [(int(u0)-1,int(v0)-1,int(u1)+1,int(v1)+1,(w+2)*4)])

    def test_glyph_interior_identity_and_adjacent_dynamic_update(self):
        atlas = self.setup_atlas(256)
        first, _ = self.glyph("7", 24, False)
        second, _ = self.glyph("m", 24, False)
        a = atlas.ensure_dynamic_qimage("current", first)
        b = atlas.ensure_qimage("neighbor", second)
        ax0, ay0, ax1, ay1 = map(int, a[:4])
        bx0, by0, bx1, by1 = map(int, b[:4])
        expected = pixels(first)
        np.testing.assert_array_equal(atlas.gpu.texture[ay0:ay1, ax0:ax1], expected)
        before = atlas.gpu.texture[by0-1:by1+1,bx0-1:bx1+1].copy()
        self.assertEqual(ax1 + 2, bx0)
        # Existing dynamic slot is overwritten, not repacked; neighboring
        # sprite and its own gutter are left byte-identical.
        alt = first.copy()
        alt.fill(QColor(22, 40, 80, 100))
        a2 = atlas.ensure_dynamic_qimage("current", alt)
        self.assertEqual(a2, a)
        np.testing.assert_array_equal(atlas.gpu.texture[by0-1:by1+1,bx0-1:bx1+1], before)
        px = pixels(alt)
        self.assertTrue(np.array_equal(atlas.gpu.texture[ay0-1, ax0-1], px[0,0]))
        self.assertTrue(np.array_equal(atlas.gpu.texture[ay1, ax1], px[-1,-1]))
        self.assertEqual(len(atlas.gpu.calls), 3)
        atlas.ensure_dynamic_qimage("current", alt)
        self.assertEqual(len(atlas.gpu.calls), 3)

    def test_row_pitch_and_premultiplied_conversion(self):
        atlas = self.setup_atlas()
        im = QImage(3, 5, QImage.Format.Format_RGBA8888)
        im.fill(QColor(230, 20, 60, 90))
        uv = atlas.ensure_qimage("rgba", im)
        x,y,rx,ry = map(int,uv[:4])
        expected = pixels(im.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied))
        np.testing.assert_array_equal(atlas.gpu.texture[y:ry,x:rx], expected)
        np.testing.assert_array_equal(atlas.gpu.texture[y-1:ry+1,x-1:rx+1],
                                      np.pad(expected, ((1,1),(1,1),(0,0)), mode="edge"))
        self.assertEqual(atlas.gpu.calls[-1][-1], (3+2)*4)

class EpochTransactionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.Atlas, cls.Box = extract_atlas()
        source = MODULE / "gpu_overlay_controller.py"
        tree = ast.parse(source.read_text(encoding="utf8"))
        cls.clock = [100.]
        from types import SimpleNamespace
        env = dict(globals(), time=SimpleNamespace(perf_counter=lambda: cls.clock[0]))
        renderer = next(n for n in tree.body if isinstance(n, ast.ClassDef)
                         and any(isinstance(x, ast.FunctionDef) and x.name == "_live_instances" for x in n.body))
        renderer.body = [n for n in renderer.body if isinstance(n, ast.FunctionDef)
                         and n.name in ("_live_instances", "_build_atlas_attempt", "_invalidate_atlas_rows")]
        baker = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "GpuSpriteBaker")
        baker.body = [n for n in baker.body if isinstance(n, ast.FunctionDef)
                      and n.name in ("__init__", "clear_on_atlas_reset")]
        exec(compile(ast.Module(body=[renderer,baker], type_ignores=[]), str(source), "exec"), env)
        cls.Renderer = env[renderer.name]
        cls.Baker = env[baker.name]

    def setUp(self):
        from types import SimpleNamespace
        self.clock[0] = 100.
        self.atlas = AtlasUploadTests.setup_atlas(self, 32)
        self.sprite = QImage(12,12,QImage.Format.Format_ARGB32_Premultiplied)
        self.sprite.fill(QColor(20,40,60,100))
        self.baker = SimpleNamespace(atlas=self.atlas)
        self.snap = SimpleNamespace(mode="overworld")
        self.ctrl = self.Renderer.__new__(self.Renderer)
        self.ctrl._compass_smoother = SimpleNamespace(state=None)
        self.ctrl._compass_rows = lambda *a: []
        self.ctrl._overworld_base = None
        self.ctrl._overworld_base_epoch = None
        self.ctrl._atlas_retry_pending = False
        self.ctrl._atlas_retry_after = 0.
        self.ctrl._atlas_present_required = False
        self.ctrl._pan_plan_cache = "old"
        self.ctrl._rendered_pois = [1]
        self.ctrl._gps_waypoint_hitboxes = [2]
        self.ctrl._toolbar_hitboxes = [3]

    def row(self, mode, uv=(0,0,0,0)):
        return [0.,0.,1.,1.,*uv,1.,800.,mode,0.]

    def test_rollover_retries_once_and_preserves_full_frame(self):
        a = self.atlas
        a.ensure_qimage("no-longer-used", self.sprite)
        calls = []
        def build(*_args,**_kwargs):
            calls.append(a.epoch)
            one = a.ensure_qimage("glyph-a", self.sprite)
            two = a.ensure_qimage("glyph-b", self.sprite)
            self.ctrl._rendered_pois[:] = [42]
            return np.array([self.row(0,one[:4]),self.row(3,two[:4]),self.row(1)],np.float32)
        self.ctrl.build_gpu_instances = build
        out=self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=True)
        self.assertEqual(len(calls),2)
        self.assertEqual(list(out[:,10]),[0.,3.,1.])
        self.assertEqual(self.ctrl._overworld_base_epoch,a.epoch)
        self.assertFalse(self.ctrl._atlas_retry_pending)
        self.assertTrue(self.ctrl._atlas_present_required)
        self.assertEqual(self.ctrl._rendered_pois,[42])
        self.assertIs(self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=False),out)
        self.assertEqual(len(calls),2)

    def test_compass_rollover_rebuilds_old_cached_base(self):
        a = self.atlas
        a.ensure_qimage("old-unused", self.sprite)
        calls = []
        def build(*args,**kwargs):
            calls.append(a.epoch)
            uv = a.ensure_qimage("base", self.sprite)
            return np.array([self.row(0,uv[:4]),self.row(2)],np.float32)
        self.ctrl.build_gpu_instances = build
        self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=True)
        self.ctrl._compass_rows = lambda *_: [self.row(3,a.ensure_qimage("compass",self.sprite)[:4])]
        out=self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=False)
        self.assertEqual(len(calls),2)
        self.assertEqual(list(out[:,10]),[3.,0.,2.])
        self.assertEqual(self.ctrl._overworld_base_epoch,a.epoch)
        self.assertFalse(self.ctrl._atlas_retry_pending)

    def test_overcapacity_cooldown_never_presents_mixed_epoch(self):
        a = self.atlas
        calls = []
        def build(*args,**kwargs):
            calls.append(a.epoch)
            rows=[self.row(0,a.ensure_qimage(k,self.sprite)[:4]) for k in ("a","b","c")]
            return np.array(rows+[self.row(1)],np.float32)
        self.ctrl.build_gpu_instances = build
        out=self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=True)
        self.assertEqual(len(calls),2)
        self.assertEqual(list(out[:,10]),[1.])
        self.assertTrue(self.ctrl._atlas_retry_pending)
        self.assertIsNone(self.ctrl._overworld_base)
        self.assertFalse(self.ctrl._rendered_pois)
        self.assertEqual(self.ctrl._atlas_retry_after,101.)
        self.assertIsNone(self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=False))
        self.assertEqual(len(calls),2)
        self.clock[0]=100.5
        out=self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=True)
        self.assertEqual(len(calls),3)  # no repeated extra repack within cooldown
        self.assertEqual(list(out[:,10]),[1.])
        self.clock[0]=101.1
        self.ctrl._live_instances(self.baker,self.snap,800,600,rebuild=True)
        self.assertEqual(len(calls),5)

    def test_cache_epoch_invalidates_even_if_next_generation_nonempty(self):
        baker=self.Baker(self.atlas)
        baker._label_cache["old"]=(1,2,3,4)
        self.atlas.reset()
        self.atlas.ensure_qimage("new",self.sprite)
        baker.clear_on_atlas_reset()
        self.assertEqual(baker._label_cache,{})
        self.assertEqual(baker._cache_epoch,self.atlas.epoch)


if __name__ == "__main__":
    unittest.main()
