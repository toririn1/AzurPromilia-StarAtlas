"""Synthetic accepted GPS events and CPU-only toast composition."""
from dataclasses import replace
from types import SimpleNamespace as NS
from unittest.mock import Mock,patch
import unittest
from PyQt6.QtGui import QImage,QColor
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import gpu_overlay_controller as render
from ap_map_overlay.vision_engine import VisionEngine
from ap_map_overlay.toast_display import next_manual_warp_toast,offer_event,select_events,card_lines,alert_metrics
from ap_map_overlay.gps_router import manual_warp_arrival_radius
import test_manual_warp_gps as fixture

class WarpTransitionTests(unittest.TestCase):
    def setUp(self):
        self.case=fixture.ManualWarpTests()
        self.case.setUp()
        self.addCleanup(self.case.doCleanups)
    def test_actual_vision_advance_once(self):
        c=self.case;c.db.overlay_enabled=True;c.db.overlay_minimap_gps_enabled=True;c.db.done_map={}
        host=NS(gps=c.gps,db=c.db,push_toast=Mock())
        c.gps.set_active_index(1)
        VisionEngine._advance_gps_and_emit_toast(host,1,30.,0.,capture_mono=c.t)
        host.push_toast.assert_called_once()
        args,kw=host.push_toast.call_args
        self.assertEqual(kw,{"kind":"gps_warp_next","poi_id":"portal"})
        self.assertIn("2/4",args[0]);self.assertIn("Warp A",args[1])
        snap=c.gps.get_snapshot();self.assertTrue(snap.at_manual_warp)
        VisionEngine._advance_gps_and_emit_toast(host,1,30.,0.,capture_mono=c.t)
        self.assertEqual(host.push_toast.call_count,1)
        self.assertIsNone(next_manual_warp_toast({"event":"waypoint_reached","gps_version":snap.gps_version-1,"next_index":2},snap))
        c.t+=.1
        VisionEngine._advance_gps_and_emit_toast(host,1,100.,0.,capture_mono=c.t)
        self.assertEqual(host.push_toast.call_count,2);self.assertEqual(host.push_toast.call_args.kwargs["kind"],"gps_step")
    def test_unknown_metadata_fail_closed(self):
        c=self.case;c.db.active_profile_id="default";c.db.profile_revision=1
        peer=NS(id="other",area_id=1,category="teleport",world_x=200.,world_z=0.)
        c.db.pois_by_area[1]=[c.db.poi_by_id["portal"],peer]
        self.assertEqual(manual_warp_arrival_radius(c.db,c.anchor),20.)
        self.assertEqual(manual_warp_arrival_radius(c.db,replace(c.anchor,native_px=c.anchor.native_px+1)),10.5)
        peer.world_z=None
        self.assertEqual(manual_warp_arrival_radius(c.db,c.anchor),10.5)
        peer.world_z=0.;c.db.pois_by_area[1].append(peer)
        self.assertEqual(manual_warp_arrival_radius(c.db,c.anchor),10.5)
    def test_priority_expiry_and_off(self):
        old=dict(kind="gps_warp_next",title="2번 완료",detail="다음: 순간이동 · Warp A",created_mono=10.)
        new=dict(kind="existing_done",title="done",created_mono=11.)
        self.assertEqual(offer_event([old],new,"brief",mono_now=11.,wall_now=11.,ttl=4.5),[old])
        self.assertEqual(offer_event([old],new,"brief",mono_now=15.,wall_now=15.,ttl=4.5),[new])
        self.assertEqual(offer_event([old],new,"off",mono_now=11.,wall_now=11.,ttl=4.5),[])
        self.assertEqual(select_events([old,new],"brief"),(old,))
        self.assertEqual(select_events([old,new],"off"),())
        self.assertEqual(len(card_lines(old,"brief")),2)
        for kind in ("gps_step","auto_done","estimated_done","undo"):
            step=dict(new,kind=kind)
            self.assertEqual(offer_event([old],step,"brief",mono_now=11.,wall_now=11.,ttl=4.5),[step])
            if kind!="gps_step":self.assertEqual(select_events([old,step],"brief"),(step,))

class Baker:
    def __init__(self):
        self.atlas=NS(entries={});self.images={};self.icon_paths=[]
    def alert_icon_image(self,rel):
        self.icon_paths.append(rel);img=QImage(24,24,QImage.Format.Format_ARGB32_Premultiplied);img.fill(QColor("#EFBF66"));return img
    def bake_custom_pill(self,key,img):
        self.images[key]=img
        entry=(0.,0.,1.,1.,img.width(),img.height())
        self.atlas.entries[key]=entry;return entry

class RasterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def test_actual_card_raster_cached_and_viewport(self):
        event=dict(kind="gps_warp_next",title="2번 완료 · 2/4",detail="다음: 순간이동 · Warp A",created_mono=10.,icon_rel="game/mapnode_csd.png")
        for w,h,size in ((640,360,100),(640,360,150),(1920,1080,100)):
            with self.subTest(w=w,size=size):
                b=Baker();metrics=alert_metrics(w,h,1.,size)
                first=render._gps_warp_transition_sprite(b,event,metrics)
                second=render._gps_warp_transition_sprite(b,event,metrics)
                self.assertEqual(first,second);self.assertEqual(len(b.images),1)
                self.assertEqual(b.icon_paths,["game/mapnode_csd.png"])
                img=next(iter(b.images.values()))
                self.assertGreater(img.pixelColor(img.width()//2,img.height()//2).alpha(),0)
                self.assertLessEqual(img.width(),metrics[0]);self.assertLessEqual(img.height(),h)
        # Defensive unknown detail still generates a single bounded card.
        b=Baker();render._gps_warp_transition_sprite(b,dict(event,detail=""),alert_metrics(640,360,1.))
        self.assertEqual(len(b.images),1)
    def test_actual_toast_rows_expire(self):
        event=dict(kind="gps_warp_next",title="2번 완료 · 2/4",detail="다음: 순간이동 · Warp A",created_mono=10.)
        ctrl=NS(db=NS(toast_display_mode="brief"))
        rows=[]
        with patch.object(render.time,"time",return_value=11.),patch.object(render.time,"perf_counter",return_value=11.):
            render.D3D11FrameLockedOverlay._append_toast_instances(ctrl,Baker(),[event],640.,360.,1.,rows)
        self.assertEqual(len(rows),1)
        x,y,w,h=rows[0][:4];self.assertTrue(0<=x<=640-w and 0<=y<=360-h)
        rows=[]
        with patch.object(render.time,"time",return_value=20.),patch.object(render.time,"perf_counter",return_value=20.):
            render.D3D11FrameLockedOverlay._append_toast_instances(ctrl,Baker(),[event],640.,360.,1.,rows)
        self.assertEqual(rows,[])
