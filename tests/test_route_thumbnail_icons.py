"""Truthful route thumbnails: no game, network or external fetch."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as S
from unittest.mock import patch
import unittest
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage,QColor
from ap_map_overlay.easy_route_dialog import _KiboThumbnails
from ap_map_overlay.easy_route_core import TargetGroup
from ap_map_overlay.local_kibo_icons import local_portrait_path
from ap_map_overlay.native_map_dialog import _near_icon,_small_icon
from ap_map_overlay.database import _kibo_species_info

class RouteThumbnailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication(["thumbnail-test"])
    def test_verified_member_fallback_not_unrelated(self):
        point=S(species=("三角蜥","乐乐蛙"),category="capturable_kibo",name="compound")
        db=S(poi_by_id={"a":point},_kibo_species={})
        thumbs=_KiboThumbnails(db)
        with patch.dict(os.environ,{"AP_LOCAL_KIBO_PORTRAIT_DIR":"","AP_LOCAL_KIBO_ICON_DIR":""}):
            g=TargetGroup("local-family:500042:all","family",("a",),"",("500040","500041","500042"))
            self.assertIsNone(thumbs.by_id("500042"))
            self.assertIsNotNone(thumbs.group(g))
            self.assertIn("최종형 아님",thumbs.group_hint(g))
            unrelated=TargetGroup("local-family:999999:all","other",("a",),"",("999999",))
            self.assertIsNone(thumbs.group(unrelated))
    def test_multi_prioritizes_real_candidates_and_native_shape(self):
        names=("三角蜥","乐乐蛙")
        infos={n:{"icon_url":"/static/assets/kibo_pixels/"+pid+".png"} for n,pid in zip(names,("500041","500369"))}
        p=S(species=names,category="capturable_kibo",name="compound")
        db=S(poi_by_id={"a":p},_kibo_species=infos)
        pix=_KiboThumbnails(db).point(p)
        self.assertIsNotNone(pix);self.assertEqual((pix.width(),pix.height()),(32,26))
        urls=_near_icon(db,p);self.assertEqual(len(urls),2)
        composite=_small_icon(urls);self.assertIsNotNone(composite)
        self.assertEqual((composite.width(),composite.height()),(24,24))
    def test_portrait_whitelist_and_local_decode(self):
        with TemporaryDirectory() as td:
            root=Path(td);im=QImage(64,64,QImage.Format.Format_ARGB32);im.fill(QColor("blue"))
            if not im.save(str(root/"500042.webp")):self.skipTest("WebP encoder absent")
            (root/"999999.webp").write_bytes((root/"500042.webp").read_bytes())
            with patch.dict(os.environ,{"AP_LOCAL_KIBO_PORTRAIT_DIR":td}):
                self.assertEqual(local_portrait_path("500042"),root/"500042.webp")
                self.assertIsNone(local_portrait_path("999999"))
                self.assertIsNone(local_portrait_path("../500042"))
                self.assertIsNotNone(_KiboThumbnails(S()).by_id("500042"))
if __name__=="__main__":unittest.main()
