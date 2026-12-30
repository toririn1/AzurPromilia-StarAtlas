import sys,unittest,tempfile,json,hashlib
from pathlib import Path
from unittest.mock import Mock,patch
from ap_map_overlay.portable_activation import *
q=Path(__file__).resolve().parent
class Activation(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()));(self.root/'state').mkdir();(self.root/'staratlas-versions').mkdir();(self.root/'.staratlas-portable.json').write_text('{"schema":"staratlas-portable-v1"}');(self.root/'state'/'user_progress.json').write_bytes(b'completed-points');(self.root/'state'/'gps_route.json').write_bytes(b'paused-route');self.a=self.version('v1.0.0',b'old');self.b=self.version('v1.1.0',b'new');self.prior={'schema':'staratlas-active-v1','current':self.a.tag,'exe_sha256':self.a.exe_sha256,'previous':None};(self.root/'active-version.json').write_text(json.dumps(self.prior));self.launch=Mock();self.verify=Mock(return_value=True)
    def version(self,tag,data):
        folder=self.root/'staratlas-versions'/tag;folder.mkdir();(folder/'StarAtlas.exe').write_bytes(data);return Version(tag,hashlib.sha256(data).hexdigest())
    def perform(self,**opts):return activate_after_clean_exit(self.root,expected_current=self.a,target=self.b,clean_exit=opts.get('clean_exit',True),verify_stage=self.verify,launch=self.launch)
    def unchanged_state(self):self.assertEqual((self.root/'state'/'user_progress.json').read_bytes(),b'completed-points');self.assertEqual((self.root/'state'/'gps_route.json').read_bytes(),b'paused-route')
    def test_success(self):
        self.assertTrue(self.perform());self.assertEqual(read_pointer(self.root),Pointer(self.b,self.a));self.launch.assert_called_once_with(executable(self.root,self.b));self.unchanged_state()
    def test_no_clean_exit_or_failed_stage(self):
        self.assertRaises(ActivationError,self.perform,clean_exit=False);self.verify.return_value=False;self.assertRaises(ActivationError,self.perform);self.assertEqual(read_pointer(self.root).current,self.a);self.launch.assert_not_called();self.unchanged_state()
    def test_launch_failed_rolls_pointer_back(self):
        self.launch.side_effect=[OSError('startup refused'),None];self.assertFalse(self.perform());self.assertEqual(read_pointer(self.root),Pointer(self.a));self.assertEqual(self.launch.call_count,2);self.unchanged_state()
    def test_wrong_hash_and_atomic_write_failure(self):
        with patch('ap_map_overlay.portable_activation.os.replace',side_effect=OSError('disk failure')):self.assertRaises(OSError,self.perform)
        self.assertEqual(read_pointer(self.root).current,self.a);(self.root/'staratlas-versions'/self.b.tag/'StarAtlas.exe').write_bytes(b'tampered');self.assertRaises(ActivationError,self.perform);self.launch.assert_not_called();self.unchanged_state()
if __name__=='__main__':unittest.main(verbosity=2)