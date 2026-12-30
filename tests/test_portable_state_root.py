import importlib.util,sys,tempfile,unittest,json,hashlib,os
from pathlib import Path
from unittest.mock import patch
q=Path(__file__).resolve().parent

from ap_map_overlay import app_meta as m
class Portable(unittest.TestCase):
    def setUp(self):self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
    def install(self,version):
        p=self.root/'staratlas-versions'/version;p.mkdir(parents=True);return p/'StarAtlas.exe'
    def init(self):
        (self.root/'.staratlas-portable.json').write_text(json.dumps({'schema':'staratlas-portable-v1'})); (self.root/'state').mkdir()
    def test_version_and_rollback_same_path(self):
        a,b=self.install('v1'),self.install('v2');self.init(); state=self.root/'state'
        vals={'user_progress.json':b'completed-checks','gps_route.json':b'paused-current-route','settings.json':b'preferences','route_catalog/custom.json':b'custom route'}
        for name,data in vals.items():p=state/name;p.parent.mkdir(exist_ok=True,parents=True);p.write_bytes(data)
        for exe in (a,b,a):
            with patch.object(sys,'frozen',True,create=True),patch.object(sys,'executable',str(exe)):
                self.assertEqual(m.state_dir(),state)
                self.assertEqual({name:(m.state_dir()/name).read_bytes() for name in vals},vals)
    def test_flat_and_source_unchanged(self):
        exe=self.root/'StarAtlas.exe';self.assertEqual(m._portable_state_dir(exe),self.root/'state')
        with patch.object(sys,'frozen',False,create=True),patch.object(m,'resource_root',return_value=self.root):self.assertEqual(m.state_dir(),self.root/'state')
    def test_missing_marker_and_state_reject(self):
        a=self.install('v1');self.assertRaises(RuntimeError,m._portable_state_dir,a)
        (self.root/'.staratlas-portable.json').write_text('{"schema":"staratlas-portable-v1"}');self.assertRaises(RuntimeError,m._portable_state_dir,a)
        self.assertFalse((a.parent/'state').exists())
    def test_invalid_marker_and_conflict_reject(self):
        a=self.install('v1');self.init(); marker=self.root/'.staratlas-portable.json';marker.write_text('{}');self.assertRaises(RuntimeError,m._portable_state_dir,a);marker.write_text('{"schema":"staratlas-portable-v1"}');(a.parent/'state').mkdir();self.assertRaises(RuntimeError,m._portable_state_dir,a)
    def test_actual_progress_route_profile_after_version_switch(self):

        from ap_map_overlay.database import MapDatabase
        from ap_map_overlay.gps_router import GpsNavigator
        a,b=self.install('v1'),self.install('v2');self.init()
        def reopen(exe):
            with patch.object(sys,'frozen',True,create=True),patch.object(sys,'executable',str(exe)):
                state=m.state_dir()
            db=MapDatabase(state_file=state/'user_progress.json');gps=GpsNavigator(db,state/'gps_route.json');return db,gps
        db,gps=reopen(a); first=next(p for p in db.pois_by_area[100000] if p.group_id=='chest');pid=db.create_profile('Friend fixture');db.mark_done(first.id);db.update_filters(hide_done=True,active_groups=['chest']);gps.add_waypoint_world(100000,first.world_x,first.world_z);gps.add_waypoint_world(100000,first.world_x+20,first.world_z);gps.set_active_index(1);snap=gps.set_paused(True)
        for exe in (b,a):
            db2,gps2=reopen(exe);self.assertEqual(db2.active_profile_id,pid);self.assertTrue(db2.is_done(first.id));self.assertTrue(db2.hide_done);self.assertEqual(set(db2.active_groups),{'chest'});self.assertEqual(gps2.get_snapshot(),snap)
if __name__=='__main__':unittest.main(verbosity=2)