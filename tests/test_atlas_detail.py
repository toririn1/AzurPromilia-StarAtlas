"""Offscreen F9 detail decode tests; no live application state."""
import os, unittest, time
from concurrent.futures import Future
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import native_map_dialog as m
from ap_map_overlay.display_atlas import load_detail_atlas, load_display_atlas

def img(edge):
    i=QImage(edge,edge,QImage.Format.Format_RGB32);i.fill(0xff224466);return i

class DetailTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.c=m.AtlasCanvas(None,lambda _:None);self.c.resize(800,600)
        self.addCleanup(self.c.close)
        self.enterContext(patch.object(m,"load_display_atlas",side_effect=lambda _:img(2048)))
        self.c.region(100000,8192);self.c.show();self.app.processEvents()
        self.c._detail_timer.stop()
    def service(self):
        self.c._detail_timer.stop();self.c._service_detail();self.c._detail_timer.stop()
    def test_density_and_cache_pan_zoom(self):
        c=self.c;future=Future()
        with patch.object(m,"_submit_detail",return_value=future) as submit:
            self.service();submit.assert_not_called()
            c.zoom(.2);self.service();submit.assert_called_once_with(100000)
            point=QPointF(4100,4200);screen=c._screen(point);center=QPointF(c.center);span=c.span
            future.set_result(img(4096));self.service()
            self.assertEqual(c._detail_image.width(),4096)
            self.assertEqual(c.center,center);self.assertEqual(c.span,span);self.assertEqual(c._screen(point),screen)
            c.center+=QPointF(10,10);self.service();c.fit();self.service();c.zoom(.2);self.service()
            self.assertEqual(submit.call_count,1)
    def test_dpi_threshold(self):
        c=self.c;c.span=3000
        with patch.object(m.AtlasCanvas,"devicePixelRatioF",return_value=1.):self.assertFalse(c._wants_detail())
        with patch.object(m.AtlasCanvas,"devicePixelRatioF",return_value=1.5):self.assertTrue(c._wants_detail())
    def test_stale_region_and_close(self):
        c=self.c;old=Future();old.set_running_or_notify_cancel();new=Future()
        with patch.object(m,"_submit_detail",side_effect=[old,new]) as submit:
            c.zoom(.2);self.service();c.region(101000,8192);old.set_result(img(4096))
            self.assertIsNone(c._detail_future);self.assertIsNone(c._detail_image)
            c.zoom(.2);self.service();self.assertEqual(submit.call_count,2)
            new.set_running_or_notify_cancel();c.hide();new.set_result(img(4096))
            self.assertIsNone(c._detail_future);self.assertIsNone(c._detail_image);self.assertFalse(c._detail_timer.isActive())
    def test_village_failure_and_cancel(self):
        c=self.c;f=Future()
        with patch.object(m,"_submit_detail",return_value=f) as submit:
            c.region(200000,8192);c.zoom(.02);self.service();submit.assert_not_called()
            c.region(100000,8192);c.zoom(.2);self.service();f.set_result(None);self.service()
            self.assertTrue(c._detail_failed);self.service();self.assertEqual(submit.call_count,1)
            c.clear_cache();self.assertIsNone(c.image);self.assertFalse(c._detail_failed)
    def test_zoom_out_before_completion(self):
        c=self.c;f=Future()
        with patch.object(m,"_submit_detail",return_value=f):
            c.zoom(.2);self.service();c.fit();f.set_result(img(4096));self.service()
            self.assertIsNone(c._detail_image)
    def test_real_async_decode(self):
        c=self.c;c.zoom(.2);self.service()
        end=time.monotonic()+8
        while c._detail_image is None and time.monotonic()<end:
            time.sleep(.04);self.app.processEvents()
        self.assertIsNotNone(c._detail_image)
        self.assertEqual(c._detail_image.width(),4096)
        c.hide();self.assertIsNone(c._detail_image)
    def test_assets(self):
        self.assertEqual(load_detail_atlas(101000).width(),4096)
        self.assertIsNone(load_detail_atlas(200000))
        self.assertIsNone(load_display_atlas(100000,4096))

if __name__=="__main__":unittest.main()
