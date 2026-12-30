import json,hashlib,unittest,tempfile,io
from pathlib import Path
from dataclasses import replace
from ap_map_overlay.release_channel import *
q=Path(__file__).resolve().parent
class Channel(unittest.TestCase):
    def setUp(self):
        self.tag='v1.2.0-beta.2';self.zip=b'synthetic archive';self.hash=hashlib.sha256(self.zip).hexdigest();self.name=f'StarAtlas-{self.tag}-update.zip';self.base=f'https://github.com/{REPOSITORY}/releases/download/{self.tag}/';self.desc={'schema':'staratlas-update-v1','tag':self.tag,'archive_name':self.name,'archive_size':len(self.zip),'archive_sha256':self.hash,'exe_sha256':'2'*64,'source_commit':'1'*40,'notes_ko':['지도와 경로가 더 편해졌어요.']};self.raw=json.dumps(self.desc).encode();self.rel={'tag_name':self.tag,'draft':False,'prerelease':True,'assets':[self.asset('StarAtlas-update.json',self.raw),self.asset(self.name,self.zip)]}
    def asset(self,name,data):return {'name':name,'state':'uploaded','size':len(data),'digest':'sha256:'+hashlib.sha256(data).hexdigest(),'browser_download_url':self.base+name}
    def fetch(self,url,limit):return json.dumps([self.rel]).encode() if url==API else self.raw
    def test_valid_and_notes(self):
        r=check_release('v1.2.0-beta.1',fetch=self.fetch);self.assertEqual(r.tag,self.tag);self.assertEqual(r.archive_sha256,self.hash);self.assertEqual(r.notes,tuple(self.desc['notes_ko']));self.assertIsNone(check_release('v1.2.0',fetch=self.fetch))
    def test_wrong_url_missing_digest_wrong_descriptor(self):
        a=self.rel['assets'][0];a['browser_download_url']='https://example.com/evil';self.assertRaises(UpdateError,check_release,'v1.2.0-beta.1',fetch=self.fetch);a['browser_download_url']=self.base+a['name'];a['digest']=None;self.assertRaises(UpdateError,check_release,'v1.2.0-beta.1',fetch=self.fetch);a['digest']='sha256:'+hashlib.sha256(self.raw).hexdigest();self.raw=b'changed';self.assertRaises(UpdateError,check_release,'v1.2.0-beta.1',fetch=self.fetch)
    def test_download_hash_and_no_partial(self):
        r=check_release('v1.2.0-beta.1',fetch=self.fetch);root=Path(self.enterContext(tempfile.TemporaryDirectory()));(root/'state').mkdir();path=download_verified(root,r,opener=lambda _:io.BytesIO(self.zip));self.assertEqual(path.read_bytes(),self.zip);self.assertRaises(UpdateError,download_verified,root,replace(r,archive_sha256='0'*64),opener=lambda _:io.BytesIO(self.zip));self.assertEqual(len(list((root/'.staratlas-update-cache').glob('*.zip'))),1)
if __name__=='__main__':unittest.main(verbosity=2)