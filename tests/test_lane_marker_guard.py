"""Pure marker confidence trial, no game/capture/UI."""
import unittest
from ap_map_overlay.lane_marker_guard import LaneMarkerGuard, LaneObservation


class LaneMarkerGuardTests(unittest.TestCase):
    def setUp(self):
        self.g=LaneMarkerGuard()
        self.context=(1,"route-a",3)
        self.frame=0
        self.cross=lambda p,q:(q[0],20.)

    def observe(self, t, y, *, score=.8, focused=True, hwnd=1, context=None, frame=None, now=None):
        self.frame += 1
        obs=LaneObservation(t,score,self.frame if frame is None else frame,hwnd,(0,0,1920,1080),1,focused)
        return self.g.observe(self.context if context is None else context,(0.,y),abs(y),self.cross,obs,t if now is None else now)

    def test_outlier_duplicate_and_sustained_departure(self):
        self.assertIsNone(self.observe(1.,10.))
        self.assertIsNone(self.observe(1.1,31.))
        self.assertIsNone(self.observe(1.2,10.))
        self.assertIsNone(self.observe(1.3,28.))
        f=self.frame
        self.assertIsNone(self.observe(1.3,28.,frame=f,now=1.4))
        self.assertIsNone(self.observe(1.45,29.))
        self.assertEqual(self.observe(1.58,30.),(1,0.,20.))
        self.assertEqual(self.observe(1.68,15.),(1,0.,20.))
        self.assertIsNone(self.observe(1.81,15.))

    def test_weak_stale_focus_context_and_jump_reset(self):
        for reset in ("weak","stale","focus","window","route","jump"):
            with self.subTest(reset=reset):
                self.g.reset()
                self.observe(1.,10.)
                self.observe(1.1,30.)
                if reset=="weak": self.observe(1.2,30.,score=.53)
                elif reset=="stale": self.observe(1.2,30.,now=1.5)
                elif reset=="focus": self.observe(1.2,30.,focused=False)
                elif reset=="window": self.observe(1.2,30.,hwnd=2)
                elif reset=="route": self.observe(1.2,30.,context=(1,"route-b",3))
                else: self.observe(1.2,110.)
                self.assertIsNone(self.observe(1.35,30.))
                self.assertIsNone(self.observe(1.5,30.))

    def test_marker_expires_and_does_not_rearm_outside(self):
        self.observe(1.,10.)
        self.observe(1.1,30.)
        self.observe(1.25,31.)
        self.assertEqual(self.observe(1.39,32.),(1,0.,20.))
        self.assertIsNone(self.g.visible(1.65))
        self.assertIsNone(self.observe(1.7,30.))
        self.assertIsNone(self.observe(1.85,31.))
        self.assertIsNone(self.observe(2.,32.))


if __name__=="__main__":
    unittest.main()
