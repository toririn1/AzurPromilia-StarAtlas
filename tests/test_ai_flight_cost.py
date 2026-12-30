import unittest, json, itertools, math, hashlib, time, os
from pathlib import Path
from ap_map_overlay.ai_flight_cost import plan,compact_export,resolve_alias_order,MAX_GOALS


def rows(coords):
    return {i:{'id':i,'area_id':r,'world_x':x,'world_y':y,'world_z':z,'name_ko':i} for i,r,x,y,z in coords}

class Tests(unittest.TestCase):
    def setUp(self):
        self.p=rows([('a',100000,0,0,0),('b',100000,1,20,0),('c',100000,2,0,0),('d',100000,4,5,0)])
    def test_exact_directed(self):
        s=['a','b','c','d'];r=plan(self.p,[s],ascent_penalty=3,ai_order=[s])['segments'][0]
        def cost(t):
            return sum(math.hypot(self.p[a]['world_x']-self.p[b]['world_x'],self.p[a]['world_z']-self.p[b]['world_z'])+3*max(0,self.p[b]['world_y']-self.p[a]['world_y']) for a,b in zip(t,t[1:]))
        brute=min(cost(('a',)+x) for x in itertools.permutations(s[1:]))
        self.assertAlmostEqual(r['cost'],brute);self.assertTrue(r['optimal_under_heuristic']);self.assertEqual(set(r['order']),set(s));self.assertEqual(r['order'][0],'a')
        self.assertGreaterEqual(r['candidate_costs']['ai'],r['cost']);self.assertEqual(len(r['legs']),3)
    def test_asymmetry(self):
        a=plan(self.p,[['a','b']],ascent_penalty=2)['segments'][0]['cost'];b=plan(self.p,[['b','a']],ascent_penalty=2)['segments'][0]['cost'];self.assertEqual(a,41);self.assertEqual(b,1)
    def test_no_link_cross_segment(self):
        self.p['d']['area_id']=101000;r=plan(self.p,[['a','b'],['d']]);self.assertEqual(len(r['segments'][0]['legs']),1);self.assertEqual(r['segments'][1]['legs'],[]);self.assertFalse(r['inferred_teleports']);self.assertFalse(r['activation_permitted'])
        with self.assertRaises(ValueError):plan(self.p,[['a','d']])
    def test_invalid(self):
        for seg,kw in [([['a','a']],{}),([['a','unknown']],{}),([['a','b']],{'ai_order':[['b','a']]}),([['a','b']],{'ai_order':[['a','c']]}),([['a','b']],{'ascent_penalty':True}),([['a','b']],{'mode':'ground'}),([['a','b']],{'clearance':10})]:
            with self.assertRaises(ValueError):plan(self.p,seg,**kw)
    def test_missing_height(self):
        self.p['b']['world_y']=None
        with self.assertRaises(ValueError):plan(self.p,[['a','b']],ascent_penalty=1)
        r=plan(self.p,[['a','b']],ascent_penalty=0)['segments'][0]['legs'][0];self.assertIsNone(r['endpoint_dy_m']);self.assertIsNone(r['ascent_proxy_m']);self.assertEqual(r['cost'],1)
        self.assertIsNone(json.loads(compact_export(self.p,[['a','b']])['prompt_json'])['points'][1][-1])
    def test_raster_proxy(self):
        def samp(a,b):return {'complete':True,'revision':'synthetic-raster','max_ground_y':100}
        r=plan(self.p,[['a','b']],ascent_penalty=2,terrain_sampler=samp,clearance=5)['segments'][0]['legs'][0]
        self.assertEqual(r['cost'],211);self.assertEqual(r['required_height_proxy'],105);self.assertEqual(r['terrain_revision'],'synthetic-raster');self.assertFalse(r['verified_travel'])
        r=plan(self.p,[['a','b']],terrain_sampler=samp,clearance=5,altitude_limit=90)['segments'][0];self.assertEqual(r['status'],'unresolved');self.assertIsNone(r['order'])
        r=plan(self.p,[['a','b']],terrain_sampler=lambda a,b:{'complete':False},clearance=5)['segments'][0];self.assertEqual(r['status'],'unresolved')
    def test_prompt_alias(self):
        c=compact_export(self.p,[['a','b','c','d']],ascent_penalty=2);v=json.loads(c['prompt_json']);self.assertLessEqual(c['chars'],12000);self.assertLessEqual(len(v['neighbor_costs']),200);self.assertEqual(resolve_alias_order([['p01','p03','p02','p04']],c['aliases']),[['a','c','b','d']]);self.assertNotIn('world_x',c['prompt_json'])
        with self.assertRaises(ValueError):resolve_alias_order([['p99']],c['aliases'])
    def test_actual_static_sample(self):
        base=os.environ.get("STARATLAS_TERRAIN_FIXTURE_ROOT")
        if not base:self.skipTest("optional local fixture root not set")
        q=Path(base)/"interop-guide-preview/atlas-static-catalog.json"
        if not q.exists():self.skipTest("optional local fixture absent")
        raw=q.read_bytes();self.assertEqual(hashlib.sha256(raw).hexdigest(),'01a20c1c5025c842723a932c7197a392e2933b1d6a4acbf0a7d8150ba358d325')
        data=json.loads(raw);src=sorted((x for x in data['points'] if x['area_id']==101000 and x['category']=='boss'),key=lambda x:x['id'])[:8];p={x['id']:x for x in src};s=list(p);a=time.perf_counter();r=plan(p,[s],ascent_penalty=1);dt=time.perf_counter()-a;c=compact_export(p,[s],ascent_penalty=1);v=r['segments'][0]
        self.assertEqual(len(s),8);self.assertEqual(set(s),set(v['order']));self.assertLessEqual(v['cost'],v['candidate_costs']['given']+1e-9);self.assertTrue(v['optimal_under_heuristic']);print('static_sample goals',len(s),'cost given/best',round(v['candidate_costs']['given'],2),round(v['cost'],2),'prompt chars',c['chars'],'elapsed_s',round(dt,4))

if __name__=='__main__':unittest.main(verbosity=2)
