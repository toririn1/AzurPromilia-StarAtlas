"""Synthetic offline delta tests; use only the exact scratch candidate."""
import sys,unittest,tempfile,hashlib,json,zipfile,stat,io,os,importlib.util
from pathlib import Path
from unittest.mock import patch,Mock
from contextlib import nullcontext
from dataclasses import replace
from ap_map_overlay import portable_delta as d,portable_activation as a,portable_update as u,portable_update_controller as ctl,release_channel as c
from scripts import build_code_delta as builder,bootstrap_code_delta as bridge,staratlas_brand_icon as icon
H=lambda b:hashlib.sha256(b).hexdigest()
def mk(path,tag,commit,files,approved=False):
    path.mkdir(parents=True)
    for k,v in files.items():
        f=path/k;f.parent.mkdir(parents=True,exist_ok=True);f.write_bytes(v)
    rows=[dict(path=k,size=len(v),sha256=H(v),category="package_file") for k,v in sorted(files.items())]
    m=dict(schema="staratlas-release-provenance-v1",stage="local_package_validated",package_validated=True,source_commit_binding_verified=True,release_isolation_screen_passed=True,public_distribution_approved=approved,release_tag=tag,source_commit=commit,package_files=rows,package_tree_sha256=d.digest(rows),exe_sha256=H(files["StarAtlas.exe"]))
    (path/d.BUILD).write_bytes(d.canonical(m));return m

