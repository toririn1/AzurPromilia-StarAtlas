"""Pure notification preference/event tests: no GUI, capture or GPU."""
from pathlib import Path
import tempfile
import unittest

from ap_map_overlay.toast_display import load_mode, save_mode, select_events, card_lines, alert_metrics, northup_wedge


class ToastDisplayTest(unittest.TestCase):
    def test_mode_persistence_and_bad_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "toast_display_mode.txt"
            self.assertEqual(load_mode(path), "brief")
            for mode in ("off", "detail", "brief"):
                save_mode(path, mode)
                self.assertEqual(load_mode(path), mode)
            with self.assertRaises(ValueError):
                save_mode(path, "invalid")
            self.assertEqual(load_mode(path), "brief")
            path.write_bytes(b"off" + b" " * 17)
            self.assertEqual(load_mode(path), "brief")

    def test_completion_priority_and_discovery_burst(self):
        a = {"kind": "verified_undone", "title":"미니맵 미완료 감지: 상자", "ts": 1}
        b = {"kind": "verified_undone", "title":"미니맵 미완료 감지: 우미", "ts": 2}
        c = {"kind": "estimated_done","title":"완료로 추정: 상자", "ts":3}
        d = {"kind": "gps_step","title":"다음 지점", "ts":4}
        self.assertEqual(select_events((a,b), "brief"), (a,))
        self.assertEqual(select_events((a,b,c,d), "brief"), (c,))
        self.assertEqual(select_events((a,b,c,d), "detail"), (c,d))
        self.assertEqual(select_events((a,b), "detail", hide_discoveries=True), ())
        self.assertEqual(select_events((a,b,c,d), "off"), ())
        self.assertEqual(card_lines(c, "brief", "R"), ("? 완료로 추정: 상자",))
        self.assertEqual(card_lines(a, "brief", "R"), ("◇ 근처 후보: 상자",))
        self.assertEqual(card_lines(d, "brief", "R"), ("➤ 다음 지점",))

    def test_compact_lanes_have_separate_bounded_slots(self):
        for w,h,s in ((640,360,.85),(1280,720,.85),(1920,1080,1.),(2560,1440,1.33),(3840,2160,1.55)):
            width,font,pad,gap,icon,brief,detail,y,toast_y=alert_metrics(w,h,s)
            self.assertLessEqual(width, min(round(w*.60),round(420*s)))
            self.assertGreaterEqual(font, 13)
            self.assertGreaterEqual(brief, 32)
            self.assertGreaterEqual(toast_y, y+detail+gap)
            self.assertLess(toast_y+detail*2+gap,h*.8)
            self.assertLess(icon,brief)

    def test_northup_wedge_all_eight_axes_and_invalid(self):
        import math
        for k in range(8):
            points=northup_wedge(k)
            self.assertEqual(len(points),3)
            x,y=points[0]
            self.assertAlmostEqual(x,.88*math.sin(math.radians(k*45)))
            self.assertAlmostEqual(y,-.88*math.cos(math.radians(k*45)))
        self.assertLess(northup_wedge(0)[0][1],0)
        self.assertGreater(northup_wedge(2)[0][0],0)
        self.assertGreater(northup_wedge(4)[0][1],0)
        self.assertLess(northup_wedge(6)[0][0],0)
        for v in (None,-1,8,True,1.2):
            self.assertEqual(northup_wedge(v),())

if __name__ == "__main__":
    unittest.main()
