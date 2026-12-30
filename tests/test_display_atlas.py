"""Display map geometry, bounded decoding and color fallback."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtGui import QImage,QColor
from ap_map_overlay import display_atlas as atlas

def write(path,w,h,color):
    path.parent.mkdir(parents=True,exist_ok=True)
    img=QImage(w,h,QImage.Format.Format_RGB32)
    img.fill(QColor(color))
    assert img.save(str(path))

class DisplayAtlasTests(unittest.TestCase):
    def test_color_map_size_and_sources(self):
        for aid in (100000,101000,200000):
            img=atlas.load_display_atlas(aid,512)
            self.assertIsNotNone(img,aid)
            self.assertEqual(img.width(),img.height())
            self.assertLessEqual(img.width(),512)
            self.assertFalse(img.isGrayscale(),aid)
    def test_prefer_small_color_and_validate_square(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);raw=root/"raw";cache=raw/"maps"/"cache"
            d8=cache/"xysg_z7_d8.png";d2=cache/"xysg_z7_d2.png"
            ref=root/"native_atlas"/"100000"/"reference.jpg"
            write(d8,64,64,"#aa7733");write(d2,128,128,"#3366aa");write(ref,64,64,"#777777")
            with patch.object(atlas,"RAW_APBM_DIR",raw),patch.object(atlas,"resource_root",lambda:root):
                self.assertEqual(atlas.load_display_atlas(100000,32).pixelColor(0,0).name(),"#aa7733")
                self.assertEqual(atlas.load_display_atlas(100000,1400).pixelColor(0,0).name(),"#3366aa")
                write(d8,64,32,"#aa7733")
                self.assertEqual(atlas.load_display_atlas(100000,32).pixelColor(0,0).name(),"#3366aa")
                d2.unlink()
                self.assertTrue(atlas.load_display_atlas(100000,32).isGrayscale())
                self.assertIsNone(atlas.load_display_atlas(100000,4096))
    def test_village_never_uses_world_cache(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);raw=root/"raw"
            write(raw/"maps"/"cache"/"xll_z7_d8.png",64,64,"#ff0000")
            write(root/"native_atlas"/"200000"/"reference.jpg",64,64,"#777777")
            with patch.object(atlas,"RAW_APBM_DIR",raw),patch.object(atlas,"resource_root",lambda:root):
                self.assertTrue(atlas.load_display_atlas(200000,32).isGrayscale())

if __name__=="__main__":unittest.main()
