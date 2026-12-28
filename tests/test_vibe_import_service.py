"""Integration tests: local static catalog, isolated dummy state, no live profile."""
from pathlib import Path
import json,os,tempfile,unittest
from unittest.mock import patch
from ap_map_overlay.database import MapDatabase,GROUP_META
from ap_map_overlay.vibe_import_service import preview_file,apply_confirmed
from ap_map_overlay.vibe_adapter import SCHEMA
from ap_map_overlay import profiles

MAPS=os.environ.get('VIBE_STATIC_MAP_DIR')
TMP=os.environ.get('VIBE_TEST_TMP')
@unittest.skipUnless(MAPS and TMP,'Set local verified VIBE_STATIC_MAP_DIR and VIBE_TEST_TMP (F-drive)')
class TestVibeImport(unittest.TestCase):
    def setUp(self):
        self.t=tempfile.TemporaryDirectory(dir=TMP);self.addCleanup(self.t.cleanup);self.p=Path(self.t.name)
        self.db=MapDatabase(state_file=self.p/'state.json');self.f=self.p/'backup.json'
        self.f.write_text(json.dumps({'schema':SCHEMA,'exported_at':1800000000000,'regions':{'valley':{'found':['100:1300825','world_reborn_pos:150115','unknown'],'foundAt':{}}}}),encoding='utf-8')
        self.before=self.db.state_file.read_bytes();self.pv=preview_file(self.db,self.f,MAPS)
    def test_preview_no_mutation(self):
        self.assertEqual(self.pv['counts'],{'review_external_unverified':1,'respawning_excluded':1,'source_catalog_missing':1});self.assertEqual(self.db.state_file.read_bytes(),self.before)
    def test_requires_consent(self):
        with self.assertRaises(ValueError):apply_confirmed(self.db,self.f,MAPS,self.pv,accepted=False)
        self.assertEqual(self.db.state_file.read_bytes(),self.before)
    def test_rollback(self):
        with patch.object(self.db,'_write_progress',side_effect=OSError('disk failure')):
            with self.assertRaises(OSError):apply_confirmed(self.db,self.f,MAPS,self.pv,accepted=True)
        self.assertEqual(self.db.state_file.read_bytes(),self.before);self.assertFalse(self.db.done_map)
    def test_source_and_backup_reload(self):
        settings=self.db._saved_settings();r=apply_confirmed(self.db,self.f,MAPS,self.pv,accepted=True)
        self.assertEqual(r['imported'],1);self.assertEqual(self.db._saved_settings(),settings);self.assertFalse(self.db.auto_history);self.assertFalse(self.db.verified_undone)
        rec=self.db.done_map['worldmap_100.json:1300825'];self.assertEqual(rec['source'],'external_vibe_reviewed');self.assertFalse(rec['external_provenance']['individually_seen']);self.assertEqual(len(rec['external_provenance']['source_map_sha256']),64)
        self.assertTrue(Path(r['backup']).is_file());name,data=profiles.load_bundle(Path(r['profile_backup']),self.db._defaults,GROUP_META);self.assertFalse(data['done_map'])
        reload=MapDatabase(state_file=self.db.state_file);self.assertEqual(reload.done_map,self.db.done_map)
        bundle=self.p/'new-profile.json';reload.export_profile_bundle(bundle);_,data=profiles.load_bundle(bundle,reload._defaults,GROUP_META);self.assertEqual(data['done_map'],self.db.done_map)
    def test_stale(self):
        apply_confirmed(self.db,self.f,MAPS,self.pv,accepted=True)
        with self.assertRaises(ValueError):apply_confirmed(self.db,self.f,MAPS,self.pv,accepted=True)
    def test_file_changed(self):
        self.f.write_bytes(self.f.read_bytes()+b' ')
        with self.assertRaises(ValueError):apply_confirmed(self.db,self.f,MAPS,self.pv,accepted=True)
