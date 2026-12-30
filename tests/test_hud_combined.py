"""HUD priority, producer coverage and real CPU card geometry, no game or GPU."""
from pathlib import Path
import os,ast,unittest,contextlib
from types import SimpleNamespace as S
from unittest.mock import Mock,patch
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from ap_map_overlay.toast_display import offer_event,display_mode,event_age,alert_metrics
from ap_map_overlay.semantic_alert import fit_parts,fit_progress,semantic_event
from ap_map_overlay import display_settings_preview as preview,control_hub_window as control,gpu_overlay_controller as render
from PyQt6.QtWidgets import QApplication,QLabel
from PyQt6.QtGui import QPainter,QFontMetrics,QFont,QImage
from PyQt6.QtCore import QRectF
from ap_map_overlay.font_ko import install_application_font,ko_font
repo=Path(__file__).resolve().parents[1]
folder=repo/"ap_map_overlay"

def get_ast(file,func):
 t=ast.parse((folder/file).read_text(encoding="utf-8"));return next(n for n in ast.walk(t) if isinstance(n,ast.FunctionDef) and n.name==func)
def function(file,func,ns):
 f=get_ast(file,func);f.decorator_list=[];exec(compile(ast.fix_missing_locations(ast.Module(body=[f],type_ignores=[])),str(folder/file),"exec"),ns);return ns[func]
class ManualPriority(unittest.TestCase):
 def ev(self,k,t=10.,explicit=False):
    d=dict(kind=k,title=k,created_mono=t,ts=1000+t)
    if explicit:d["explicit_action"]=True
    return d
 def offer(self,a,b,mode="detail",hidden=False):
    t=b["created_mono"];return offer_event([a],b,mode,mono_now=t,wall_now=t+1000,ttl=4.5,hide_discoveries=hidden)
 def test_manual_action_visible_after_completion(self):
    for mode in ("brief","detail"):
     for kind in ("auto_done","estimated_done","undo"):
      with self.subTest(mode=mode,kind=kind):
       a=self.ev(kind);b=self.ev("gps_step",10.1,True);self.assertEqual(self.offer(a,b,mode),[b])
 def test_automatic_step_keeps_completion_both_modes(self):
    for mode in ("brief","detail"):
     a=self.ev("auto_done");b=self.ev("gps_step",10.15);self.assertEqual(self.offer(a,b,mode),[a])
 def test_manual_confirmation_kept_vs_discovery_but_auto_progress_may_replace(self):
    for mode in ("brief","detail"):
     a=self.ev("gps_step",10.,True);disc=self.ev("verified_undone",10.1);old=self.ev("existing_done",10.2);step=self.ev("gps_step",10.3)
     self.assertEqual(self.offer(a,disc,mode),[a]);self.assertEqual(self.offer(a,old,mode),[a]);self.assertEqual(self.offer(a,step,mode),[step])
 def test_expiry_and_off_and_higher_priority(self):
    a=self.ev("gps_step",10.,True);b=self.ev("verified_undone",14.5);self.assertEqual(self.offer(a,b),[b]);self.assertEqual(self.offer(a,b,"off"),[])
    for k in ("auto_done","undo","gps_warp_next","gps_done"):
      b=self.ev(k,11.);self.assertEqual(self.offer(a,b),[b])
 def test_distinct_discoveries_and_hide_mode(self):
    a=self.ev("verified_undone");b=self.ev("verified_undone",10.2);self.assertEqual(self.offer(a,b),[b]);self.assertEqual(self.offer(a,b,"detail",True),[a])
 def test_actual_engine_push_marker_and_scope(self):
    ns=dict(time=S(time=lambda:1000.,perf_counter=lambda:10.,perf_counter_ns=lambda:1),offer_event=offer_event,display_mode=display_mode,TOAST_TTL_S=4.5,point_label=lambda _:"")
    push=function("vision_engine.py","push_toast",ns);h=S(_lock=contextlib.nullcontext(),_sync_profile=lambda:None,_emit_frame_updated=lambda:None,db=S(toast_display_mode="brief"),_toasts=[self.ev("auto_done",9.9)])
    push(h,"skip","done",kind="gps_step",explicit_action=True);self.assertTrue(h._toasts[0]["explicit_action"]);self.assertEqual(h._toasts[0]["kind"],"gps_step")
    h._toasts=[];push(h,"auto","reached",kind="gps_step");self.assertNotIn("explicit_action",h._toasts[0])
    h._toasts=[];push(h,"notice","test",kind="info",explicit_action=True);self.assertNotIn("explicit_action",h._toasts[0])
 def test_actual_skip_function_and_source_callers(self):
    ns=dict(snapshot_route_label=lambda s:"route");skip=function("hotkeys.py","skip_with_toast",ns)
    for done in (True,False):
     target=S(completed=done,active_idx=1);gps=S(get_snapshot=lambda:S(paused=False,at_manual_warp=False),skip_current_waypoint=lambda:target);engine=S(push_toast=Mock());self.assertIs(skip(gps,engine),target);self.assertEqual(engine.push_toast.call_args.kwargs,{"kind":"gps_step","explicit_action":True})
    for file,n in (("hotkeys.py",2),("web_server.py",3),("control_hub_window.py",1),("gpu_overlay_controller.py",6),("vision_engine.py",0)):
     t=ast.parse((folder/file).read_text(encoding="utf-8"));calls=[x for x in ast.walk(t) if isinstance(x,ast.Call) and any(k.arg=="kind" and isinstance(k.value,ast.Constant) and k.value.value=="gps_step" for k in x.keywords)];explicit=[x for x in calls if any(k.arg=="explicit_action" and isinstance(k.value,ast.Constant) and k.value.value is True for k in x.keywords)];self.assertEqual(len(explicit),n,(file,ast.dump(t)[:20]))

