import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from ap_map_overlay import preview_channel as p,release_channel as c,portable_update_controller as controller

class PreviewChannelTests(unittest.TestCase):
 def fixture(self,root,direct=False):
    (root/'state').mkdir();(root/'staratlas-versions').mkdir();(root/'.staratlas-portable.json').write_text('{"schema":"staratlas-portable-v1"}')
    (root/'active-version.json').write_text(json.dumps({'schema':'staratlas-active-v1','current':'v1.2.0-beta.9','exe_sha256':'0'*64,'previous':None}))
    folder=root/p.FOLDER;folder.mkdir();tag='v1.2.0-beta.10';base='v1.2.0-beta.9';data=b'private fixture exact bytes'
    name=c.direct_archive_name(tag,base) if direct else f'StarAtlas-{tag}-delta.zip'
    desc={'schema':'staratlas-update-delta-v2','tag':tag,'archive_name':name,'archive_size':len(data),'archive_sha256':hashlib.sha256(data).hexdigest(),'exe_sha256':'a'*64,'source_commit':'b'*40,'notes_ko':['test only'],'base_tag':base,'base_tree':'c'*64,'target_tree':'d'*64,'delta_manifest_sha256':'e'*64}
    (folder/p.DESCRIPTOR).write_text(json.dumps(desc));(folder/name).write_bytes(data)
    return desc,data,folder/name
 def test_identical_release_and_verifier_for_canonical_and_direct(self):
    for direct in (False,True):
      with self.subTest(direct=direct),tempfile.TemporaryDirectory(prefix='preview-channel-') as td:
        root=Path(td);desc,data,archive=self.fixture(root,direct)
        self.assertFalse(p.enabled(root));p.set_enabled(root,True);self.assertTrue(p.enabled(root))
        release=p.check(root,desc['base_tag']);self.assertEqual(release,c.parse_descriptor(desc,c._asset_url(desc['tag'],desc['archive_name']),current_tag=desc['base_tag']))
        seen=[];out=p.download(root,release,lambda n,total:seen.append((n,total)))
        self.assertEqual(out.read_bytes(),data);self.assertTrue(seen);self.assertEqual(archive.read_bytes(),data)
        out.unlink();archive.write_bytes(b'x'*len(data))
        with self.assertRaises(c.UpdateError):p.download(root,release,lambda *a:None)
        self.assertFalse(list((root/'.staratlas-update-cache').glob('download-*')))
        p.set_enabled(root,False);self.assertFalse(p.enabled(root))
 def test_preview_opt_in_never_falls_through_to_public(self):
    with tempfile.TemporaryDirectory(prefix='preview-route-') as td:
        root=Path(td);desc,_,_=self.fixture(root)
        with patch.object(controller,'installed_root',return_value=root),patch.object(c,'check_release',wraps=c.check_release) as check:
            p.set_enabled(root,True);release=controller.check_available();self.assertEqual(release.tag,desc['tag']);self.assertTrue(check.call_args.kwargs.get('fetch'))
        (root/p.FOLDER/p.DESCRIPTOR).unlink()
        with patch.object(controller,'installed_root',return_value=root),patch.object(c,'check_release',side_effect=AssertionError('network fallback forbidden')):
            self.assertIsNone(controller.check_available())
        p.set_enabled(root,False)
        with patch.object(controller,'installed_root',return_value=root),patch.object(c,'check_release',return_value=None) as public:
            self.assertIsNone(controller.check_available());public.assert_called_once_with(desc['base_tag'])