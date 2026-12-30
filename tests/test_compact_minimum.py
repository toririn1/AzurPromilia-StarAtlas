"""Compact home minimum-size regression: real Qt, synthetic routes and state."""
from pathlib import Path
import os,unittest
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import QPoint,QRect
from ap_map_overlay import app_meta,ui_text_scale,database,flight_route_support,local_family_index,route_catalog_metadata
from ap_map_overlay import public_route_catalog_dialog as catalog,route_catalog_bookmarks as bookmarks
import test_compact_home as home

class Minimum(unittest.TestCase):
 @classmethod
 def setUpClass(cls):home.CompactHomeTests.setUpClass.__func__(cls)
 def setUp(self):
    for module in (database,catalog,bookmarks,flight_route_support,local_family_index,route_catalog_metadata):
        self.enterContext(patch.object(module,"state_dir",side_effect=lambda:app_meta.state_dir()))
    home.CompactHomeTests.setUp(self)
 def test_minimum(self):
    h,c=self.h,self.c
    key,_=next(iter(h.daily_quick_choices.values()))
    self.gps.load_preset_route(*key)
    h.refresh();self.app.processEvents()
    for mode in ("active","recent"):
        if mode=="recent":c.stop.click();self.app.processEvents()
        before=self.gps.get_snapshot()
        minimum_heights=[]
        for scale in (100,150,100):
            ui_text_scale.set_text_scale(scale);self.app.processEvents()
            h.resize(360,300);self.app.processEvents()
            print(mode,scale,"actual",h.size(),"minimum",h.minimumSize(),"hint",h.minimumSizeHint(),"card",c.current.size(),"scroll",c.scroll.geometry(),"footer",c.records.geometry(),flush=True)
            output=os.environ.get("COMPACT_MINIMUM_QA_OUTPUT")
            if output:
                out=Path(output);out.mkdir(parents=True,exist_ok=True)
                self.assertTrue(h.grab().save(str(out/f"{mode}-{scale}.png")))
            minimum_heights.append(h.minimumHeight())
            with self.subTest(mode=mode,scale=scale):
                self.assertGreaterEqual(c.current_kind.height(),c.current_kind.fontMetrics().height())
                self.assertGreaterEqual(c.route_title.height(),max(c.route_title.fontMetrics().height(),c.route_title.heightForWidth(c.route_title.width())))
                self.assertGreaterEqual(c.number.height(),c.number.fontMetrics().height())
                self.assertLess(c.scroll.geometry().bottom(),c.records.geometry().top())
                for w in (c.resume,c.pause,c.stop):
                    if w.isVisible():
                        self.assertTrue(c.current.rect().contains(QRect(w.mapTo(c.current,QPoint()),w.size())))
                        self.assertGreaterEqual(w.height(),w.fontMetrics().height()+4)
            self.assertEqual(self.gps.get_snapshot(),before)
        self.assertGreater(minimum_heights[1],minimum_heights[0])
        self.assertEqual(minimum_heights[2],minimum_heights[0])
        h.resize(520,650);self.app.processEvents()
        self.assertEqual((h.width(),h.height()),(520,650))
        h.refresh();self.app.processEvents()
        self.assertEqual((h.width(),h.height()),(520,650))
        self.assertEqual(self.gps.get_snapshot(),before)
