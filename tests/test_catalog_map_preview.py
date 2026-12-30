"""Pure catalog crop geometry checks; no application, capture or GPU."""
from copy import deepcopy
import unittest
from ap_map_overlay.public_route_catalog_dialog import _native_preview_viewport
from ap_map_overlay.route_catalog import NATIVE

def fixture(points, area=100000, frame=NATIVE):
    route={"region":area,"coord_frame":frame,"strokes":[{"points":points}]}
    entry={"region":area,"coord_frame":frame,"vertices":len(points)}
    return route,entry

class CatalogMapPreviewTests(unittest.TestCase):
    def test_padding_and_edges_do_not_change_coordinates(self):
        route,entry=fixture([[10,10],[400,100]])
        before=deepcopy(route)
        left,top,side,extent=_native_preview_viewport(route,entry)
        self.assertEqual((left,top,extent),(0.,0.,8192.))
        self.assertGreater(side,400)
        self.assertEqual(route,before)
    def test_fits_all_strokes_and_home_extent(self):
        route,entry=fixture([[100,200]],200000)
        route["strokes"].append({"points":[[1800,1900]]})
        entry["vertices"]=2
        left,top,side,extent=_native_preview_viewport(route,entry)
        self.assertEqual(extent,2048.)
        for stroke in route["strokes"]:
            for x,y in stroke["points"]:
                self.assertTrue(left<=x<=left+side and top<=y<=top+side)
        self.assertLessEqual(left+side,extent)
        self.assertLessEqual(top+side,extent)
    def test_unknown_out_of_bounds_nonfinite_or_wrong_count_is_not_mapped(self):
        for points,frame in (([[0,0]],"unknown"),([[-1,1]],NATIVE),([[8192,0]],NATIVE),([[float("nan"),0]],NATIVE)):
            self.assertIsNone(_native_preview_viewport(*fixture(points,frame=frame)))
        route,entry=fixture([[0,0]])
        entry["vertices"]=2
        self.assertIsNone(_native_preview_viewport(route,entry))
        entry["vertices"]=10001
        self.assertIsNone(_native_preview_viewport(route,entry))
        entry["vertices"]=1;entry["region"]=101000
        self.assertIsNone(_native_preview_viewport(route,entry))

if __name__=="__main__": unittest.main()
