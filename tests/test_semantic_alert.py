"""Pure semantic-card tests; no Qt, capture, runtime or network."""
import unittest
from types import SimpleNamespace
from ap_map_overlay.semantic_alert import distance_text, semantic_event, fit_parts, undo_matches

class SemanticAlertTests(unittest.TestCase):
    def test_actual_check_distinct_from_pickup_and_undo_exact(self):
        rec={"poi_id":"a","ts":1.5}
        db=SimpleNamespace(auto_history=[rec],done_map={"a":rec},hotkey_undo_mark="Ctrl+Alt+M")
        e={"kind":"existing_done","poi_id":"a","record_ts":1.5,
           "item_name":"금빛 보물상자","category":"chest","icon_rel":"game/mapnode_box.png","distance_m":22,
           "title":"Verbose legacy","detail":"Never draw this"}
        self.assertEqual(semantic_event(e,db,"detail"),("금빛 보물상자","이전 완료 확인","chest","game/mapnode_box.png","22m","Ctrl+Alt+M"))
        self.assertTrue(undo_matches(e,db))
        db.auto_history.append({"poi_id":"b","ts":2})
        self.assertFalse(undo_matches(e,db))
        self.assertEqual(semantic_event(e,db,"brief")[-1],"")
        self.assertEqual(semantic_event(dict(e,kind="estimated_done"),db,"brief")[1],"완료 추정")
        self.assertEqual(semantic_event(dict(e,kind="auto_done"),db,"brief")[1],"직접 체크")
        self.assertIsNone(semantic_event({"kind":"gps_step","title":"경로"},db,"detail"))
    def test_fitting_does_not_cut_shortcut_or_state(self):
        f=lambda x:len(x)*8
        a=fit_parts(380,8,f,"금빛 보물상자","이전 완료 확인","22m","Ctrl+Alt+M")
        self.assertGreater(a[0],48);self.assertEqual(a[-2],"Ctrl+Alt+M")
        a=fit_parts(128,8,f,"긴 이름","이전 완료 확인","22m","Ctrl+Alt+M")
        self.assertEqual(a[-2],"");self.assertEqual(a[2],"");self.assertEqual(a[1],f("이전 완료 확인")+12)
        # A full shortcut is optional, not a reason to cut a primary name.
        a=fit_parts(230,8,f,"긴 이름","이전 완료 확인","22m","Ctrl+Alt+Z",lambda _:120)
        self.assertEqual(a[-2],"");self.assertGreaterEqual(a[0],120)

    def test_distance_and_unknown(self):
        self.assertEqual(distance_text(45,True),"약 45m")
        for x in (None,float("nan"),-1,True,"2"):
            self.assertEqual(distance_text(x),"")

from pathlib import Path
import ast
from tempfile import TemporaryDirectory
from unittest.mock import patch

class SourceIconCacheTests(unittest.TestCase):
    def test_existing_icon_cache_bounded_and_reused(self):
        src=Path("ap_map_overlay/gpu_overlay_controller.py").read_text(encoding="utf8")
        tree=ast.parse(src)
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="GpuSpriteBaker")
        f=next(n for n in cls.body if isinstance(n,ast.FunctionDef) and n.name=="alert_icon_image")
        calls=[]
        class Img:
            def __init__(self,path):calls.append(path)
            def isNull(self):return False
            def width(self):return 32
            def height(self):return 32
        with TemporaryDirectory() as d:
            root=Path(d)
            for n in range(18):
                (root/f"{n}.png").write_bytes(b"mock")
            ns={"Path":Path,"ICONS_DIR":root,"QImage":Img}
            exec(compile(ast.Module(body=[f],type_ignores=[]),"<icon-cache>","exec"),ns)
            get=ns["alert_icon_image"]
            host=SimpleNamespace(_raw_images={})
            a=get(host,"0.png")
            self.assertIs(a,get(host,"0.png"));self.assertEqual(len(calls),1)
            self.assertIsNone(get(host,"../0.png"))
            self.assertIsNone(get(host,"C:/0.png"))
            self.assertIsNone(get(host,"0.jpg"))
            for n in range(1,18):get(host,f"{n}.png")
            self.assertEqual(len(host._alert_icons),16)
            before=len(calls)
            self.assertIsNone(get(host,"missing.png"))
            self.assertIsNone(get(host,"missing.png"))
            self.assertEqual(len(calls),before)
