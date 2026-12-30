"""Standalone repair: stable identity, exact reconstruction, no live state edits."""
import tempfile,unittest
from pathlib import Path
from contextlib import nullcontext
from unittest.mock import Mock
from ap_map_overlay import portable_activation as a,portable_delta as d,release_channel as c
from scripts import build_code_delta as b,stable_recovery as r
from test_code_delta import mk

class Recovery(unittest.TestCase):
    def setUp(self):
        self.q=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.root=self.q/"install";self.root.mkdir();(self.root/"state").mkdir();(self.root/"staratlas-versions").mkdir()
        (self.root/".staratlas-portable.json").write_text('{"schema":"staratlas-portable-v1"}')
        self.progress=self.root/"state"/"gps_route.json";self.progress.write_bytes(b"unchanged progress")
        self.base=self.root/"staratlas-versions"/"v1.2.0-beta.9"
        self.files={"LICENSE":b"MIT","THIRD_PARTY_NOTICES.md":b"notice","THIRD_PARTY_LICENSES/INVENTORY.json":b"{}","THIRD_PARTY_LICENSES/PyQt6/LICENSE":b"GPL","StarAtlas.exe":b"old","_internal/runtime.dll":b"runtime"}
        self.m=mk(self.base,"v1.2.0-beta.9","9"*40,self.files)
        self.old=a.Version(self.m["release_tag"],self.m["exe_sha256"]);a._atomic_pointer(self.root,a.Pointer(self.old))
        self.releases=[];self.archives={}
        src=self.base
        for i in (10,11):
            tag=f"v1.2.0-beta.{i}";target=self.q/tag
            mk(target,tag,str(i-1)[-1]*40,{**self.files,"StarAtlas.exe":str(i).encode()})
            output=self.q/f"out{i}";output.mkdir()
            plan=b.build(src,target,output,["update"],audit=Mock())
            doc=b.build(src,target,output,["update"],dict(plan["publish_review"],status="reviewed_code_delta_only"),audit=Mock())
            release=c.parse_descriptor(doc,c._asset_url(tag,doc["archive_name"]),current_tag=doc["base_tag"])
            self.releases.append(release);self.archives[tag]=output/doc["archive_name"];src=target
        self.final=self.releases[-1]
    def go(self):
        return r.recover(self.root,self.final.source_commit,self.final.tag,self.releases,guard=nullcontext,download=lambda work,rel,**kw:self.archives[rel.tag])
    def test_multi_hop_and_unchanged_state(self):
        self.assertEqual(self.go(),self.final.tag)
        self.assertEqual(a.read_pointer(self.root).current.tag,self.final.tag)
        self.assertTrue(r.verified_target(self.root/"staratlas-versions"/self.final.tag,self.final))
        self.assertEqual(self.progress.read_bytes(),b"unchanged progress")
        self.assertFalse((self.root/"staratlas-versions"/self.releases[0].tag).exists())
        self.assertEqual(self.go(),self.final.tag)
        self.assertEqual(self.progress.read_bytes(),b"unchanged progress")
    def test_corrupt_same_version_reconstruct(self):
        self.go();dest=self.root/"staratlas-versions"/self.final.tag
        (dest/"StarAtlas.exe").write_bytes(b"broken")
        self.go()
        self.assertTrue(r.verified_target(dest,self.final))
        self.assertEqual(self.progress.read_bytes(),b"unchanged progress")
    def test_missing_valid_base_refuses_without_pointer_change(self):
        (self.base/"StarAtlas.exe").write_bytes(b"broken")
        with self.assertRaises(d.RecoveryRequired):self.go()
        self.assertEqual(a.read_pointer(self.root).current,self.old)
        self.assertEqual(self.progress.read_bytes(),b"unchanged progress")
    def test_stable_commit_mismatch_refuses(self):
        with self.assertRaises(c.UpdateError):
            r.recover(self.root,"f"*40,self.final.tag,self.releases,guard=nullcontext)
        self.assertEqual(a.read_pointer(self.root).current,self.old)
if __name__=="__main__":unittest.main()
