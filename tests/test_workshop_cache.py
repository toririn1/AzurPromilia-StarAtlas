"""No real network. Public cache, opt-in and native dialog contract."""
import os,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from ap_map_overlay import workshop_cache as c, workshop_client as ws, app_meta
from ap_map_overlay.workshop_access import WorkshopAccess
from PyQt6.QtWidgets import QApplication
from ap_map_overlay.workshop_cache_dialog import WorkshopSync,WorkshopCacheDialog

def listing():
    return {"ok":True,"items":[{"id":"a","area_id":100000,"stop_count":2,"downloads":17,
             "title":"공개 경로","author":"작성자","summary":"설명","area_name":"지역","tags":["扫图"],
             "unexpected_private":"must not persist"}],"page":1,"limit":100,"total":1,"has_more":False}

class PublicCacheTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="public-cache-")))
        self.enterContext(patch.dict(os.environ,{"AP_DISABLE_WORKSHOP":"0"}))
        self.enterContext(patch.object(ws,"_private_access",None))
        self.enterContext(patch.object(app_meta,"state_dir",lambda:self.root))
        self.pref=ws.configure_private_access(self.root/"access.json")
        self.db=SimpleNamespace(areas={})
        self.enterContext(patch.object(ws,"build_opener",side_effect=AssertionError("real network forbidden")))
    def test_off_no_requests_and_startup_opt_in(self):
        with patch.object(ws,"list_routes") as request:
            with self.assertRaises(ValueError):c.refresh(self.db)
            with self.assertRaises(ValueError):self.pref.select_startup_refresh(True)
            self.pref.select("public")
            self.assertFalse(self.pref.startup_refresh)
            sync=WorkshopSync(self.db)
            with patch.object(sync,"refresh") as refresh:
                sync.startup();refresh.assert_not_called()
            self.pref.select_startup_refresh(True)
            self.assertTrue(WorkshopAccess(self.pref.path).startup_refresh)
            sync=WorkshopSync(self.db)
            with patch.object(sync,"refresh") as refresh:
                sync.startup();sync.startup();refresh.assert_called_once_with()
            self.pref.select("off")
            self.assertFalse(WorkshopAccess(self.pref.path).startup_refresh)
            request.assert_not_called()
    def test_one_get_cache_search_offline_and_failure_preserves(self):
        self.pref.select("public")
        with patch.object(ws,"list_routes",return_value=listing()) as request:
            got=c.refresh(self.db)
            request.assert_called_once_with(self.db,"all","all","","latest",1,100)
        self.assertEqual(c.load(),got)
        self.assertNotIn("unexpected_private",c.cache_path().read_text(encoding="utf8"))
        before=c.cache_path().read_bytes()
        with patch.object(ws,"list_routes",side_effect=OSError("offline")):
            with self.assertRaises(OSError):c.refresh(self.db)
        with patch.object(ws,"list_routes",return_value={"items":[],"total":-1,"has_more":False}):
            with self.assertRaises(ValueError):c.refresh(self.db)
        self.assertEqual(c.cache_path().read_bytes(),before)
        self.pref.select("off")
        with patch.object(ws,"list_routes") as request:
            sync=WorkshopSync(self.db);d=WorkshopCacheDialog(None,sync)
            d.show();self.app.processEvents()
            self.assertEqual(d.listing.count(),1)
            self.assertFalse(d.refresh_button.isEnabled())
            d.search.setText("not present");self.assertEqual(d.listing.count(),0)
            d.search.clear();self.assertEqual(d.listing.count(),1)
            d.sort.setCurrentIndex(1);self.assertEqual(d.listing.count(),1)
            d.listing.setCurrentRow(0)
            self.assertFalse(d.load_button.isEnabled())
            request.assert_not_called()
            d.reject();d.deleteLater();self.app.processEvents()
    def test_detail_get_only_stable_geometry_and_provenance(self):
        self.pref.select("share")
        raw={"route":{"id":"a","area_id":100000,"title":"경로","author":"작성자","summary":"설명","tags":["扫图"],
                      "stops":[{"x":300,"y":300},{"x":310,"y":310}]}}
        with patch.object(ws,"fetch_route",return_value=raw) as get:
            a=c.fetch_selected(self.db,"a");b=c.fetch_selected(self.db,"a")
            self.assertEqual(a["version"],b["version"])
            self.assertEqual(a["source"],"staratlas-workshop")
            self.assertEqual(a["strokes"][0]["points"],[[300,300],[310,310]])
            self.assertTrue(all(x.kwargs=={"download":False} for x in get.call_args_list))
        self.pref.select("off")
        with patch.object(ws,"fetch_route") as get:
            with self.assertRaises(ValueError):c.fetch_selected(self.db,"a")
            get.assert_not_called()
    def test_disable_env_and_revocation_keep_cache(self):
        self.pref.select("public")
        with patch.object(ws,"list_routes",return_value=listing()):c.refresh(self.db)
        before=c.cache_path().read_bytes()
        self.pref.select_startup_refresh(True)
        with patch.dict(os.environ,{"AP_DISABLE_WORKSHOP":"1"}):
            sync=WorkshopSync(self.db)
            with patch.object(sync,"refresh") as fn:sync.startup();fn.assert_not_called()
            with self.assertRaises(ValueError):c.refresh(self.db)
        def revoked(*_):
            self.pref.select("off")
            return listing()
        with patch.object(ws,"list_routes",side_effect=revoked):
            with self.assertRaises(ValueError):c.refresh(self.db)
        self.assertEqual(c.cache_path().read_bytes(),before)
    def test_no_overlap_and_refresh_signal(self):
        self.pref.select("public");sync=WorkshopSync(self.db)
        with patch("ap_map_overlay.workshop_cache_dialog.Thread") as thread:
            self.assertTrue(sync.refresh())
            self.assertFalse(sync.refresh());self.assertFalse(sync.detail("a"))
            thread.assert_called_once()
            sync._finished("list",{"version":1}, "")
            self.assertFalse(sync.busy)

    def test_exact_translation_and_one_selection(self):
        self.pref.select("public")
        raw=listing()
        raw["items"][0].update(title="扫图",summary="先传送")
        with patch.object(ws,"list_routes",return_value=raw):c.refresh(self.db)
        sync=WorkshopSync(self.db)
        from ap_map_overlay import public_route_catalog_dialog as catalog
        aliases={"a":{"title":["扫图","지역 순회"],"summary":["先传送","먼저 순간이동"]}}
        with patch.object(catalog,"_load_workshop_aliases",return_value=aliases),patch.object(sync,"detail",return_value=True) as detail:
            d=WorkshopCacheDialog(None,sync)
            d.show();self.app.processEvents()
            self.assertTrue(d.sketch.isVisible())
            self.assertIn("지역 순회",d.listing.item(0).text())
            self.assertEqual(d._title({"id":"a","title":"改名"}),"改名")
            d.search.setText("먼저 순간이동")
            self.assertEqual(d.listing.count(),1)
            detail.assert_not_called()
            d.listing.setCurrentRow(0)
            detail.assert_called_once_with("a")
            self.assertIn("먼저 순간이동",d.detail_label.text())
            self.assertIn("先传送",d.detail_label.toolTip())
            d.reject();d.deleteLater();self.app.processEvents()
