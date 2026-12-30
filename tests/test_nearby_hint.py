"""Read-only nearby hint: synthetic snapshot/renderer, no capture or game."""
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
import ast
import json
import tempfile
import unittest

from ap_map_overlay.nearby_hint import NearbyHint, NearbyHintLatch, NearbyPresentation, derive_nearby_hint
from ap_map_overlay.vision_engine import VisionSnapshot
from ap_map_overlay.gpu_overlay_controller import D3D11FrameLockedOverlay


class NearbyHintTests(unittest.TestCase):
    def setUp(self):
        self.p1 = SimpleNamespace(id="one",area_id=1,category="chest",category_label="宝箱",native_px=0.,native_py=-40.)
        self.p2 = SimpleNamespace(id="two",area_id=1,category="astraxiom",category_label="星律",native_px=45.,native_py=0.)
        self.done=set()
        self.db=SimpleNamespace(nearby_hint_enabled=True,overlay_enabled=True,auto_verify_chest_wumi=True,
            auto_verify_astraxiom=True,auto_verify_kibo_puzzle=True,verified_undone={"one":1.,"two":2.},
            poi_by_id={"one":self.p1,"two":self.p2},is_done=self.done.__contains__)
        self.row={"id":"one","state":"active_icon_undone","alert_hits":2,"dist_m":40.1,"direction_candidate":True}
        self.snap=VisionSnapshot(mode="overworld",window_found=True,player_known=True,active_area_id=1,
            capture_mono=10.,minimap_confidence=.8,player_npx=0.,player_npy=0.,nearby_candidates=(
                dict(self.row,id="two",dist_m=45.),self.row))
    def derive(self,snap=None,heading=0.,now=10.1):
        return derive_nearby_hint(snap or self.snap,self.db,heading,now)
    def test_nearest_current_northup_octant_camera_independent(self):
        h=self.derive();self.assertTrue(h.text.startswith("최근 발견"));self.assertIn("약 40m",h.text)
        self.assertEqual(h.map_octant,0)
        self.assertEqual(self.derive(heading=90.),h)
        self.assertEqual(self.derive(heading=None),h)
        self.assertEqual(self.derive(heading=float("nan")),h)
        self.assertNotIn("정면",h.text)
        self.done.add("one")
        h=self.derive()
        self.assertIn("약 45m",h.text)
        self.assertEqual(h.map_octant,2)
    def test_all_eight_northup_octants(self):
        import math
        for k in range(8):
            self.p1.native_px=40*math.sin(math.radians(k*45))
            self.p1.native_py=-40*math.cos(math.radians(k*45))
            self.assertEqual(self.derive().map_octant,k)
    def test_ambiguous_or_weak_fix_distance_only(self):
        for snap in (
            replace(self.snap,minimap_confidence=.45),
            replace(self.snap,nearby_candidates=(dict(self.row,direction_candidate=False),)),
            replace(self.snap,nearby_candidates=(dict(self.row,direction_candidate=None),)),
        ):
            h=self.derive(snap)
            self.assertIn("약 40m",h.text)
            self.assertIsNone(h.map_octant)
        self.p1.native_px=float("nan")
        self.assertIsNone(self.derive().map_octant)
    def test_disabled_stale_no_fix_done_wrong_area_unconfirmed_fail_closed(self):
        for snap,now in (
            (replace(self.snap,mode="big_map"),10.1),
            (replace(self.snap,minimap_confidence=0.),10.1),
            (replace(self.snap,window_found=False),10.1),
            (replace(self.snap,active_area_id=2),10.1),
            (replace(self.snap,nearby_candidates=(dict(self.row,alert_hits=1),)),10.1),
            (replace(self.snap,nearby_candidates=(dict(self.row,state="ambiguous_hold"),)),10.1),
            (self.snap,10.51),
        ): self.assertIsNone(self.derive(snap,now=now))
        self.db.nearby_hint_enabled=False;self.assertIsNone(self.derive())
        self.db.nearby_hint_enabled=True;self.db.verified_undone.clear();self.assertIsNone(self.derive())
    def test_existing_verifiers_disabled_never_emit_hint(self):
        self.db.auto_verify_chest_wumi=False
        self.db.auto_verify_astraxiom=False
        self.db.auto_verify_kibo_puzzle=False
        self.assertIsNone(self.derive())
    def test_session_default_follows_existing_verifier_preferences(self):
        from ap_map_overlay.database import MapDatabase
        with tempfile.TemporaryDirectory(prefix="nearby-default-") as d:
            path=Path(d)/"progress.json"
            db=MapDatabase(state_file=path)
            self.assertTrue(db.nearby_hint_enabled)
            self.assertNotIn("nearby_hint_enabled",json.loads(path.read_bytes()))
            db.update_filters(auto_verify_chest_wumi=False,auto_verify_astraxiom=False,auto_verify_kibo_puzzle=False)
            before=path.read_bytes()
            reloaded=MapDatabase(state_file=path)
            self.assertFalse(reloaded.nearby_hint_enabled)
            # Explicit session toggle does not touch disk or enable a verifier.
            reloaded.nearby_hint_enabled=True
            self.assertEqual(path.read_bytes(),before)
            self.assertFalse(reloaded.auto_verify_chest_wumi or reloaded.auto_verify_astraxiom or reloaded.auto_verify_kibo_puzzle)
    def test_render_one_central_card_and_quiet_warp_suppression(self):
        self.db.toast_display_mode="detail"
        sink=[]
        baker=SimpleNamespace(get_label=lambda *a,**kw:(0.,0.,1.,1.,250,25))
        host=SimpleNamespace(db=self.db,_manual_warp_render=False,
                             _alert_card_sprite=lambda *a,**kw:(0.,0.,1.,1.,250,36))
        s=NearbyPresentation(self.derive(),.625)
        with patch("ap_map_overlay.gpu_overlay_controller.should_hide_passive_hud",return_value=False):
            D3D11FrameLockedOverlay._append_nearby_hint(host,baker,s,1920,1080,1.,sink)
            self.assertEqual(len(sink),1)
            self.assertEqual(sink[0][0],835.)
            self.assertEqual(sink[0][1],313.)
            self.assertEqual(sink[0][8],.625)
            host._manual_warp_render=True
            D3D11FrameLockedOverlay._append_nearby_hint(host,baker,s,1920,1080,1.,sink)
            self.assertEqual(len(sink),1)
        host._manual_warp_render=False
        with patch("ap_map_overlay.gpu_overlay_controller.should_hide_passive_hud",return_value=True):
            D3D11FrameLockedOverlay._append_nearby_hint(host,baker,s,1920,1080,1.,sink)
        self.assertEqual(len(sink),1)
    def test_candidate_passes_actual_icon_metadata_and_one_cached_card(self):
        self.db.toast_display_mode="detail"
        self.p1.icon_rel="game/mapnode_box.png"
        self.p1.group_id="chest"
        self.p1.tier="normal"
        fields=[]
        octants=[]
        baker=SimpleNamespace()
        host=SimpleNamespace(db=self.db,_manual_warp_render=False,
            _alert_card_sprite=lambda baker,lines,*a,**kw:(fields.append(kw["semantic"]) or octants.append(kw.get("map_octant")) or (0.,0.,1.,1.,250,44)))
        state=NearbyPresentation(self.derive(),1.)
        sink=[]
        with patch("ap_map_overlay.gpu_overlay_controller.should_hide_passive_hud",return_value=False):
            D3D11FrameLockedOverlay._append_nearby_hint(host,baker,state,1920,1080,1.,sink)
            self.assertEqual(len(sink),1)
            self.assertEqual(fields[0][1],"지도 후보")
            self.assertEqual(fields[0][3],"game/mapnode_box.png")
            self.assertEqual(octants,[0])
            host._drawn_collectible_pid=state.hint.poi_id
            self.db.toast_display_mode="brief"
            D3D11FrameLockedOverlay._append_nearby_hint(host,baker,state,1920,1080,1.,sink)
            self.assertEqual(len(sink),2)
            self.assertEqual(octants,[0,None])
            self.db.toast_display_mode="off"
            D3D11FrameLockedOverlay._append_nearby_hint(host,baker,state,1920,1080,1.,sink)
            self.assertEqual(len(sink),2)

    def test_guide_is_independent_of_discovery_card(self):
        self.db.nearby_hint_enabled=False;self.db.nearby_hint_mode="off";self.db.nearby_vector_enabled=True
        hint=self.derive();self.assertIsNotNone(hint)
        self.p1.world_x=0.;self.p1.world_z=-40.
        snap=replace(self.snap,nearby_hint=hint,player_wx=0.,player_wz=0.,frame_id=1)
        normal=NearbyHintLatch();guide=NearbyHintLatch()
        self.assertIsNone(normal.sample(snap,self.db,10.1))
        self.assertIsNotNone(guide.sample(snap,self.db,10.1,presentation_mode="persistent",enabled_override=True))
        snap=replace(snap,capture_mono=14.,frame_id=2,nearby_hint=None)
        self.assertIsNotNone(guide.sample(snap,self.db,14.1,presentation_mode="persistent",enabled_override=True))
        self.assertIsNone(guide.sample(snap,self.db,14.2,presentation_mode="persistent",enabled_override=False))

    def test_persistent_option_holds_then_fades_on_completion_or_departure(self):
        self.db.nearby_hint_mode="persistent"
        self.p1.world_x,self.p1.world_z=0.,40.
        hint=self.derive();latch=NearbyHintLatch()
        def frame(t,i,**kwargs):
            return replace(self.snap,frame_id=i,capture_mono=t,nearby_hint=hint,**kwargs)
        self.assertEqual(latch.sample(frame(10.,1),self.db,10.).opacity,1.)
        self.assertEqual(latch.sample(frame(20.,2,player_wz=20.),self.db,20.).hint.distance_m,20)
        missing=replace(frame(20.1,3),player_known=False,mode="idle",nearby_hint=None)
        self.assertEqual(latch.sample(missing,self.db,20.1).opacity,1.)
        self.done.add("one")
        self.assertEqual(latch.sample(frame(20.2,4),self.db,20.2).opacity,1.)
        self.assertIsNone(latch.sample(frame(20.6,5),self.db,20.6))
        self.done.clear();latch.reset();self.assertIsNotNone(latch.sample(frame(21.,6),self.db,21.))
        self.assertIsNotNone(latch.sample(frame(21.1,7,player_wz=-30.),self.db,21.1))
        self.assertIsNone(latch.sample(frame(21.5,8,player_wz=-30.,nearby_candidates=()),self.db,21.5))
    def test_saved_persistent_or_off_does_not_touch_progress(self):
        from ap_map_overlay.database import MapDatabase
        with tempfile.TemporaryDirectory(prefix="nearby-mode-") as d:
            path=Path(d)/"progress.json";db=MapDatabase(state_file=path);before=path.read_bytes()
            for mode in ("persistent","off","brief"):
                db.set_nearby_hint_mode(mode)
                other=MapDatabase(state_file=path)
                self.assertEqual(other.nearby_hint_mode,mode)
                self.assertEqual(other.nearby_hint_enabled,mode!="off")
                self.assertEqual(path.read_bytes(),before)

    def test_latch_freezes_event_and_fades_without_restarting(self):
        latch=NearbyHintLatch()
        a=self.derive()
        b=NearbyHint("other direction and distance", "two")
        def frame(t, hint, i, **kw):
            return replace(self.snap,frame_id=i,capture_mono=t,nearby_hint=hint,**kw)
        self.assertEqual(latch.sample(frame(10,a,1),self.db,10).hint,a)
        for i,(t,hint) in enumerate(((10.01,None),(10.02,b),(10.03,NearbyHint("changed","one")),
                                     (11.2,None),(12.9,b),(13.,a)),2):
            state=latch.sample(frame(t,hint,i),self.db,t)
            self.assertEqual(state.hint,a)
            self.assertEqual(state.opacity,1.)
        half=latch.sample(frame(13.15,b,8),self.db,13.15)
        self.assertEqual(half.hint,a)
        self.assertEqual(half.opacity,.5)
        next_state=latch.sample(frame(13.31,b,9),self.db,13.31)
        self.assertEqual(next_state.hint,b)
        self.assertEqual(next_state.opacity,1.)
        self.assertIsNone(latch.sample(frame(16.7,a,10),self.db,16.7))
        self.assertIsNone(latch.sample(frame(25.,b,11),self.db,25.))

    def test_brief_duration_uses_user_value(self):
        latch=NearbyHintLatch();hint=self.derive()
        self.db.nearby_hint_seconds=7
        def sample(t,i):
            return latch.sample(replace(self.snap,frame_id=i,capture_mono=t,nearby_hint=hint),self.db,t)
        self.assertEqual(sample(10,1).hint,hint)
        self.assertEqual(sample(13.4,2).opacity,1.)
        self.assertEqual(sample(17.15,3).opacity,.5)
        self.assertIsNone(sample(17.4,4))

    def test_latch_rearms_on_real_departure_and_clears_context(self):
        latch=NearbyHintLatch()
        hint=self.derive()
        def sample(t,h,i,**kw):
            snap=replace(self.snap,frame_id=i,capture_mono=t,nearby_hint=h,**kw)
            return latch.sample(snap,self.db,t)
        self.assertIsNotNone(sample(10.,hint,1))
        self.assertIsNone(sample(14.,hint,2))
        self.assertIsNone(sample(15.,None,3,player_wx=65.,nearby_candidates=()))
        self.assertIsNotNone(sample(16.,hint,4))
        self.assertIsNone(sample(16.1,None,5,player_wx=200.))
        self.assertIsNotNone(sample(17.,hint,6))
        self.assertIsNone(sample(17.01,None,7,active_area_id=2))
        self.assertIsNotNone(sample(18.,hint,8))
        self.db.nearby_hint_enabled=False
        self.assertIsNone(sample(18.01,None,9))
        self.db.nearby_hint_enabled=True
        self.assertIsNotNone(sample(19.,hint,10))
        self.done.add("one")
        self.assertIsNone(sample(19.01,None,11))
        self.done.clear()
        latch.reset()
        self.assertIsNotNone(sample(20.,hint,12))
        self.assertIsNone(latch.sample(replace(self.snap,nearby_hint=hint),self.db,20.1,blocked=True))

    def test_no_octant_upgrade_and_stale_permanently_hides_wedge(self):
        latch=NearbyHintLatch()
        weak=replace(self.snap,minimap_confidence=.45)
        distance_only=self.derive(weak)
        first=replace(weak,nearby_hint=distance_only,frame_id=1)
        self.assertEqual(latch.sample(first,self.db,10.1).hint,distance_only)
        later=replace(self.snap,nearby_hint=self.derive(),frame_id=2,capture_mono=10.2)
        self.assertEqual(latch.sample(later,self.db,10.2).hint,distance_only)
        latch.reset()
        north=self.derive()
        strong=replace(self.snap,nearby_hint=north,frame_id=3)
        self.assertEqual(latch.sample(strong,self.db,10.1,route_context="a").hint.map_octant,0)
        stale=latch.sample(strong,self.db,10.51,route_context="a")
        self.assertIsNone(stale.hint.map_octant)
        self.assertEqual(stale.hint.text,north.text)
        fresh=replace(strong,frame_id=4,capture_mono=10.6)
        self.assertIsNone(latch.sample(fresh,self.db,10.6,route_context="a").hint.map_octant)
        self.assertIsNone(latch.sample(strong,self.db,10.7,route_context="b"))

    def test_display_hold_does_not_hide_latched_nearby(self):
        state=NearbyPresentation(self.derive(),1.)
        for status in ("hold","search"):
            calls=[]
            host=SimpleNamespace(db=self.db,_manual_warp_render=False,
                _minimap_hold=SimpleNamespace(persistence=True,status=status),
                _center_alert=SimpleNamespace(state=None),
                _nearby_latch=SimpleNamespace(state=state),
                _append_nearby_hint=lambda baker,shown,w,h,scale,rows: calls.append(shown))
            with patch("ap_map_overlay.gpu_overlay_controller.compass_sprites",return_value=()):
                list(D3D11FrameLockedOverlay._compass_rows(host,None,SimpleNamespace(),1920,1080))
            self.assertEqual(calls,[state])

    def test_transient_idle_keeps_candidate_without_rearming(self):
        latch=NearbyHintLatch()
        hint=self.derive()
        first=replace(self.snap,nearby_hint=hint,frame_id=1)
        self.assertEqual(latch.sample(first,self.db,10.).hint.poi_id,"one")
        idle=replace(first,mode="idle",player_known=False,nearby_hint=None,
                     active_area_id=None,frame_id=2,capture_mono=10.2)
        saved=latch.sample(idle,self.db,10.2)
        self.assertEqual(saved.hint.poi_id,"one")
        self.assertEqual(saved.opacity,1.)
        self.assertIsNone(saved.hint.map_octant)
        self.assertIsNotNone(latch.sample(replace(first,frame_id=3,capture_mono=10.3),self.db,10.3))
        self.assertIsNone(latch.sample(replace(idle,frame_id=4,capture_mono=13.4),self.db,13.4))
        self.assertIsNone(latch.sample(replace(first,frame_id=5,capture_mono=13.5),self.db,13.5))

    def test_duplicate_toast_suppression_only_for_nearby_type_and_overworld(self):
        toasts=({"kind":"verified_undone"},{"kind":"auto_done"},{"kind":"estimated_done"},{"kind":"undo"})
        snap=replace(self.snap,recent_toasts=toasts)
        host=SimpleNamespace(db=self.db)
        self.db.toast_display_mode="detail"
        visible=D3D11FrameLockedOverlay._visible_toasts
        self.assertEqual(visible(host,snap),toasts[-2:])
        self.assertEqual(visible(host,replace(snap,mode="big_map")),toasts[-2:])
        self.db.nearby_hint_enabled=False
        self.assertEqual(visible(host,snap),toasts[-2:])
        self.db.toast_display_mode="off"
        self.assertEqual(visible(host,snap),())

    def test_completion_toast_fades_before_expiry(self):
        from ap_map_overlay.vision_engine import TOAST_TTL_S
        from ap_map_overlay.gpu_overlay_controller import toast_opacity
        self.assertEqual(toast_opacity(0.),1.)
        self.assertAlmostEqual(toast_opacity(TOAST_TTL_S-.3),1.)
        self.assertAlmostEqual(toast_opacity(TOAST_TTL_S-.15),.5)
        self.assertEqual(toast_opacity(TOAST_TTL_S),0.)
        self.assertEqual(toast_opacity(TOAST_TTL_S+1),0.)

    def test_dynamic_hud_not_base_cache(self):
        source=Path(__file__).resolve().parents[1]/"ap_map_overlay"/"gpu_overlay_controller.py"
        tree=ast.parse(source.read_text(encoding="utf-8"))
        bases=[n.value for n in ast.walk(tree) if isinstance(n,ast.Assign)
               and any(isinstance(t,ast.Name) and t.id=="base_key" for t in n.targets)
               and isinstance(n.value,ast.Tuple)]
        self.assertEqual(len(bases),1)
        self.assertFalse(any(isinstance(x,ast.Name) and x.id=="nearby_hint" for x in bases[0].elts))
        hud=next(n for n in ast.walk(tree) if isinstance(n,ast.FunctionDef) and n.name=="_sample_hud")
        self.assertTrue(any(isinstance(n,ast.Attribute) and n.attr=="_sample_nearby" for n in ast.walk(hud)))

if __name__ == "__main__":
    unittest.main()
