import os,unittest
from types import SimpleNamespace as N
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QImage
from ap_map_overlay import route_preview_inventory as inv,route_catalog as rc
from ap_map_overlay.public_route_catalog_dialog import RouteSketch

def point(i,species,x=100):
    return N(id=i,species=species,name="point",name_ko="후보",native_px=x,native_py=100,group_id="capturable_kibo",icon_rel="")

class KindInventoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.points=(point("1",("a","b","a")),point("2",("a",),200),point("3",("c",),300),point("4",(),400))
        self.db=N(_kibo_species={k:{"icon_url":k+".png"} for k in ("a","b","c")},kibo_display_label=lambda s:s.upper(),_collect_items={})
    def test_per_kind_counts_and_no_duplicate_locations(self):
        rows=inv.inventory(self.db,self.points,"kibo")
        self.assertEqual({k:n for k,_,n,_ in rows},{"a":2,"b":1,"c":1,inv.UNKNOWN_KIBO:1})
        self.assertEqual([p.id for p in inv.filtered_points(self.points,"kibo",{"a","b"})],["1","2"])
        self.assertEqual(inv.filtered_points(self.points,"kibo",set()),self.points)
    def test_sketch_filter_and_zoom(self):
        w=RouteSketch();w.resize(700,500)
        route={"region":100000,"coord_frame":rc.NATIVE,"strokes":[{"points":[[100,100],[500,500]]}]}
        entry={"region":100000,"coord_frame":rc.NATIVE,"vertices":2,"warnings":[],"provenance":{"geometry_status":"verified_exact"}}
        with patch("ap_map_overlay.public_route_catalog_dialog._read_preview_map",return_value=QImage(512,512,QImage.Format.Format_RGB32)):
            w.set_route(route,entry)
        with patch("ap_map_overlay.public_route_catalog_dialog.coverage.candidates",return_value=(self.points,50)),patch("ap_map_overlay.native_map_dialog._small_icon",return_value=QImage(24,24,QImage.Format.Format_ARGB32)):
            self.assertEqual(w.set_coverage(self.db,"kibo",50),(4,True))
            w.zoom(.7);view=w._view
            self.assertEqual(w.set_kind_filter({"a"}),2)
            self.assertEqual(w._marker_labels,("A","A"))
            self.assertEqual(w._view,view)
            self.assertEqual(w.set_kind_filter({"a","b"}),2)
            self.assertEqual(w.set_kind_filter(set()),4)
            self.assertEqual(w._view,view)
        w.close()
