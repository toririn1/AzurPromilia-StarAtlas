"""Completion feedback and safe fresh defaults. No capture, no game input."""
import os,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage,QColor
from PyQt6.QtCore import QPointF
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.native_map_dialog import AtlasCanvas
from ap_map_overlay.vision_engine import VisionEngine

class CompletionFeedback(unittest.TestCase):
    def test_fresh_defaults_and_explicit_preferences(self):
        with tempfile.TemporaryDirectory() as td:
            state=Path(td)/"progress.json"
            db=MapDatabase(state_file=state)
            self.assertTrue(db.hide_done);self.assertTrue(db.auto_verify_astraxiom)
            db.update_filters(hide_done=False,auto_verify_astraxiom=False)
            loaded=MapDatabase(state_file=state)
            self.assertFalse(loaded.hide_done);self.assertFalse(loaded.auto_verify_astraxiom)
    def test_melody_only_uses_positive_checkmark_branch(self):
        self.assertIn("astraxiom",VisionEngine._CHECKMARK_ONLY_CATS)
        self.assertNotIn("astraxiom",VisionEngine._ON_SPOT_ONLY_CATS)
    def test_done_marker_badge_has_explicit_green_check(self):
        self.app=QApplication.instance() or QApplication([]);self.app.setQuitOnLastWindowClosed(False)
        canvas=AtlasCanvas(None,lambda _:None);self.addCleanup(canvas.close)
        canvas.resize(320,240);canvas.aid=1;canvas.extent=100;canvas.span=100
        canvas.center=QPointF(50,50);canvas.image=QImage(100,100,QImage.Format.Format_ARGB32)
        canvas.image.fill(QColor("#101C26"));canvas.set_markers([("p",50,50,"done")])
        canvas.set_icons({"p":"fixture"},True)
        icon=QImage(24,24,QImage.Format.Format_ARGB32);icon.fill(QColor("#FFFFFF"))
        canvas.show();self.app.processEvents()
        with patch("ap_map_overlay.native_map_dialog._small_icon",return_value=icon):
            img=canvas.grab().toImage()
        center=canvas._screen(QPointF(50,50))
        colors=[img.pixelColor(int(center.x())+x,int(center.y())+y) for x in range(5,14) for y in range(5,14)]
        self.assertTrue(any(c.green()>c.red()+10 and c.green()>c.blue() for c in colors))
if __name__=="__main__":unittest.main()
