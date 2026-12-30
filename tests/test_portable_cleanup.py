"""Safe cleanup uses only synthetic installed packages and never a game."""
import os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from ap_map_overlay import portable_cleanup as cleanup,portable_activation as a,portable_delta as d
from test_code_delta import mk

class Cleanup(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()));(self.root/"state").mkdir();(self.root/"staratlas-versions").mkdir()
        (self.root/".staratlas-portable.json").write_text('{"schema":"staratlas-portable-v1"}')
        (self.root/"state"/"gps.json").write_bytes(b"progress")
        self.files={"StarAtlas.exe":b"test exe","_internal/runtime.dll":b"runtime","LICENSE":b"MIT"}
        self.old=self.package(4);self.old2=self.package(5);self.prev=self.package(6);self.current=self.package(7);self.future=self.package(8)
        self.pointer=a.Pointer(a.Version(self.current.name,d._read(self.current/d.BUILD)["exe_sha256"]),a.Version(self.prev.name,d._read(self.prev/d.BUILD)["exe_sha256"]))
        a._atomic_pointer(self.root,self.pointer)
    def package(self,n):
        tag=f"v1.2.0-beta.{n}";dest=self.root/"staratlas-versions"/tag;mk(dest,tag,str(n)*40,self.files);return dest
    def unchanged(self):
        self.assertEqual(a.read_pointer(self.root),self.pointer)
        self.assertEqual((self.root/"state/gps.json").read_bytes(),b"progress")
        for p in (self.prev,self.current,self.future):self.assertEqual((p/"StarAtlas.exe").read_bytes(),b"test exe")
    def test_old_versions_retired_logs_preserved(self):
        logs=self.old/"logs";logs.mkdir();(logs/"user.log").write_bytes(b"private diagnostics")
        result=cleanup.prune_old_versions(self.root);self.assertEqual(set(result["removed"]),{self.old.name,self.old2.name});self.assertFalse(self.old.exists());self.assertFalse(self.old2.exists())
        self.assertEqual(next((self.root/"state/archived-update-logs").glob("*/user.log")).read_bytes(),b"private diagnostics")
        self.assertGreater(result["bytes"],0);self.unchanged()
    def test_protected_logs_kept_without_retaining_program_files(self):
        logs=self.old/"logs";logs.mkdir();(logs/"private.log").write_bytes(b"diagnostics")
        with patch.object(cleanup,"_archive_logs",side_effect=PermissionError("fixture")):
            self.assertIn(self.old.name,cleanup.prune_old_versions(self.root)["removed"])
        self.assertEqual(set(x.name for x in self.old.iterdir()),{"logs"});self.assertEqual((logs/"private.log").read_bytes(),b"diagnostics")
        self.assertEqual(cleanup.prune_old_versions(self.root)["skipped"],[]);self.unchanged()
    def test_modified_or_unknown_files_preserved(self):
        (self.old/"user.txt").write_bytes(b"don't delete")
        (self.old2/"_internal/runtime.dll").write_bytes(b"modified")
        result=cleanup.prune_old_versions(self.root);self.assertEqual(result["removed"],[]);self.assertEqual(set(result["skipped"]),{self.old.name,self.old2.name})
        self.assertEqual((self.old/"user.txt").read_bytes(),b"don't delete");self.assertEqual((self.old2/"_internal/runtime.dll").read_bytes(),b"modified");self.unchanged()
    def test_partial_cleanup_resumes_only_owned_marker(self):
        meta=d._read(self.old/d.BUILD);(self.old/cleanup.RETIRE).write_bytes(d.canonical({"schema":"staratlas-retire-v1","tag":self.old.name,"tree":meta["package_tree_sha256"]}))
        (self.old/"StarAtlas.exe").unlink()
        result=cleanup.prune_old_versions(self.root);self.assertIn(self.old.name,result["removed"]);self.unchanged()
    def test_no_previous_no_deletion(self):
        a._atomic_pointer(self.root,a.Pointer(self.pointer.current));self.assertEqual(cleanup.prune_old_versions(self.root)["removed"],[]);self.assertTrue(self.old.exists())
    def test_abandoned_owned_stage_removed_unknown_stage_preserved(self):
        stage=self.root/"staratlas-versions/.delta-stage-abcdefgh";stage.mkdir();(stage/"partial.tmp").write_bytes(b"owned")
        other=self.root/"staratlas-versions/.delta-stage-ijklmnop";other.mkdir();(other/"user.txt").write_bytes(b"unowned")
        marker=cleanup.mark_stage(self.root,stage);os.utime(marker,(time.time()-90000,time.time()-90000))
        self.assertEqual(cleanup.clean_stale_downloads(self.root),1);self.assertFalse(stage.exists());self.assertFalse(marker.exists());self.assertTrue(other.exists());self.unchanged()
    def test_stale_private_cache_only(self):
        cache=self.root/".staratlas-update-cache";cache.mkdir()
        stale=cache/"download-abcdefgh.zip";stale.write_bytes(b"old")
        fresh=cache/"download-12345678.zip";fresh.write_bytes(b"new")
        user=cache/"my-file.zip";user.write_bytes(b"user")
        for p in (stale,user):os.utime(p,(time.time()-90000,time.time()-90000))
        managed=self.root/"state/.workshop-cache-abcdefgh";managed.write_bytes(b"cache")
        unknown=self.root/"state/user_progress.tmp";unknown.write_bytes(b"progress")
        for p in (managed,unknown):os.utime(p,(time.time()-90000,time.time()-90000))
        self.assertEqual(cleanup.clean_stale_downloads(self.root),2);self.assertFalse(stale.exists());self.assertFalse(managed.exists());self.assertTrue(unknown.exists());self.assertTrue(fresh.exists());self.assertTrue(user.exists());self.unchanged()

if __name__=="__main__":unittest.main()
