"""Geometry-only regression: clipped minimaps must not be stretched.
Existing real HUD fixture tests full CPU vs full GPU ROI; no capture/atlas/GPU.
"""
import math
from pathlib import Path
import unittest
import cv2
import numpy as np
from ap_map_overlay.vision_engine import VisionEngine, locate_minimap_player_arrow

FIXTURE=Path(__file__).with_name("fixtures")/"real_minimap_rare_kibo_edge.jpg"

def full_roi_dims(w,h):
    scale=max(w/1920.,h/1080.)
    pad=max(0.,(w-h*(16./9.))*.5) if w/h>1.82 else 0.
    return min(w,max(64,math.ceil(pad+282*scale))),min(h,max(64,math.ceil(262*scale)))

class MinimapGeometry(unittest.TestCase):
    def setUp(self):
        self.eng=VisionEngine.__new__(VisionEngine)
    def test_partial_and_separate_terrain_vs_full(self):
        geom=(194.,123.5*4/3,4/3)
        fast=np.zeros((235,262,4),np.uint8)
        self.assertIsNone(self.eng._extract_minimap_137(fast,full_size=(2560,1440),mm_geom=geom))
        self.assertIsNone(self.eng._extract_minimap_full_246(fast,full_size=(2560,1440),mm_geom=geom))
        # Keep valid 137 terrain crop when only the larger disk is clipped.
        terrain_only=np.zeros((260,286,4),np.uint8)
        self.assertEqual(self.eng._extract_minimap_137(terrain_only,mm_geom=geom).shape,(137,137,3))
        self.assertIsNone(self.eng._extract_minimap_full_246(terrain_only,mm_geom=geom))
    def test_left_and_top_clipping_and_fallback(self):
        crop=np.zeros((300,400,3),np.uint8)
        for geom in ((30.,123.,1.),(145.,30.,1.)):
            self.assertIsNone(self.eng._extract_minimap_137(crop,mm_geom=geom))
            self.assertIsNone(self.eng._extract_minimap_full_246(crop,mm_geom=geom))
        tiny=np.zeros((180,190,3),np.uint8)
        self.assertIsNone(self.eng._extract_minimap_137(tiny,full_size=(1920,1080)))
        self.assertIsNone(self.eng._extract_minimap_full_246(tiny,full_size=(1920,1080)))
    def test_real_hud_scales_and_aspects_cpu_gpu_identical(self):
        im=cv2.imdecode(np.fromfile(FIXTURE,np.uint8),cv2.IMREAD_COLOR)
        self.assertEqual(im.shape,(282,330,3))
        # Original existing test_star_compass.py scales .75/1/1.35/1.5.
        # Non-16:9 cases use the same real HUD pasted at the equal-aspect
        # top-left anchor; they test geometry only, not actual game UI layout.
        cases=[(round(2560*s),round(1440*s),s) for s in (.75,1.,1.35,1.5)]
        cases += [(2560,1600,1.),(3440,1440,1.)]
        for w,h,s in cases:
            with self.subTest(viewport=(w,h),scale=s):
                res=cv2.resize(im,None,fx=s,fy=s,interpolation=cv2.INTER_AREA if s<1 else cv2.INTER_LINEAR)
                left,top=round(35*s),round(18*s)
                rw,rh=full_roi_dims(w,h)
                roi=np.zeros((rh,rw,4),np.uint8)
                roi[top:top+res.shape[0],left:left+res.shape[1],:3]=res
                frame=np.zeros((h,w,3),np.uint8)
                frame[:rh,:rw]=roi[:,:,:3]
                arrow=locate_minimap_player_arrow(roi,full_size=(w,h))
                self.assertIsNotNone(arrow)
                _,cx,cy,u=arrow
                geom=(cx,cy,u)
                for radius,sz,method in [(68.5,137,self.eng._extract_minimap_137),(92.,246,self.eng._extract_minimap_full_246)]:
                    x0,x1=round(cx-radius*u),round(cx+radius*u)
                    y0,y1=round(cy-radius*u),round(cy+radius*u)
                    self.assertTrue(0<=x0<x1<=rw and 0<=y0<y1<=rh)
                    raw=frame[y0:y1,x0:x1]
                    expected=cv2.resize(raw,(sz,sz),interpolation=cv2.INTER_AREA if raw.shape[0]>sz else cv2.INTER_LINEAR)
                    got_cpu=method(frame,mm_geom=geom)
                    got_gpu=method(roi,full_size=(w,h),mm_geom=geom)
                    np.testing.assert_array_equal(got_cpu,expected)
                    np.testing.assert_array_equal(got_gpu,expected)
if __name__=="__main__":unittest.main()
