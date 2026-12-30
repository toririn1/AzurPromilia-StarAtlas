import unittest
from ap_map_overlay.route_eta import estimate_route_time,summarize_estimate
class EtaSummaryTests(unittest.TestCase):
    def test_owner_example_midpoint_not_speed_midpoint(self):
        r=estimate_route_time(2108,33,4,speed_mps=(5,10),stop_seconds=(2,5),warp_seconds=(5,20),assumptions="illustrative")
        self.assertAlmostEqual(r["total_seconds"][0],296.8)
        self.assertAlmostEqual(r["total_seconds"][1],666.6)
        a=summarize_estimate(r)
        for measured,wanted in zip(a["representative_components"],(316.2,115.5,50.0)):
            self.assertAlmostEqual(measured,wanted)
        self.assertAlmostEqual(a["representative_seconds"],481.7)
        self.assertEqual(a["primary"],"약 8분 (예시)")
        self.assertEqual(a["breakdown"],"이동 5분 · 지점 2분 · 순간이동 50초")
        self.assertEqual(a["assumption_range"],"4~12분")
    def test_custom_exact_and_no_warp(self):
        a=summarize_estimate(estimate_route_time(1000,5,speed_mps=10,stop_seconds=2))
        self.assertEqual(a["representative_seconds"],110)
        self.assertEqual(a["primary"],"약 2분 (내 설정)")
        self.assertEqual(a["assumption_range"],"")
        self.assertNotIn("순간이동",a["breakdown"])
    def test_short_and_zero(self):
        a=summarize_estimate(estimate_route_time(0,1,stop_seconds=1))
        self.assertEqual(a["primary"],"10초 미만 (내 설정)")
        self.assertEqual(summarize_estimate(estimate_route_time(0,1,stop_seconds=0))["primary"],"약 0초 (내 설정)")
    def test_unknown_remains_unavailable(self):
        self.assertIsNone(summarize_estimate(estimate_route_time(None,1)))
        self.assertIsNone(summarize_estimate(estimate_route_time(100,2,repeats=3)))
    def test_user_advanced_range_outward(self):
        r=estimate_route_time(100,2,speed_mps=(5,10),stop_seconds=(0,2))
        a=summarize_estimate(r)
        self.assertEqual(a["assumption_range"],"10~30초")
        self.assertEqual(a["representative_seconds"],17)
