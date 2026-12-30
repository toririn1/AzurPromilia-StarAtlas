"""Release-readiness check, independent of developer PC external asset paths.

No network, downloads, packaging, or game capture. Report missing distinct
species artwork even if the generic fallback is valid. Rights review remains
separate from technical file validation.
"""
import argparse,json,os,sys,tempfile
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import app_meta
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.native_map_dialog import _small_icon
from scripts.build_release import manifest

def audit():
    app=QApplication.instance() or QApplication([])
    with tempfile.TemporaryDirectory(prefix="portable-assets-") as tmp:
        with patch.dict(os.environ,{"AP_LOCAL_KIBO_ICON_DIR":"","AP_LOCAL_KIBO_PORTRAIT_DIR":"","AP_DISABLE_WORKSHOP":"1"}),patch.object(app_meta,"state_dir",lambda:Path(tmp)):
            paths,metadata=manifest(with_metadata=True)
            db=MapDatabase(state_file=Path(tmp)/"progress.json")
            _small_icon.cache_clear()
            missing=[];generic=[]
            for group,items in (("kibo",db._kibo_species),("collect",db._collect_items)):
                for key,v in items.items():
                    url=v.get("icon_url","")
                    row=dict(group=group,id=key,name=v.get("name_ko") or key,icon_url=url)
                    if _small_icon(url) is None:missing.append(row)
                    elif group=="kibo" and url=="/assets/icon/kibo.png":generic.append(row)
            _small_icon.cache_clear()
            return dict(files=len(paths),resource_bytes=sum((ROOT/p).stat().st_size for p in paths),species=len(db._kibo_species),materials=len(db._collect_items),missing=missing,generic_species=generic,counts=metadata,technical_ready=not missing and not generic,rights_review_required=True)
if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--report-only",action="store_true",help="Print audit without failing on missing species artwork")
    args=parser.parse_args()
    result=audit()
    print(json.dumps(result,ensure_ascii=False,indent=2))
    raise SystemExit(0 if args.report_only or result["technical_ready"] else 2)
