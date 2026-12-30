"""Local owner-only icons and habitat display LOD (no game or network)."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage,QColor
from ap_map_overlay.local_kibo_icons import MISSING_IDS,PREFIX,local_icon_path,resolve_url
from ap_map_overlay.database import _kibo_species_info
from ap_map_overlay.native_map_dialog import _small_icon
from ap_map_overlay.kibo_render import _icon,habitat_sprite,place_habitat,habitat_cluster_cell
from ap_map_overlay.easy_route_dialog import _KiboThumbnails
from types import SimpleNamespace

class LocalIconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["icons-test"])
    def test_default_and_exact_local_path(self):
        with patch.dict(os.environ,{"AP_LOCAL_KIBO_ICON_DIR":""}):
            for name,pid in MISSING_IDS.items():
                self.assertEqual(_kibo_species_info(name,{})["icon_url"],"/assets/icon/kibo.png")
                self.assertIsNone(local_icon_path(pid))
        with TemporaryDirectory() as td:
            root=Path(td);image=QImage(96,96,QImage.Format.Format_ARGB32);image.fill(QColor("red"))
            for pid in MISSING_IDS.values():self.assertTrue(image.save(str(root/(pid+".png"))))
            with patch.dict(os.environ,{"AP_LOCAL_KIBO_ICON_DIR":td}):
                for name,pid in MISSING_IDS.items():
                    url=PREFIX+pid+".png"
                    info=_kibo_species_info(name,{})
                    self.assertEqual(info["icon_url"],url)
                    self.assertEqual(info["pixel_file"],pid+".png")
                    self.assertEqual(resolve_url(url),root/(pid+".png"))
                    self.assertFalse(_icon(url).isNull())
                    self.assertFalse(_small_icon(url).isNull())
                    self.assertFalse(_KiboThumbnails(SimpleNamespace()).by_name(name).isNull())
                    sprite,_,_=habitat_sprite(url,info["name_ko"],14,11,"undone",False)
                    self.assertFalse(sprite.isNull())
                for url in (PREFIX+"../500896.png",PREFIX+"500933.png",PREFIX+"500896.jpg",PREFIX+"C:/500896.png"):
                    self.assertIsNone(resolve_url(url))
        _small_icon.cache_clear();_icon.cache_clear();habitat_sprite.cache_clear()
    def test_invalid_png_or_unapproved_folder(self):
        with TemporaryDirectory() as td:
            root=Path(td);(root/"500896.png").write_bytes(b"fake"*16)
            with patch.dict(os.environ,{"AP_LOCAL_KIBO_ICON_DIR":td}):
                self.assertIsNone(local_icon_path("500896"))
        with patch.dict(os.environ,{"AP_LOCAL_KIBO_ICON_DIR":"C:\\Windows"}):
            self.assertIsNone(local_icon_path("500896"))

class HabitatLodTests(unittest.TestCase):
    def test_low_zoom_only_and_search(self):
        p={"species":("a",),"display_species":"a","species_filtered":True}
        self.assertEqual(habitat_cluster_cell(p,.4,1,2.5,False),160.)
        self.assertEqual(habitat_cluster_cell(p,.84,1,2.,False),128.)
        self.assertEqual(habitat_cluster_cell(p,.85,1,2.,False),0.)
        self.assertEqual(habitat_cluster_cell(p,.4,1,2.,True),0.)
        self.assertEqual(habitat_cluster_cell({"display_species":"herb"},.4,1,2.,False),0.)
    def test_dense_and_edge_offsets_bounded(self):
        import math
        occupied=set()
        for _ in range(100):
            dx,dy=place_habitat(occupied,200,200,110,48,55,18,8,8,(0,0,640,360))
            self.assertLessEqual(math.hypot(dx,dy),72.)
        for x,y in ((0,0),(639,359),(3,350)):
            dx,dy=place_habitat(set(),x,y,180,60,90,30,8,8,(0,0,640,360),max_offset=40.)
            self.assertLessEqual(math.hypot(dx,dy),40.)
if __name__=="__main__":unittest.main()