class UndoFit(unittest.TestCase):
 def setUp(self):self.f=lambda s:len(s)*8;self.args=(8,self.f,"Long item 12","checked","22m","Ctrl+Alt+M")
 def test_preserve_key_over_distance(self):
    a=fit_parts(280,*self.args);self.assertEqual(a[4],"Ctrl+Alt+M");self.assertEqual(a[2],"");self.assertGreaterEqual(a[0],96)
 def test_keep_both_when_space(self):
    a=fit_parts(330,*self.args);self.assertEqual((a[2],a[4]),("22m","Ctrl+Alt+M"))
 def test_distance_fallback_if_key_does_not_fit(self):
    a=fit_parts(210,*self.args);self.assertEqual(a[4],"");self.assertEqual(a[2],"22m")
 def test_progress_yields_to_exact_undo(self):
    a=fit_progress(280,*self.args,"12/50");self.assertEqual(a[4],"Ctrl+Alt+M");self.assertEqual(a[6],"");self.assertGreaterEqual(a[0],96)
 def test_progress_preserved_when_key_impossible(self):
    a=fit_progress(240,*self.args,"12/50");self.assertEqual(a[4],"");self.assertEqual(a[6],"12/50")
 def test_progress_and_key_when_space(self):
    a=fit_progress(400,*self.args,"12/50");self.assertEqual((a[2],a[4],a[6]),("22m","Ctrl+Alt+M","12/50"))

class HonestPreview(unittest.TestCase):
 def test_actual_preview_one_card_both_modes(self):
    app=QApplication.instance() or QApplication([]);install_application_font(app)
    for mode,count in (("brief",1),("detail",1),("off",0)):
      with self.subTest(mode=mode):
       w=preview.toast_example(mode);w.show();app.processEvents();cards=w.findChildren(QLabel,"toastExampleCard");self.assertEqual(len(cards),count)
       if cards:self.assertEqual("12m" in cards[0].accessibleName(),mode=="detail")
       w.close()
    detail=next(d for m,n,d in control.TOAST_CHOICES if m=="detail");self.assertNotIn("두 장",detail)


class CombinedAudit(unittest.TestCase):
 def test_all_14_producers_exact(self):
    counts={}
    for f in sorted((repo/"ap_map_overlay").rglob("*.py")):
        tree=ast.parse(f.read_text(encoding="utf8"))
        calls=[n for n in ast.walk(tree) if isinstance(n,ast.Call) and any(k.arg=="kind" and isinstance(k.value,ast.Constant) and k.value.value=="gps_step" for k in n.keywords)]
        if not calls:continue
        explicit=[n for n in calls if any(k.arg=="explicit_action" and isinstance(k.value,ast.Constant) and k.value.value is True for k in n.keywords)]
        counts[f.name]=(len(calls),len(explicit))
    self.assertEqual(counts,{"control_hub_window.py":(1,1),"hotkeys.py":(2,2),"web_server.py":(3,3),"gpu_overlay_controller.py":(6,6),"vision_engine.py":(2,0)})
 def test_actual_gpu_user_action_functions_no_game(self):
    gs=S(waypoints=[1,2],completed=False,active_idx=0)
    gps=S(restart_route=Mock(return_value=True),start_new_route=Mock(return_value=gs),switch_route=Mock(return_value=True),get_snapshot=lambda:gs)
    engine=S(push_toast=Mock())
    h=S(gps=gps,engine=engine,_ui_dirty=False)
    for name in ("_trigger_gps_restart","_trigger_gps_new_route","_trigger_gps_switch_route"):
        engine.push_toast.reset_mock();h._ui_dirty=False
        function("gpu_overlay_controller.py",name,dict(snapshot_route_label=lambda _:"route"))(h)
        engine.push_toast.assert_called_once()
        self.assertEqual(engine.push_toast.call_args.kwargs,dict(kind="gps_step",explicit_action=True))
        self.assertTrue(h._ui_dirty)
 def test_explicit_tradeoff_and_fade(self):
    for mode in ("brief","detail"):
        a=dict(kind="estimated_done",created_mono=10.,poi_id="a",title="완료 추정")
        b=dict(kind="verified_undone",created_mono=11.,poi_id="b",title="근처 후보")
        c=dict(b,kind="gps_step",explicit_action=True)
        def offer(old,new,t,hidden=False):
            return offer_event(old,new,mode,mono_now=t,wall_now=t,ttl=4.5,hide_discoveries=hidden)
        self.assertIs(offer([a],b,11.)[0],a)
        self.assertIs(offer([a],b,11.,True)[0],a)
        self.assertEqual(offer([a],c,11.),[c])
        self.assertEqual(offer([a],dict(b,created_mono=14.5),14.5),[dict(b,created_mono=14.5)])
        self.assertEqual(render.toast_opacity(4.1),1.)
        self.assertAlmostEqual(render.toast_opacity(4.35),.5)
        self.assertEqual(render.toast_opacity(4.5),0.)
    self.assertIn("완료·취소 우선",next(d for m,n,d in control.TOAST_CHOICES if m=="detail"))

