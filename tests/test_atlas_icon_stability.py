"""F9 atlas marker selection stays fixed during real canvas motion, no game input."""
import os,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication
from ap_map_overlay.native_map_dialog import AtlasCanvas,_ICON_LIMIT

class Stability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_world_anchored_representatives_and_bound(self):
        c=AtlasCanvas(None,lambda *a:None);self.addCleanup(c.close);c.resize(440,380);c.extent=4000;c.span=1200;c.center=QPointF(2000,2000)
        rows=[(f"{x}:{y}",x,y,"undone") for x in range(100,3900,40) for y in range(100,3900,40)]
        c.set_markers(rows);c.set_icons({p:"/assets/icon/kibo.png" for p,*_ in rows},True)
        r=c._rect();grid=c._stable_icon_grid(r);first={pid for pid,_,_ in c._visible_stable_icons(r)};self.assertTrue(first);self.assertLessEqual(len(first),_ICON_LIMIT)
        for dx in range(1,121,3):
            c.center=QPointF(2000+dx,2000+dx/2)
            self.assertIs(c._stable_icon_grid(r),grid)
            visible={pid for pid,_,_ in c._visible_stable_icons(r)}
            self.assertLessEqual(len(visible),_ICON_LIMIT)
            # Any previously represented point still within the visible world rect remains.
            for pid in first:
                q,_=c.markers[pid]
                if r.contains(c._screen(q)):self.assertIn(pid,visible)
        c.span=800;self.assertIsNot(c._stable_icon_grid(c._rect()),grid)
    def test_stable_rep_prefers_uncompleted_and_invalidates_on_filter(self):
        c=AtlasCanvas(None,lambda *a:None);self.addCleanup(c.close);c.resize(440,380);c.extent=4000;c.span=1200;c.center=QPointF(2000,2000)
        c.set_markers([("a",2000,2000,"done"),("b",2000,2000,"undone")]);c.set_icons({"a":"a","b":"b"},True)
        self.assertEqual([x[0] for x in c._stable_icon_grid(c._rect())],["b"])
        c.set_markers([("a",2000,2000,"done")]);self.assertEqual([x[0] for x in c._stable_icon_grid(c._rect())],["a"])

if __name__=="__main__":unittest.main()
