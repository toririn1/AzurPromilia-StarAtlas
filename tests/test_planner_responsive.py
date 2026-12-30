"""Lightweight real Qt planner regression; no live game, network or profile."""
import os
from pathlib import Path
from unittest.mock import patch, Mock
import unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import Qt, QRect, QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMessageBox, QFileDialog
from ap_map_overlay import app_meta, ui_text_scale, public_route_catalog_dialog as catalog
from ap_map_overlay.easy_route_dialog import EasyRouteDialog
import test_compact_home as fixture


class PlannerResponsiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture.CompactHomeTests.setUpClass.__func__(cls)

    def setUp(self):
        # These modules bind state_dir at import; follow the fixture's
        # temporary directory even when this suite runs by itself.
        for mod in ("database","public_route_catalog_dialog","flight_route_support","local_family_index",
                    "route_catalog_bookmarks","route_catalog_metadata"):
            self.enterContext(patch("ap_map_overlay."+mod+".state_dir",side_effect=lambda:app_meta.state_dir()))
        fixture.CompactHomeTests.setUp(self)

    def click(self,w):
        self.assertTrue(w.isVisible() and w.isEnabled(),w.accessibleName() or w.text())
        QTest.mouseClick(w,Qt.MouseButton.LeftButton)
        self.app.processEvents()

    def shot(self,p,name):
        output=os.environ.get("PLANNER_QA_OUTPUT")
        if output:
            out=Path(output);out.mkdir(parents=True,exist_ok=True)
            self.assertTrue(p.grab().save(str(out/(name+".png"))))

    def check_buttons(self,p,widgets):
        for w in widgets:
            self.assertTrue(w.isVisible(),w.text())
            self.assertGreaterEqual(w.height(),w.fontMetrics().height()+4,w.text())
            self.assertGreaterEqual(w.width(),w.fontMetrics().horizontalAdvance(w.text())+4,w.text())
        for w in (p.recommend_button,p.start_button,p.save_button,p.close_button):
            self.assertTrue(p.rect().contains(QRect(w.mapTo(p,QPoint()),w.size())),w.text())

    def test_small_first_click_keyboard_map_and_resize(self):
        ui_text_scale.set_text_scale(150)
        self.click(self.c.tasks["shiny"][0])
        p=self.h._route_builder
        self.assertIsInstance(p,EasyRouteDialog)
        self.addCleanup(p.accept)
        p.resize(640,480);self.app.processEvents()
        self.assertEqual((p.width(),p.height()),(640,480))
        self.assertEqual(p._left.horizontalScrollBar().maximum(),0)
        self.check_buttons(p,[p.add_button,p.public_button,*p._pane_by_key.values()])
        self.shot(p,"initial")
        p.query.setFocus()
        p.query.setText("이")
        self.app.processEvents()
        query=p.query.text()
        self.assertGreater(p.matches.count(),1)
        QTest.keyClick(p.query,Qt.Key.Key_Tab)
        self.assertTrue(p.list_fields["results"].top_grip.hasFocus())
        QTest.keyClick(p.list_fields["results"].top_grip,Qt.Key.Key_Tab)
        self.assertTrue(p.matches.hasFocus())
        # Exact non-first real group selected by key press, not an injected model edit.
        for i in range(1,p.matches.count()):
            group=p._groups[p.matches.item(i).data(Qt.ItemDataRole.UserRole)]
            if 2<=len(group.ids)<=40:break
        else:self.fail("no suitable real target")
        p.matches.setCurrentRow(i-1)
        QTest.keyClick(p.matches,Qt.Key.Key_Down)
        item=p.matches.currentItem()
        self.assertEqual(item.data(Qt.ItemDataRole.UserRole),group.key)
        QTest.keyClick(p.matches,Qt.Key.Key_Tab)
        self.assertTrue(p.list_fields["results"].bottom_grip.hasFocus())
        QTest.keyClick(p.list_fields["results"].bottom_grip,Qt.Key.Key_Tab)
        self.assertTrue(p.add_button.hasFocus())
        QTest.keyClick(p.add_button,Qt.Key.Key_Space)
        self.app.processEvents()
        ids=tuple(p._ids())
        self.assertEqual(set(ids),set(group.ids))
        self.assertEqual(p.recommend_button.objectName(),"aiPrimary")
        self.shot(p,"added")
        self.click(p._pane_by_key["options"])
        self.assertTrue(p.targets.isVisible())
        p.targets.setCurrentRow(0);p.points_list.setCurrentRow(0)
        pid=p.points_list.currentItem().data(Qt.ItemDataRole.UserRole)
        p._options_scroll.ensureWidgetVisible(p.toggle_point);self.app.processEvents()
        self.click(p.toggle_point)
        self.assertIn(pid,p._excluded)
        self.assertEqual(p.points_list.currentItem().data(Qt.ItemDataRole.UserRole),pid)
        self.click(p.toggle_point)
        self.assertEqual(tuple(p._ids()),ids)
        self.shot(p,"options")
        self.click(p._pane_by_key["map"])
        self.check_buttons(p,[p.map_fit,p.map_full,p.point_icons,p.point_dots,p.map_plus,p.map_minus])
        self.assertGreaterEqual(p.map.height(),220)
        self.assertIsNotNone(p.map._image)
        self.click(p.point_dots);self.assertFalse(p.map._icons)
        self.click(p.point_icons);self.assertTrue(p.map._icons)
        self.click(p.map_plus);self.assertIsNotNone(p.map._view)
        self.click(p.map_fit);self.assertIsNone(p.map._view)
        self.click(p._pane_by_key["search"])
        self.assertEqual(p.matches.currentItem().data(Qt.ItemDataRole.UserRole),group.key)
        p.query.setFocus()
        p.resize(1080,750);self.app.processEvents()
        self.assertTrue(p._right.isVisible() and p.query.hasFocus())
        p.split.setSizes([430,600]);self.app.processEvents();sizes=p.split.sizes()
        self.shot(p,"wide")
        p.resize(640,480);self.app.processEvents()
        self.assertTrue(p.query.hasFocus())
        p.resize(1080,750);self.app.processEvents()
        self.assertEqual(p.split.sizes(),sizes)
        p.resize(640,480);self.app.processEvents()
        self.assertEqual(tuple(p._ids()),ids)
        self.assertEqual(p.query.text(),query)
        self.assertEqual(p.matches.currentItem().data(Qt.ItemDataRole.UserRole),group.key)
        self.click(p.recommend_button)
        self.assertEqual(set(p._rec["ids"]),set(ids))
        self.assertTrue(p.start_button.isEnabled())
        self.assertEqual(p.start_button.objectName(),"aiPrimary")
        self.assertTrue(p._pane_by_key["map"].isChecked())
        self.shot(p,"recommendation")
        p.resize(560,420);self.app.processEvents()
        self.assertEqual((p.width(),p.height()),(560,420))
        self.check_buttons(p,[p.map_fit,p.map_full,p.point_dots,p.point_icons,p.start_button])
        self.assertEqual(p._right.horizontalScrollBar().maximum(),0)
        self.shot(p,"minimum-map")
        self.click(p._pane_by_key["search"])
        self.check_buttons(p,[p.add_button,p.public_button,p.recent_draft_button])
        self.assertEqual(p._left.horizontalScrollBar().maximum(),0)
        self.shot(p,"minimum-search")
        ui_text_scale.set_text_scale(100);self.app.processEvents()
        p.resize(640,480);self.app.processEvents()
        self.check_buttons(p,[p.add_button,p.public_button,p.start_button])
        self.shot(p,"text100")

    def test_save_restore_cancel_error_and_isolated_guidance(self):
        ui_text_scale.set_text_scale(150)
        p=EasyRouteDialog(None,self.db,None,None,gps=self.gps,on_open_catalog=Mock())
        p.resize(560,420);p.show();self.app.processEvents()
        # Offscreen screen placement may clamp the initial show at high DPR.
        p.resize(560,420);self.app.processEvents()
        self.addCleanup(p.accept)
        p.goal.setCurrentIndex(p.goal.findData("shiny"))
        # choose bounded real group
        for i in range(p.matches.count()):
            g=p._groups[p.matches.item(i).data(Qt.ItemDataRole.UserRole)]
            if 2<=len(g.ids)<=20:break
        else:self.fail("no real group")
        p.matches.setCurrentRow(i);self.click(p.add_button)
        original_ids=tuple(p._ids())
        with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No) as confirm:
            self.click(p.close_button)
            confirm.assert_called_once()
        self.assertTrue(p.isVisible());self.assertEqual(tuple(p._ids()),original_ids)
        self.click(p.public_button)
        p._on_open_catalog.assert_called_once()
        self.assertEqual(tuple(p._ids()),original_ids)
        self.click(p.recommend_button)
        route=p._current_route()
        self.assertTrue(p.recent_draft_button.isVisible())
        # Cancelled chooser leaves the draft and all saved lists untouched.
        with patch("ap_map_overlay.easy_route_dialog.choose_snapshot_parent",return_value=""):
            self.click(p.save_button)
        self.assertIsNone(p.saved_index)
        self.assertEqual(p._current_route(now=route["provenance"]["retrieved_at"]),route)
        # Actual immutable catalog snapshot under the isolated fixture folder.
        folder=self.db.state_file.parent/"save-test";folder.mkdir()
        with patch("ap_map_overlay.easy_route_dialog.choose_snapshot_parent",return_value=str(folder)):
            self.click(p.save_button)
        self.assertTrue(p.saved_index.is_file(),p.status.text())
        self.assertFalse(p.save_button.isEnabled())
        self.assertTrue(p._feedback_scroll.isVisible())
        self.shot(p,"saved")
        self.click(p.close_button)
        self.assertFalse(p.isVisible())
        q=EasyRouteDialog(None,self.db,None,None,gps=self.gps)
        q.resize(560,420);q.show();self.app.processEvents()
        # Offscreen screen placement may clamp the initial show at high DPR.
        q.resize(560,420);self.app.processEvents()
        self.addCleanup(q.accept)
        self.click(q.recent_draft_button)
        self.assertEqual(q._current_route(now=route["provenance"]["retrieved_at"]),route)
        self.assertTrue(q._pane_by_key["map"].isChecked())
        self.assertEqual(tuple(q._ids()),original_ids)
        self.shot(q,"restored")
        # Explicit error while map is hidden is not a hover-only message.
        self.click(q._pane_by_key["search"])
        with patch.object(q,"_check_profile",side_effect=ValueError("프로필이 변경되었습니다. 다시 열어 주세요.")):
            self.click(q.save_button)
        self.assertTrue(q._feedback_scroll.isVisible())
        self.assertIn("프로필",q._feedback.text())
        self.assertEqual((q.width(),q.height()),(560,420))
        self.check_buttons(q,[q.add_button,q.public_button,q.start_button])
        self.shot(q,"error")
        # The GPS store here is the test's own F: state, not real game progress.
        before=self.gps.get_snapshot()
        with patch.object(catalog,"confirm_route_dialog",return_value=True):
            self.click(q.start_button)
        active=self.gps.get_snapshot()
        self.assertNotEqual(active,before)
        self.assertEqual(len(active.waypoints),len(route["provenance"]["selected_poi_ids"]))
        self.assertFalse(q.isVisible())
        # Replacing existing isolated guidance can be cancelled without mutation.
        z=EasyRouteDialog(None,self.db,None,None,gps=self.gps)
        z.resize(640,480);z.show();self.app.processEvents()
        # Offscreen screen placement may clamp the initial show at high DPR.
        z.resize(640,480);self.app.processEvents()
        self.addCleanup(z.accept)
        self.click(z.recent_draft_button)
        with patch.object(catalog,"confirm_route_dialog",return_value=False) as confirm:
            self.click(z.start_button)
            confirm.assert_called_once()
        self.assertEqual(self.gps.get_snapshot(),active)
        self.assertTrue(z.isVisible())
