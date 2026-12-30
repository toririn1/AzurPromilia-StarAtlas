"""Small synthetic provenance fixture, no real asset tree/build/dependencies."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

from scripts.release_provenance import (MANIFEST_NAME, make_plan, finalize_package,
                                        hash_file, git_inputs_match)

class ReleaseProvenanceTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory(prefix="provenance-",dir=Path(__file__).parent)))
        self.src=self.root/"src"; self.src.mkdir()
        self.resources=["raw_apbm/maps/poi/icons/boss/a.png","native_atlas/100000/map.json",
                        "native_atlas/701001/map.json","raw_apbm/assets/routes/test.apbroute.json"]
        self.docs=["LICENSE","THIRD_PARTY_NOTICES.md"]
        self.meta={"adventure_area_ids":[100000],"visual_reference_area_ids":[100000,701001],
                   "adventure_poi_count":5,"builtin_route_count":1,"boss_portrait_count":1,
                   "boss_portrait_resources":[self.resources[0]]}
        def write(name):
            p=self.src/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text("fixture "+name,encoding="utf8")
        for p in self.resources+self.docs+["requirements-windows-py312.lock.txt","requirements.txt",".gitignore"]:
            write(p)
        (self.src/".gitignore").write_text("local-extra.png\n",encoding="utf8")
        self.git("init","-q")
        self.git("add",".")
        self.git("-c","user.name=fixture","-c","user.email=fixture@local.invalid","commit","-qm","fixture")
        self.commit=self.git("rev-parse","HEAD").decode().strip()
    def git(self,*args):
        return subprocess.check_output(["git","-C",str(self.src),*args],stderr=subprocess.DEVNULL)
    def plan(self,files=None):
        return make_plan(self.src,self.resources if files is None else files,self.docs,self.meta,"v1.2.0",
                         {"qt_version":"fixture","pyqt_version":"fixture"})

    def test_plan_has_exact_source_and_categories_not_public_approval(self):
        p=self.plan()
        self.assertEqual(p["source_commit"],self.commit)
        self.assertTrue(p["source_commit_binding_verified"])
        self.assertFalse(p["package_validated"])
        self.assertFalse(p["release_isolation_screen_passed"])
        self.assertFalse(p["public_distribution_approved"])
        self.assertIsNone(p["archive_sha256"])
        self.assertIsNone(p["exe_sha256"])
        self.assertIn(self.commit[:12],p["candidate_build_id"])
        self.assertEqual(p["resource_count"],4)
        self.assertEqual(p["resource_category_counts"],{"adventure_visual_references":1,"boss_portraits":1,
                       "home_visual_reference":1,"upstream_builtin_routes":1})
        self.assertEqual(p["release_documents"],sorted(self.docs))
        self.assertEqual(p["map_counts"]["visual_reference_area_ids"],[100000,701001])
        self.assertEqual(p["input_manifest_sha256"],self.plan()["input_manifest_sha256"])
        self.assertNotIn(str(self.root),json.dumps(p,ensure_ascii=False))

    def test_dirty_or_ignored_extra_cannot_bind(self):
        extra=self.src/"local-extra.png";extra.write_bytes(b"local only")
        p=self.plan(self.resources+["local-extra.png"])
        self.assertTrue(p["source_git_clean"])
        self.assertFalse(p["source_inputs_all_tracked"])
        self.assertFalse(p["source_commit_binding_verified"])
        path=self.resources[0]
        self.git("update-index","--assume-unchanged",path)
        (self.src/path).write_bytes(b"modified")
        self.assertFalse(git_inputs_match(self.src,self.commit,[path]))
        p=self.plan()
        self.assertFalse(p["source_commit_binding_verified"])
        self.assertNotEqual(p["input_manifest_sha256"],"")

    def test_package_digest_excludes_no_self_hash_or_archive(self):
        plan=self.plan()
        dest=self.root/"package";dest.mkdir()
        exe=dest/"StarAtlas.exe";exe.write_bytes(b"fixture fake executable")
        (dest/"LICENSE").write_bytes(b"fixture notice")
        validation={"isolation_screen_passed":True,"exe_name":exe.name,"exe_sha256":hash_file(exe)[1]}
        result=finalize_package(plan,dest,validation)
        self.assertTrue(result["package_validated"])
        self.assertFalse(result["public_distribution_approved"])
        self.assertIsNone(result["archive_sha256"])
        self.assertEqual(len(result["package_files"]),2)
        self.assertEqual(result["stage"],"local_package_validated")
        self.assertNotIn(MANIFEST_NAME,[r["path"] for r in result["package_files"]])
        self.assertEqual(result["package_tree_sha256"],finalize_package(plan,dest,validation)["package_tree_sha256"])
        exe.write_bytes(b"changed")
        with self.assertRaises(ValueError):finalize_package(plan,dest,validation)
        with self.assertRaises(ValueError):finalize_package({**plan,"source_commit_binding_verified":False},dest,validation)

    def test_relative_bounds_and_boss_mapping(self):
        with self.assertRaises(ValueError):self.plan(self.resources+["../outside"])
        with self.assertRaises(ValueError):self.plan(self.resources[1:])

if __name__=="__main__":unittest.main()
