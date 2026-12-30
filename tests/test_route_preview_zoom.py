import os,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QPointF,Qt,QPoint
from PyQt6.QtGui import QImage,QWheelEvent
from PyQt6.QtTest import QTest
from unittest.mock import patch
from types import SimpleNamespace as N
from ap_map_overlay.public_route_catalog_dialog import RouteSketch
from ap_map_overlay import route_catalog as rc

class PreviewZoomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.w=RouteSketch()
        self.w.resize(540,420)
        self.route={"region":100000,"coord_frame":rc.NATIVE,"strokes":[{"points":[[1000,1000],[1500,1500]]}]}
        self.entry={"region":100000,"coord_frame":rc.NATIVE,"vertices":2,"warnings":[],"provenance":{"geometry_status":"verified_exact"}}
        with patch("ap_map_overlay.public_route_catalog_dialog._read_preview_map",return_value=QImage(2048,2048,QImage.Format.Format_RGB32)) as load:
            self.w.set_route(self.route,self.entry)
            load.assert_called_once_with(100000,2048)
        self.w.show();self.app.processEvents()
        self.addCleanup(self.w.close)
    def test_wheel_anchor_and_fit(self):
        w=self.w;v=w._view;r=w._target_rect();a=r.center()+QPointF(30,15)
        u=(a.x()-r.left())/r.width();t=(a.y()-r.top())/r.height()
        old=(v[0]+u*v[2],v[1]+t*v[2])
        ev=QWheelEvent(a,w.mapToGlobal(a.toPoint()).toPointF(),QPoint(),QPoint(0,120),Qt.MouseButton.NoButton,Qt.KeyboardModifier.NoModifier,Qt.ScrollPhase.NoScrollPhase,False)
        QApplication.sendEvent(w,ev)
        n=w._view
        self.assertLess(n[2],v[2])
        self.assertAlmostEqual(old[0],n[0]+u*n[2])
        self.assertAlmostEqual(old[1],n[1]+t*n[2])
        self.assertGreater(w._icon_size(),26.)
        for _ in range(80):w.zoom(.8)
        self.assertGreaterEqual(w._view[2],128.)
        self.assertLessEqual(w._icon_size(),42.)
        w.fit();self.assertEqual(w._view,v)
    def test_drag_and_coverage_preserve_user_view(self):
        w=self.w;w.zoom(.5);v=w._view;pos=w._target_rect().center().toPoint()
        QTest.mousePress(w,Qt.MouseButton.LeftButton,pos=pos)
        QTest.mouseMove(w,pos+QPoint(30,20))
        QTest.mouseRelease(w,Qt.MouseButton.LeftButton,pos=pos+QPoint(30,20))
        self.assertNotEqual(w._view,v)
        self.assertEqual(w._view[2],v[2])
        moved=w._view
        db=N(areas={100000:N(projection=N(scale=1.0))},pois_by_area={100000:[]})
        self.assertEqual(w.set_coverage(db,"kibo",50),(0,True))
        self.assertEqual(w._view,moved)
        w.fit();self.assertEqual(w._view,w._fit_view)
        self.assertFalse(w.grab().isNull())
    def test_no_map_does_not_zoom(self):
        self.w.clear()
        self.assertFalse(self.w.zoom(.8))
