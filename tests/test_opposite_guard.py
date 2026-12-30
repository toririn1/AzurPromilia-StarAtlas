import os
import unittest
from unittest.mock import patch
from ap_map_overlay.star_compass import GuardedOriginalGpsHeading, relative_bearing

class OppositeGuardTest(unittest.TestCase):
    def create(self,flag):
        with patch.dict(os.environ,{"AP_ORIGINAL_OPPOSITE_GUARD":flag}):
            q=GuardedOriginalGpsHeading()
        q.update(0,0,1.0)
        for t in (1.14,1.25,1.36):q.update(None,0,t)
        self.assertTrue(q.actor_proxy)
        return q
    def test_transient_near_opposite_rejected(self):
        old,new=self.create("0"),self.create("1")
        for t in (1.5,1.61,1.72,1.83,1.94):
            for q in (old,new):q.update(180,0,t)
        self.assertGreater(abs(relative_bearing(old.angle,0)),90)
        self.assertLess(abs(relative_bearing(new.angle,0)),1)
        new.update(None,0,2.05)
        self.assertTrue(new.actor_proxy)
    def test_sustained_true_look_behind_accepted(self):
        q=self.create("1")
        for t in (1.5,1.61,1.72,1.83,1.94,2.05,2.16,2.27):
            q.update(180,0,t)
        self.assertFalse(q.actor_proxy)
        self.assertGreater(abs(relative_bearing(q.angle,0)),150)
    def test_non_opposite_remains_equivalent(self):
        old,new=self.create("0"),self.create("1")
        for t in (1.5,1.61,1.72,1.83,1.94,2.05):
            self.assertAlmostEqual(old.update(90,0,t),new.update(90,0,t))
    def test_same_source_turn_not_delayed(self):
        objs=[]
        for flag in ("0","1"):
            with patch.dict(os.environ,{"AP_ORIGINAL_OPPOSITE_GUARD":flag}):objs.append(GuardedOriginalGpsHeading())
        for t,raw in ((1.,0),(1.1,0),(1.2,180),(1.31,180),(1.42,180),(1.53,180),(1.64,180)):
            self.assertAlmostEqual(objs[0].update(raw,None,t),objs[1].update(raw,None,t))
if __name__=="__main__":unittest.main()
