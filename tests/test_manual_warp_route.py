"""Manual warp builder/importer tests, synthetic state only."""
import os,sys,pathlib,tempfile,math,json,time,unittest,copy
from types import SimpleNamespace as NS
from unittest.mock import patch
from ap_map_overlay.feature_modules import override_modules
from ap_map_overlay.database import MapProjection,MapDatabase
from ap_map_overlay.easy_route_core import groups_for,union_ids
from ap_map_overlay.gps_router import GpsNavigator,native_point_in_bounds
from ap_map_overlay.exact_route_import import prepare_exact_import,confirm_exact_import
from ap_map_overlay.route_catalog import validate
from ap_map_overlay.manual_warp_route import build,validate_manual_warp_payload

class Tests(unittest.TestCase):
 def setUp(self):
    tmp=pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
    self.path=tmp/'gps.json'
    proj=MapProjection(8192,8192,8192,8192,0,0,0)
    self.area=NS(area_id=100000,projection=proj,boundary_z7=[(10,10),(8000,10),(8000,8000),(10,8000)])
    self.by={}
    for id,x,c in [('a',0,'capturable_kibo'),('b',15,'capturable_kibo'),('c',1000,'capturable_kibo'),('d',1040,'capturable_kibo'),('w',980,'teleport')]:
        u,v=proj.world_to_pixel(x,0)
        self.by[id]=NS(id=id,category=c,area_id=100000,world_x=x,world_z=0,world_y=0,native_px=u,native_py=v,name=id,name_ko=id)
    self.ids=['a','b','c','d']
    self.db=NS(areas={100000:self.area},poi_by_id=self.by,pois_by_area={},gps_follow_mode="strict")
    self.nav=GpsNavigator(self.db,self.path)
    self.t=100.0
    self.enterContext(patch("ap_map_overlay.gps_router.time.perf_counter",lambda:self.t))
 def build(self,**kw):
    return build(self.ids,100000,'a','synthetic',self.by,self.area,native_point_in_bounds,**kw)
 def test_default_off_and_high_cost_fallback(self):
    for opts in ({},{"confirmed_warp_ids":['w'],"manual_warp_from_current":True,"penalty":2000}):
        r=self.build(**opts);self.assertEqual(r['anchor_count'],0);self.assertEqual(r['goal_count'],4)
        self.assertEqual(len(r['route']['strokes']),1);self.assertFalse(self.path.exists())
 def test_access_validation(self):
    for opts in ({"confirmed_warp_ids":['w'],"penalty":100},
                 {"confirmed_warp_ids":['w'],"manual_warp_from_current":True,"penalty":0},
                 {"confirmed_warp_ids":['w'],"manual_warp_from_current":True,"penalty":True},
                 {"confirmed_warp_ids":['w'],"manual_warp_from_current":True,"penalty":1e100},
                 {"confirmed_warp_ids":['a'],"manual_warp_from_current":True,"penalty":100},
                 {"confirmed_warp_ids":['w','w'],"manual_warp_from_current":True,"penalty":100},
                 {"confirmed_warp_ids":['unknown'],"manual_warp_from_current":True,"penalty":100}):
        with self.assertRaises(ValueError):self.build(**opts)
    self.by['w'].area_id=101000
    with self.assertRaises(ValueError):self.build(confirmed_warp_ids=['w'],manual_warp_from_current=True,penalty=100)
 def test_exact_synthetic_transfer(self):
    r=self.build(confirmed_warp_ids=['w'],manual_warp_from_current=True,penalty=100,now="2026-12-28")
    self.assertEqual(r['goal_ids'],self.ids);self.assertEqual(r['anchor_count'],1);self.assertEqual(r['breaks'],[2])
    self.assertEqual(validate(r['route'])['vertices'],5)
    self.assertEqual(r['manual_warps'][0]['warp_id'],'w')
    with self.assertRaises(ValueError):prepare_exact_import(self.nav,r['route'])
    token=prepare_exact_import(self.nav,r['route'],allow_manual_warps=True);self.assertFalse(self.path.exists())
    self.assertEqual((token['goal_count'],token['anchor_count']),(4,1))
    with self.assertRaises(ValueError):confirm_exact_import(self.nav,r['route'],confirmation={**token,'allow_manual_warps':False})
    snapshot,receipt=confirm_exact_import(self.nav,r['route'],confirmation=token)
    self.assertEqual(json.loads(receipt.read_text(encoding='utf-8'))['original_payload'],r['route'])
    self.assertTrue(all(p.poi_id is None for p in snapshot.waypoints))
    self.assertEqual([p.warp_anchor_id for p in snapshot.waypoints],[None,None,'w',None,None])
    self.assertEqual(GpsNavigator(self.db,self.path).get_snapshot(),snapshot)
    self.assertEqual([p.segment_id for p in snapshot.waypoints],[0,0,1,1,1])
    self.assertFalse(snapshot.connected(1));self.assertAlmostEqual(snapshot.remaining_m,r['moving_m'])
    self.assertEqual(self.nav.update_player_position(100000,0,0)['next_index'],1)
    self.assertEqual(self.nav.update_player_position(100000,15,0)['next_index'],2)
    current=self.nav.get_snapshot();self.assertTrue(current.at_transfer)
    self.assertTrue(current.waiting_for_transfer(15,0))
    overlay=self.nav.compute_minimap_overlay(100000,15,0,1920,1080)
    self.assertTrue(overlay['transferring']);self.assertIsNone(overlay['next_segment']);self.assertFalse(overlay['lane_dashes'])
    self.assertIsNone(self.nav.update_player_position(100000,15,0))
    self.assertIsNone(self.nav.update_player_position(101000,980,0))
    self.assertIsNone(self.nav.update_player_position(100000,1040,0))
    self.assertEqual(self.nav.get_snapshot().active_idx,2)
    self.assertIsNone(self.nav.update_player_position(100000,980,0))
    self.t+=.1
    self.assertEqual(self.nav.update_player_position(100000,980,0,observation_mono=self.t)['next_index'],3)
    self.assertEqual(self.nav.update_player_position(100000,1000,0)['next_index'],4)
    self.assertEqual(self.nav.update_player_position(100000,1040,0)['event'],'route_completed')
 def test_import_all_modes_disabled_feature(self):
    route=self.build(confirmed_warp_ids=['w'],manual_warp_from_current=True,penalty=100)['route']
    with override_modules(route_segments=False,free_follow_compass=True):
        token=prepare_exact_import(self.nav,route,allow_manual_warps=True)
        confirm_exact_import(self.nav,route,confirmation=token)
        for mode in ('strict','relaxed','free'):
            self.db.gps_follow_mode=mode
            self.nav.restart_route()
            self.nav.update_player_position(100000,0,0)
            self.nav.update_player_position(100000,15,0)
            self.assertTrue(self.nav.get_snapshot().at_manual_warp)
            self.assertFalse(self.nav.get_snapshot().connected(1))
            self.t+=.1
            self.assertIsNone(self.nav.update_player_position(100000,1040,0,observation_mono=self.t))
            self.t+=.1
            self.assertEqual(self.nav.update_player_position(100000,980,0,observation_mono=self.t)['next_index'],3)
            self.assertEqual(self.db.gps_follow_mode,mode)
 def test_forged_metadata_rejected(self):
    src=self.build(confirmed_warp_ids=['w'],manual_warp_from_current=True,penalty=100)['route']
    for tamper in (
        lambda x:x['provenance'].pop('manual_warp_schema'),
        lambda x:[x["provenance"].pop(k,None) for k in ("manual_warp_schema","manual_warps","point_roles","confirmed_warp_ids","warp_access_assumption","warp_penalty_equivalent_m","anchor_count")],
        lambda x:x['provenance']['manual_warps'][0].update(warp_name='fake'),
        lambda x:x['provenance']['manual_warps'][0].update(warp_id='a'),
        lambda x:x['provenance']['manual_warps'][0].update(manual=1),
        lambda x:x['provenance']['point_roles'].__setitem__(3,123),
        lambda x:x['provenance']['point_roles'][2].update(point_id='a'),
        lambda x:x['provenance'].update(anchor_count=2),
        lambda x:x['provenance'].update(confirmed_warp_ids=[]),
        lambda x:x['provenance'].update(warp_penalty_equivalent_m=0),
        lambda x:x['strokes'][1]['points'][0].__setitem__(0,4000.0),
        lambda x:x['strokes'][0]['points'][0].__setitem__(0,4000.0),
        lambda x:x['strokes'][0].update(poi_ids=['a','b']),
        lambda x:x.update(source='other'),
    ):
        bad=copy.deepcopy(src);tamper(bad)
        with self.assertRaises(ValueError):prepare_exact_import(self.nav,bad,allow_manual_warps=True)
        self.assertFalse(self.path.exists())
    self.by['w'].area_id=101000
    with self.assertRaises(ValueError):prepare_exact_import(self.nav,src,allow_manual_warps=True)
 def test_actual_33_catalog_dry_run(self):
    if os.environ.get('STARATLAS_TEST_ACTUAL_STATIC')!='1':self.skipTest('optional static map')
    db=MapDatabase(state_file=self.path.parent/'isolated-progress.json')
    region=100000;pois=db.pois_by_area[region];p=db.poi_by_id
    ids=union_ids([groups_for(pois,region,"shiny",q)[0] for q in ('nightfall','phantomfly','\uc545\uc18c\ub85c\ub4dc')])
    self.assertEqual(len(ids),33)
    area=db.areas[region]
    # Synthetic permission scenario only, NOT evidence of user's unlocks.
    warps=[x.id for x in pois if x.category=='teleport' and native_point_in_bounds(area,x.native_px,x.native_py)]
    self.assertEqual(len(warps),12)

    t=time.monotonic()
    r=build(ids,region,ids[0],'actual 33 fixture',p,area,native_point_in_bounds,confirmed_warp_ids=warps,manual_warp_from_current=True,penalty=400)
    print('actual 33:',{k:r[k] for k in ('goal_count','anchor_count','baseline_m','moving_m','cost_proxy')},'ms',round(1000*(time.monotonic()-t),2))
    self.assertEqual(r['manual_warps'][0]['warp_id'],'worldmap_100.json:200131')
    self.assertEqual(r['manual_warps'][0]['warp_name'],'연암 산지·성맥 노드')
    self.assertEqual(r['goal_count'],33);self.assertEqual(r['anchor_count'],1)
    self.assertEqual(len(r['route']['strokes']),2);self.assertEqual(set(r['goal_ids']),set(ids));self.assertEqual(r['goal_ids'][0],ids[0])
    self.assertAlmostEqual(r['cost_proxy'],3063.874,places=3)
    nav=GpsNavigator(NS(areas={region:area},poi_by_id=p,pois_by_area={},gps_follow_mode='strict'),self.path)
    token=prepare_exact_import(nav,r['route'],allow_manual_warps=True)
    self.assertEqual(token['vertices'],34);self.assertEqual(token['strokes'],2);self.assertFalse(self.path.exists())
    self.assertFalse(token['requires_coordinate_only'])
    with override_modules(route_segments=False):
        self.assertEqual(prepare_exact_import(nav,r['route'],allow_manual_warps=True),token)
if __name__=='__main__':unittest.main(verbosity=2)
