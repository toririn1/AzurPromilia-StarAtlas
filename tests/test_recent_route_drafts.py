import os,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace as S
from unittest.mock import patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication,QMessageBox
from ap_map_overlay.easy_route_core import TargetGroup
from ap_map_overlay.easy_route_dialog import EasyRouteDialog
from ap_map_overlay.database import MapProjection
from ap_map_overlay.recent_route_drafts import load_recent
from ap_map_overlay.gps_router import native_point_in_bounds

class RecentDraftTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="recent-route-draft-")))
        aid=100000;area=S(area_id=aid,projection=MapProjection(1000,1000,500,500,0,0,0),boundary_z7=[(0,0),(1000,0),(1000,1000),(0,1000)])
        pts=[S(id=f"p{i}",area_id=aid,category="chest",name="box",name_ko="보물상자",
               world_x=float(i*20),world_z=0.,native_px=500.+i*20,native_py=500.,species=(),world_y=None) for i in range(3)]
        self.db=S(areas={aid:area},pois_by_area={aid:pts},poi_by_id={p.id:p for p in pts},
                  profile_revision=1,active_profile_id="default",state_file=self.root/"progress.json")
        self.path=self.root/"recent_route_drafts.json"
        for target,val in (("route_list_resize.preference_file",self.root/"sizes.json"),
                           ("flight_route_support.remembered_terrain",None),("local_family_index.remembered_index",None),
                           ("public_route_catalog_dialog._saved_index",""),("easy_route_dialog._KiboThumbnails.group",None),
                           ("easy_route_dialog._KiboThumbnails.point",None)):
            self.enterContext(patch("ap_map_overlay."+target,return_value=val))
    def dialog(self):
        d=EasyRouteDialog(None,self.db,None,None);self.addCleanup(d.accept)
        d.show();self.app.processEvents()
        return d
    def recommended(self):
        d=self.dialog();d._add_group(TargetGroup("g","보물상자",("p0","p1","p2")))
        d.warp.setChecked(False);d.title.setText("내 루트")
        d._pin_clicked("p2")
        d.eta_choice.setCurrentIndex(d.eta_choice.findData("custom"));d.eta_km.setValue(250)
        d.recommend_button.click()
        self.assertTrue(self.path.exists(),d.status.text())
        self.assertTrue(d.recent_draft_button.isVisible())
        return d
    def test_actual_recommend_restore_close_without_confirmation(self):
        a=self.recommended();old=a._current_route();raw=self.path.read_bytes()
        with patch.object(QMessageBox,"question",side_effect=AssertionError("recoverable cannot prompt")):
            self.assertTrue(a.close())
        d=self.dialog();self.assertEqual(d._ids(),[]);self.assertTrue(d.recent_draft_button.isVisible())
        d.recent_draft_button.click();self.assertEqual(d._ids(),["p0","p1"]);self.assertEqual(d._excluded,{"p2"})
        self.assertEqual(d._rec["ids"],a._rec["ids"]);self.assertEqual(d.eta_km.value(),250)
        self.assertEqual(d._current_route(now=old["provenance"]["retrieved_at"]),old)
        self.assertEqual(self.path.read_bytes(),raw)
        self.assertFalse(d.start_button.isEnabled());self.assertTrue(d.save_button.isEnabled())
        with patch.object(QMessageBox,"question",side_effect=AssertionError("recoverable cannot prompt")):
            self.assertTrue(d.close())
    def test_stale_and_corrupt_never_replace_or_close_silently(self):
        a=self.recommended();valid=self.path.read_bytes()
        self.db.poi_by_id["p0"].native_px+=1
        b=self.dialog();self.assertFalse(b.recent_draft_button.isVisible())
        b._add_group(TargetGroup("new","other",("p1","p2")))
        before=b._ids()
        self.assertFalse(b._restore_recent_draft());self.assertEqual(b._ids(),before)
        self.assertEqual(self.path.read_bytes(),valid)
        self.db.poi_by_id["p0"].native_px-=1
        self.path.write_text("["*1500,encoding="utf-8");self.assertFalse(a._recent_is_recoverable())
        self.assertFalse(a._autosave_recent_draft());self.assertEqual(self.path.read_text(), "["*1500)
        self.path.write_bytes(valid)
        self.db.active_profile_id="a"*32;self.db.profile_revision+=1
        self.assertIsNone(load_recent(self.db,native_point_in_bounds))
        self.assertFalse(a._restore_recent_draft())

    def test_manual_warp_plan_exact_restore_and_revocation(self):
        from ap_map_overlay.manual_warp_preferences import remember_warps
        aid=100000;proj=MapProjection(8192,8192,8192,8192,0,0,0)
        self.db.areas[aid]=S(area_id=aid,projection=proj,boundary_z7=[(10,10),(8000,10),(8000,8000),(10,8000)])
        pts=[]
        for pid,x,cat in (("a",0,"chest"),("b",15,"chest"),("c",1000,"chest"),("d",1040,"chest"),("w",980,"teleport")):
            u,v=proj.world_to_pixel(x,0)
            pts.append(S(id=pid,category=cat,area_id=aid,world_x=x,world_z=0,world_y=0,native_px=u,native_py=v,name=pid,name_ko=pid,species=()))
        self.db.poi_by_id={p.id:p for p in pts};self.db.pois_by_area[aid]=pts
        self.assertTrue(remember_warps(self.db,aid,("w",),{"w"}))
        a=self.dialog();a._add_group(TargetGroup("g","목표",("a","b","c","d")))
        a.warp.setChecked(True);a.warp_penalty.setValue(100)
        a.recommend_button.click()
        self.assertTrue(self.path.exists(),a.status.text());self.assertEqual(a._warp_plan["anchor_count"],1)
        raw=self.path.read_bytes();route=a._current_route()
        b=self.dialog();b.recent_draft_button.click()
        self.assertEqual(b._warp_plan["manual_warps"],a._warp_plan["manual_warps"])
        self.assertEqual(b._current_route(now=route["provenance"]["retrieved_at"]),route)
        self.assertEqual(b.warp_penalty.value(),100);self.assertEqual(self.path.read_bytes(),raw)
        self.assertTrue(remember_warps(self.db,aid,(),{"w"}))
        self.assertFalse(b._recent_is_recoverable())
        c=self.dialog();self.assertFalse(c.recent_draft_button.isVisible())
        self.assertIsNone(c._rec)

    def test_eta_summary_remains_readable_after_draft_restore(self):
        a=self.recommended()
        d=self.dialog();d.recent_draft_button.click()
        self.assertEqual(d._rec["ids"],a._rec["ids"])
        d.eta_choice.setCurrentIndex(d.eta_choice.findData("fast"))
        d.advanced_toggle.setChecked(False);self.app.processEvents()
        summary=d.eta_label.text()
        self.assertIn("(예시)",summary)
        self.assertIn("이동",summary);self.assertIn("지점",summary)
        self.assertNotIn("~",summary)
        self.assertFalse(d.eta_detail.isVisible())
        self.assertIn("가정 범위",d.eta_label.toolTip())
        d._pane_by_key["options"].click();self.app.processEvents()
        d.advanced_toggle.setChecked(True);self.app.processEvents()
        self.assertTrue(d.eta_detail.isVisible())
