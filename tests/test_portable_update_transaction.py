from pathlib import Path
import sys,unittest,tempfile,hashlib,json,zipfile,os
from unittest.mock import patch,Mock
repo=Path(__file__).resolve().parents[1];sys.path.insert(0,str(repo))
from ap_map_overlay import portable_activation as a,portable_update_controller as c,release_channel as channel
H=lambda b:hashlib.sha256(b).hexdigest()
class Transaction(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()));(self.root/'state').mkdir();(self.root/'state'/'user_progress.json').write_bytes(b'completed checks');(self.root/'state'/'gps_route.json').write_bytes(b'paused route');(self.root/'.staratlas-portable.json').write_text('{"schema":"staratlas-portable-v1"}');self.old_dir=self.root/'staratlas-versions'/'v1.2.0-beta.1';self.old_dir.mkdir(parents=True);self.old_exe=self.old_dir/'StarAtlas.exe';self.old_exe.write_bytes(b'old-test-non-exe');self.old=a.Version(self.old_dir.name,H(self.old_exe.read_bytes()));(self.root/'active-version.json').write_text(json.dumps({'schema':'staratlas-active-v1','current':self.old.tag,'exe_sha256':self.old.exe_sha256,'previous':None}));self.tag='v1.2.0-beta.2';self.commit='1'*40;files={'StarAtlas.exe':b'new-test-non-exe','_internal/data':b'resource'};rows=[{'path':k,'size':len(v),'sha256':H(v),'category':'package_file'} for k,v in sorted(files.items())];md={'schema':'staratlas-release-provenance-v1','stage':'local_package_validated','package_validated':True,'source_commit_binding_verified':True,'release_isolation_screen_passed':True,'public_distribution_approved':True,'release_tag':self.tag,'source_commit':self.commit,'package_files':rows,'package_tree_sha256':H(json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()),'exe_sha256':H(files['StarAtlas.exe'])};self.archive=self.root/'synthetic.zip'
        with zipfile.ZipFile(self.archive,'w') as z:
            for k,v in files.items():z.writestr(k,v)
            z.writestr('BUILD_PROVENANCE.json',json.dumps(md))
        self.release=channel.Release(self.tag,f'https://github.com/{channel.REPOSITORY}/releases/download/{self.tag}/StarAtlas-{self.tag}-update.zip',self.archive.stat().st_size,H(self.archive.read_bytes()),md['exe_sha256'],self.commit,('경로 안내 개선',));self.enterContext(patch.object(c,'installed_root',return_value=self.root));self.addCleanup(c.cancel_restart)
    def unchanged(self):self.assertEqual((self.root/'state'/'user_progress.json').read_bytes(),b'completed checks');self.assertEqual((self.root/'state'/'gps_route.json').read_bytes(),b'paused route');self.assertEqual(self.old_exe.read_bytes(),b'old-test-non-exe')
    def test_click_stage_then_clean_exit(self):
        p=c.prepare_update(self.release,root=self.root,downloader=lambda *args,**kw:self.archive);self.assertEqual(a.read_pointer(self.root).current,self.old);c.arm_restart(p)
        with patch.object(c,'_launch_and_check') as popen:
            popen.assert_not_called();self.assertTrue(c.finish_after_exit(0));popen.assert_called_once();self.assertEqual(popen.call_args.args[0],a.executable(self.root,p.target));self.assertTrue(popen.call_args.kwargs['monitor'])
        self.assertEqual(a.read_pointer(self.root),a.Pointer(p.target,self.old));self.unchanged()
    def test_cancelled_shutdown(self):
        p=c.prepare_update(self.release,root=self.root,downloader=lambda *args,**kw:self.archive);c.arm_restart(p)
        with patch.object(c,'_launch_and_check') as popen:self.assertIsNone(c.finish_after_exit(1));popen.assert_not_called()
        self.assertEqual(a.read_pointer(self.root).current,self.old);self.unchanged()
    def test_launch_failure_restore_old(self):
        p=c.prepare_update(self.release,root=self.root,downloader=lambda *args,**kw:self.archive);c.arm_restart(p)
        with patch.object(c,'_launch_and_check',side_effect=[OSError('blocked'),Mock()]) as popen:self.assertFalse(c.finish_after_exit(0));self.assertEqual(popen.call_count,2)
        self.assertEqual(a.read_pointer(self.root).current,self.old);self.unchanged()
    def test_failed_stage_verification_restarts_current(self):
        p=c.prepare_update(self.release,root=self.root,downloader=lambda *args,**kw:self.archive);c.arm_restart(p)
        with patch.object(c.staging,"_verify_manifest",side_effect=ValueError("fixture")),patch.object(c,"_launch_and_check",return_value=True) as launch:
            self.assertFalse(c.finish_after_exit(0));launch.assert_called_once();self.assertEqual(launch.call_args.args[0],self.old_exe);self.assertFalse(launch.call_args.kwargs["monitor"])
        self.assertEqual(a.read_pointer(self.root).current,self.old);self.unchanged()
    def test_startup_timeout_not_reported_as_verified(self):
        p=c.prepare_update(self.release,root=self.root,downloader=lambda *args,**kw:self.archive);c.arm_restart(p)
        with patch.object(c,"_launch_and_check",return_value=False) as launch:
            self.assertIsNone(c.finish_after_exit(0));launch.assert_called_once()
        self.assertEqual(a.read_pointer(self.root).current,p.target);self.unchanged()
    def test_health_marker_success(self):
        def popen(argv,**kwargs):
            token=kwargs['env']['AP_UPDATE_HEALTH_TOKEN'];folder=self.root/'.staratlas-update-cache';(folder/('ready-'+token)).write_text(token,encoding='ascii');return Mock(poll=lambda:None)
        c._launch_and_check(self.old_exe,self.root,monitor=True,popen=popen)
        self.assertFalse(any((self.root/'.staratlas-update-cache').iterdir()));self.unchanged()
    def test_health_early_exit_and_no_forced_kill(self):
        child=Mock();child.poll.return_value=1
        self.assertRaises(OSError,c._launch_and_check,self.old_exe,self.root,monitor=True,popen=lambda *args,**kw:child)
        child.poll.return_value=None;times=iter([0.,26.]);c._launch_and_check(self.old_exe,self.root,monitor=True,popen=lambda *args,**kw:child,clock=lambda:next(times));child.terminate.assert_not_called();child.kill.assert_not_called();self.unchanged()
if __name__=='__main__':unittest.main(verbosity=2)