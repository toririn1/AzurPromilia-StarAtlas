from pathlib import Path
from tempfile import TemporaryDirectory
from dataclasses import replace
import unittest
from ap_map_overlay.alert_layout import DEFAULT, AlertLayout, load_layout, save_layout, positions, candidate_position
from ap_map_overlay.toast_display import alert_metrics

class AlertLayoutTests(unittest.TestCase):
    def test_default_and_persistence(self):
        with TemporaryDirectory() as td:
            p=Path(td)/"toast_layout.json"
            self.assertEqual(load_layout(p),DEFAULT)
            obj=AlertLayout(x=100,y=0,linked=False,toast_x=0,toast_y=100,size=147,opacity=33)
            save_layout(p,obj)
            self.assertEqual(load_layout(p),obj)
            with self.assertRaises(ValueError):save_layout(p,replace(obj,x=101))
            self.assertEqual(load_layout(p),obj)
            p.write_bytes(b"x"*1025)
            self.assertEqual(load_layout(p),DEFAULT)
    def test_geometry_bounds_and_linked_independent(self):
        for w,h,s in ((640,360,.85),(640,360,1.55),(1920,1080,1.),(3840,2160,1.55)):
            for size in (70,100,150):
                m=alert_metrics(w,h,s,size)
                width,font,pad,gap,icon,brief,detail,*_=m
                # Actual sprite heights conservatively approximate Qt line metrics.
                cand_h=max(brief,round(font*1.5)+4)
                toast_h=max(detail,round(font*1.5)*2+4)
                for x in (0,50,100):
                    for y in (0,29,100):
                        for linked in (True,False):
                            for nearby in (True,False):
                                cfg=AlertLayout(x=x,y=y,linked=linked,toast_x=x,toast_y=y,size=size)
                                sizes=[(width,toast_h)]*(1 if nearby else 2)
                                cx,cy=candidate_position(cfg,w,h,m,width,cand_h)
                                _,loc=positions(cfg,w,h,m,sizes,nearby=nearby)
                                self.assertTrue(0<=cx<=w-width and 0<=cy<=h-cand_h)
                                for tx,ty in loc:
                                    self.assertTrue(0<=tx<=w-width and 0<=ty<=h-toast_h,(w,h,size,cfg,tx,ty))
                                    if nearby:
                                        self.assertTrue(ty>=cy+cand_h or ty+toast_h<=cy or tx>=cx+width or tx+width<=cx,(w,h,cfg,cx,cy,tx,ty))
                                if len(loc)==2:self.assertTrue(loc[1][1]>=loc[0][1]+toast_h+gap)
    def test_default_legacy_center(self):
        m=alert_metrics(1920,1080,1.)
        cw,ch=200,36
        x,y=candidate_position(DEFAULT,1920,1080,m,cw,ch)
        self.assertEqual((x,y),(860,round(1080*.29)))
        _,loc=positions(DEFAULT,1920,1080,m,[(cw,ch)],nearby=True)
        self.assertEqual(loc[0],(860,m[-1]))
if __name__=="__main__":unittest.main()
