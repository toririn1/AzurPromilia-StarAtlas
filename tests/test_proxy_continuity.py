import unittest
from ap_map_overlay.proxy_continuity import ProxyContinuity

class ProxyContinuityTests(unittest.TestCase):
    def setUp(self):self.g=ProxyContinuity();self.k=("route",1)
    def obs(self,frame,heading,proxy=False,trusted=False,t=None,key=None):
        return self.g.observe(self.k if key is None else key,frame,heading,proxy,trusted,frame*.05 if t is None else t)
    def test_raw_turns_do_not_hold(self):
        self.assertFalse(self.obs(1,0,trusted=True))
        self.assertFalse(self.obs(2,150,trusted=True))
    def test_small_proxy_wrap_then_hold(self):
        self.obs(1,350,trusted=True)
        self.assertFalse(self.obs(2,5,proxy=True))
        self.assertTrue(self.obs(3,40,proxy=True))
        self.assertTrue(self.obs(4,70,proxy=True))
    def test_two_raw_observations_duration_and_coherence(self):
        self.obs(1,0,trusted=True)
        self.assertTrue(self.obs(2,80,proxy=True))
        self.assertTrue(self.obs(3,90,trusted=True))
        self.assertTrue(self.obs(3,90,trusted=True,t=.5))
        self.assertTrue(self.obs(4,120,trusted=True,t=.2))
        self.assertFalse(self.obs(5,113,trusted=True,t=.26))
    def test_disagreeing_raw_and_proxy_do_not_release(self):
        self.obs(1,0,trusted=True);self.obs(2,80,proxy=True)
        self.assertTrue(self.obs(3,90,trusted=True))
        self.assertTrue(self.obs(4,150,trusted=True,t=.26))
        self.assertTrue(self.obs(5,150,proxy=True,t=.4))
        self.assertTrue(self.obs(6,150,trusted=True,t=.5))
        self.assertFalse(self.obs(7,151,trusted=True,t=.63))
    def test_key_change_never_carries_hold(self):
        self.obs(1,0,trusted=True);self.obs(2,80,proxy=True)
        self.assertFalse(self.obs(3,85,proxy=True,key=("other",1)))
        self.assertTrue(self.obs(4,175,proxy=True,key=("other",1))) # new independent evidence
    def test_reset_and_no_anchor(self):
        self.assertFalse(self.obs(1,80,proxy=True))
        self.obs(2,0,trusted=True);self.assertTrue(self.obs(3,85,proxy=True))
        self.g.reset()
        self.assertFalse(self.obs(4,85,proxy=True))
    def test_proxy_only_and_raw_reacquire_without_anchor(self):
        self.assertFalse(self.obs(1,10,proxy=True))
        self.assertFalse(self.obs(2,30,proxy=True))
        self.assertTrue(self.obs(3,60,proxy=True))
        self.g.reset()
        self.assertFalse(self.obs(4,10,proxy=True))
        self.assertTrue(self.obs(5,70,trusted=True))
        self.assertTrue(self.obs(6,75,trusted=True,t=.30))
        self.assertFalse(self.obs(7,76,trusted=True,t=.37))
    def test_gap_cannot_complete_raw_run(self):
        self.obs(1,0,trusted=True);self.obs(2,85,proxy=True)
        self.assertTrue(self.obs(3,80,trusted=True,t=.2))
        self.assertTrue(self.obs(4,81,trusted=True,t=1.0))
        self.assertFalse(self.obs(5,82,trusted=True,t=1.12))
