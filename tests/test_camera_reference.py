"""CPU-only diagnostic pairing tests; no live capture or game data."""
import ast
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import patch
import zipfile

import cv2
import numpy as np

from ap_map_overlay.camera_reference import predicted_reference_disk
from ap_map_overlay.camera_diagnostic import CameraDiagnostic

SOURCE=Path(__file__).resolve().parents[1]/"ap_map_overlay"/"vision_engine.py"


def fixture():
    y,x=np.mgrid[:512,:512].astype(np.float32)
    return np.dstack((x*.35,y*.36,(x+y)*.17)).astype(np.uint8)


class ReferenceTests(unittest.TestCase):
    def test_rounded_crop_mapping_matches_137_pixel_center(self):
        atlas=fixture()
        raw=(190.49,175.49,1.333333)
        snapped=(190.49,175.49,1.3333)
        patch_img,reason=predicted_reference_disk(
            atlas,native_center=(256.,254.),ratio=1.,match_scale=.9,
            match_geom=raw,disk_geom=snapped,source_size=(400,350))
        self.assertEqual(reason,"registered")
        self.assertEqual(patch_img.shape,(246,246,3))
        q0,q1=round(raw[0]-68.5*raw[2]),round(raw[0]+68.5*raw[2])
        d0,d1=round(snapped[0]-92*snapped[2]),round(snapped[0]+92*snapped[2])
        for u in (10,123,238):
            query=(d0-q0+(u+.5)*(d1-d0)/246)*137/(q1-q0)-.5
            atlas_x=256.-.5+(query-68)*.9
            self.assertAlmostEqual(float(patch_img[123,u,0]),atlas_x*.35,delta=1.1)
        # Center matches expected remapped query origin to within pixel quantization.
        self.assertAlmostEqual(float(patch_img[123,123,1]),254.*.36,delta=1.5)

    def test_invalid_reference_rejects_instead_of_clamping(self):
        atlas=fixture()
        opts=dict(native_center=(256,256),ratio=1.,match_scale=.9,
                  match_geom=(190,175,1.33),disk_geom=(190,175,1.33),source_size=(400,350))
        for changes,reason in [
            (dict(native_center=(0,1)),"reference_out_of_bounds"),
            (dict(match_scale=float("nan")),"invalid_geometry"),
            (dict(match_geom=None),"invalid_geometry"),
            (dict(disk_geom=(15,15,1.33)),"incomplete_source_crop"),
        ]:
            result=predicted_reference_disk(atlas,**(opts|changes))
            self.assertEqual(result,(None,reason))

    def test_actual_observe_registration_gate(self):
        tree=ast.parse(SOURCE.read_text("utf8"))
        v=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="VisionEngine")
        fn=next(n for n in v.body if isinstance(n,ast.FunctionDef) and n.name=="_camera_reference_for_diagnostic")
        env={"predicted_reference_disk":predicted_reference_disk}
        exec(compile(ast.Module(body=[fn],type_ignores=[]),str(SOURCE),"exec"),env)
        run=env[fn.name]
        atlas=fixture()
        self_obj=SimpleNamespace(_mm_area_id=1,_mm_last_fix_mono=10.,_mm_wx=256.,_mm_wz=256.,
             _compass=SimpleNamespace(radar=SimpleNamespace(has_atlas_fix=lambda s:s.minimap_confidence>=.7)),
             db=SimpleNamespace(areas={1:SimpleNamespace(projection=SimpleNamespace(world_to_pixel=lambda x,z:(x,z)))}),
             _atlas_bgr={1:atlas},_atlas_ratio={1:1.},_mm_scale=.9,_mm_geom_hint=(190,175,1.33))
        snap=SimpleNamespace(mode="overworld",player_known=True,active_area_id=1,
                             minimap_confidence=.9,minimap_cx=190,minimap_cy=175,minimap_ui_scale=1.33)
        image,reason=run(self_obj,snap,10.,(400,350))
        self.assertEqual(reason,"registered")
        self.assertEqual(image.shape,(246,246,3))
        self.assertEqual(run(self_obj,snap,10.01,(400,350)),(None,"no_current_fix"))
        snap.minimap_confidence=0.
        self.assertEqual(run(self_obj,snap,10.,(400,350)),(None,"no_current_fix"))


class DiagnosticPairTests(unittest.TestCase):
    def test_lazy_pairs_only_admitted_legacy_and_private_local_zip(self):
        clock=[100.]
        diag=CameraDiagnostic(clock=lambda:clock[0])
        disk=np.full((246,246,3),20,np.uint8)
        ref=np.full((246,246,3),50,np.uint8)
        calls=[]
        def factory():
            calls.append(1)
            return ref,"registered"
        def sample(frame,**kwargs):
            return diag.observe(disk=kwargs.pop("disk",disk),frame_id=frame,capture_mono=clock[0],
                 actor_deg=0.,sector_deg=None,filtered_deg=None,center=(145.,123.),
                 unit=1.,viewport_size=(1920,1080),source_size=(282,262),confidence=.91,**kwargs)
        self.assertFalse(sample(1,reference_factory=factory))
        self.assertEqual(calls,[])
        diag.start()
        self.assertTrue(sample(1,reference_factory=factory))
        self.assertFalse(sample(2,reference_factory=factory))
        self.assertEqual(calls,[1])
        clock[0]+=.5
        self.assertTrue(sample(2,disk=None,reference_factory=factory))
        self.assertEqual(calls,[1])
        clock[0]+=.5
        self.assertTrue(sample(3,reference_factory=lambda:(None,"no_current_fix")))
        clock[0]+=.5
        self.assertTrue(sample(4,reference_factory=lambda:(_ for _ in ()).throw(RuntimeError("private"))))
        with tempfile.TemporaryDirectory(prefix="camera-pair-") as d:
            path=Path(d)/"paired.zip"
            with patch("ap_map_overlay.camera_diagnostic.diagnostic_zip_path",return_value=path):
                self.assertEqual(diag.export(path),4)
            with zipfile.ZipFile(path) as z:
                self.assertEqual(set(z.namelist()),{"camera.json","minimap-01.png","minimap-03.png","minimap-04.png","reference-01.png"})
                meta=json.loads(z.read("camera.json"))
                self.assertEqual(meta["schema"],"staratlas-camera-evidence-v2")
                rows=meta["samples"]
                self.assertEqual([r["reference_status"] for r in rows],
                                 ["registered","no_disk","no_current_fix","reference_error"])
                self.assertNotIn("player_wx",rows[0])
                self.assertNotIn("native_center",rows[0])
                self.assertNotIn("private",json.dumps(meta))
                img=cv2.imdecode(np.frombuffer(z.read("reference-01.png"),np.uint8),cv2.IMREAD_COLOR)
                np.testing.assert_array_equal(img[123,123],[50,50,50])
                np.testing.assert_array_equal(img[0,0],[0,0,0])
                np.testing.assert_array_equal(ref[0,0],[50,50,50])
            diag.start()
            self.assertTrue(sample(5))
            legacy=Path(d)/"legacy.zip"
            with patch("ap_map_overlay.camera_diagnostic.diagnostic_zip_path",return_value=legacy):
                diag.export(legacy)
            with zipfile.ZipFile(legacy) as z:
                self.assertEqual(json.loads(z.read("camera.json"))["schema"],"staratlas-camera-evidence-v1")


if __name__=="__main__":unittest.main()
