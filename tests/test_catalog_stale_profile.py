"""Catalog stale profile recovery; real Qt actions and isolated local routes."""
import os,unittest,json
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QMessageBox
from PyQt6.QtCore import Qt
from PyQt6.QtTest import QTest
from ap_map_overlay import app_meta,ui_text_scale,public_route_catalog_dialog as catalog,route_catalog as rc,route_catalog_bookmarks as bookmarks
from ap_map_overlay import database,flight_route_support,local_family_index,route_catalog_metadata
import test_compact_home as home

class CatalogStale(unittest.TestCase):
    @classmethod
    def setUpClass(cls):home.CompactHomeTests.setUpClass.__func__(cls)
    def setUp(self):
        for module in (database,catalog,bookmarks,flight_route_support,local_family_index,route_catalog_metadata):
            self.enterContext(patch.object(module,'state_dir',side_effect=lambda:app_meta.state_dir()))
        home.CompactHomeTests.setUp(self)
    def click(self,w):
        self.assertTrue(w.isVisible() and w.isEnabled(),w.text())
        QTest.mouseClick(w,Qt.MouseButton.LeftButton);self.app.processEvents()
    def prepare(self,select=True):
        self.click(self.c.tasks['shiny'][0]);p=self.h._route_builder;self.addCleanup(p.accept)
        for i in range(p.matches.count()):
            g=p._groups[p.matches.item(i).data(Qt.ItemDataRole.UserRole)]
            if 2<=len(g.ids)<=20:break
        else:self.fail('no bounded target')
        p.resize(640,480);self.app.processEvents();p.matches.setCurrentRow(i)
        self.click(p.add_button);self.click(p.recommend_button);route=p._current_route();p.accept();self.app.processEvents()
        index,payload=rc.build_index([route]);folder=self.db.state_file.parent/'catalog';(folder/'routes').mkdir(parents=True,exist_ok=True)
        (folder/'index.json').write_text(json.dumps(index),encoding='utf8')
        for k,v in payload.items():(folder/'routes'/(k+'.json')).write_bytes(v)
        catalog._save_index(catalog._catalog_preference(),str(folder/'index.json'))
        self.click(self.c.library);d=self.h._route_catalog_dialog;self.addCleanup(d.accept)
        ui_text_scale.set_text_scale(int(os.environ.get("CATALOG_STALE_TEXT_SCALE","100")))
        self.app.processEvents();d._card_timer.stop();d.resize(850,610);self.app.processEvents();d._card_timer.stop();d._reflow_cards();d._load_card_page()
        row,_,button,_=d._cards[0]
        if select:self.click(button)
        return d,row['key'],button
    def assert_stale(self,d,before):
        self.assertEqual(self.gps.get_snapshot(),before)
        self.assertFalse(d.import_button.isEnabled())
        self.assertIn('프로필이 변경되었습니다',d.warning.text())
        self.assertIn('다시 열어',d.warning.text())
        self.assertEqual(d.close_button.objectName(),'catalogStart')
        self.assertTrue(d.close_button.isVisible() and d.close_button.isEnabled())
    def capture(self,d,name):
        output=os.environ.get("CATALOG_STALE_QA_OUTPUT")
        if output:
            out=Path(output);out.mkdir(parents=True,exist_ok=True)
            self.app.processEvents();self.assertTrue(d.grab().save(str(out/(name+".png"))))
    def test_profile_change_after_selection(self):
        d,key,_=self.prepare();before=self.gps.get_snapshot();self.assertTrue(d.import_button.isEnabled());self.db.profile_revision+=1
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Ok) as modal,patch.object(d,'_confirm_import',return_value=True) as confirm:
            self.click(d.import_button)
        self.capture(d,'stale');self.assert_stale(d,before);self.assertFalse(confirm.called);self.assertFalse(modal.called)
        d._select_key(key);self.assert_stale(d,before)
        d.search.setText('no match fixture');self.app.processEvents();self.assert_stale(d,before)
        self.db.profile_revision-=1;d.search.clear();self.app.processEvents();d._card_timer.stop();d._select_key(key);self.assert_stale(d,before)
    def test_profile_change_before_selection(self):
        d,key,button=self.prepare(select=False);before=self.gps.get_snapshot();self.db.profile_revision+=1
        self.click(button);self.capture(d,'stale-selection');self.assert_stale(d,before)
        self.assertTrue(d.export_button.isEnabled())
        self.assertTrue(d.preview_toggle.isEnabled())
        self.assertTrue(d.favorite_button.isEnabled())
        self.click(d.favorite_button)
        self.assertEqual(d.favorite_button.text(),"즐겨찾기 해제")
        self.click(d.favorite_button)
        self.assertEqual(d.favorite_button.text(),"즐겨찾기 추가")
        self.click(d.table_toggle)
        self.assertTrue(d.export_button.isVisible())
        if d._selected is None:d._select_key(key)
        self.assert_stale(d,before)
        target=self.db.state_file.parent/"stale-export.json"
        with patch.object(catalog.QFileDialog,"getSaveFileName",return_value=(str(target),"JSON")),patch.object(QMessageBox,"information",return_value=QMessageBox.StandardButton.Ok):
            self.click(d.export_button)
        self.assertEqual(json.loads(target.read_text(encoding="utf8")),d._selected)
        self.assert_stale(d,before)
        self.click(d.close_button)
        self.assertFalse(d.isVisible())
    def test_profile_change_during_confirmation(self):
        d,key,_=self.prepare();before=self.gps.get_snapshot()
        def switch(*a,**kw):self.db.profile_revision+=1;return True
        with patch.object(QMessageBox,'warning',return_value=QMessageBox.StandardButton.Ok) as modal,patch.object(d,'_confirm_import',side_effect=switch) as confirm:
            self.click(d.import_button)
        self.assert_stale(d,before);confirm.assert_called_once();self.assertFalse(modal.called)
    def test_ordinary_cancel_before_start(self):
        d,key,_=self.prepare();before=self.gps.get_snapshot()
        with patch.object(d,'_confirm_import',return_value=False):self.click(d.import_button)
        self.assertEqual(self.gps.get_snapshot(),before);self.assertTrue(d.import_button.isEnabled())
        with patch.object(d,'_confirm_import',return_value=True):self.click(d.import_button)
        self.assertTrue(self.gps.get_snapshot().waypoints)
