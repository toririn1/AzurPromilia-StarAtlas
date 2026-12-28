"""Offline UI presentation regression; never imports Qt, capture, or game."""
import ast
from pathlib import Path
import unittest
from types import SimpleNamespace
from ap_map_overlay import ui_text_ko as u
from ap_map_overlay import feature_modules
from ap_map_overlay.modules.detect_radius import bootstrap_payload

ROOT=Path(__file__).resolve().parent.parent
class ExhaustiveUiTest(unittest.TestCase):
    def test_exact_errors_and_templates(self):
        for raw,ko in u.ERRORS_KO.items():
            self.assertEqual(u.error_text(raw),ko)
        self.assertEqual(u.error_text("设置值超出允许范围或类型不正确（key）"),"설정 값이 허용 범위를 벗어났거나 형식이 올바르지 않습니다 (key).")
        self.assertEqual(u.error_text("路线标题须为 2～30 字"),"경로 제목은(는) 2~30자여야 합니다.")
        self.assertEqual(u.error_text("署名昵称含有不可见字符"),"작성자 닉네임에 보이지 않는 문자가 포함되어 있습니다.")
        self.assertEqual(u.error_text("第 9 站与路线区域不一致"),"9번 지점이 경로 지역과 일치하지 않습니다.")
        self.assertEqual(u.error_text("第 23 站缺少地图坐标"),"23번 지점에 지도 좌표가 없습니다.")
        self.assertEqual(u.error_text("第 17 站超出地图边界或坐标无效"),"17번 지점이 지도 경계를 벗어났거나 좌표가 올바르지 않습니다.")
        self.assertEqual(u.error_text("arbitrary error"),"arbitrary error")
    def test_directions_and_fallback(self):
        for raw,ko in zip(("正前方","右前方","右侧","右后方","正后方","左后方","左侧","左前方"),("정면","오른쪽 앞","오른쪽","오른쪽 뒤","정후방","왼쪽 뒤","왼쪽","왼쪽 앞")):
            self.assertEqual(u.direction_display_text(f"{raw} · 约 38m"),f"{ko} · 약 38m")
        self.assertEqual(u.direction_display_text("unrecognized"),"unrecognized")
    def test_point_labels_never_mutate_raw(self):
        p=SimpleNamespace(name="未知",name_ko="나이트폴",category_label="宝箱")
        db=SimpleNamespace(poi_by_id={"1":p})
        rec={"poi_id":"1","name":"未知"}
        self.assertEqual(u.record_label(db,rec),"나이트폴")
        self.assertEqual(rec,{"poi_id":"1","name":"未知"})
        self.assertEqual(p.name,"未知")
        self.assertEqual(u.point_category_label(p),"보물상자")
        p.name_ko="未知"
        self.assertEqual(u.point_label(p),"미확인 명칭")
        self.assertEqual(u.record_label(SimpleNamespace(),rec),"미확인 명칭")
        self.assertEqual(u.game_display_text("별의 선율","星律"),"별의 선율")
        self.assertEqual(u.game_display_text(None,"未知"),"미확인 명칭")
        self.assertEqual(u.game_display_text(None,"B1"),"B1")
    def test_gps_labels_preserve_event_and_custom_values(self):
        gps=SimpleNamespace(route_id="route_01",route_name="预设·每日宝箱·扫图 · 弗利斯城邦",preset_origin=False,area_id=101000,target=SimpleNamespace(poi_id=None))
        db=SimpleNamespace(poi_by_id={})
        self.assertEqual(u.gps_event_label(gps,"弗利斯城邦",db),"플리스 성방")
        self.assertEqual(u.gps_event_label(gps,"传送至下段起点 #22",db),"다음 구간 시작 지점 #22로 순간이동")
        self.assertEqual(u.gps_event_label(gps,"检查点 18",db),"경유 지점 #18")
        self.assertEqual(u.gps_event_label(gps,"직접 만든 경로",db),"직접 만든 경로")
        self.assertEqual(gps.route_name,"预设·每日宝箱·扫图 · 弗利斯城邦")
    def test_module_raw_fields_and_additive_labels(self):
        metadata=feature_modules.module_catalog()
        self.assertEqual(len(metadata),8)
        for row,spec in zip(metadata,feature_modules.MODULE_SPECS):
            self.assertEqual((row["id"],row["title"],row["summary"],row["backend_module"]),(spec.module_id,spec.title,spec.summary,spec.backend_module))
            self.assertTrue(row["title_ko"])
            self.assertTrue(row["summary_ko"])
        for row in bootstrap_payload()["presets"]:
            self.assertTrue(row["hint_ko"])
            self.assertTrue(row["hint"])
    def test_integration_labels_only(self):
        for f in ("gpu_overlay_controller.py","qt_overlay.py"):
            source=(ROOT/"ap_map_overlay"/f).read_text(encoding="utf8")
            tree=ast.parse(source)
            self.assertIn("game_display_text(poi.get('subtitle_ko')",source)
            self.assertIn('poi["group_id"]',source)
            self.assertIn('poi["status"]',source)
            self.assertTrue(any(isinstance(n,ast.Call) and isinstance(n.func,ast.Name) and n.func.id=="game_display_text" for n in ast.walk(tree)))
        v=(ROOT/"ap_map_overlay/vision_engine.py").read_text(encoding="utf8")
        self.assertIn('log.info("GPS 路线已完成")',v)
        self.assertIn('done_ids = set(self.db.done_map.keys())',v)
        self.assertIn('kind="gps_step"',v)
if __name__=="__main__":unittest.main(verbosity=2)
