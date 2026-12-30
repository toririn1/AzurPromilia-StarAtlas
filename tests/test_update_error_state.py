import json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from ap_map_overlay import update_error_state as errors,portable_update_controller as controller

class ErrorStateTests(unittest.TestCase):
    def test_bounded_local_event_and_failed_identity(self):
        with tempfile.TemporaryDirectory(prefix='update-error-') as td:
            root=Path(td);(root/'state').mkdir();progress=root/'state'/'progress.json';progress.write_bytes(b'47')
            old=SimpleNamespace(tag='v1.2.0-beta.10',exe_sha256='a'*64)
            new=SimpleNamespace(tag='v1.2.0-beta.11',exe_sha256='b'*64)
            alternate=SimpleNamespace(tag=old.tag,exe_sha256='c'*64)
            errors.mark_failed(root,old,OSError('C:\\Users\\Someone\\file email@example.com token Bearer secret'))
            self.assertTrue(errors.is_failed(root,old));self.assertFalse(errors.is_failed(root,new));self.assertFalse(errors.is_failed(root,alternate))
            log=root/'state'/'logs'/errors.EVENT_FILE
            raw=log.read_text(encoding='utf8');self.assertNotIn('Someone',raw);self.assertNotIn('email@example.com',raw);self.assertNotIn('Bearer secret',raw)
            for i in range(25):errors.record(root,'prepare','failed',target=old,error=ValueError('x'*600))
            self.assertLessEqual(log.stat().st_size,errors.MAX_EVENT_BYTES)
            for line in log.read_text(encoding='utf8').splitlines():json.loads(line)
            self.assertEqual(progress.read_bytes(),b'47')
            self.assertFalse(list((root/'state'/'logs').glob('.support-event-*')))
    def test_damaged_release_is_not_reoffered(self):
        old=SimpleNamespace(tag='v1.2.0-beta.10',exe_sha256='a'*64)
        with patch.object(controller,'installed_root',return_value=Path('unused')),patch.object(controller.activation,'read_pointer',return_value=SimpleNamespace(current=SimpleNamespace(tag='v1.2.0-beta.9'))),patch.object(controller.channel,'check_release',return_value=old),patch.object(errors,'is_failed',return_value=True):
            with self.assertRaises(controller.RejectedRelease):controller.check_available()
        with patch.object(controller,'installed_root',return_value=Path('unused')),patch.object(controller.activation,'read_pointer',return_value=SimpleNamespace(current=SimpleNamespace(tag='v1.2.0-beta.9'))),patch.object(controller.channel,'check_release',return_value=old),patch.object(errors,'is_failed',return_value=False):
            self.assertIs(controller.check_available(),old)