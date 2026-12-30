import hashlib,json,stat,unittest,tempfile,zipfile
from pathlib import Path
from ap_map_overlay.portable_update import stage_verified_zip,UpdateError
from unittest.mock import patch
q=Path(__file__).resolve().parent
H=lambda b:hashlib.sha256(b).hexdigest()
class Stage(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())); (self.root/'staratlas-versions').mkdir();(self.root/'state').mkdir();(self.root/'state'/'user_progress.json').write_bytes(b'prior-progress');(self.root/'.staratlas-portable.json').write_text('{"schema":"staratlas-portable-v1"}');self.old=self.root/'staratlas-versions'/'v1.0.0';self.old.mkdir();(self.old/'StarAtlas.exe').write_bytes(b'old-not-a-real-exe');self.tag='v1.1.0';self.commit='1'*40
    def archive(self,extras=(),approved=True,wrong_file=False,tag=None):
        p=self.root/'test.zip'; files={'StarAtlas.exe':b'new-not-a-real-exe','_internal/resource':b'data'}; rows=[{'path':k,'size':len(v),'sha256':H(v),'category':'package_file'} for k,v in sorted(files.items())]; m={'schema':'staratlas-release-provenance-v1','stage':'local_package_validated','package_validated':True,'release_isolation_screen_passed':True,'source_commit_binding_verified':True,'public_distribution_approved':approved,'source_commit':self.commit,'release_tag':tag or self.tag,'package_files':rows,'package_tree_sha256':H(json.dumps(rows,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()),'exe_sha256':H(files['StarAtlas.exe'])};
        with zipfile.ZipFile(p,'w') as z:
            for k,v in files.items():z.writestr(k,b'evil' if wrong_file and k.startswith('_internal') else v)
            z.writestr('BUILD_PROVENANCE.json',json.dumps(m))
            for k,v in extras:z.writestr(k,v)
        return p,H(p.read_bytes())
    def stage(self,p,d):return stage_verified_zip(p,self.root,tag=self.tag,digest=d,commit=self.commit,exe_name='StarAtlas.exe')
    def assert_old(self):
        self.assertFalse(list((self.root/"staratlas-versions").glob(".stage-*")))
        self.assertEqual((self.root/'state'/'user_progress.json').read_bytes(),b'prior-progress');self.assertEqual((self.old/'StarAtlas.exe').read_bytes(),b'old-not-a-real-exe')
    def test_success_keeps_state_and_old(self):
        p,d=self.archive(); target=self.stage(p,d);self.assertEqual(target.name,self.tag);self.assertEqual((target/'StarAtlas.exe').read_bytes(),b'new-not-a-real-exe');self.assert_old();self.assertRaises(UpdateError,self.stage,p,d)
    def test_bad_digest_and_invalid_zip_path(self):
        p,d=self.archive();self.assertRaises(UpdateError,self.stage,p,'0'*64)
        for seq in ('../escape','/absolute','state/user_progress.json','logs/private','ops_cloudflare/config','ops_private/asset','folder/CON.txt','a:stream','a./x','_INTERNAL/RESOURCE','_internal/resource/child'):
            p,d=self.archive(((seq,b'bad'),));self.assertRaises(UpdateError,self.stage,p,d);self.assertFalse((self.root/'staratlas-versions'/self.tag).exists());self.assert_old()
    def test_symlink_and_extra_file(self):
        sy=zipfile.ZipInfo('link');sy.create_system=3;sy.external_attr=(stat.S_IFLNK|0o777)<<16
        for entry in (sy,'extra.txt'):
            p,d=self.archive(((entry,b'bad'),));self.assertRaises(UpdateError,self.stage,p,d);self.assert_old()
    def test_unapproved_wrong_identity_and_corrupt(self):
        for opts in ({'approved':False},{'wrong_file':True},{'tag':'v9.9.9'}):
            p,d=self.archive(**opts);self.assertRaises(UpdateError,self.stage,p,d);self.assertFalse((self.root/'staratlas-versions'/self.tag).exists());self.assert_old()
    def test_failed_publish_keeps_old(self):
        p,d=self.archive();
        with patch('ap_map_overlay.portable_update.os.rename',side_effect=OSError('disk failure')):self.assertRaises(OSError,self.stage,p,d)
        self.assertFalse((self.root/'staratlas-versions'/self.tag).exists());self.assert_old()
if __name__=='__main__':unittest.main(verbosity=2)