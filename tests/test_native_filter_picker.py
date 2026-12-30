"""Offscreen, static map picker workflow, isolated progress and no capture/network."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QDialog, QMessageBox
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.native_filter_picker import NativeFilterPicker, edit_native_map_filter, filter_rows

class PickerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.temp=cls.enterClassContext(tempfile.TemporaryDirectory(prefix="atlas-native-filter-"))
        cls.db=MapDatabase(state_file=Path(cls.temp)/"progress.json")
    def setUp(self):
        self.db.update_filters(selected_kibo_species=[],selected_collect_items=[],active_groups=[])
    def _pick(self, dialog, raw, checked=True):
        item=next(dialog.list.item(i) for i in range(dialog.list.count()) if dialog.list.item(i).data(Qt.ItemDataRole.UserRole)==raw)
        item.setCheckState(Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked)
        self.app.processEvents()
    def test_species_exact_raw_and_region_selection_preserved(self):
        rows={r.raw:r for r in filter_rows(self.db,"kibo")}
        self.assertEqual(rows["小夜蝠"].label,"섀도우뱃")
        self.assertGreater(rows["小夜蝠"].count(100000),0)
        d=NativeFilterPicker(self.db,"kibo",[],initial_area=100000)
        d.search.setText("섀도우뱃"); self._pick(d,"小夜蝠")
        d.search.setText("플로톤"); self._pick(d,"小浮蝶")
        self.assertEqual(d.selected_values(),sorted(["小夜蝠","小浮蝶"]))
        d.area.setCurrentIndex(d.area.findData(101000))
        self.assertEqual(d.selected_values(),sorted(["小夜蝠","小浮蝶"]))
        self.assertIn("현재 목록에 없는 선택",d.count.text())
        self.assertEqual(self.db.get_filter_state()["selected_kibo_species"],[])
        d.reject()
    def test_collect_exact_raw_multi_apply_and_clear(self):
        rows={r.raw:r for r in filter_rows(self.db,"collect")}
        self.assertIn("토마토",rows["红茄"].label)
        self.assertEqual(rows["云棉"].label,"구름솜")
        before=self.db.get_filter_state()
        def choose(d):
            d.area.setCurrentIndex(0)
            d.search.setText("토마토"); self._pick(d,"红茄")
            d.search.setText("구름솜"); self._pick(d,"云棉")
            self.assertEqual(self.db.get_filter_state(),before)
            return QDialog.DialogCode.Accepted
        with patch.object(NativeFilterPicker,"exec",choose):
            self.assertTrue(edit_native_map_filter(None,self.db,"collect"))
        state=self.db.get_filter_state()
        self.assertEqual(state["selected_collect_items"],sorted(["红茄","云棉"]))
        self.assertEqual(state["selected_kibo_species"],[])
        self.assertIn("collect",state["active_groups"])
        def clear(d):
            d.clear_button.click()
            self.assertEqual(d.selected_values(),[])
            return QDialog.DialogCode.Accepted
        with patch.object(NativeFilterPicker,"exec",clear):
            self.assertTrue(edit_native_map_filter(None,self.db,"collect"))
        self.assertEqual(self.db.get_filter_state()["selected_collect_items"],[])
        self.assertNotIn("collect",self.db.get_filter_state()["active_groups"])
    def test_cancel_and_concurrent_edit(self):
        def cancel(d):
            d.search.setText("섀도우뱃"); self._pick(d,"小夜蝠")
            return QDialog.DialogCode.Rejected
        with patch.object(NativeFilterPicker,"exec",cancel):
            self.assertFalse(edit_native_map_filter(None,self.db,"kibo"))
        self.assertEqual(self.db.get_filter_state()["selected_kibo_species"],[])
        def conflict(d):
            d.search.setText("섀도우뱃"); self._pick(d,"小夜蝠")
            self.db.update_filters(selected_kibo_species=["小浮蝶"])
            return QDialog.DialogCode.Accepted
        with patch.object(NativeFilterPicker,"exec",conflict),patch.object(QMessageBox,"information") as msg:
            self.assertFalse(edit_native_map_filter(None,self.db,"kibo"))
            self.assertEqual(msg.call_count,1)
        self.assertEqual(self.db.get_filter_state()["selected_kibo_species"],["小浮蝶"])
    def test_species_map_filter_sync_uses_existing_setter(self):
        def select(d):
            d.search.setText("섀도우뱃");self._pick(d,"小夜蝠")
            d.search.setText("플로톤");self._pick(d,"小浮蝶")
            return QDialog.DialogCode.Accepted
        with patch.object(NativeFilterPicker,"exec",select):
            self.assertTrue(edit_native_map_filter(None,self.db,"kibo",100000))
        state=self.db.get_filter_state()
        self.assertEqual(state["selected_kibo_species"],sorted(["小夜蝠","小浮蝶"]))
        self.assertIn("capturable_kibo",state["active_groups"])
        pois=self.db.query_visible_pois(100000)
        self.assertTrue(pois)
        self.assertTrue(all(set(p["species"])&{"小夜蝠","小浮蝶"} for p in pois))
    def test_bulk_both_kinds_preserve_hidden_and_commit_once(self):
        for kind,count,key in (("kibo",153,"selected_kibo_species"),("collect",53,"selected_collect_items")):
            with self.subTest(kind=kind):
                rows=filter_rows(self.db,kind)
                self.assertEqual(len(rows),count)
                def choose(d):
                    d.area.setCurrentIndex(0)
                    self.assertEqual(d.select_visible_button.text(),f"전체 {count}종 선택")
                    d.select_visible_button.click()
                    all_raw={r.raw for r in rows}
                    self.assertEqual(d.selected,all_raw)
                    self.assertFalse(d.select_visible_button.isEnabled())
                    self.assertEqual(self.db.get_filter_state()[key],[])
                    d.area.setCurrentIndex(1)
                    shown=d._visible_values()
                    self.assertTrue(shown)
                    self.assertTrue(shown <= all_raw)
                    d.clear_visible_button.click()
                    self.assertEqual(d.selected,all_raw-shown)
                    d.select_visible_button.click()
                    self.assertEqual(d.selected,all_raw)
                    query=rows[0].label.split()[0]
                    d.search.setText(query)
                    shown=d._visible_values()
                    if not shown:
                        d.area.setCurrentIndex(0)
                        shown=d._visible_values()
                    self.assertTrue(shown)
                    self.assertLess(len(shown),count)
                    d.clear_visible_button.click()
                    self.assertEqual(d.selected,all_raw-shown)
                    d.select_visible_button.click()
                    self.assertEqual(d.selected,all_raw)
                    d.selected_only.setChecked(True)
                    self.assertEqual(d.select_visible_button.text(),"선택한 종류만 보는 중")
                    self.assertIn("추가 선택",d.count.text())
                    self.assertEqual(d.clear_visible_button.text(),"현재 목록 해제")
                    self.assertTrue(d.search.accessibleName() and d.list.accessibleName())
                    self.assertFalse(d.select_visible_button.isEnabled())
                    d.clear_visible_button.click()
                    self.assertEqual(d.selected,all_raw-shown)
                    d.selected_only.setChecked(False)
                    d.select_visible_button.click()
                    self.assertEqual(d.selected,all_raw)
                    d.search.setText("no-match-xyz")
                    self.assertFalse(d.select_visible_button.isEnabled())
                    self.assertFalse(d.clear_visible_button.isEnabled())
                    self.assertEqual(d.selected,all_raw)
                    d.clear_button.click()
                    self.assertEqual(d.selected,set())
                    d.area.setCurrentIndex(0); d.search.clear()
                    d.select_visible_button.click()
                    return QDialog.DialogCode.Accepted
                with patch.object(NativeFilterPicker,"exec",choose), patch.object(self.db,"update_filters",wraps=self.db.update_filters) as updater:
                    self.assertTrue(edit_native_map_filter(None,self.db,kind))
                    self.assertEqual(updater.call_count,1)
                self.assertEqual(set(self.db.get_filter_state()[key]),{r.raw for r in rows})

    def test_bulk_cancel_never_saves(self):
        before=self.db.get_filter_state()
        def cancel(d):
            d.select_visible_button.click()
            self.assertTrue(d.selected)
            return QDialog.DialogCode.Rejected
        with patch.object(NativeFilterPicker,"exec",cancel),patch.object(self.db,"update_filters",wraps=self.db.update_filters) as updater:
            self.assertFalse(edit_native_map_filter(None,self.db,"kibo"))
            self.assertEqual(updater.call_count,0)
        self.assertEqual(self.db.get_filter_state(),before)

if __name__=="__main__":unittest.main()
