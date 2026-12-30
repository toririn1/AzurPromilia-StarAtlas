"""CPU offscreen app-window regression; no engine, game, capture or live state."""
import os
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from pathlib import Path
import unittest
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
from PyQt6.QtCore import Qt,QPoint
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication,QDialog,QWidget,QPushButton,QMessageBox
from ap_map_overlay.workspace_windows import configure_workspace,present_workspace
from ap_map_overlay.easy_route_dialog import EasyRouteDialog
from ap_map_overlay.easy_route_core import TargetGroup
from ap_map_overlay.database import MapProjection
from ap_map_overlay.route_list_resize import load_heights,load_point_style,DEFAULTS

class WorkspaceWindowsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def test_real_modeless_flags_and_maximize_restore(self):
        main=QWidget();main.resize(500,350);button=QPushButton("main",main)
        actions=[];button.clicked.connect(lambda:actions.append(1))
        main.show()
        dialog=QDialog()
        try:
            configure_workspace(dialog)
            present_workspace(dialog);self.app.processEvents()
            self.assertIsNone(dialog.parent())
            self.assertEqual(dialog.windowModality(),Qt.WindowModality.NonModal)
            flags=dialog.windowFlags()
            self.assertTrue(flags & Qt.WindowType.WindowMinimizeButtonHint)
            self.assertTrue(flags & Qt.WindowType.WindowMaximizeButtonHint)
            self.assertFalse(flags & Qt.WindowType.WindowStaysOnTopHint)
            button.click();self.assertEqual(actions,[1])
            dialog.showMaximized();self.app.processEvents();self.assertTrue(dialog.isMaximized())
            present_workspace(dialog);self.app.processEvents();self.assertTrue(dialog.isMaximized())
            dialog.showMinimized();self.app.processEvents()
            present_workspace(dialog);self.app.processEvents();self.assertFalse(dialog.isMinimized())
        finally:
            dialog.close();main.close()
    def test_builder_selected_draft_and_resizable_lists(self):
        scratch=Path(self.enterContext(TemporaryDirectory(prefix='route-list-grips-')))
        preferences=scratch/'sizes.json'
        self.enterContext(patch('ap_map_overlay.route_list_resize.preference_file',return_value=preferences))
        aid=100000
        area=SimpleNamespace(area_id=aid,projection=MapProjection(1000,1000,500,500,0,0,0),
                             boundary_z7=[(0,0),(1000,0),(1000,1000),(0,1000)])
        pts=[SimpleNamespace(id=f"p{i}",area_id=aid,category="chest",name="box",name_ko="보물상자",
                             world_x=float(i),world_z=0.,native_px=500.+i,native_py=500.,species=()) for i in range(2)]
        db=SimpleNamespace(areas={aid:area},pois_by_area={aid:pts},poi_by_id={p.id:p for p in pts},profile_revision=1)
        with patch("ap_map_overlay.flight_route_support.remembered_terrain",return_value=None),patch("ap_map_overlay.local_family_index.remembered_index",return_value=None),patch("ap_map_overlay.public_route_catalog_dialog._saved_index",return_value=""),patch("ap_map_overlay.easy_route_dialog._KiboThumbnails.group",return_value=None),patch("ap_map_overlay.easy_route_dialog._KiboThumbnails.point",return_value=None):
            dialog=EasyRouteDialog(None,db,None,None)
        main=QWidget();main.show()
        try:
            configure_workspace(dialog);dialog.resize(1080,900);present_workspace(dialog);self.app.processEvents()
            with patch.object(dialog,"_group_icon"),patch.object(dialog,"_point_icon"):
                dialog._add_group(TargetGroup("x","보물상자",("p0","p1")))
                self.assertEqual(dialog._ids(),["p0","p1"])
                dialog.title.setText("내 루트")
                old=dialog._draft_signature()
                self.assertEqual(set(dialog.list_fields),{"results","targets","points"})
                fields=dialog.list_fields
                def heights():return {key:field.list_widget.height() for key,field in fields.items()}
                self.assertEqual(heights(),DEFAULTS)
                for key,field in fields.items():
                    dialog._pane_by_key["search" if key=="results" else "options"].click()
                    self.app.processEvents()
                    self.assertEqual(field.top_grip.geometry().bottom()+1,field.list_widget.geometry().top())
                    self.assertEqual(field.list_widget.geometry().bottom()+1,field.bottom_grip.geometry().top())
                def drag(grip,dy):
                    search=grip.field.key=="results"
                    dialog._pane_by_key["search" if search else "options"].click()
                    scroll=dialog._left if search else dialog._options_scroll
                    scroll.ensureWidgetVisible(grip)
                    self.app.processEvents()
                    center=grip.rect().center()
                    dest=grip.mapToGlobal(center)+QPoint(0,dy)
                    QTest.mousePress(grip,Qt.MouseButton.LeftButton,pos=center)
                    QTest.mouseMove(grip,grip.mapFromGlobal(dest),delay=1)
                    self.app.processEvents()
                    QTest.mouseRelease(grip,Qt.MouseButton.LeftButton,pos=grip.mapFromGlobal(dest))
                    self.app.processEvents()
                for key,edge,dy,delta in (("results","bottom",72,72),("targets","top",-40,40),
                                          ("points","bottom",60,60),("results","top",30,-30)):
                    before=heights()
                    grip=getattr(fields[key],edge+"_grip")
                    self.assertEqual(grip.cursor().shape(),Qt.CursorShape.SizeVerCursor)
                    drag(grip,dy)
                    expected=dict(before);expected[key]+=delta
                    self.assertEqual(heights(),expected)
                    self.assertEqual(load_heights(preferences)[key],expected[key])
                sizes=heights()
                dialog.query.setText("x");self.app.processEvents()
                self.assertEqual(dialog._draft_signature(),old)
                self.assertEqual(heights(),sizes)
                self.assertTrue(dialog.map._icons)
                dialog.point_dots.click();self.assertFalse(dialog.map._icons)
                self.assertEqual(load_point_style(preferences),"dots")
                dialog.point_icons.click();self.assertTrue(dialog.map._icons)
                self.assertEqual(load_point_style(preferences),"icons")
                self.assertEqual(load_heights(preferences),sizes)
                dialog.resize(560,420);self.app.processEvents()
                self.assertEqual(heights(),sizes)
                self.assertGreater(dialog._left.verticalScrollBar().maximum(),0)
                grip=fields["targets"].bottom_grip
                dialog._pane_by_key["options"].click()
                dialog._options_scroll.ensureWidgetVisible(grip);self.app.processEvents()
                QTest.mouseDClick(grip,Qt.MouseButton.LeftButton,pos=grip.rect().center())
                self.app.processEvents()
                self.assertEqual(fields["targets"].list_widget.height(),DEFAULTS["targets"])
                self.assertEqual(load_heights(preferences)["targets"],DEFAULTS["targets"])
                dialog._pane_by_key["map"].click();self.app.processEvents()
                self.assertTrue(dialog.point_dots.isVisible())
                dialog.point_dots.click()
                with patch("ap_map_overlay.flight_route_support.remembered_terrain",return_value=None),patch("ap_map_overlay.local_family_index.remembered_index",return_value=None),patch("ap_map_overlay.public_route_catalog_dialog._saved_index",return_value=""):
                    reopened=EasyRouteDialog(None,db,None,None)
                try:
                    self.assertFalse(reopened.map._icons)
                    self.assertTrue(reopened.point_dots.isChecked())
                    self.assertEqual({key:field.height_value for key,field in reopened.list_fields.items()},heights())
                finally:
                    reopened.reject()
                dialog.showMinimized();self.app.processEvents();main.activateWindow()
                present_workspace(dialog);self.app.processEvents()
                self.assertEqual(dialog._draft_signature(),old)
                db.profile_revision=2
                with self.assertRaises(ValueError):dialog._check_profile()
            with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No):
                self.assertFalse(dialog.close());self.assertEqual(dialog._ids(),["p0","p1"])
            with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.Yes):
                self.assertTrue(dialog.close())
        finally:
            dialog.accept();main.close()
