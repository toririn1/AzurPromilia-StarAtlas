# -*- coding: utf-8 -*-
"""Runtime display-only localization invariants. No app import, Qt or capture."""
from __future__ import annotations
import ast
import pathlib
import runpy
import unittest

ROOT=pathlib.Path(__file__).resolve().parent.parent
APP=ROOT/'ap_map_overlay'
def parse(path):return ast.parse(path.read_text(encoding='utf-8'))
def literal(node):
    return ast.literal_eval(node)
def assign_value(tree,key):
    for n in ast.walk(tree):
        if isinstance(n,ast.Assign):
            if any(isinstance(t,ast.Name) and t.id==key for t in n.targets):return n.value
    raise AssertionError(key)
def has_name(node,name):
    return any(isinstance(x,ast.Name) and x.id==name for x in ast.walk(node))
def call_nodes(tree,method):
    return [n for n in ast.walk(tree) if isinstance(n,ast.Call) and isinstance(n.func,ast.Attribute) and n.func.attr==method]

class RuntimeKoreanDisplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.meta=runpy.run_path(str(APP/'app_meta.py'))
    def test_application_identity_is_unchanged(self):
        m=self.meta
        self.assertEqual(m['APP_NAME'],'蓝色星原领航台')
        self.assertEqual(m['APP_SHORT_NAME'],'星图')
        self.assertEqual(m['OVERLAY_TITLE'],'星图 v1.2 · 桌面165Hz')
        self.assertEqual(m['APP_DISPLAY_NAME'],'StarAtlas')
        self.assertEqual(m['OVERLAY_DISPLAY_TITLE'],'StarAtlas v1.2 · 데스크톱 165Hz')
        hub=parse(APP/'control_hub_window.py')
        self.assertTrue(any(isinstance(c.args[0],ast.Attribute) and c.args[0].attr=='APP_DISPLAY_NAME' for c in call_nodes(hub,'setWindowTitle') if c.args))
        qt=parse(APP/'qt_overlay.py')
        self.assertTrue(any(has_name(c,'OVERLAY_TITLE') for c in call_nodes(qt,'setWindowTitle')))
        run=parse(ROOT/'run_overlay.py')
        self.assertTrue(any(has_name(c,'APP_DISPLAY_NAME') for c in call_nodes(run,'setApplicationName')))
        # Native GPU window creation must keep the original window caption.
        gpu=parse(APP/'gpu_overlay_controller.py')
        self.assertTrue(any(has_name(c,'OVERLAY_TITLE') for c in call_nodes(gpu,'CreateWindowExW')))

    def test_metadata_raw_fields_remain_and_display_fields_added(self):
        m=self.meta;data=m['metadata']()
        self.assertEqual(data['app_name'],m['APP_NAME'])
        self.assertEqual(data['app_short_name'],m['APP_SHORT_NAME'])
        self.assertEqual(data['app_display_name'],m['APP_DISPLAY_NAME'])
        self.assertEqual(data['app_version'],'v1.2.0')
        self.assertEqual(data['author_name'],'天之圣杯hikari')
        self.assertEqual(data['capture_detail'],m['CAPTURE_DETAIL'])
        self.assertEqual(data['capture_detail_ko'],m['CAPTURE_DETAIL_KO'])
        for term in ('WGC', 'DXGI', 'PrintWindow', 'D3D11'):
            self.assertIn(term, data['capture_detail_ko'])
        self.assertNotIn('제작자 설명', data['capture_detail_ko'])
        self.assertEqual(m['display_error_text']('显卡初始化超时'),'GPU 초기화 시간 초과')
        self.assertEqual(m['display_error_text']('unexpected raw error'),'unexpected raw error')

    def test_release_notes_localized_without_changing_version_or_raw_notes(self):
        m=self.meta;raw=m['RELEASE_NOTES'];ko=m['RELEASE_NOTES_KO']
        self.assertEqual([(e['version'],e['date'],len(e['items'])) for e in raw],
                         [(e['version'],e['date'],len(e['items'])) for e in ko])
        self.assertEqual(raw[0]['title'],'路线编辑增强、扫图足迹与 PyQt6 架构升级')
        self.assertIn('경로 편집 강화',m['format_release_notes_ko'](version='v1.2.0'))
        self.assertIn('路线编辑增强',m['format_release_notes'](version='v1.2.0'))
        self.assertNotIn('v1.2.0',m['format_release_notes_ko'](version='v1.2.0',include_header=False))
        self.assertIsNone(m['get_release_note_ko']('not-a-version'))
        self.assertEqual(m['format_release_notes_ko'](version='not-a-version'),'')

    def test_runtime_labels_not_commands(self):
        gpu=parse(APP/'gpu_overlay_controller.py')
        # Quick groups retain key order, localized labels are separate tuple elements.
        fn=next(n for n in ast.walk(gpu) if isinstance(n,ast.FunctionDef) and n.name=='_append_top_capsule_instances')
        groups=literal(assign_value(fn,'quick_groups'))
        self.assertEqual([k for k,v in groups],['kibo_puzzle','chest','daily_chest','astraxiom','wumi','egg','boss','challenge','capturable_kibo'])
        self.assertEqual(dict(groups)['wumi'],'우미')
        self.assertEqual(dict(groups)['astraxiom'],'별의 선율')
        tray=parse(APP/'win32_tray.py')
        cmds=[c.args[2].id for c in call_nodes(tray,'AppendMenuW') if len(c.args)==4 and isinstance(c.args[2],ast.Name)]
        self.assertIn('CMD_OPEN_WEB',cmds)
        self.assertIn('CMD_OPEN_WORKSHOP',cmds)
        self.assertIn('CMD_RESTORE_DESKTOP',cmds)
        self.assertIn('CMD_QUIT',cmds)

    def test_run_diagnostics_keep_raw_log_strings_and_identity(self):
        s=(ROOT/'run_overlay.py').read_text(encoding='utf-8')
        self.assertIn('if buf.value in (APP_NAME, APP_DISPLAY_NAME):',s)
        self.assertIn('qt.setApplicationName(APP_DISPLAY_NAME)',s)
        self.assertIn('log.error(msg)',s)
        self.assertIn('session.write_native_note(f"[WebHubFallback] {msg}")',s)
        self.assertIn('print(message, last_error, file=sys.stderr)',s)
        self.assertIn('检测到当前系统 Intel 核显驱动',s)
        self.assertIn('Intel 내장 그래픽 드라이버',s)
        self.assertIn('QMessageBox.warning(None, APP_DISPLAY_NAME, message_ko)',s)
        self.assertIn('None, text, APP_DISPLAY_NAME',s)

if __name__=='__main__':unittest.main(verbosity=2)
