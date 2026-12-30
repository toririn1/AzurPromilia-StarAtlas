"""App-only geometry and preference tests; no capture, network, or GPU."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QRect, QSize
from PyQt6.QtWidgets import QApplication, QWidget
from ap_map_overlay import app_window_size as sizing


class AppWindowSizeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="atlas-window-size-")))
        self.pref = self.root / "ui_window_preferences.json"

    def test_sizes_in_logical_pixels(self):
        base = QSize(1000,660)
        self.assertEqual(sizing.wanted_client_size(base,"small"),QSize(920,607))
        self.assertEqual(sizing.wanted_client_size(base,"normal"),base)
        self.assertEqual(sizing.wanted_client_size(base,"large"),QSize(1250,825))
        self.assertEqual(sizing.wanted_client_size(base,"invalid"),base)

    def test_only_window_modes_are_remembered(self):
        self.assertEqual(sizing.load_size_modes(self.pref),{})
        self.assertTrue(sizing.remember_size_mode("main","large",self.pref))
        self.assertTrue(sizing.remember_size_mode("catalog","small",self.pref))
        before=self.pref.read_bytes()
        self.assertEqual(json.loads(before),{"main":"large","catalog":"small"})
        self.assertFalse(sizing.remember_size_mode("overlay","large",self.pref))
        self.assertFalse(sizing.remember_size_mode("main","bad",self.pref))
        self.assertEqual(self.pref.read_bytes(),before)
        self.assertEqual(list(self.root.iterdir()),[self.pref])

    def test_selector_initialization_and_explicit_event_only(self):
        w=QWidget()
        self.addCleanup(w.close)
        with patch.object(sizing,"_preference_file",return_value=self.pref), \
             patch.object(sizing,"resize_app_window") as resize:
            selector=sizing.make_size_selector(w,"main",QSize(1000,660))
            self.assertFalse(self.pref.exists())
            resize.assert_not_called()
            selector.setCurrentIndex(selector.findData("large"))
            resize.assert_not_called()  # view-only setCurrentIndex
            selector.activated[int].emit(selector.currentIndex())
            resize.assert_called_once_with(w,QSize(1000,660),"large")
            self.assertEqual(json.loads(self.pref.read_bytes()),{"main":"large"})
            other=sizing.make_size_selector(w,"catalog",QSize(850,610))
            self.assertEqual(other.currentData(),"large")
            self.assertEqual(json.loads(self.pref.read_bytes()),{"main":"large"})

    def test_visible_resize_stays_on_logical_screen(self):
        w=QWidget()
        w.setMinimumSize(100,100)
        w.resize(200,200)
        w.show()
        self.addCleanup(w.close)
        self.app.processEvents()
        sizing.resize_app_window(w,QSize(1000,660),"large")
        self.app.processEvents()
        work=w.screen().availableGeometry()
        self.assertLessEqual(w.frameGeometry().width(),work.width())
        self.assertLessEqual(w.frameGeometry().height(),work.height())
        self.assertTrue(work.contains(w.frameGeometry()))


if __name__ == "__main__":
    unittest.main()