class SemanticRaster(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
    cls.app=QApplication.instance() or QApplication([])
    cls.app.setQuitOnLastWindowClosed(False)
    install_application_font(cls.app)
 def test_real_font_fit_cached_cpu_raster(self):
    # Only independently drawn vector icons; no game asset copy or GPU.
    class Baker:
        def __init__(self):
            self.atlas=S(entries={});self.images={}
        def bake_custom_pill(self,k,img):
            self.images[k]=img;entry=(0.,0.,1.,1.,img.width(),img.height());self.atlas.entries[k]=entry;return entry
    class RecordingPainter(QPainter):
        draws=[]
        def drawText(self,*args):
            if len(args)==3 and isinstance(args[0],QRectF):
                self.draws.append((QRectF(args[0]),str(args[2]),QFontMetrics(self.font()).horizontalAdvance(str(args[2]))))
            return super().drawText(*args)
    rec={"poi_id":"a","ts":1.5}
    db=S(auto_history=[rec],done_map={"a":rec},hotkey_undo_mark="Ctrl+Alt+M")
    event=dict(kind="estimated_done",poi_id="a",record_ts=1.5,item_name="금빛 보물상자",category="chest",distance_m=22)
    semantic=semantic_event(event,db,"detail")
    self.assertEqual(semantic[-1],"Ctrl+Alt+M")
    self.assertEqual(semantic[1],"완료 추정")
    self.assertEqual(semantic_event(event,db,"brief")[4],"")
    output=os.environ.get("ORCH_HUD_QA")
    out=Path(output) if output else None
    if out:out.mkdir(parents=True,exist_ok=True)
    saw_narrow=False;saw_wide=False
    for w,h,scale in ((640,360,.85),(800,450,1.),(1920,1080,1.55)):
        metrics=alert_metrics(w,h,scale)
        for octant in (None,2):
            b=Baker();RecordingPainter.draws=[]
            with patch.object(render,"QPainter",RecordingPainter):
                first=render._semantic_card_sprite(b,semantic,"estimated_done",metrics,octant,"체크 12/50")
                n=len(RecordingPainter.draws)
                self.assertEqual(first,render._semantic_card_sprite(b,semantic,"estimated_done",metrics,octant,"체크 12/50"))
                self.assertEqual(len(RecordingPainter.draws),n)
            self.assertEqual(len(b.images),1)
            im=next(iter(b.images.values()))
            self.assertLessEqual(im.width(),metrics[0]);self.assertLessEqual(im.height(),h)
            labels={text for _,text,_ in RecordingPainter.draws}
            self.assertIn("완료 추정",labels)
            self.assertIn("금빛 보물상자",labels)
            # Verify actual drawn text rects (no clipped text or overlaps).
            for rect,text,advance in RecordingPainter.draws:
                self.assertGreaterEqual(rect.left(),0.,text)
                self.assertLessEqual(rect.right(),im.width()+.1,text)
                self.assertGreaterEqual(rect.width()+1,advance,text)
            for i,(a,ta,_) in enumerate(RecordingPainter.draws):
                for c,tc,_ in RecordingPainter.draws[i+1:]:
                    self.assertFalse(a.intersects(c),(ta,tc,a,c))
            if "Ctrl+Alt+M" in labels and ("22m" not in labels or "체크 12/50" not in labels):saw_narrow=True
            if {"Ctrl+Alt+M","22m","체크 12/50"}<=labels:saw_wide=True
            if out:self.assertTrue(im.save(str(out/f"semantic-{w}-{octant}.png")))
            print("raster",w,octant,im.width(),im.height(),sorted(labels),flush=True)
    self.assertTrue(saw_narrow,"no actual narrow key-preserving case")
    self.assertTrue(saw_wide,"no actual wide all-fields case")
 def test_existing_icon_loader_available_and_missing(self):
    host=S(_raw_images={})
    get=render.GpuSpriteBaker.alert_icon_image
    found=[]
    for rel in ("game/mapnode_box.png","game/mapnode_csd.png"):
        image=get(host,rel)
        if image is not None:
            self.assertIs(image,get(host,rel));found.append((rel,image.width(),image.height()))
    print("existing map icons (not publisher clearance)",found,flush=True)
    self.assertIsNone(get(host,"../missing.png"))
    self.assertIsNone(get(host,"game/__hud_test_missing__.png"))
    self.assertLessEqual(len(host._alert_icons),16)
