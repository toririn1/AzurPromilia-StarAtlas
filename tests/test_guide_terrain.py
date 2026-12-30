import unittest, json, time, math, os
from pathlib import Path
from unittest.mock import patch
import numpy as np
from ap_map_overlay.guide_terrain import HeightGrid, GuideTerrain, _read_pinned, SOURCES
from ap_map_overlay.ai_flight_cost import plan,compact_terrain_export
BASE=os.environ.get("STARATLAS_TERRAIN_FIXTURE_ROOT")
ROOT=Path(BASE)/"terrain-elevation-source" if BASE else None
ATLAS=Path(__file__).resolve().parents[1]/"native_atlas"
FIXTURE=Path(BASE)/"interop-guide-preview/atlas-static-catalog.json" if BASE else None

def p(x,z):return {'x':x,'z':z,'area_id':100000}

class TerrainTests(unittest.TestCase):
    def setUp(self):
        self.a=np.zeros((17,17),dtype=np.uint16)
    def test_plane_coverage_quantization(self):
        self.a[:]=10000;g=HeightGrid(self.a,(0,0,16,16,0),(0,65535),'synthetic')
        a,b=p(-4,2),p(4,-2);v=g.corridor(a,b)
        self.assertTrue(v['complete']);self.assertEqual(v['max_ground_y'],10001);self.assertEqual(v['ground_a_y'],10000)
        self.assertEqual(v['ground_b_y'],10000)
    def test_ridge_and_neighbor(self):
        self.a[8,8]=60000;self.a[10,8]=65000
        g=HeightGrid(self.a,(0,0,16,16,0),(0,65535),'synthetic')
        v=g.corridor(p(-4,0),p(4,0));self.assertEqual(v['max_ground_y'],65001);self.assertEqual(v['ground_a_y'],0);self.assertEqual(v['ground_b_y'],0)
        self.assertEqual(g.corridor(p(4,0),p(-4,0))['max_ground_y'],65001)
        self.assertEqual(len(g.cache),1)
    def test_slope_reverse(self):
        self.a[:,5]=100;self.a[:,11]=400;g=HeightGrid(self.a,(0,0,16,16,0),(0,65535),'synthetic')
        x=g.corridor(p(-3,0),p(3,0));y=g.corridor(p(3,0),p(-3,0));self.assertEqual((x['ground_a_y'],x['ground_b_y']),(100,400));self.assertEqual((y['ground_a_y'],y['ground_b_y']),(400,100));self.assertEqual(x['max_ground_y'],y['max_ground_y'])
    def test_rotation(self):
        for rot in (0,90,180):
            g=HeightGrid(self.a,(20,-2,350,350,rot),(0,100),'synthetic')
            for u,v in ((.2,.3),(.5,.5),(.8,.7)):
                x,z=g.world_xz(u,v);i,j=g.grid_xy(x,z);self.assertAlmostEqual(i,u*16);self.assertAlmostEqual(j,v*16)
        g=HeightGrid(self.a,(20,-2,350,350,180),(0,100),'synthetic');i,j=g.grid_xy(20+87.5,-2+87.5);self.assertAlmostEqual(i,4);self.assertAlmostEqual(j,12)
    def test_outside_and_margin(self):
        g=HeightGrid(self.a,(0,0,16,16,0),(0,100),'synthetic')
        self.assertFalse(g.corridor(p(-9,0),p(3,0))['complete']);self.assertFalse(g.corridor(p(-7,0),p(3,0))['complete']);self.assertIsNone(g.anchor_ground_y(9,0))
    def test_manifest_reject(self):
        if ROOT is None or not ROOT.exists():self.skipTest('local source unavailable')
        with self.assertRaises(ValueError):_read_pinned(ROOT/'guide-map-height-meta.json','0'*64,16384)
        t=GuideTerrain(ROOT,ATLAS);t.manifest['results'][0]['size']=[512,512]
        with self.assertRaises(ValueError):t.load(100000)
    def test_real_small_felis(self):
        if ROOT is None or not ROOT.exists() or not FIXTURE.exists():self.skipTest('local fixture unavailable')
        d=json.loads(FIXTURE.read_text(encoding='utf8'));src=sorted((x for x in d['points'] if x['area_id']==101000 and x['category']=='boss'),key=lambda x:x['id'])[:8];rows={x['id']:x for x in src};ids=list(rows)
        t=GuideTerrain(ROOT,ATLAS);self.assertEqual(t.grids,{})
        start=time.perf_counter();b=plan(rows,[ids],ascent_penalty=1,ai_order=[ids]);r=plan(rows,[ids],ascent_penalty=1,ai_order=[b['segments'][0]['order']],terrain_sampler=t,clearance=5);elapsed=time.perf_counter()-start
        self.assertEqual(list(t.grids),[101000]);s=r['segments'][0];self.assertEqual(s['status'],'advisory');self.assertEqual(set(s['order']),set(ids));self.assertTrue(s['optimal_under_heuristic']);self.assertLessEqual(s['cost'],s['candidate_costs']['ai']);self.assertTrue(all(x['terrain_revision']==SOURCES[101000][1] and x['max_ground_y'] is not None for x in s['legs']));self.assertTrue(all(x['verified_travel'] is False for x in s['legs']))
        pe=compact_terrain_export(rows,[ids],ascent_penalty=1,terrain_sampler=t,clearance=5);doc=json.loads(pe['prompt_json']);self.assertLessEqual(pe['chars'],12000);self.assertEqual(doc['terrain_revisions'],[SOURCES[101000][1]]);self.assertEqual(len(doc['neighbor_costs']),24);self.assertEqual(doc['unavailable_directed_edges'],0);print('terrain prompt chars',pe['chars'])
        print('actual Felis sample: endpoint given/best',round(b['segments'][0]['candidate_costs']['given'],2),round(b['segments'][0]['cost'],2),'terrain cost on endpoint-optimized/best',round(s['candidate_costs']['ai'],2),round(s['cost'],2),'elapsed',round(elapsed,4),'cached pairs',len(t.grids[101000].cache),'peak ground range',round(min(x['max_ground_y'] for x in s['legs']),2),round(max(x['max_ground_y'] for x in s['legs']),2))
    def test_real_map200(self):
        if ROOT is None or not ROOT.exists(): self.skipTest('local source absent')
        t=GuideTerrain(ROOT,ATLAS);g=t.load(200000);self.assertEqual(g.n,513);ox,oz,sw,sh,_=g.xf;i,j=g.grid_xy(ox+sw*.25,oz+sh*.25);self.assertAlmostEqual(i,128);self.assertAlmostEqual(j,384)
        self.assertGreaterEqual(g.anchor_ground_y(ox,oz),g.low);self.assertLessEqual(g.anchor_ground_y(ox,oz),g.high)

if __name__=='__main__':unittest.main(verbosity=2)
