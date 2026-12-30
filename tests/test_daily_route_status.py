"""Pure daily route status tests; no live display, files, or game input."""
from types import SimpleNamespace as P
import unittest
from ap_map_overlay.daily_route_status import daily_route_summary, daily_area_manual_count


class DailyRouteStatusTests(unittest.TestCase):
    def test_cursor_and_manual_are_independent(self):
        pois = {"a":P(category="daily_chest",area_id=1), "b":P(category="daily_chest",area_id=1),
                "other":P(category="daily_chest",area_id=1)}
        route = P(waypoints=[P(poi_id="a"),P(poi_id="b"),P(poi_id="a")],active_idx=3,area_id=1)
        records = {"a":{"source":"manual_hotkey"}, "b":{"source":"auto_minimap"}, "other":{"source":"manual"}}
        self.assertEqual(daily_route_summary(route,pois,records),(3,3,1,2))
        route.active_idx=0
        self.assertEqual(daily_route_summary(route,pois,records),(0,3,1,2))
        self.assertEqual(daily_route_summary(route,pois,{}),(0,3,0,2))
        records["b"]["source"]="manual"
        self.assertEqual(daily_route_summary(route,pois,records),(0,3,2,2))

    def test_unknown_mixed_region_and_empty_fail_closed(self):
        route=P(waypoints=[P(poi_id="a")],active_idx=0,area_id=1)
        for pois in ({},{"a":P(category="chest",area_id=1)},{"a":P(category="daily_chest",area_id=2)}):
            self.assertIsNone(daily_route_summary(route,pois,{}))
        route.waypoints=[]
        self.assertIsNone(daily_route_summary(route,{},{}))


    def test_coordinate_only_route_counts_independent_area_records(self):
        route=P(waypoints=[P(poi_id=None)]*108,active_idx=65,area_id=1)
        pois={"a":P(category="daily_chest",area_id=1),"b":P(category="daily_chest",area_id=1),
              "c":P(category="daily_chest",area_id=2),"d":P(category="chest",area_id=1)}
        records={"a":{"source":"manual_hotkey"},"b":{"source":"auto_minimap"},"c":{"source":"manual"},
                 "d":{"source":"manual"},"unknown":{"source":"manual"}}
        self.assertIsNone(daily_route_summary(route,pois,records))
        self.assertEqual(daily_area_manual_count(1,pois,records),1)
        route.active_idx=0
        self.assertEqual(daily_area_manual_count(1,pois,records),1)
        self.assertEqual(daily_area_manual_count(2,pois,records),1)
        self.assertEqual(daily_area_manual_count(1,pois,{}),0)

if __name__ == "__main__":
    unittest.main()
