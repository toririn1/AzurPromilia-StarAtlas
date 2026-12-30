"""CPU-only renderer mock checks; no D3D or game capture."""
import unittest
from types import SimpleNamespace as NS
from PyQt6.QtWidgets import QApplication
from ap_map_overlay.gpu_overlay_controller import D3D11FrameLockedOverlay as Render, bigmap_edge_safe_rect

class Baker:
    def __init__(self):
        self.calls=[];self.atlas=NS(entries={})
    def bake_custom_pill(self,key,image):
        self.calls.append(("edge",key[1],key[2],key[3]))
        result=(1.,2.,3.,4.,image.width(),image.height())
        self.atlas.entries[key]=result
        return result
    def get_gps_waypoint_badge(self,n,state,r):
        self.calls.append(("badge",n,state,r))
        return (1.,2.,3.,4.,2*r,2*r,r)
    def get_marker(self,*args):
        self.calls.append(("marker",*args))
        return (1.,2.,3.,4.,40,40,20,20)
    def get_label(self,text,style,font_px,pill_card=False):
        self.calls.append(("label",text,style,font_px,pill_card))
        return (1.,2.,3.,4.,130,30)

class BigMapTargetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def render(self,point,warp=None,paused=False,completed=False,known=True,width=640.,height=360.,right=480.,scale=1.):
        target=NS(npx=point[0],npy=point[1],wx=100.,wz=50.,label="target",warp_anchor_id=warp)
        other=NS(npx=90.,npy=90.,wx=90.,wz=90.,label="other",warp_anchor_id=None)
        gps=NS(area_id=1,route_id="x",route_name="test",waypoints=(target,other),completed=completed,
               segmented=False,active_idx=0,paused=paused,connected=lambda i:False,
               waiting_for_transfer=lambda *args:True)
        db=NS(poi_by_id={"w":NS(category="teleport",icon_rel="game/mapnode_csd.png",group_id="tp",tier="normal")})
        host=NS(gps=NS(get_snapshot=lambda:gps),gps_draw_mode=False,interactive=True,db=db,_gps_waypoint_hitboxes=[])
        snap=NS(player_known=known,active_area_id=1,player_wx=0.,player_wz=0.,player_npx=0.,player_npy=0.)
        rows=[];baker=Baker()
        Render._append_bigmap_gps_instances(host,baker,snap,NS(area_id=1,is_moving=False),0.,0.,1.,width,height,scale,right,rows)
        return host,baker,rows
    def test_target_last_and_label_bounds(self):
        for point in ((120.,120.),(120.,1.),(479.,180.),(479.,359.)):
            with self.subTest(point=point):
                host,baker,rows=self.render(point)
                self.assertEqual(baker.calls[0][1:3],(2,"pending"))
                self.assertEqual(baker.calls[-2][1:3],(1,"active"))
                self.assertGreater(baker.calls[-2][3],baker.calls[0][3])
                self.assertIn("112m",baker.calls[-1][1])
                x,y,w,h=rows[-1][:4]
                self.assertGreaterEqual(x,0);self.assertGreaterEqual(y,0)
                self.assertLessEqual(x+w,480);self.assertLessEqual(y+h,360)
                self.assertIn(0,[r[-1] for r in host._gps_waypoint_hitboxes])
    def test_offscreen_no_fake_waypoint_or_hit(self):
        for point in ((-300.,50.),(800.,50.),(100.,-300.),(100.,900.)):
            host,baker,rows=self.render(point)
            self.assertFalse(any(c[:3]==("badge",1,"active") for c in baker.calls))
            self.assertNotIn(0,[r[-1] for r in host._gps_waypoint_hitboxes])
            self.assertIn("지도 밖",baker.calls[-1][1])
            x,y,w,h=rows[-1][:4]
            self.assertTrue(0<=x<=480-w and 0<=y<=360-h)
    def test_physical_sentinel_and_corner_safe_chevron(self):
        for w,h,right,scale in ((2560.,1440.,2624.,1.33),(1920.,1080.,1984.,1.),(640.,360.,480.,.8)):
            visible=min(w,right)
            points=[((visible+31,h*3),1),((visible+31,h/2),0),
                    ((visible/2,-500),6),((-300,h/2),4),
                    ((visible/2,h+500),2)]
            # At the bottom-right, make the ray genuinely diagonal.
            points[0]=((visible*2,h*2),1)
            for point,octant in points:
                with self.subTest(w=w,h=h,right=right,point=point):
                    host,baker,rows=self.render(point,warp="w",width=w,height=h,right=right,scale=scale)
                    self.assertFalse(any(c[0]=="marker" or c[:3]==("badge",1,"active") for c in baker.calls))
                    self.assertNotIn(0,[r[-1] for r in host._gps_waypoint_hitboxes])
                    self.assertEqual(baker.calls[-1][0],"edge")
                    self.assertIn("지도 밖",baker.calls[-1][1]);self.assertIn("순간이동",baker.calls[-1][1])
                    self.assertEqual(baker.calls[-1][3],octant)
                    x,y,bw,bh=rows[-1][:4]
                    l,t,r,b=bigmap_edge_safe_rect(w,h,right,scale)
                    self.assertTrue(l-.6<=x and t-.6<=y and x+bw<=r+.6 and y+bh<=b+.6)
                    self.assertLessEqual(x+bw,w);self.assertLessEqual(y+bh,h)

    def test_warp_icon_and_no_distance_completed_clear(self):
        host,baker,rows=self.render((120.,120.),warp="w")
        self.assertEqual(baker.calls[-2][0],"marker")
        self.assertNotIn("112m",baker.calls[-1][1]);self.assertIn("순간이동",baker.calls[-1][1])
        self.assertEqual(self.render((120.,120.),completed=True)[2],[])
        self.assertNotIn("112m",self.render((120.,120.),paused=True)[1].calls[-1][1])
        self.assertNotIn("112m",self.render((120.,120.),known=False)[1].calls[-1][1])
