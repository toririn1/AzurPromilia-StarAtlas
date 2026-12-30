"""Batch catalog requests and native browsing without live network or user state."""
import os, unittest
from unittest.mock import patch, Mock
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from ap_map_overlay import app_meta, workshop_cache as c, workshop_client as ws, route_catalog as rc
from ap_map_overlay import public_route_catalog_dialog as catalog, route_catalog_metadata as meta, route_catalog_bookmarks as bookmarks
from ap_map_overlay.workshop_cache_dialog import WorkshopSync
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from PyQt6.QtCore import Qt

def raw(rid):
    return {"route":{"id":rid,"area_id":100000,"title":"경로 "+rid,"author":"작성자","summary":"설명","tags":[],
                      "stops":[{"x":300,"y":300},{"x":310,"y":310}]}}
def listing(ids):
    return {"items":[{"id":rid,"area_id":100000,"stop_count":2,"downloads":0,"title":"경로 "+rid,
                    "author":"작성자","summary":"설명","area_name":"지역","tags":[]} for rid in ids],"total":len(ids),"has_more":False}
def make_catalog(parent,routes):
    parent.mkdir();(parent/"routes").mkdir()
    index,payloads=rc.build_index(routes)
    (parent/"index.json").write_bytes(rc._encode(index))
    for key,rawbytes in payloads.items():(parent/"routes"/(key+".json")).write_bytes(rawbytes)
    return parent/"index.json"

class BatchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="batch-test-")))
        self.enterContext(patch.dict(os.environ,{"AP_DISABLE_WORKSHOP":"0","AP_DEFAULT_ROUTE_CATALOG":""}))
        for m in (app_meta,catalog,meta,bookmarks):
            if hasattr(m,"state_dir"):self.enterContext(patch.object(m,"state_dir",return_value=self.root))
        self.enterContext(patch.object(ws,"_private_access",None))
        self.pref=ws.configure_private_access(self.root/"access.json")
        self.pref.select("public")
        self.db=SimpleNamespace(areas={})
        self.enterContext(patch.object(ws,"build_opener",side_effect=AssertionError("real network forbidden")))
    def test_batch_gets_once_skips_failures_and_cancels(self):
        calls=[]
        def get(db,rid,download=False):
            calls.append((rid,download))
            if rid=="b":raise OSError()
            return raw(rid)
        progress=[]
        with patch.object(ws,"fetch_route",side_effect=get):
            result=c.fetch_many(self.db,("a","a","b","c"),cancelled=lambda:len(calls)>=2,
                                progress=lambda d,t:progress.append((d,t)))
        self.assertEqual(calls,[("a",False),("b",False)])
        self.assertEqual((result["done"],result["total"],result["failed"]), (2,3,1))
        self.assertEqual([r["route_id"] for r in result["routes"]],["a"])
        self.assertEqual(progress,[(1,3),(2,3)])
    def test_real_button_reads_filtered_rows_and_saves_once(self):
        with patch.object(ws,"list_routes",return_value=listing(("a","b","c"))):c.refresh(self.db)
        with patch.object(ws,"fetch_route",side_effect=lambda db,rid,download=False:raw(rid)):
            old=c.fetch_selected(self.db,"a")
        oldpath=make_catalog(self.root/"old",[old])
        sync=WorkshopSync(self.db)
        d=catalog.PublicRouteCatalogDialog(None,workshop_sync=sync)
        d.open_index(oldpath);d.resize(1052,752);d.show();self.app.processEvents()
        self.addCleanup(d.close)
        self.assertTrue(d.batch_button.isVisible());self.assertTrue(d.merge_catalog_button.isVisible())
        self.assertIn("(2)",d.batch_button.text())
        d.search.setText("경로 b")
        self.assertIn("(1)",d.batch_button.text())
        with patch.object(sync,"details",return_value=True) as detail:
            QTest.mouseClick(d.batch_button,Qt.MouseButton.LeftButton)
            detail.assert_called_once_with(("b",))
        with patch.object(ws,"fetch_route",side_effect=lambda db,rid,download=False:raw(rid)):
            got=c.fetch_selected(self.db,"b")
        d._online_completed("batch",{"routes":[got],"failed":0,"total":1,"done":1},"")
        self.assertEqual(d.search.text(),"경로 b")
        self.assertEqual({v["route_id"] for v in d._index["entries"].values()},{"a","b"})
        self.assertEqual(len(list((self.root/"catalog_imports").glob("*/index.json"))),1)
        self.assertIn("저장 완료",d.online_status.text())
        d.search.clear()
        self.assertIn("(1)",d.batch_button.text())
        other=make_catalog(self.root/"other", [got])
        with patch.object(catalog.QFileDialog,"getOpenFileName",return_value=(str(other),"")):
            QTest.mouseClick(d.merge_catalog_button,Qt.MouseButton.LeftButton)
        self.assertEqual(len(list((self.root/"catalog_imports").glob("*/index.json"))),1)
        self.assertEqual({v["route_id"] for v in d._index["entries"].values()},{"a","b"})

if __name__=="__main__":unittest.main()
