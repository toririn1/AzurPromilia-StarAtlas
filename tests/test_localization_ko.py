# -*- coding: utf-8 -*-
"""Display-only Korean alias tests; no application import, Qt, capture or network."""
from __future__ import annotations
import ast
import base64
import copy
import gzip
import os
import json
import pathlib
import re
import runpy
import types
import typing
import unittest

ROOT = pathlib.Path(os.environ.get('STARATLAS_TEST_ROOT', pathlib.Path(__file__).resolve().parent.parent))
APP = pathlib.Path(os.environ.get('STARATLAS_TEST_STAGE',ROOT / 'ap_map_overlay'))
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
        cls.records = read(ROOT / 'ap_map_overlay/static/assets/kibo_pixels/manifest.json')
        cls.poi_catalog = read(STATIC / 'localized_poi_names_ko.json')
        cls.functions = actual_functions(
            {'_kibo_species_info','kibo_display_label','_build_visible_pois_unlocked'},
            {'Any':typing.Any,'re':re,'KIBO_PIXEL_DIR':ROOT/'ap_map_overlay/static/assets/kibo_pixels',
             'RAW_APBM_DIR':ROOT/'raw_apbm','kibo_label':cls.mod['kibo_label'],
             'category_label':cls.mod['category_label'],
             'kibo_source_label':cls.mod['kibo_source_label'],
             'subtitle_display_label':cls.mod['subtitle_display_label']},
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
                alias=self.poi_catalog['source_aliases'][zh]
                self.assertIs(alias['official_capture_name'],True)
                self.assertNotEqual(alias['pet_id'],pid)
                self.assertEqual(row['name_ko'],alias['kr_name'])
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
        self.assertEqual(label('星律'),'별의 선율')  # 105-point Korean guide corroborates terminology
        self.assertEqual(label('星脉节点'),'성맥 노드')  # exact public map labels corroborate terminology

    def fixture(self, query='', selected=(), hide_done=False, done=None, verified=None):
        names=('三角蜥','乐乐蛙')
        unknown='Unknown fixture species'
        info=dict(self.info)
        info[unknown]=self.functions['_kibo_species_info'](unknown,{})
        def poi(pid,group,name,species=()):
            o=types.SimpleNamespace(id=pid,group_id=group,category='kibo_spawn' if species else group,
                category_label='奇波解谜' if species else '宝箱',name=name,name_ko='',world_x=1.2,world_y=2.3,world_z=3.4,
                native_px=4.5,native_py=5.6,z7_px=6.7,z7_py=7.8,tier='normal',subtitle='',icon_rel='fake.png',species=species)
            o.habitat_species=lambda selected:next((n for n in species if n in selected),None) if selected else (species[0] if species else None)
            return o
        ps=[poi('fixture-1','capturable_kibo','、'.join(names),names),poi('fixture-2','capturable_kibo',unknown,(unknown,)),poi('fixture-3','chest','宝箱')]
        db=types.SimpleNamespace(pois_by_area={100000:ps},search_query=query,active_groups={'capturable_kibo','chest'},
            selected_kibo_species=list(selected),selected_collect_items=[],hide_done=hide_done,done_map=done or {},
            verified_undone=verified or {},_kibo_species=info,_collect_items={})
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


    def test_variant_asset_id_is_not_capture_id(self):
        for raw,icon_id,capture_id,kr in (
            ('苗鸡','500297','500023','싹이닭'),
            ('菜鸡','500298','500024','배추닭'),
        ):
            row=self.info[raw]
            self.assertEqual(self.records[raw]['id'],icon_id)
            self.assertEqual(row['pet_id'],icon_id)
            self.assertEqual(row['pixel_file'],self.records[raw]['file'])
            self.assertEqual(row['name_ko'],kr)
            self.assertEqual(self.poi_catalog['source_aliases'][raw]['pet_id'],capture_id)
            self.assertEqual(self.mod['kibo_label'](icon_id,raw),raw)
            self.assertEqual(self.mod['kibo_source_label'](raw),kr)

    def test_exhaustive_display_alias_unknown_fallback(self):
        label=self.mod['map_display_label']
        self.assertEqual(label('collect','红茄'),'평범한 토마토')
        self.assertEqual(label('collect','云棉'),'구름솜')
        self.assertNotEqual(label('collect','红果'),'부드러운 나무')
        self.assertEqual(label('chest','神圣宝箱'),'신성 보물상자')
        self.assertEqual(label('boss','神圣宝箱'),'神圣宝箱')
        self.assertEqual(label('collect','future raw label'),'future raw label')
        self.assertEqual(self.mod['category_label']('星律'),'별의 선율')
        self.assertEqual(self.mod['category_label']('星脉节点'),'성맥 노드')
        self.assertEqual(self.mod['subtitle_display_label']('昼 10% / 夜 10%（图鉴展示，每池选1） · 候选池 3 选 2 · 动态刷新点'),'낮 10% / 밤 10% (도감 표기, 후보군당 1개 선택) · 후보 3개 중 2개 선택 · 동적 재출현 지점')

    def test_unknown_source_is_not_translated(self):
        self.assertEqual(self.mod['kibo_source_label']('arbitrary fake label'),'arbitrary fake label')

    def raw_points(self):
        for area in (100000,101000,200000):
            src=(ROOT / 'raw_apbm/maps/poi' / f'tc-{area}.js').read_text(encoding='utf8')
            data=json.loads(gzip.decompress(base64.b64decode(re.search(r'receive\(\s*"[^"]+"\s*,\s*"([^"]+)"\s*\)',src).group(1))))
            for point in data['points']:
                yield area,point

    def test_full_creature_pois_and_actual_boss_labels(self):
        bosses=EXPECTED_BOSSES
        observed={}
        counts={'boss':0,'capturable_kibo':0,'kibo_spawn':0}
        for area,point in self.raw_points():
            cat=point.get('category')
            if cat not in counts:
                continue
            counts[cat]+=1
            raw=point['displayName'].strip()
            pid=point['id']
            before=copy.deepcopy(point)
            label=self.mod['poi_label'](area,pid,cat,raw,point)
            self.assertEqual(point,before)
            if cat=='boss':
                observed[pid]=label
            else:
                source=list(dict.fromkeys((e['kiboName'],str(e['petId'])) for e in point['capture']['entries']))
                expected=[]
                for zh,pet in source:
                    record=self.poi_catalog['source_aliases'][zh]
                    self.assertEqual(record['pet_id'],pet)
                    self.assertIs(record['official_capture_name'],True)
                    expected.append(record['kr_name'])
                self.assertEqual(label,' / '.join(expected),pid)
        self.assertEqual(counts,{'boss':27,'capturable_kibo':1159,'kibo_spawn':17})
        self.assertEqual(observed,bosses)

    def test_boss_serialized_raw_fields_and_coordinates(self):
        db,_,_=self.fixture()
        db.active_groups={'boss'}
        ps=[]
        for area,point in self.raw_points():
            if point.get('category')!='boss':
                continue
            pid=point['id']; raw=point['displayName'].strip()
            wx,wy,wz=point['xyz']
            p=types.SimpleNamespace(id=pid,group_id='boss',category='boss',category_label=point['categoryLabel'],
                name=raw,name_ko=self.mod['poi_label'](area,pid,'boss',raw,point),
                world_x=wx,world_y=wy,world_z=wz,native_px=11.1,native_py=12.2,z7_px=13.3,z7_py=14.4,
                tier='normal',subtitle='',icon_rel='fixture.png',species=())
            ps.append(p)
        db.pois_by_area={100000:ps}
        actual=self.functions['_build_visible_pois_unlocked'](db,100000)
        self.assertEqual(len(actual),27)
        for p,row in zip(ps,actual):
            self.assertEqual(row['id'],p.id)
            self.assertEqual(row['name'],p.name)
            self.assertEqual(row['name_ko'],EXPECTED_BOSSES[p.id])
            self.assertEqual(row['group_id'],p.group_id)
            self.assertEqual(row['category'],p.category)
            self.assertEqual(row['category_label'],p.category_label)
            self.assertEqual(row['icon'],p.icon_rel)
            self.assertEqual([row[k] for k in ('wx','wy','wz','npx','npy','z7x','z7y')],[round(v,2) for v in (p.world_x,p.world_y,p.world_z,p.native_px,p.native_py,p.z7_px,p.z7_py)])
            self.assertEqual(row['status'],'undone')
            self.assertIsNone(row['done_source'])

    def test_exact_boss_scope_capture_and_order_negative_cases(self):
        get=self.mod['poi_label']
        points={p['id']:(a,p) for a,p in self.raw_points() if p.get('category') in ('boss','capturable_kibo')}
        aid,p=points['worldmap_100.json:200509']
        raw=p['displayName']
        self.assertEqual(get(aid+1000,p['id'],'boss',raw,p),raw)
        self.assertEqual(get(aid,'worldmap_100.json:000000','boss',raw,p),raw)
        self.assertEqual(get(aid,p['id'],'chest',raw,p),raw)
        modified=copy.deepcopy(p); modified['displayName']='wrong'
        self.assertEqual(get(aid,p['id'],'boss',raw,modified),raw)
        aid,p=points['worldmap_100.json:200965']; raw=p['displayName']
        modified=copy.deepcopy(p); modified['capture']['entries'][0]['petId']='500185'
        self.assertEqual(get(aid,p['id'],'boss',raw,modified),raw)
        modified=copy.deepcopy(p); modified['capture']['entries'][0]['kiboName']='wrong'
        self.assertEqual(get(aid,p['id'],'boss',raw,modified),raw)
        for aid,p in points.values():
            entries=p.get('capture',{}).get('entries',[])
            if len({e['kiboName'] for e in entries})>1:
                raw=p['displayName']
                modified=copy.deepcopy(p); modified['capture']['entries'].reverse()
                self.assertEqual(get(aid,p['id'],p['category'],raw,modified),raw)
                break
        else:
            self.fail('no multi-species raw fixture')

    def test_subregion_raw_id_scope_and_nine_exact_display_labels(self):
        src=(ROOT/'raw_apbm/maps/poi/region-exploration-data.js').read_text(encoding='utf8')
        data=json.loads(re.search(r'RegionExplorationData\s*=\s*(\{.*\})\s*;?\s*$',src,re.S).group(1))
        seen={}
        for key,regions in data['maps'].items():
            area=int(key.split('-')[-1])
            for sr in regions:
                before=copy.deepcopy(sr)
                sid=str(sr['id']); source=sr['name']
                label=self.mod['subregion_label'](area,sid,source)
                seen[sid]=(area,source,label)
                self.assertEqual(self.mod['subregion_label'](area+999,sid,source),source)
                self.assertEqual(self.mod['subregion_label'](area,sid,'not the raw name'),'not the raw name')
                self.assertEqual(sr,before)
        self.assertEqual(seen,EXPECTED_SUBREGIONS)

EXPECTED_BOSSES={'worldmap_100.json:200507': '라자킹', 'worldmap_100.json:200508': '팬텀플라이', 'worldmap_100.json:200509': '스파이트호른', 'worldmap_100.json:200585': '프레이자드', 'worldmap_100.json:200965': '나이트폴', 'worldmap_100.json:201079': '배추닭', 'worldmap_100.json:201080': '골든 아루비', 'worldmap_100.json:201081': '사운드킹개굴', 'worldmap_100.json:201082': '수정반디', 'worldmap_100.json:201083': '둥실딩', 'worldmap_100.json:201084': '어질버섯', 'worldmap_100.json:201085': '블레이즈칠라', 'worldmap_100.json:201086': '마운틴 리자드', 'worldmap_100.json:201087': '스타 만타', 'worldmap_100.json:201088': '플레임 가드', 'worldmap_101.json:200293': '썬더야크', 'worldmap_101.json:200397': '파워킹', 'worldmap_101.json:200408': '팬텀 비스트·크리샤', 'worldmap_101.json:200409': '팬텀 비스트·아마르티아', 'worldmap_101.json:200456': '블루 시그니', 'worldmap_101.json:200457': '사파이널', 'worldmap_101.json:200458': '램울프', 'worldmap_101.json:200459': '패왕상어', 'worldmap_101.json:200460': '칼날호치', 'worldmap_101.json:200461': '실바디', 'worldmap_101.json:200462': '어둠 파수꾼', 'worldmap_101.json:4800023': '그림자숭이'}
EXPECTED_SUBREGIONS={'100004': (100000, '狼嚎平原', '하울링 평원'), '100001': (100000, '倚风林地', '바람이 머문 숲'), '100002': (100000, '雾叶密林', '안개가 자욱한 밀림'), '100003': (100000, '缘岩山地', '연암 산지'), '100005': (100000, '迹影崖谷', '그림자 계곡'), '101001': (101000, '丰饶谷地', '풍요로운 골짜기'), '101002': (101000, '融冬湖', '프로스트멜트 호수'), '101003': (101000, '迷迹森林', '미혹의 숲'), '101004': (101000, '终战之痕', '최종전의 흔적')}

if __name__ == '__main__':
    unittest.main(verbosity=2)
