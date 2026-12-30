"""Logical work-area placement tests; only synthetic offscreen widgets."""
import os
import unittest
os.environ["QT_QPA_PLATFORM"] = "offscreen"

from PyQt6.QtCore import QRect, QSize
from PyQt6.QtWidgets import QApplication, QWidget

from ap_map_overlay.window_recovery import choose_work_area, fit_frame, _accessible, install_window_recovery


class GeometryTests(unittest.TestCase):
    def test_100_125_150_logical_dpi(self):
        for scale in (1,1.25,1.5):
            with self.subTest(scale=scale):
                # Qt gives logical pixels after the platform's DPI conversion.
                work=QRect(0,0,round(1920/scale),round(1040/scale))
                frame=QRect(1700,920,1000,660)
                got=fit_frame(frame,work,QSize(920,600))
                self.assertTrue(work.contains(got))
                self.assertEqual(got.size(),QSize(1000,660))
                self.assertEqual(fit_frame(got,work,QSize(920,600)),got)

    def test_negative_origin_and_taskbar(self):
        work=QRect(-1536,40,1536,824)
        got=fit_frame(QRect(-1700,-100,850,610),work)
        self.assertTrue(work.contains(got))
        self.assertEqual(got,QRect(-1536,40,850,610))

    def test_removed_monitor_falls_back_to_surviving_primary(self):
        old=QRect(-1700,80,1000,660)
        left=QRect(-1920,0,1920,1040)
        primary=QRect(0,0,1920,1040)
        self.assertEqual(choose_work_area(old,[primary,left],primary),left)
        chosen=choose_work_area(old,[primary],primary)
        self.assertEqual(chosen,primary)
        self.assertFalse(_accessible(old,[primary]))
        self.assertTrue(primary.contains(fit_frame(old,chosen)))

    def test_intentional_spanning_still_reachable(self):
        areas=[QRect(-1000,0,1000,800),QRect(0,0,1000,800)]
        frame=QRect(-400,80,850,610)
        self.assertTrue(_accessible(frame,areas))
        self.assertEqual(choose_work_area(frame,areas,areas[0]),areas[1])

    def test_tiny_work_area_bounds(self):
        tiny=QRect(0,0,880,480)
        got=fit_frame(QRect(0,0,1000,660),tiny,QSize(920,600))
        self.assertTrue(tiny.contains(got))
        self.assertEqual(got.size(),tiny.size())
        self.assertIsNone(choose_work_area(got,[]))


class OffscreenTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def test_recovery_one_shot_respects_explicit_resize_and_no_activation(self):
        w=QWidget()
        self.addCleanup(w.close)
        w.setMinimumSize(280,180)
        w.resize(400,300)
        w.move(-10000,-10000)
        recovery=install_window_recovery(w)
        self.assertTrue(recovery._scheduled.isSingleShot())
        w.show()
        for _ in range(4):
            self.app.processEvents()
        available=w.screen().availableGeometry()
        self.assertTrue(available.contains(w.frameGeometry()),str(w.frameGeometry()))
        self.assertFalse(recovery._scheduled.isActive())
        w.resize(350,240)
        w.move(available.x()+25,available.y()+25)
        self.app.processEvents()
        expected=QRect(w.frameGeometry())
        recovery._screen_changed()
        for _ in range(4):
            self.app.processEvents()
        self.assertEqual(w.frameGeometry(),expected)
        self.assertFalse(recovery._scheduled.isActive())
        w.hide()
        self.app.processEvents()
        recovery._screen_changed()
        self.assertFalse(recovery._scheduled.isActive())


if __name__=="__main__":
    unittest.main()
