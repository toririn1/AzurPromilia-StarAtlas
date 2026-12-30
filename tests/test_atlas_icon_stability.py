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
    def test_clusters_count_all_markers_and_split_on_zoom(self):
        c=AtlasCanvas(None,lambda *_:None);self.addCleanup(c.close);c.resize(440,380);c.extent=4000;c.span=1200;c.center=QPointF(2000,2000)
        c.set_markers([("a",2000,2000,"undone"),("b",2010,2010,"undone"),("c",2050,2050,"undone")])
        c.set_icons({"a":"a","b":"b"},True)
        c._stable_icon_grid(c._rect())
        self.assertEqual(sum(c._icon_cluster_counts.values()),3)
        self.assertGreater(max(c._icon_cluster_counts.values()),1)
        c.span=80;c._stable_icon_grid(c._rect())
        self.assertEqual(len(c._icon_cluster_counts),3)
        self.assertEqual(set(c._icon_cluster_counts.values()),{1})
    def test_floating_rect_fills_without_stretch_and_roundtrips(self):
        c=AtlasCanvas(None,lambda *_:None);self.addCleanup(c.close)
        c.extent=4000;c.span=4000;c.center=QPointF(2000,2000)
        c.resize(600,320);c.set_fill_viewport(True)
        for w,h in ((600,320),(320,600),(446,415),(900,250)):
            c.resize(w,h);c._clamp()
            r=c._rect()
            self.assertEqual((r.width(),r.height()),(w-12,h-12))
            self.assertLessEqual(c._horizontal_span(),4000.000001)
            self.assertLessEqual(c._view_span(),4000.000001)
            q=c._native(r.center()+QPointF(10,15))
            self.assertLess((c._screen(q)-(r.center()+QPointF(10,15))).manhattanLength(),.00001)
        c.set_fill_viewport(False);self.assertLess(c._rect().width(),c.width()-12)
    def test_stable_rep_prefers_uncompleted_and_invalidates_on_filter(self):
        c=AtlasCanvas(None,lambda *a:None);self.addCleanup(c.close);c.resize(440,380);c.extent=4000;c.span=1200;c.center=QPointF(2000,2000)
        c.set_markers([("a",2000,2000,"done"),("b",2000,2000,"undone")]);c.set_icons({"a":"a","b":"b"},True)
        self.assertEqual([x[0] for x in c._stable_icon_grid(c._rect())],["b"])
        c.set_markers([("a",2000,2000,"done")]);self.assertEqual([x[0] for x in c._stable_icon_grid(c._rect())],["a"])

if __name__=="__main__":unittest.main()
