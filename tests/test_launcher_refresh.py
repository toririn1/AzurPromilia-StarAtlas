import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from ap_map_overlay import launcher_refresh as r, launcher_payload as p

class LauncherRefreshTests(unittest.TestCase):
    def test_verified_one_time_refresh(self):
        with tempfile.TemporaryDirectory(prefix='launcher-refresh-') as td:
            root=Path(td);(root/'state').mkdir();(root/'staratlas-versions').mkdir()
            (root/'.staratlas-portable.json').write_text('{"schema":"staratlas-portable-v1"}')
            pointer=root/'active-version.json';pointer.write_text(json.dumps({'schema':'staratlas-active-v1','current':'v1.2.0-beta.9','exe_sha256':'0'*64,'previous':None}))
            launcher=root/'StarAtlas.exe';launcher.write_bytes(b'old launcher')
            progress=root/'state'/'progress.json';progress.write_bytes(b'{"completed":47}')
            old=hashlib.sha256(launcher.read_bytes()).hexdigest(); before=pointer.read_bytes(),progress.read_bytes()
            self.assertFalse(r.refresh_root_launcher(root))
            with patch.object(p,'LAUNCHER_SHA256','1'*64),self.assertRaises(ValueError):
                r.refresh_root_launcher(root,known={old})
            self.assertEqual(launcher.read_bytes(),b'old launcher')
            self.assertTrue(r.refresh_root_launcher(root,known={old}))
            self.assertEqual(hashlib.sha256(launcher.read_bytes()).hexdigest(),p.LAUNCHER_SHA256)
            self.assertFalse(r.refresh_root_launcher(root,known={old}))
            self.assertEqual((pointer.read_bytes(),progress.read_bytes()),before)
            self.assertFalse(list(root.glob('.staratlas-launcher-*')))