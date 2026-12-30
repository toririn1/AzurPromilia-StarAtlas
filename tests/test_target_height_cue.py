from types import SimpleNamespace as S
import unittest
import numpy as np
from ap_map_overlay.guide_terrain import HeightGrid,SOURCES
from ap_map_overlay.target_height_cue import exact_anchor,previous_leg,ground_reference,surface_hint,Surface
def poi(pid,y,area=100000):
    return S(id=pid,area_id=area,world_x=0.,world_y=y,world_z=0.,native_px=12.,native_py=20.)
class HeightCueTests(unittest.TestCase):
    def test_exact_only(self):
        ps={"a":poi("a",100)}
        self.assertIsNone(exact_anchor(None,100000,ps,native_xy=(12,20)))
        self.assertIsNone(exact_anchor("a",101000,ps))
        self.assertIsNone(exact_anchor("a",100000,ps,native_xy=(12.2,20)))
        self.assertEqual(exact_anchor("a",100000,ps,native_xy=(12,20)).y,100)
    def test_static_leg_warp_and_threshold(self):
        ps={x:poi(x,y) for x,y in (("a",100),("b",136),("c",105))}
        a,b,c=[exact_anchor(x,100000,ps) for x in ("a","b","c")]
        self.assertEqual(previous_leg(b,a).delta_m,36)
        self.assertEqual(previous_leg(a,b).relation,"below")
        self.assertFalse(previous_leg(c,a).relative_text)
        self.assertFalse(previous_leg(b,a,warp_crossing=True).relative_text)
        self.assertFalse(previous_leg(b,None).relative_text)
    def test_surface_preloaded_pinned_and_neighborhood(self):
        ps={"a":poi("a",55)}
        a=exact_anchor("a",100000,ps)
        grid=HeightGrid(np.full((5,5),32768,np.uint16),(0.,0.,100.,100.,0.),(0.,20.),SOURCES[100000][1])
        ref=ground_reference(100000,0,0,grid)
        self.assertIsNotNone(ref)
        self.assertTrue(surface_hint(a,ref,at_target=True).relative_text)
        self.assertIn("추정",surface_hint(a,ref).relative_text)
        self.assertFalse(surface_hint(a,ref,multilayer_unknown=True).relative_text)
        self.assertIsNone(ground_reference(101000,0,0,grid))
        self.assertIsNone(ground_reference(100000,-50,0,grid))
    def test_surface_fail_closed(self):
        a=exact_anchor("a",100000,{"a":poi("a",55)})
        revision=SOURCES[100000][1]
        for s in (Surface(100000,revision,30,0,40),Surface(100000,revision,50,45,55),
                  Surface(100000,revision,-150,-150,-150),Surface(101000,revision,0,0,0),
                  Surface(100000,"unverified",0,0,0),None):
            self.assertFalse(surface_hint(a,s).relative_text)
if __name__=="__main__":unittest.main()