class Delta(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.install=self.root/"installed";self.install.mkdir()
        (self.install/"state").mkdir();(self.install/"logs").mkdir()
        self.keep={"state/user_progress.json":b"done","state/gps_route.json":b"route paused at index 1","state/settings.json":b"settings","logs/old.log":b"prior"}
        for k,v in self.keep.items():(self.install/k).write_bytes(v)
        (self.install/".staratlas-portable.json").write_text('{"schema":"staratlas-portable-v1"}')
        self.oldtag="v1.2.0-beta.3";self.tag="v1.2.0-beta.4";self.commit="4"*40
        self.files={"StarAtlas.exe":b"old synthetic binary","_internal/raw_apbm/map.png":b"local-only game map","_internal/runtime.dll":b"old runtime","_internal/ap_map_overlay/static/app.js":b"old code","LICENSE":b"MIT notice","THIRD_PARTY_NOTICES.md":b"PyQt GPL; Qt corresponding source directions","THIRD_PARTY_LICENSES/INVENTORY.json":b'{"status":"not clearance"}',"THIRD_PARTY_LICENSES/PyQt6/LICENSE":b"GPL notice"}
        self.old_dir=self.install/"staratlas-versions"/self.oldtag
        self.base=mk(self.old_dir,self.oldtag,"3"*40,self.files)
        self.old=a.Version(self.oldtag,self.base["exe_sha256"])
        a._atomic_pointer(self.install,a.Pointer(self.old))
        self.target=self.root/"target"
        self.newfiles={**self.files,"StarAtlas.exe":b"new synthetic binary","_internal/ap_map_overlay/static/app.js":b"new code"}
        self.new=mk(self.target,self.tag,self.commit,self.newfiles)
        self.output=self.root/"output";self.output.mkdir()
        self.audit=Mock()
        self.notes=["안내 기능 개선"]
        self.plan=builder.build(self.old_dir,self.target,self.output,self.notes,audit=self.audit)
        self.review=dict(self.plan["publish_review"],status="reviewed_code_delta_only")
        self.desc=builder.build(self.old_dir,self.target,self.output,self.notes,self.review,audit=self.audit)
        self.archive=self.output/self.desc["archive_name"]
        self.release=c.parse_descriptor(self.desc,c._asset_url(self.tag,self.archive.name),current_tag=self.oldtag)
        self.dest=self.install/"staratlas-versions"/self.tag
        self.addCleanup(ctl.cancel_restart)
    def unchanged(self):
        for k,v in self.keep.items():self.assertEqual((self.install/k).read_bytes(),v)
        self.assertEqual((self.old_dir/"StarAtlas.exe").read_bytes(),self.files["StarAtlas.exe"])
    def assert_not_staged(self):
        self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.dest.parent.glob(".delta-stage-*")))
        self.assertEqual(a.read_pointer(self.install),a.Pointer(self.old))
        self.unchanged()
    def stage(self,release=None,archive=None):return d.stage_delta(archive or self.archive,self.install,release or self.release)
    def test_builder_plan_review_and_local_only(self):
        self.assertEqual(self.plan["publish_review"]["status"],"pending_review")
        self.assertEqual(self.audit.call_count,2)
        self.assertRaises(u.UpdateError,d.make_manifest,self.base,self.new,self.plan["publish_review"])
        with zipfile.ZipFile(self.archive) as z:
            self.assertEqual(set(z.namelist()),{r["path"] for r in self.plan["payload"]}|{d.BUILD,d.DELTA})
            self.assertNotIn("_internal/raw_apbm/map.png",z.namelist());self.assertNotIn("_internal/runtime.dll",z.namelist())
            self.assertFalse(json.loads(z.read(d.BUILD))["public_distribution_approved"])
            self.assertIsNone(z.testzip())
        self.assert_not_staged()
    def test_stage_full_tree_and_old_verifier_remains_strict(self):
        self.assertEqual(self.stage(),self.dest)
        self.assertEqual(d.verify_target(self.dest,self.release,self.base),self.dest)
        self.assertEqual((self.dest/"_internal/raw_apbm/map.png").read_bytes(),self.files["_internal/raw_apbm/map.png"])
        self.assertEqual((self.dest/"_internal/runtime.dll").read_bytes(),self.files["_internal/runtime.dll"])
        self.assertRaises(u.UpdateError,u._verify_manifest,self.dest,self.tag,a.EXE,self.commit)
        self.assertEqual(a.read_pointer(self.install),a.Pointer(self.old));self.unchanged()
    def test_runtime_logs_preserved_without_copying(self):
        logs=self.old_dir/"logs";logs.mkdir()
        for name in ("xingtu_runtime.log","xingtu_runtime.log.1","fatal_native.log"):
            (logs/name).write_bytes(b"diagnostic")
        (self.old_dir/"unknown.exe").write_bytes(b"arbitrary")
        self.assertRaises(d.RecoveryRequired,d.verified_base,self.install,self.release)
        (self.old_dir/"unknown.exe").unlink()
        (logs/"opaque-local-data").write_bytes(b"not copied or opened")
        self.assertEqual(self.stage(),self.dest)
        self.assertFalse((self.dest/"logs").exists())
        for name in ("xingtu_runtime.log","xingtu_runtime.log.1","fatal_native.log"):
            self.assertEqual((logs/name).read_bytes(),b"diagnostic")

    def test_controller_one_click_activation_and_cached_stage(self):
        download=Mock(return_value=self.archive)
        with patch.object(ctl,"installed_root",return_value=self.install):
            p=ctl.prepare_update(self.release,root=self.install,downloader=download)
            self.assertEqual(ctl.prepare_update(self.release,root=self.install,downloader=download),p)
            download.assert_called_once()
            ctl.arm_restart(p)
            with patch.object(ctl,"_launch_and_check") as launch:
                launch.assert_not_called();self.assertTrue(ctl.finish_after_exit(0));launch.assert_called_once()
        self.assertEqual(a.read_pointer(self.install),a.Pointer(p.target,self.old));self.unchanged()
    def test_rollback_and_cancel(self):
        with patch.object(ctl,"installed_root",return_value=self.install):
            p=ctl.prepare_update(self.release,root=self.install,downloader=lambda *a,**k:self.archive)
            ctl.arm_restart(p)
            with patch.object(ctl,"_launch_and_check") as launch:self.assertIsNone(ctl.finish_after_exit(1));launch.assert_not_called()
            ctl.arm_restart(p)
            with patch.object(ctl,"_launch_and_check",side_effect=[OSError("fixture"),None]) as launch:self.assertFalse(ctl.finish_after_exit(0));self.assertEqual(launch.call_count,2)
        self.assertEqual(a.read_pointer(self.install),a.Pointer(self.old));self.unchanged()
    def test_tampered_or_missing_base_fails_before_download(self):
        p=self.old_dir/"_internal/raw_apbm/map.png"
        for missing in (False,True):
            if missing:p.unlink()
            else:p.write_bytes(b"tampered")
            download=Mock()
            self.assertRaises(d.RecoveryRequired,ctl.prepare_update,self.release,root=self.install,downloader=download)
            download.assert_not_called();self.assert_not_staged()
            p.write_bytes(self.files["_internal/raw_apbm/map.png"])
        self.assertRaises(d.RecoveryRequired,self.stage,replace(self.release,base_tree="0"*64));self.assert_not_staged()
    def mutate_zip(self,extra=None,tamper=False):
        p=self.root/"bad.zip"
        with zipfile.ZipFile(self.archive) as src,zipfile.ZipFile(p,"w") as out:
            for e in src.infolist():
                out.writestr(e,b"evil" if tamper and e.filename=="StarAtlas.exe" else src.read(e))
            if extra:out.writestr(extra,b"evil")
        return replace(self.release,archive_size=p.stat().st_size,archive_sha256=H(p.read_bytes())),p
    def test_unsafe_paths_and_tampered_payload(self):
        sy=zipfile.ZipInfo("link");sy.create_system=3;sy.external_attr=(stat.S_IFLNK|0o777)<<16
        for e in ("../outside","/absolute","state/user_progress.json","logs/private","x:stream","x/CON","_INTERNAL/raw_apbm/map.png","_internal/runtime.dll","staratlas.EXE",sy):
            rel,p=self.mutate_zip(e)
            self.assertRaises(u.UpdateError,self.stage,rel,p);self.assert_not_staged()
        rel,p=self.mutate_zip(tamper=True)
        self.assertRaises(u.UpdateError,self.stage,rel,p);self.assert_not_staged()
    def test_forbidden_asset_or_runtime_change(self):
        for k in ("_internal/raw_apbm/map.png","_internal/runtime.dll"):
            m=json.loads(d.canonical(self.new))
            row=next(r for r in m["package_files"] if r["path"]==k);row["sha256"]="0"*64;m["package_tree_sha256"]=d.digest(m["package_files"])
            self.assertRaises(d.RecoveryRequired,d.payload_plan,self.base,m)
    def test_cached_tamper_never_activates(self):
        with patch.object(ctl,"installed_root",return_value=self.install):
            p=ctl.prepare_update(self.release,root=self.install,downloader=lambda *a,**k:self.archive)
            ctl.arm_restart(p);(self.dest/"_internal/runtime.dll").write_bytes(b"bad")
            with patch.object(ctl,"_launch_and_check") as launch:
                self.assertFalse(ctl.finish_after_exit(0));launch.assert_called_once();self.assertEqual(launch.call_args.args[0],self.old_dir/"StarAtlas.exe");self.assertFalse(launch.call_args.kwargs["monitor"])
        self.assertEqual(a.read_pointer(self.install),a.Pointer(self.old));self.unchanged()
    def test_bootstrap_old_client_and_fresh_reject(self):
        path=self.output/"StarAtlas-update.json";h=H(path.read_bytes())
        self.assertRaises(ValueError,bridge.bootstrap,self.install,self.archive,path,"0"*64,guard=nullcontext)
        self.assertTrue(bridge.bootstrap(self.install,self.archive,path,h,guard=nullcontext))
        self.assertEqual(a.read_pointer(self.install),a.Pointer(a.Version(self.tag,self.new["exe_sha256"]),self.old));self.unchanged()
        fresh=self.root/"fresh";fresh.mkdir()
        self.assertRaises((OSError,ValueError),bridge.bootstrap,fresh,self.archive,path,h,guard=nullcontext)
    def test_fixed_release_descriptor_and_download(self):
        raw=d.canonical(self.desc);blob=self.archive.read_bytes()
        def asset(name,b):return {"name":name,"state":"uploaded","size":len(b),"digest":"sha256:"+H(b),"browser_download_url":c._asset_url(self.tag,name)}
        listing=[{"tag_name":self.tag,"draft":False,"prerelease":True,"assets":[asset("StarAtlas-update.json",raw),asset(self.archive.name,blob)]}]
        def fetch(url,limit):return d.canonical(listing) if url==c.API else raw
        self.assertEqual(c.check_release(self.oldtag,fetch=fetch),self.release)
        # Real previous full-only parser, not a guessed compatibility assertion.
        try:
            import old_channel
        except ModuleNotFoundError:
            old_channel=None
        if old_channel is not None:
            self.assertRaises(old_channel.UpdateError,old_channel.check_release,self.oldtag,fetch=fetch)

        self.assertRaises(d.RecoveryRequired,c.check_release,"v1.2.0-beta.2",fetch=fetch)
        with patch.object(c.shutil,"disk_usage",return_value=Mock(free=10*1024**3)):
            out=c.download_verified(self.install,self.release,opener=lambda _:io.BytesIO(blob))
            self.assertEqual(out.read_bytes(),blob)
        listing[0]["assets"][1]["browser_download_url"]="https://example.invalid/evil"
        self.assertRaises(c.UpdateError,c.check_release,self.oldtag,fetch=fetch)
    def test_link_reparse_and_failed_copy(self):
        with patch.object(d,"_write_verified",side_effect=OSError("disk write failure")):
            self.assertRaises(OSError,self.stage)
        self.assert_not_staged()
        with patch.object(d,"_safe",wraps=d._safe) as safe:
            self.stage();self.assertTrue(any(x.args[0].name=="map.png" for x in safe.call_args_list))
        # A real symlink may require Windows developer mode; simulate reparse attribute on lstat.
        from types import SimpleNamespace
        with patch.object(Path,"lstat",return_value=SimpleNamespace(st_mode=stat.S_IFREG,st_file_attributes=0x400)):
            self.assertRaises(u.UpdateError,d._safe,self.archive)
    def test_next_delta_uses_reconstructed_base(self):
        self.stage()
        a._atomic_pointer(self.install,a.Pointer(a.Version(self.tag,self.new["exe_sha256"]),self.old))
        target=self.root/"target5";tag="v1.2.0-beta.5"
        mk(target,tag,"5"*40,{**self.newfiles,"StarAtlas.exe":b"next synthetic binary"})
        out=self.root/"out5";out.mkdir()
        plan=builder.build(self.dest,target,out,self.notes,audit=self.audit)
        review=dict(plan["publish_review"],status="reviewed_code_delta_only")
        desc=builder.build(self.dest,target,out,self.notes,review,audit=self.audit)
        rel=c.parse_descriptor(desc,c._asset_url(tag,desc["archive_name"]),current_tag=self.tag)
        final=d.stage_delta(out/desc["archive_name"],self.install,rel)
        self.assertEqual((final/"_internal/raw_apbm/map.png").read_bytes(),self.files["_internal/raw_apbm/map.png"])
        self.assertEqual((final/"StarAtlas.exe").read_bytes(),b"next synthetic binary")
        self.unchanged()
    def test_direct_latest_from_reviewed_older_manifest(self):
        latest=self.root/"latest";tag="v1.2.0-beta.5"
        new=mk(latest,tag,"5"*40,{**self.newfiles,"StarAtlas.exe":b"latest full executable"})
        out=self.root/"direct";out.mkdir()
        # Publication uses a pinned prior manifest, not an additional full local copy.
        pins=dict(expected_tree=self.base["package_tree_sha256"],expected_commit=self.base["source_commit"],expected_manifest=d.digest(self.base),audit=self.audit)
        plan=builder.build_direct_from_manifest(self.old_dir/d.BUILD,latest,out,self.notes,**pins)
        review=dict(plan["publish_review"],status="reviewed_code_delta_only")
        desc=builder.build_direct_from_manifest(self.old_dir/d.BUILD,latest,out,self.notes,review,**pins)
        self.assertEqual(desc["archive_name"],c.direct_archive_name(tag,self.oldtag))
        alt_name=c.direct_descriptor_name(self.oldtag);alt_raw=(out/alt_name).read_bytes();blob=(out/desc["archive_name"]).read_bytes()
        def asset(name,raw,target=tag):return {"name":name,"state":"uploaded","size":len(raw),"digest":"sha256:"+H(raw),"browser_download_url":c._asset_url(target,name)}
        # Latest canonical descriptor is from beta4; exact beta3 direct alternate
        # must be preferred, without fetching any beta4 package or descriptor.
        listing=[{"tag_name":tag,"draft":False,"prerelease":True,"assets":[asset(alt_name,alt_raw),asset(desc["archive_name"],blob)]}]
        def fetch(url,limit):
            if url==c.API:return json.dumps(listing).encode()
            self.assertEqual(url,c._asset_url(tag,alt_name));return alt_raw
        rel=c.check_release(self.oldtag,fetch=fetch);self.assertEqual(rel.tag,tag);self.assertEqual(rel.base_tag,self.oldtag)
        with patch.object(c.shutil,"disk_usage",return_value=Mock(free=10*1024**3)):
            archive=c.download_verified(self.install,rel,opener=lambda _:io.BytesIO(blob))
        final=d.stage_delta(archive,self.install,rel)
        self.assertEqual(final.name,tag);self.assertEqual((final/"StarAtlas.exe").read_bytes(),b"latest full executable")
        self.assertFalse((self.install/"staratlas-versions"/self.tag).exists());self.unchanged()
        self.assertRaises(ValueError,builder.build_direct_from_manifest,self.old_dir/d.BUILD,latest,out,self.notes,expected_tree="0"*64,expected_commit=self.base["source_commit"],expected_manifest=d.digest(self.base),audit=self.audit)
        bad={**desc,"archive_name":"arbitrary.zip"};self.assertRaises(c.UpdateError,c.parse_descriptor,bad,c._asset_url(tag,"arbitrary.zip"),current_tag=self.oldtag)
        listing[0]["assets"].append(asset(alt_name,alt_raw));self.assertRaises(c.UpdateError,c.check_release,self.oldtag,fetch=fetch)
    def test_direct_forbidden_asset_change_cannot_publish(self):
        latest=self.root/"changed";tag="v1.2.0-beta.5"
        mk(latest,tag,"5"*40,{**self.newfiles,"_internal/raw_apbm/map.png":b"changed map"})
        out=self.root/"direct-unsafe";out.mkdir()
        self.assertRaises(d.RecoveryRequired,builder.build_direct_from_manifest,self.old_dir/d.BUILD,latest,out,self.notes,expected_tree=self.base["package_tree_sha256"],expected_commit=self.base["source_commit"],expected_manifest=d.digest(self.base),audit=self.audit)
    def test_original_icon_and_actual_old_pe_rejected(self):
        import struct
        ico=icon.icon_bytes();self.assertEqual(struct.unpack_from("<H",ico,4)[0],7)
        self.assertEqual(ico,icon.icon_bytes())
        fixture=os.environ.get("DELTA_QA_ROOT")
        if not fixture or not (Path(fixture)/"beta3-inspection.exe").is_file():return
        p=Path(fixture)/"beta3-inspection.exe"
        self.assertRaisesRegex(ValueError,"non-original embedded icon",builder.audit_exe,p)

if __name__=="__main__":unittest.main(verbosity=2)
