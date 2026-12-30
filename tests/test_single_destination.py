"""Static coordinate-only native destination payload, no capture or user state."""
from types import SimpleNamespace as S
import unittest
from ap_map_overlay.native_map_dialog import _single_destination_payload
from ap_map_overlay.route_catalog import validate

class SingleDestinationPayloadTests(unittest.TestCase):
    def setUp(self):
        self.p=S(id="exact",area_id=100000,native_px=50.125,native_py=51.75,
                 world_x=20.,world_z=21.,name="raw",name_ko="정확 지점",species=())
        area=S(area_id=100000,projection=S(width=100,height=100),boundary_z7=((0,0),(100,0),(100,100),(0,100)))
        self.db=S(areas={100000:area},poi_by_id={"exact":self.p})
    def test_exact_single_coordinate_no_completion_association(self):
        route=_single_destination_payload(self.db,"exact",100000)
        self.assertEqual(validate(route)["vertices"],1)
        self.assertEqual(route["strokes"][0]["points"],[[50.125,51.75]])
        self.assertFalse(route["strokes"][0]["closed"])
        self.assertNotIn("poi_ids",route["strokes"][0])
        self.assertEqual(route["provenance"]["selected_poi_ids"],["exact"])
        self.assertEqual(route["name"],"정확 지점")
    def test_outside_wrong_area_and_missing_refused(self):
        with self.assertRaises(ValueError):_single_destination_payload(self.db,"unknown",100000)
        with self.assertRaises(ValueError):_single_destination_payload(self.db,"exact",101000)
        self.p.native_px=101.
        with self.assertRaises(ValueError):_single_destination_payload(self.db,"exact",100000)
if __name__=="__main__":unittest.main()