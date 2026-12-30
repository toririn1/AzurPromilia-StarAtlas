"""Reproducible offscreen UI microbenchmark using static atlas and synthetic positions.
Never starts the game, capture engine, server or network. Run from repository root:
  python -m tests.bench_floating_map (or python -m ... if tests is a package)
  python tests/bench_floating_map.py --output F:\\Temp\\floating-nav-qa
"""
import argparse
import json
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("QT_QPA_PLATFORM","offscreen")
from statistics import mean,median
from time import perf_counter,perf_counter_ns,process_time_ns
from tempfile import TemporaryDirectory
from types import SimpleNamespace as S
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from ap_map_overlay import app_meta
from ap_map_overlay.database import MapDatabase
from ap_map_overlay.gps_router import GpsNavigator,GpsSnapshot,GpsWaypoint,native_point_in_bounds
from ap_map_overlay.native_map_dialog import NativeMapDialog
from ap_map_overlay.workspace_windows import configure_workspace
from ap_map_overlay.font_ko import install_application_font

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args();args.output.mkdir(parents=True,exist_ok=True)
    app=QApplication.instance() or QApplication([])
    app.setQuitOnLastWindowClosed(False);install_application_font(app)
    with TemporaryDirectory(prefix="floating-bench-") as td, patch.object(app_meta,"state_dir",lambda:Path(td)):
        db=MapDatabase(state_file=Path(td)/"progress.json")
        gps=GpsNavigator(db,Path(td)/"gps.json")
        aid=100000;area=db.areas[aid]
        points=[p for p in db.poi_by_id.values() if p.area_id==aid and native_point_in_bounds(area,p.native_px,p.native_py)]
        p=min(points,key=lambda p:(p.native_px-area.projection.width/2)**2+(p.native_py-area.projection.height/2)**2)
        candidates=[q for q in points if 250<((q.native_px-p.native_px)**2+(q.native_py-p.native_py)**2)**.5<650]
        target=candidates[0] if candidates else points[-1]
        w=GpsWaypoint("target",aid,target.world_x,target.world_z,target.native_px,target.native_py)
        route=GpsSnapshot(gps_version=1,active_area_id=aid,waypoints=(w,))
        snap=S(window_found=True,mode="overworld",player_known=True,minimap_confidence=.95,
               capture_mono=perf_counter(),active_area_id=aid,player_npx=p.native_px,player_npy=p.native_py)
        d=configure_workspace(NativeMapDialog(None,db,gps,S(get_snapshot=lambda:snap)))
        # Avoid event-driven initial layout work in the measured sample.
        d.show_floating();app.processEvents()
        results={}
        for mode in ("compact-moving","expanded-moving","hidden"):
            if mode=="expanded-moving":d._set_float_compact(False)
            if mode=="hidden":d.hide_floating()
            app.processEvents()
            times=[];cpus=[]
            for i in range(132):
                x=p.native_px+(i%11)-5;y=p.native_py+((i*3)%11)-5
                if not native_point_in_bounds(area,x,y):x,y=p.native_px,p.native_py
                snap.player_npx=x;snap.player_npy=y;snap.capture_mono=perf_counter()
                t=perf_counter_ns();c=process_time_ns()
                d.refresh_existing(snap,route);app.processEvents()
                if i>=12:
                    times.append((perf_counter_ns()-t)/1e6)
                    cpus.append((process_time_ns()-c)/1e6)
            results[mode]={"samples":len(times),"mean_ms":round(mean(times),4),
              "median_ms":round(median(times),4),"p95_ms":round(sorted(times)[int(.95*len(times))-1],4),
              "mean_cpu_ms":round(mean(cpus),4),"size":[d.width(),d.height()],"markers":len(d.canvas.markers)}
            if d.isVisible():
                assert d.grab().save(str(args.output/(mode+".png")))
        # Separate UI appearance audit, with explicit synthetic cursor location.
        from PyQt6.QtCore import Qt
        from ap_map_overlay.native_filter_picker import filter_rows
        from ap_map_overlay.ui_text_scale import apply_window
        d._set_float_compact(True);d.show_floating();app.processEvents()
        with patch("ap_map_overlay.native_map_dialog.QCursor.pos",return_value=d.mapToGlobal(d.rect().center())):
            d._set_float_hover(True);app.processEvents()
            assert d.grab().save(str(args.output/"compact-hover.png"))
            for kind in ("kibo","collect"):d._float_bulk_toggle(kind)
            d.float_filter_btn.setChecked(True);app.processEvents()
            d._place_float_menu();assert d.grab().save(str(args.output/"compact-filter.png"))
            d.float_bulk["kibo"][1].setChecked(True);app.processEvents()
            d._place_float_menu();assert d.grab().save(str(args.output/"compact-kibo.png"))
            d.float_filter_btn.setChecked(False);d._set_float_hover(False);app.processEvents()
            # All enabled, no hover: keep rendering cost measurable independently.
            with patch("ap_map_overlay.native_map_dialog.QCursor.pos",return_value=d.mapToGlobal(d.rect().bottomRight())+d.rect().bottomRight()):
                times=[];cpus=[]
                for i in range(132):
                    snap.player_npx=p.native_px+(i%11)-5;snap.player_npy=p.native_py+((i*3)%11)-5
                    snap.capture_mono=perf_counter()
                    t=perf_counter_ns();c=process_time_ns()
                    d.refresh_existing(snap,route);app.processEvents()
                    if i>=12:times.append((perf_counter_ns()-t)/1e6);cpus.append((process_time_ns()-c)/1e6)
                results["compact-all"]={"samples":len(times),"mean_ms":round(mean(times),4),"p95_ms":round(sorted(times)[int(.95*len(times))-1],4),
                    "mean_cpu_ms":round(mean(cpus),4),"markers":len(d.canvas.markers)}
                assert d.grab().save(str(args.output/"compact-all.png"))
            for percent in (120,150):
                apply_window(d,percent);d._set_float_hover(True);app.processEvents()
                d._place_float_menu();assert d.grab().save(str(args.output/f"compact-hover-{percent}.png"))
            apply_window(d,100)
        d.close();app.processEvents()
        payload={"method":"offscreen UI refresh and Qt event dispatch; synthetic position; no game FPS measurement",
                 "logical_processors":os.cpu_count(),"refresh_hz":4,"results":results}
        (args.output/"benchmark.json").write_text(json.dumps(payload,indent=2),encoding="utf-8")
        print(json.dumps(payload,ensure_ascii=True))
if __name__=="__main__":main()
