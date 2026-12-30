"""F9 atlas marker selection stays fixed during real canvas motion, no game input."""
import os,unittest
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtCore import QPointF
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QApplication
from ap_map_overlay.native_map_dialog import AtlasCanvas

class Stability(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def test_world_anchored_representatives_and_bound(self):
        c=AtlasCanvas(None,lambda *a:None);self.addCleanup(c.close);c.resize(440,380);c.extent=4000;c.span=1200;c.center=QPointF(2000,2000)
        rows=[(f"{x}:{y}",x,y,"undone") for x in range(100,3900,40) for y in range(100,3900,40)]
        c.set_markers(rows);c.set_icons({p:"/assets/icon/kibo.png" for p,*_ in rows},True,(p for p,*_ in rows))
        c.set_cluster_icons(True);r=c._rect();grid=c._stable_icon_grid(r);first={pid for pid,_,_ in c._visible_stable_icons(r)};self.assertTrue(first);self.assertLessEqual(len(first),400)
        for dx in range(1,121,3):
            c.center=QPointF(2000+dx,2000+dx/2)
            self.assertIs(c._stable_icon_grid(r),grid)
            visible={pid for pid,_,_ in c._visible_stable_icons(r)}
            self.assertLessEqual(len(visible),400)
            # Any previously represented point still within the visible world rect remains.
            for pid in first:
                q,_=c.markers[pid]
                if r.contains(c._screen(q)):self.assertIn(pid,visible)
        c.span=800;self.assertIsNot(c._stable_icon_grid(c._rect()),grid)
    def test_clusters_count_all_markers_and_split_on_zoom(self):
        c=AtlasCanvas(None,lambda *_:None);self.addCleanup(c.close);c.resize(440,380);c.extent=4000;c.span=1200;c.center=QPointF(2000,2000)
        c.set_markers([("a",2000,2000,"undone"),("b",2010,2010,"undone"),("c",2050,2050,"undone")])
        c.set_icons({"a":"a","b":"a"},True,("a","b"))
        c.set_cluster_icons(True);c._stable_icon_grid(c._rect())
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
    def test_landmarks_never_merge_with_resources_and_toggle_all(self):
        c=AtlasCanvas(None,lambda *a:None);self.addCleanup(c.close);c.resize(440,380);c.extent=4000;c.span=1200;c.center=QPointF(2000,2000)
        rows=[("plantA",2000,2000,"undone"),("plantB",2001,2001,"undone"),("otherPlant",2000,2000,"undone"),("vista",2000,2000,"undone"),("chest",2000,2000,"undone"),("donePlant",2000,2000,"done")]
        c.set_markers(rows);c.set_icons({"plantA":"a","plantB":"a","otherPlant":"b","vista":"v","chest":"c","donePlant":"a"},True,("plantA","plantB","otherPlant","donePlant"))
        c.set_cluster_icons(True);grid=c._stable_icon_grid(c._rect());ids=[x[0] for x in grid]
        self.assertEqual(len(ids),5)
        self.assertEqual(sum(c._icon_cluster_counts.values()),6)
        self.assertEqual(ids[-2:],["vista","chest"])
        self.assertEqual(c._icon_cluster_counts["otherPlant"],1)
        self.assertEqual(c._icon_cluster_counts["donePlant"],1)
        c.set_cluster_icons(False)
        self.assertEqual(len(c._stable_icon_grid(c._rect())),6)
        self.assertEqual(set(c._icon_cluster_counts.values()),{1})

    def test_static_overview_layer_reused_on_pan_and_invalidated(self):
        c=AtlasCanvas(None,lambda *a:None);self.addCleanup(c.close);c.resize(440,380)
        c.extent=4000;c.span=2400;c.center=QPointF(2000,2000)
        c.image=QImage(400,400,QImage.Format.Format_RGB32);c.image.fill(0)
        c.set_markers([("plant",2000,2000,"undone"),("vista",2010,2010,"undone")])
        c.set_icons({"plant":"","vista":""},True,("plant",))
        c.show();self.app.processEvents();c.grab();layer=c._icon_layer
        self.assertIsNotNone(layer);self.assertLessEqual(layer.sizeInBytes(),1536*1536*4)
        c.center=QPointF(2020,2030);c.grab();self.assertIs(c._icon_layer,layer)
        c.set_markers([("vista",2010,2010,"done")]);c.grab();self.assertIsNot(c._icon_layer,layer)
        c.span=100;c.grab();self.assertIsNone(c._icon_layer)
        c.span=2400;c.grab();self.assertIsNotNone(c._icon_layer)
        c.hide();self.assertIsNone(c._icon_layer)

if __name__=="__main__":unittest.main()
