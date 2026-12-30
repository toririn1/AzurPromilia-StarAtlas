import os,tempfile,unittest,json
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtGui import QImage,QColor
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import app_meta,route_catalog as rc,portable_catalog as pc
from ap_map_overlay.local_kibo_icons import local_icon_path

class PortableResourceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_relative_catalog_without_developer_path(self):
        with tempfile.TemporaryDirectory() as t:
            root=Path(t);state=root/"state";state.mkdir()
            catalog=root/"route_catalog";catalog.mkdir()
            idx,_=rc.build_index([])
            (catalog/"index.json").write_text(json.dumps(idx),encoding="utf8")
            bad=root/"bad";bad.mkdir();(bad/"index.json").write_text("invalid",encoding="utf8")
            with patch.object(app_meta,"state_dir",lambda:state),patch.object(app_meta,"resource_root",lambda:root),patch.dict(os.environ,{"AP_DEFAULT_ROUTE_CATALOG":str(bad/"index.json")}):
                self.assertEqual(pc.default_catalog_index(),str(catalog/"index.json"))
    def test_portable_user_supplied_icon_without_external_override(self):
        with tempfile.TemporaryDirectory() as t:
            state=Path(t);folder=state/"local_assets"/"kibo";folder.mkdir(parents=True)
            im=QImage(24,24,QImage.Format.Format_ARGB32);im.fill(QColor("#00FFAA"))
            self.assertTrue(im.save(str(folder/"500896.png")))
            with patch.object(app_meta,"state_dir",lambda:state),patch.dict(os.environ,{"AP_LOCAL_KIBO_ICON_DIR":""}):
                self.assertEqual(local_icon_path("500896"),(folder/"500896.png").resolve())
                self.assertIsNone(local_icon_path("500999"))
                self.assertIsNone(local_icon_path("../500896"))
                (folder/"500897.png").write_bytes(b"not png")
                self.assertIsNone(local_icon_path("500897"))
