# -*- coding: utf-8 -*-
"""Display-only Korean alias tests; no application import, Qt, capture or network."""
from __future__ import annotations
import ast
import json
import pathlib
import re
import runpy
import types
import typing
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP = ROOT / 'ap_map_overlay'
STATIC = APP / 'static'

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def actual_functions(names, namespace):
    """Execute only selected actual functions as standalone AST nodes."""
    source = APP / 'database.py'
    parsed = ast.parse(source.read_text(encoding='utf-8'))
    functions = [n for n in ast.walk(parsed) if isinstance(n, ast.FunctionDef) and n.name in names]
    assert len(functions) == len(names)
    exec(compile(ast.Module(body=functions, type_ignores=[]), str(source), 'exec'), namespace)
    return {n: namespace[n] for n in names}

class KoreanPresentationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mod = runpy.run_path(str(APP / 'localization_ko.py'))
        cls.catalog = read(STATIC / 'localized_names_ko.json')
        cls.records = read(STATIC / 'assets/kibo_pixels/manifest.json')
        cls.functions = actual_functions(
            {'_kibo_species_info','kibo_display_label','_build_visible_pois_unlocked'},
            {'Any':typing.Any,'re':re,'KIBO_PIXEL_DIR':STATIC/'assets/kibo_pixels',
             'RAW_APBM_DIR':ROOT/'raw_apbm','kibo_label':cls.mod['kibo_label'],
             'category_label':cls.mod['category_label']},
        )
        cls.info = {zh:cls.functions['_kibo_species_info'](zh, record) for zh,record in cls.records.items()}

    def test_full_manifest_exact_name_join_and_raw_fallback(self):
        self.assertEqual(len(self.records),149)
        self.assertEqual(len(self.catalog['kibo']),147)
        seen=set()
        for zh,record in self.records.items():
            pid=record['id']; row=self.info[zh]
            self.assertEqual(row['name'],zh)
            self.assertEqual(row['pet_id'],pid)
            self.assertEqual(row['e1'],record.get('e1',''))
            self.assertEqual(row['e2'],record.get('e2',''))
            self.assertEqual(row['no'],record.get('no',''))
            if pid in self.catalog['kibo']:
                kr=self.catalog['kibo'][pid]
                self.assertEqual(kr['source_zh'],zh)
                self.assertIs(kr['official_capture_name'],True)
                self.assertEqual(row['name_ko'],kr['kr_name'])
                seen.add(pid)
            else:
                self.assertEqual(row['name_ko'],zh)
        self.assertEqual(set(self.catalog['kibo']),seen)
        self.assertEqual({record['id'] for record in self.records.values()}-seen,{'500297','500298'})

    def test_mismatched_id_or_raw_name_never_guesses(self):
        label=self.mod['kibo_label']
        self.assertEqual(label('500360','wrong label'),'wrong label')
        self.assertEqual(label(None,'未知'),'未知')
        self.assertEqual(label('bogus','未知'),'未知')

    def test_area_id_exact_and_unverified_home(self):
        label=self.mod['area_label']
        self.assertEqual(label(100000,'新芽山谷'),'새싹 골짜기')
        self.assertEqual(label(101000,'弗利斯城邦'),'플리스 성방')
        self.assertEqual(label(200000,'夏露露村'),'샤루루 마을')
        self.assertEqual(label(701001,'家园'),'家园')
        self.assertEqual(label(100000,'家园'),'家园')

    def test_malformed_map_fails_closed(self):
        label=self.mod['kibo_label']; g=label.__globals__; previous=g['_catalog']
        try:
            for malformed in ({},{'kibo':[]},{'kibo':{'1':{'source_zh':'raw','kr_name':'bad','official_capture_name':False}}},{'kibo':{'1':{'source_zh':'other','kr_name':'bad','official_capture_name':True}}}):
                g['_catalog']=lambda m=malformed:m
                self.assertEqual(label(1,'raw'),'raw')
        finally:
            g['_catalog']=previous

    def test_category_terms_preserve_uncertain_names(self):
        label=self.mod['category_label']
        self.assertEqual(label('宝箱'),'보물상자')
        self.assertEqual(label('乌咪'),'우미')
        self.assertEqual(label('花卉'),'꽃')
        self.assertEqual(label('星律'),'星律')
        self.assertEqual(label('星脉节点'),'星脉节点')

    def fixture(self, query='', selected=(), hide_done=False, done=None, verified=None):
        names=('三角蜥','乐乐蛙')
        unknown=next(k for k,v in self.records.items() if v['id']=='500297')
        def poi(pid,group,name,species=()):
            o=types.SimpleNamespace(id=pid,group_id=group,category='kibo_spawn' if species else group,
                category_label='奇波解谜' if species else '宝箱',name=name,world_x=1.2,world_y=2.3,world_z=3.4,
                native_px=4.5,native_py=5.6,z7_px=6.7,z7_py=7.8,tier='normal',subtitle='',icon_rel='fake.png',species=species)
            o.habitat_species=lambda selected:next((n for n in species if n in selected),None) if selected else (species[0] if species else None)
            return o
        ps=[poi('fixture-1','capturable_kibo','、'.join(names),names),poi('fixture-2','capturable_kibo',unknown,(unknown,)),poi('fixture-3','chest','宝箱')]
        db=types.SimpleNamespace(pois_by_area={100000:ps},search_query=query,active_groups={'capturable_kibo','chest'},
            selected_kibo_species=list(selected),selected_collect_items=[],hide_done=hide_done,done_map=done or {},
            verified_undone=verified or {},_kibo_species=self.info,_collect_items={})
        db.kibo_display_label=types.MethodType(self.functions['kibo_display_label'],db)
        return db,names,unknown

    def test_visible_habitat_adds_display_only_and_preserves_existing_fields(self):
        db,names,unknown=self.fixture(selected=('乐乐蛙',),done={'fixture-3':{'source':'manual'}})
        rows=self.functions['_build_visible_pois_unlocked'](db,100000)
        self.assertEqual([r['id'] for r in rows],['fixture-1','fixture-3'])
        row=rows[0]
        self.assertEqual(row['name'],'、'.join(names))
        self.assertEqual(row['species'],names)
        self.assertEqual(row['display_species'],'乐乐蛙')
        self.assertEqual(row['display_species_ko'],'해피개굴')
        self.assertEqual(row['species_ko'],('트리자드','해피개굴'))
        self.assertEqual(row['name_ko'],'트리자드 / 해피개굴')
        self.assertEqual([row[k] for k in ('wx','wy','wz','npx','npy','z7x','z7y')],[1.2,2.3,3.4,4.5,5.6,6.7,7.8])
        self.assertEqual(rows[1]['status'],'done')
        self.assertEqual(rows[1]['done_source'],'manual')
        self.assertEqual(db.selected_kibo_species,['乐乐蛙'])
        self.assertEqual(db.done_map,{'fixture-3':{'source':'manual'}})
        self.assertEqual(row['group_id'],'capturable_kibo')
        self.assertEqual(row['category'],'kibo_spawn')

    def test_search_uses_original_raw_query_as_before(self):
        db,_,_=self.fixture(query='三角蜥')
        raw=self.functions['_build_visible_pois_unlocked'](db,100000)
        self.assertEqual([r['id'] for r in raw],['fixture-1'])
        db.search_query='트리자드'
        self.assertEqual(self.functions['_build_visible_pois_unlocked'](db,100000),[])

    def test_progress_and_unknown_habitat_unchanged(self):
        db,_,unknown=self.fixture(hide_done=True,done={'fixture-3':{'source':'manual'}})
        db.selected_kibo_species=[unknown]
        db.verified_undone={'fixture-2':12.0}
        rows=self.functions['_build_visible_pois_unlocked'](db,100000)
        self.assertEqual([r['id'] for r in rows],['fixture-2'])
        self.assertEqual(rows[0]['display_species_ko'],unknown)
        self.assertEqual(rows[0]['name_ko'],unknown)
        self.assertEqual(rows[0]['status'],'verified_undone')

if __name__ == '__main__':
    unittest.main(verbosity=2)
