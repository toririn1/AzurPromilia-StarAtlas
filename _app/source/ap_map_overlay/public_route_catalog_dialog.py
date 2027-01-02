"""User-opened, local-only public route reference catalog dialog."""
from __future__ import annotations

import json
import math
import os
import tempfile
from collections import OrderedDict
import numpy as np
from pathlib import Path
from PyQt6.QtCore import Qt, QPointF, QRectF, QSize, QTimer
from PyQt6.QtGui import QColor, QImage, QImageReader, QIcon, QPainter, QPainterPath, QPen, QPixmap, QPolygonF
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QProgressBar, QAbstractItemView, QSizeGrip, QGridLayout, QScrollArea, QToolButton, QSizePolicy, QButtonGroup, QSplitter, QListWidget, QListWidgetItem, QBoxLayout,
)
from . import route_catalog, route_catalog_metadata as catalog_meta, route_preview_coverage as coverage
from .app_meta import resource_root, state_dir
from . import route_preview_inventory as inventory
from .ai_dialog_theme import apply_ai_theme
from .desktop_theme import desktop_qss
from .display_atlas import load_display_atlas
from .window_recovery import install_window_recovery
from .app_window_size import make_size_selector

REGIONS = {100000: "새싹 골짜기", 101000: "플리스 성방", 200000: "샤루루 마을"}
MAX_VISIBLE_ROWS = 1000
MAX_DRAW_VERTICES = 10000
CARD_PAGE_SIZE = 24
CARD_MAX_VERTICES = 2000
CARD_MAX_FILE_BYTES = 256 * 1024
CARD_PAGE_BYTES = CARD_PAGE_SIZE * CARD_MAX_FILE_BYTES
CARD_SIZE = QSize(144, 82)
_PREF_MAX_BYTES = 32768

def _catalog_preference():
    return state_dir() / "catalog_preferences.json"

def _saved_index(preference):
    try:
        with preference.open("rb") as stream:
            raw = stream.read(_PREF_MAX_BYTES + 1)
        if len(raw) > _PREF_MAX_BYTES:
            return ""
        record = json.loads(raw.decode("utf-8-sig"))
        value = record.get("index_path") if isinstance(record, dict) else None
        if isinstance(value, str) and len(value) <= 32767 and Path(value).is_absolute() and Path(value).name == "index.json":
            return value
    except (OSError, ValueError, UnicodeError):
        pass
    return ""

def _save_index(preference, path):
    # A failed preference update must not invalidate a successfully opened index.
    tmp = None
    try:
        preference.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=preference.parent,
                                         prefix="catalog_preferences.", suffix=".tmp", delete=False) as stream:
            tmp = Path(stream.name)
            json.dump({"index_path": str(path)}, stream, ensure_ascii=False)
        os.replace(tmp, preference)
        return True
    except OSError:
        return False
    finally:
        if tmp is not None:
            try: tmp.unlink(missing_ok=True)
            except OSError: pass

SOURCES={"promilia-guide":"프로밀리아 가이드","staratlas-workshop":"중국 StarAtlas 창작마당",
         "vibe-curated-local":"아주르 바이브","vibe-user-supplied":"아주르 바이브 공유","ai-user-draft":"AI 제안 (로컬)","local-route-draft":"추천 경로 (로컬)","apbettermap-builtin":"APbetterMap"}
TAG_LABELS={"每日宝箱":"일일 보물상자","闪光奇波":"반짝 키보","扫图":"지도 탐색","采集":"채집"}
IMPORT_REASON={
    "unverified frame or source/extent warning; preview only":"좌표계 또는 출처 검토 필요 · 미리보기만 가능",
    "unverified or corrected geometry; preview only":"좌표 보정 기록 또는 검증 불충분 · 미리보기만 가능",
    "route exceeds preview activation guard; not simplified":"지점 수가 많아 안내를 제한합니다. 원본은 보존됩니다.",
    "enable route segments before importing multi-stroke geometry":"여러 구간을 안내하려면 경로 구간 기능이 필요합니다.",
    "missing verified map polygon":"검증된 지도 경계 정보가 없습니다.",
    "persistent GPS store required for provenance and backup":"백업 가능한 로컬 GPS 기록이 필요합니다.",
    "finish route editing before import":"현재 경로 편집을 마친 뒤 다시 시도하세요.",
    "source/native transform mismatch; preview only":"원본 좌표 변환 검증 실패 · 미리보기만 가능",
    "unverified POI linkage; preview only":"지점 연결 검증 필요 · 미리보기만 가능",
    "explicit coordinate-only choice required":"좌표 안내만 사용할지 확인해야 합니다.",
    "outside strict map polygon; no clamping":"지도 경계 밖 지점이 있습니다. 좌표를 강제로 옮기지 않습니다.",
    "stale/mismatched selection or GPS revision":"선택한 경로 또는 현재 안내가 변경되었습니다. 다시 확인하세요.",
    "GPS store differs from active state":"GPS 저장 기록이 현재 안내와 일치하지 않습니다.",
    "GPS store changed before write":"GPS 저장 기록이 변경되었습니다.",
}
def _reason(error):
    return IMPORT_REASON.get(str(error),str(error))

def _text(value, default="", limit=2048):
    return value[:limit] if isinstance(value, str) else default

def _tags(entry):
    p = entry.get("provenance")
    p = p if isinstance(p, dict) else {}
    vals = p.get("tags", [])
    if not isinstance(vals, list):
        vals = []
    vals = [TAG_LABELS.get(_text(v, limit=100), _text(v, limit=100)) for v in vals if isinstance(v, str)]
    category = _text(p.get("category"), limit=100) or _text(p.get("category_label"), limit=100)
    if entry.get("source") == "vibe-user-supplied":
        category = {"kibo":"키보","egg":"알","chest":"보물상자","gather":"채집"}.get(category,category)
    result = list(dict.fromkeys(([category] if category else []) + [v for v in vals if v]))
    # Only explicit bundled category prefixes, for sources without tags.
    if not result and entry.get("source") == "vibe-curated-local":
        rid=_text(entry.get("route_id"))
        for prefix,label in (("chest-","상자 파밍"),("egg-","알 파밍"),("scan-","스페셜 탐색"),("rare-","주간 희귀"),("bat-","키보 파밍"),("bug-","키보 파밍")):
            if rid.startswith(prefix): return [label]
    if not result and entry.get("source") == "apbettermap-builtin":
        rid=_text(entry.get("route_id"))
        for suffix,label in (("-boss.apbroute","보스"),("-full.apbroute","지도 탐색"),("-mini.apbroute","지도 탐색"),("-butterfly-bat.apbroute","키보 파밍")):
            if rid.endswith(suffix):return [label]
    return result

# Task chips derive only from explicit source categories/tags or exact bundled IDs.
TASK_GENRES=(
    ("리셋런", frozenset(("리셋런","전체 탐색"))),
    ("반짝", frozenset(("반짝 키보","반짝","shiny"))),
    ("상자", frozenset(("일일 보물상자","보물상자","상자","상자 파밍","chest"))),
    ("알", frozenset(("알","알 파밍","egg"))),
    ("채집", frozenset(("채집","채집물","gather"))),
    ("보스", frozenset(("보스","boss"))),
    ("키보", frozenset(("키보","키보 파밍","kibo","반짝 키보","반짝","shiny","스페셜 탐색","주간 희귀"))),
)
_BUNDLED_RESET_IDS=frozenset(("gzhzr-xysg-1-full.apbroute","gzhzr-fls-1-full.apbroute"))

def _task_genres(row):
    tags={t.casefold().strip() for t in row["categories"]}
    result={genre for genre,labels in TASK_GENRES if tags & labels}
    entry=row["entry"]
    if entry["source"]=="apbettermap-builtin" and entry["route_id"] in _BUNDLED_RESET_IDS:
        result.add("리셋런")
    return result

def _short_card_title(row):
    """Remove only an exact repeated region prefix from card display, never identity."""
    title=row["title"]
    for prefix in (row["region"]+" · ",row["region"]+" "):
        if title.startswith(prefix) and title[len(prefix):].strip():
            return title[len(prefix):]
    return title

def _load_workshop_aliases():
    # Same pre-existing, exact Korean display aliases as web. No JS execution.
    path = Path(__file__).resolve().parent / "static" / "app.js"
    try:
        with path.open("rb") as stream:
            content = stream.read(2 * 1024 * 1024 + 1)
        if len(content) > 2 * 1024 * 1024:
            return {}
        source = content.decode("utf-8-sig")
        marker = "const PUBLIC_WORKSHOP_KO = Object.freeze("
        pos = source.index(marker) + len(marker)
        aliases, _ = json.JSONDecoder().raw_decode(source[pos:])
        return aliases if isinstance(aliases, dict) else {}
    except (OSError, ValueError, UnicodeError):
        return {}

def workshop_display_text(aliases, route_id, field, original):
    """Exact original text match; display only, never overwrite source."""
    rec = aliases.get(route_id)
    pair = rec.get(field) if isinstance(rec, dict) else None
    if isinstance(pair, list) and len(pair) == 2 and pair[0] == original and isinstance(pair[1], str):
        return pair[1]
    return original

_BUILTIN_DESC_PREFIXES={
    "目标进化链 28/28 个窝，4 段直线约 1.36 km，每天跑一次。":"목표 진화 계열의 서식지 28/28곳, 4구간 직선거리 약 1.36km. 하루 한 번 순회.",
    "规划覆盖约 96%。":"원본 제작자가 계획한 탐색 범위 약 96%.",
    "基础覆盖约 75%，每条从附近传送点出发，执行简单。":"기본 탐색 범위 약 75%. 각 구간은 인근 순간이동 지점에서 출발해 간편하게 순회합니다.",
    "基础覆盖约 63%，每条从附近传送点出发，执行简单。":"기본 탐색 범위 약 63%. 각 구간은 인근 순간이동 지점에서 출발해 간편하게 순회합니다.",
    "极简版的两条高收益 Boss 加餐路线，可和极简扫图一起开。B1 从 8 号起点出发，B2 从 7 号起点出发。":"간편 순회와 함께 이용할 수 있는 보스 추가 경로 2개. B1은 8번, B2는 7번 출발점에서 시작합니다.",
    "极简版的两条高收益 Boss 加餐路线，可和极简扫图一起开。B1 从 1 号起点出发，B2 从 3 号起点出发。":"간편 순회와 함께 이용할 수 있는 보스 추가 경로 2개. B1은 1번, B2는 3번 출발점에서 시작합니다.",
}
_BUILTIN_DESC_TAIL="路线来自 B 站视频（故障杭州人），由视频画面提取，个别位置可能有少量偏差。按编号起点进入，沿箭头方向走。"
def builtin_description(original):
    # Exact full-string match: preserve new or changed source descriptions.
    for a,b in _BUILTIN_DESC_PREFIXES.items():
        if original==a+_BUILTIN_DESC_TAIL:
            return b+" 빌리빌리 영상(故障杭州人)의 경로를 옮긴 자료로 일부 위치에 작은 오차가 있을 수 있습니다. 번호가 붙은 출발점에서 시작해 화살표 방향으로 이동하세요."
    return original

def display_description(entry, aliases):
    original = _text(entry.get("provenance", {}).get("description"))
    if entry.get("source") == "staratlas-workshop":
        return workshop_display_text(aliases, entry["route_id"], "summary", original)
    if entry.get("source") == "apbettermap-builtin":
        return builtin_description(original)
    if entry.get("source") == "promilia-guide":
        return original.replace("「闪光/异色奇波刷新扫图路线一图流」","「반짝이·이색 키보 초기화 순회 경로 한 장 정리」")
    return original

def display_title(entry, aliases, preset_alias=None):
    name = _text(entry.get("name"), "이름 없음")
    source = _text(entry.get("source")).casefold()
    rid = _text(entry.get("route_id"))
    if "staratlas" in source and ("workshop" in source or "창작" in source):
        return workshop_display_text(aliases, rid, "title", name)
    if preset_alias is not None and ("apbettermap" in source or "apbm" in source):
        # Exact upstream preset ID and original name are verified in callback.
        return _text(preset_alias(rid, name), name)
    return name

def _entry_rows(index, aliases, preset_alias=None):
    rows = []
    for key, entry in index.get("entries", {}).items():
        if not isinstance(key, str) or route_catalog.HEX.fullmatch(key) is None or not isinstance(entry, dict):
            raise ValueError("카탈로그 항목 형식이 올바르지 않습니다.")
        if entry.get("key") != key or type(entry.get("region")) is not int or entry["region"] not in REGIONS:
            raise ValueError("카탈로그 항목 ID 또는 지역이 올바르지 않습니다.")
        if not all(isinstance(entry.get(k), str) for k in ("name", "source", "route_id", "version", "coord_frame")):
            raise ValueError("카탈로그 항목 이름 또는 출처가 올바르지 않습니다.")
        for k in ("vertices", "strokes"):
            if type(entry.get(k)) is not int or entry[k] < 1:
                raise ValueError("카탈로그 지점 수 또는 구간 수가 올바르지 않습니다.")
        warnings = entry.get("warnings")
        if not isinstance(warnings,list) or not all(isinstance(w,str) for w in warnings):
            raise ValueError("카탈로그 검토 정보가 올바르지 않습니다.")
        provenance = entry.get("provenance")
        if not isinstance(provenance, dict):
            raise ValueError("출처 정보가 없습니다.")
        tags = _tags(entry)
        title = display_title(entry, aliases, preset_alias)
        raw_source = _text(entry["source"], limit=128)
        source = SOURCES.get(raw_source,raw_source)
        region = REGIONS[entry["region"]]
        author = _text(provenance.get("author"), "작성자 미기재")
        status = "검토 필요" if warnings or entry["coord_frame"] != route_catalog.NATIVE or provenance.get("geometry_status")!="verified_exact" else "좌표 검증"
        category = ", ".join(tags) or "분류 없음"
        raw_tags=provenance.get("tags",[])
        raw_tags=" ".join(x for x in raw_tags if isinstance(x,str)) if isinstance(raw_tags,list) else ""
        search = " ".join((title, entry["name"], source,raw_source, region, author, category,raw_tags,entry["route_id"],
                           display_description(entry,aliases),_text(provenance.get("description")))).casefold()
        rows.append({"key":key,"title":title,"original":entry["name"],"source":source,"region":region,
                     "category":category,"categories":tags or ["분류 없음"],"author":author,"status":status,
                     "count":f'{entry["vertices"]}점 / {entry["strokes"]}구간',"search":search,"entry":entry})
    return sorted(rows,key=lambda r:(r["source"].casefold(),r["region"],r["title"].casefold(),r["key"]))

def confirm_route_dialog(parent,detail,requires_one_pass,requires_coordinate_only=False,requires_manual_warps=False):
    if not (requires_one_pass or requires_coordinate_only or requires_manual_warps):
        msg=QMessageBox(QMessageBox.Icon.Question,"선택 경로 안내 시작",detail,
                        QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,parent)
        apply_ai_theme(msg)
        msg.setTextFormat(Qt.TextFormat.PlainText)
        msg.setDefaultButton(QMessageBox.StandardButton.Cancel)
        return msg.exec()==QMessageBox.StandardButton.Yes
    dialog=QDialog(parent)
    apply_ai_theme(dialog)
    dialog.setWindowTitle("선택 경로 안내 시작")
    dialog.setMinimumWidth(460)
    box=QVBoxLayout(dialog)
    message=QLabel(detail)
    message.setTextFormat(Qt.TextFormat.PlainText)
    message.setWordWrap(True)
    box.addWidget(message)
    checks=[]
    if requires_one_pass:
        checks.append(QCheckBox("원본 순서대로 한 번만 안내 (자동 반복 없음)",dialog))
    if requires_coordinate_only:
        checks.append(QCheckBox("좌표 안내만 사용 (원본 지점 ID의 완료 기록 연결 없음)",dialog))
    if requires_manual_warps:
        checks.append(QCheckBox("직접 이동할 순간이동 지점을 확인했습니다",dialog))
    for check in checks: box.addWidget(check)
    buttons=QHBoxLayout()
    buttons.addStretch()
    cancel=QPushButton("취소")
    cancel.setDefault(True)
    cancel.clicked.connect(dialog.reject)
    buttons.addWidget(cancel)
    yes=QPushButton("안내 시작")
    yes.setObjectName("aiPrimary")
    yes.setEnabled(False)
    yes.clicked.connect(dialog.accept)
    buttons.addWidget(yes)
    box.addLayout(buttons)
    for check in checks:
        check.toggled.connect(lambda _v:yes.setEnabled(all(c.isChecked() for c in checks)))
    return dialog.exec()==QDialog.DialogCode.Accepted and all(c.isChecked() for c in checks)


def activate_route_ui(parent,gps,route,title,*,confirm=None,direct=False,expected_profile_revision=None,validate_selection=None):
    """Start only the exact previewed route after the caller's explicit action."""
    from .exact_route_import import prepare_exact_import,confirm_exact_import
    from .manual_warp_route import has_manual_warp_metadata
    def profile_matches():
        return expected_profile_revision is None or getattr(getattr(gps,"_db",None),"profile_revision",None)==expected_profile_revision
    if not profile_matches():
        raise ValueError("프로필이 변경되었습니다. 경로 창을 다시 열어 주세요.")
    coordinate_only=any(p is not None for st in route.get("strokes",[]) for p in st.get("poi_ids",[]))
    manual=has_manual_warp_metadata(route)
    token=prepare_exact_import(gps,route,allow_one_pass=True,allow_coordinate_only=coordinate_only,allow_manual_warps=manual)
    if not token["requires_one_pass"]:
        token=prepare_exact_import(gps,route,allow_one_pass=False,allow_coordinate_only=coordinate_only,allow_manual_warps=manual)
    needs_warp=token.get("requires_manual_warps",False)
    from .manual_warp_preferences import unknown_route_warps
    unknown_warps=unknown_route_warps(getattr(gps,"_db",None),route) if needs_warp else ()
    prior_state=gps.get_snapshot()
    prior=bool(getattr(prior_state,"active",bool(prior_state.waypoints)))
    # Starting an empty slot is already explicit when the user presses the direct
    # Start button. Existing route archival or special semantics still need a prompt.
    if not direct or prior or token["requires_one_pass"] or token["requires_coordinate_only"] or unknown_warps:
        detail=f'「{title}」 · {token["vertices"]}개 지점 / {token["strokes"]}개 구간'+'\n새 경로로 안내를 시작합니다. 기존 완료 기록과 원본 좌표는 변경하지 않습니다.'
        if prior:detail+="\n현재 안내 경로는 내 경로에 보관됩니다. 취소하면 기존 경로를 계속 사용합니다."
        if token["requires_one_pass"]:detail+="\n원본 순서대로 한 번만 안내합니다. 자동 반복이나 닫는 연결선은 추가하지 않습니다."
        if token["requires_coordinate_only"]:detail+="\n원본 지점 ID는 보존하되 완료 기록과 연결하지 않습니다. 좌표 안내만 사용합니다."
        if needs_warp:
            names=list(dict.fromkeys(w["warp_name"] for w in route["provenance"]["manual_warps"]))
            detail+=f"\n목표 {token['goal_count']}곳 · 직접 순간이동 {token['anchor_count']}회. 이동점 도착 전 다음 지점으로 넘어가지 않습니다.\n이동점: "+", ".join(names[:8])+(" 외 "+str(len(names)-8)+"곳" if len(names)>8 else "")
        if unknown_warps:
            detail+="\n저장된 이동점 목록에 없는 지점이 있습니다. 사용할 수 없으면 취소하고 이동점 목록을 수정해 경로를 다시 추천받으세요."
        ask=confirm or (lambda *args,**kwargs:confirm_route_dialog(parent,*args,**kwargs))
        approved=ask(detail,token["requires_one_pass"],token["requires_coordinate_only"],requires_manual_warps=True) if unknown_warps else ask(detail,token["requires_one_pass"],token["requires_coordinate_only"])
        if not approved:return None
    if not profile_matches():
        raise ValueError("확인 중 프로필이 변경되었습니다.")
    if validate_selection is not None:validate_selection()
    snapshot,_=confirm_exact_import(gps,route,confirmation=token)
    return snapshot


def _native_preview_viewport(route, entry, pad=0.):
    """Square, padded native-pixel crop; no correction of source coordinates."""
    area = route.get("region")
    if (entry.get("coord_frame") != route_catalog.NATIVE or route.get("coord_frame") != route_catalog.NATIVE
            or type(area) is not int or area != entry.get("region") or area not in route_catalog.EXTENTS
            or type(entry.get("vertices")) is not int or not 0 < entry["vertices"] <= MAX_DRAW_VERTICES):
        return None
    extent = route_catalog.EXTENTS[area]
    points = [p for stroke in route["strokes"] for p in stroke["points"]]
    if len(points) != entry["vertices"] or any(not math.isfinite(v) or not 0 <= v < extent
                                             for point in points for v in point):
        return None
    x0, x1 = min(p[0] for p in points), max(p[0] for p in points)
    y0, y1 = min(p[1] for p in points), max(p[1] for p in points)
    # Keep local context even for one point; clamp the crop, not the route.
    side = min(float(extent), max(extent * .18, max(x1 - x0, y1 - y0) * 1.25, max(x1-x0,y1-y0)+2*pad))
    left = max(0., min(extent - side, (x0 + x1 - side) / 2))
    top = max(0., min(extent - side, (y0 + y1 - side) / 2))
    return left, top, side, float(extent)


def _read_preview_map(area, max_side=512):
    return load_display_atlas(area,max_side)


def _preview_marker_groups(markers,target,map_point,cell_size):
    """Viewport-local groups retaining every candidate index, including duplicates."""
    groups={}
    for i,(x,y,im) in enumerate(markers):
        pt=map_point((x,y))
        if not target.contains(pt):continue
        key=(int((pt.x()-target.left())/cell_size),int((pt.y()-target.top())/cell_size))
        groups.setdefault(key,[]).append((i,pt,im))
    return tuple(groups.values())

def _fast_preview_groups(markers,coords,target,left,top,span,scale,cell_size):
    """Cull in native space, map only visible coordinates; keep every original index."""
    if coords is None or len(coords)!=len(markers):
        return _preview_marker_groups(markers,target,lambda p:QPointF(target.left()+(p[0]-left)*scale,target.top()+(p[1]-top)*scale),cell_size)
    mask=((coords[:,0]>=left)&(coords[:,0]<=left+span)&(coords[:,1]>=top)&(coords[:,1]<=top+span))
    ids=np.flatnonzero(mask)
    xy=(coords[ids]-[left,top])*scale
    cells=(xy/cell_size).astype(np.int64)
    groups={}
    tx,ty=target.left(),target.top()
    for i,(x,y),(cx,cy) in zip(ids.tolist(),xy.tolist(),cells.tolist()):
        pt=QPointF(tx+x,ty+y)
        if target.contains(pt):groups.setdefault((cx,cy),[]).append((i,pt,markers[i][2]))
    return tuple(groups.values())

def _coverage_layer(route,radius,extent,size):
    """Bounded native-space coverage raster. The high-zoom renderer stays vector-exact."""
    img=QImage(size,size,QImage.Format.Format_ARGB32_Premultiplied)
    if img.isNull():return None
    img.fill(Qt.GlobalColor.transparent)
    p=QPainter(img);p.setRenderHint(QPainter.RenderHint.Antialiasing)
    scale=size/extent
    color=QColor(80,215,170,48)
    pen=QPen(color,max(1.,2*radius*scale),Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin)
    try:
        for st in route["strokes"]:
            pts=st["points"]
            if len(pts)>1:
                p.setPen(pen);p.setBrush(Qt.BrushStyle.NoBrush)
                path=QPainterPath(QPointF(pts[0][0]*scale,pts[0][1]*scale))
                for x,y in pts[1:]:path.lineTo(x*scale,y*scale)
                p.drawPath(path)
            else:
                p.setPen(Qt.PenStyle.NoPen);p.setBrush(color)
                p.drawEllipse(QPointF(pts[0][0]*scale,pts[0][1]*scale),radius*scale,radius*scale)
    finally:p.end()
    return img

def _paint_route(painter, width, height, route, view, map_image, *, compact=False, markers=(), radius=0., icon_size=26., marker_labels=(), marker_coords=None, corridor_image=None):
    # Never join strokes or close an implicit/unknown loop.
    strokes = route["strokes"]
    content = QRectF(7., 7. if compact else 23., max(1., width-14.), max(1., height-(14. if compact else 30.)))
    if view is not None and map_image is not None:
        left, top, span, extent = view
        side = min(content.width(), content.height())
        target = QRectF(content.center().x()-side/2, content.center().y()-side/2, side, side)
        image_scale = map_image.width()/extent
        source = QRectF(left*image_scale, top*image_scale, span*image_scale, span*image_scale)
        painter.drawImage(target, map_image, source)
        painter.fillRect(target, QColor(0, 0, 0, 60))
        scale = side/span
        map_point = lambda p: QPointF(target.left()+(p[0]-left)*scale, target.top()+(p[1]-top)*scale)
        header = f'{len(strokes)}구간 · 지도 미리보기 · 초록 시작 / 노랑 끝'
    else:
        all_points = [p for st in strokes for p in st["points"]]
        xs, ys = [p[0] for p in all_points], [p[1] for p in all_points]
        x0,y0,x1,y1 = min(xs),min(ys),max(xs),max(ys)
        scale = min(max(1.0,content.width()-14)/max(1.0,x1-x0),
                    max(1.0,content.height()-14)/max(1.0,y1-y0))
        cx,cy = (x0+x1)/2,(y0+y1)/2
        map_point = lambda p: QPointF(content.center().x()+(p[0]-cx)*scale,content.center().y()+(p[1]-cy)*scale)
        header = f'{len(strokes)}구간 · 지도 연결 미확인 · 경로 모양만 표시'
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if radius>0 and view is not None and map_image is not None and corridor_image is not None and corridor_image.width()*span/extent>=side:
        s=corridor_image.width()/extent
        painter.drawImage(target,corridor_image,QRectF(left*s,top*s,span*s,span*s))
    elif radius>0 and view is not None and map_image is not None:
        painter.save()
        painter.setClipRect(target)
        pen=QPen(QColor(80,215,170,48),max(1.,2*radius*scale),Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap,Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen);painter.setBrush(Qt.BrushStyle.NoBrush)
        for st in strokes:
            pp=st["points"]
            path=QPainterPath(map_point(pp[0]))
            for pt in pp[1:]:path.lineTo(map_point(pt))
            if len(pp)>1:painter.drawPath(path)
            else:
                painter.setPen(Qt.PenStyle.NoPen);painter.setBrush(QColor(80,215,170,48))
                painter.drawEllipse(map_point(pp[0]),radius*scale,radius*scale)
                painter.setPen(pen);painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.restore()
    if view is not None and map_image is not None:
        painter.save();painter.setClipRect(target)
    palette = ("#7EF5D2","#F2C46D","#79A9FF","#D2A3E6")
    for i,st in enumerate(strokes):
        path = QPainterPath(map_point(st["points"][0]))
        for pt in st["points"][1:]:
            path.lineTo(map_point(pt))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(QColor("#17222A"),4))
        painter.drawPath(path)
        painter.setPen(QPen(QColor(palette[i%len(palette)]),2))
        painter.drawPath(path)
        painter.setPen(QPen(QColor("#FFFFFF"),1))
        painter.setBrush(QColor("#62D6A5"))
        painter.drawEllipse(map_point(st["points"][0]),3,3)
        painter.setBrush(QColor("#F2C46D"))
        painter.drawEllipse(map_point(st["points"][-1]),3,3)
    if view is not None and map_image is not None:
        painter.restore()
    hit_groups=[]
    if markers and view is not None and map_image is not None:
        painter.save();painter.setClipRect(target)
        groups=_fast_preview_groups(markers,marker_coords,target,left,top,span,scale,icon_size+6.)
        # Keep every exact candidate position represented by a small dot.
        # Groups only reduce icon overlap, never discard points or stop at a cap.
        dots=QPolygonF([pt for group in groups for _,pt,_ in group])
        painter.setPen(QPen(QColor("#B7F4D5"),3.,Qt.PenStyle.SolidLine,Qt.PenCapStyle.RoundCap))
        painter.drawPoints(dots)
        font=painter.font()
        font.setPixelSize(11);font.setBold(True);painter.setFont(font)
        for group in groups:
            i,pt,im=group[0]
            n=len(group)
            if n>1 and im is not None and marker_labels and all(marker_labels[j]==marker_labels[i] for j,_,_ in group):
                # Homogeneous clusters retain the kind's icon and a count badge.
                w=icon_size*im.width()/max(im.width(),im.height())
                h=icon_size*im.height()/max(im.width(),im.height())
                rect=QRectF(pt.x()-w/2,pt.y()-h/2,w,h)
                painter.drawImage(rect,im)
                label=str(n)
                bw=max(16.,painter.fontMetrics().horizontalAdvance(label)+6.)
                badge=QRectF(rect.right()-bw/2,rect.bottom()-10,bw,15.)
                painter.setPen(QPen(QColor("#A4E3BD"),1.))
                painter.setBrush(QColor("#173B35"));painter.drawRoundedRect(badge,5.,5.)
                painter.setPen(QColor("#F1FFF9"));painter.drawText(badge,Qt.AlignmentFlag.AlignCenter,label)
                rect=rect.united(badge)
            elif n>1:
                cx=sum(q.x() for _,q,_ in group)/n
                cy=sum(q.y() for _,q,_ in group)/n
                # Anchor on an actual candidate rather than inventing a map point.
                _,pt,_=min(group,key=lambda v:(v[1].x()-cx)**2+(v[1].y()-cy)**2)
                label=str(n)
                w=max(24.,painter.fontMetrics().horizontalAdvance(label)+10.)
                rect=QRectF(pt.x()-w/2,pt.y()-10.,w,20.)
                painter.setPen(QPen(QColor("#A4E3BD"),1.))
                painter.setBrush(QColor("#173B35"))
                painter.drawRoundedRect(rect,9.,9.)
                painter.setPen(QColor("#F1FFF9"))
                painter.drawText(rect,Qt.AlignmentFlag.AlignCenter,label)
            elif im is not None:
                w=icon_size*im.width()/max(im.width(),im.height())
                h=icon_size*im.height()/max(im.width(),im.height())
                rect=QRectF(pt.x()-w/2,pt.y()-h/2,w,h)
                painter.drawImage(rect,im)
            else:
                rect=QRectF(pt.x()-5.,pt.y()-5.,10.,10.)
                painter.setPen(QPen(QColor("#152B30"),1));painter.setBrush(QColor("#F8DC88"))
                painter.drawEllipse(pt,4,4)
            hit_groups.append((rect,tuple(i for i,_,_ in group)))
        painter.restore()
    painter.setPen(QColor("#B6CBD1"))
    if not compact:
        painter.drawText(8,15,header)
    return hit_groups


def _card_payload_size(root, row):
    """Preflight only. Selection still verifies full payload separately."""
    entry = row["entry"]
    if (entry["vertices"] > CARD_MAX_VERTICES or not route_catalog.HEX.fullmatch(row["key"])):
        return None
    try:
        folder = (root / "routes").resolve()
        path = root / "routes" / (row["key"] + ".json")
        if path.resolve().parent != folder:
            return None
        size = path.stat().st_size
        return size if 0 < size <= CARD_MAX_FILE_BYTES else None
    except (OSError, ValueError):
        return None

def _card_image(route, entry, atlas_cache):
    if entry["coord_frame"] != route_catalog.NATIVE:
        return None, "좌표계 미확인"
    view = _native_preview_viewport(route, entry)
    image = None
    if view is not None:
        area = entry["region"]
        if area not in atlas_cache:
            atlas_cache[area] = _read_preview_map(area)
        image = atlas_cache[area]
    thumb = QImage(CARD_SIZE, QImage.Format.Format_ARGB32_Premultiplied)
    thumb.fill(QColor("#10202A"))
    painter = QPainter(thumb)
    try:
        _paint_route(painter, CARD_SIZE.width(), CARD_SIZE.height(), route, view, image, compact=True)
    finally:
        painter.end()
    return thumb, "지도 미리보기" if image is not None else "경로 모양만"

class RouteSketch(QWidget):
    """Selected route only: local map preview, bounded image, no timers."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(155)
        self.setAccessibleName("선택 경로 지도 미리보기")
        self._route = None
        self._view = None
        self._entry = None
        self._markers=()
        self._radius=0.
        self._map_region = None
        self._map_image = None
        self._fit_view=None
        self._user_view=False
        self._drag=None
        self._marker_labels=()
        self._hit_groups=[]
        self._all_points=()
        self._coverage_db=None
        self._coverage_group=""
        self._kind_filter=set()
        self._coverage_cache=OrderedDict()
        self._coverage_key=None
        self._inventory_rows=None
        self._marker_coords=None
        self._markers_ready=False
        self._render_key=None
        self._render_image=None
        self._corridor_key=None;self._corridor_image=None
        self.setMouseTracking(True)
        self.setToolTip("마우스 휠로 확대·축소, 끌어서 지도 이동")
        self._message = "목록에서 경로를 클릭하면 지도와 경로를 볼 수 있습니다."
    def clear(self, message="목록에서 경로를 클릭하면 지도와 경로를 볼 수 있습니다."):
        self._route = None
        self._view = None
        self._entry=None;self._markers=();self._radius=0.
        self._fit_view=None;self._user_view=False;self._drag=None;self._marker_labels=();self._hit_groups=[]
        self._all_points=();self._coverage_db=None;self._coverage_group="";self._kind_filter=set()
        self._invalidate_preview()
        self._message = message
        self.update()
    def _invalidate_preview(self):
        self._coverage_cache.clear();self._coverage_key=None
        self._inventory_rows=None;self._marker_coords=None;self._markers_ready=False
        self._render_key=None;self._render_image=None
        self._corridor_key=None;self._corridor_image=None

    def _load_map(self, area):
        if self._map_region == area:
            return self._map_image
        self._map_region = area
        self._map_image = None
        self._map_image = _read_preview_map(area,2048)
        return self._map_image
    def set_route(self, route, entry):
        if entry["coord_frame"] != route_catalog.NATIVE:
            return self.clear("좌표계 미확인 · 원본 JSON으로 확인하세요.")
        if entry["vertices"] > MAX_DRAW_VERTICES:
            return self.clear("지점 수가 많아 선 미리보기를 생략했습니다. 원본은 모두 저장됩니다.")
        self._route = route
        self._entry=entry;self._markers=();self._radius=0.
        self._all_points=();self._coverage_db=None;self._coverage_group="";self._kind_filter=set()
        self._view = _native_preview_viewport(route, entry)
        if self._view is not None and self._load_map(route["region"]) is None:
            self._view = None
        self._fit_view=self._view
        self._user_view=False;self._drag=None;self._marker_labels=();self._hit_groups=[]
        self._invalidate_preview()
        self._message = ""
        self.update()
    def _target_rect(self):
        content=QRectF(7.,23.,max(1.,self.width()-14.),max(1.,self.height()-30.))
        side=min(content.width(),content.height())
        return QRectF(content.center().x()-side/2,content.center().y()-side/2,side,side)
    def _set_view(self,left,top,span,extent):
        span=max(min(128.,extent),min(extent,span))
        self._view=(max(0.,min(extent-span,left)),max(0.,min(extent-span,top)),span,extent)
        self._user_view=True;self.update()
    def zoom(self,factor,anchor=None):
        if self._view is None or self._map_image is None:return False
        left,top,span,extent=self._view
        rect=self._target_rect()
        pos=rect.center() if anchor is None else anchor
        if not rect.contains(pos):return False
        u=(pos.x()-rect.left())/rect.width()
        v=(pos.y()-rect.top())/rect.height()
        new=max(min(128.,extent),min(extent,span*factor))
        self._set_view(left+u*(span-new),top+v*(span-new),new,extent)
        return True
    def fit(self):
        self._view=self._fit_view;self._user_view=False;self.update()
    def _icon_size(self):
        if self._view is None or self._fit_view is None:return 26.
        return max(26.,min(42.,26.*(self._fit_view[2]/self._view[2])**.35))
    def wheelEvent(self,event):
        delta=event.angleDelta().y()
        if delta and self.zoom(.8**(delta/120),event.position()):event.accept()
        else:event.ignore()
    def mousePressEvent(self,event):
        if (event.button()==Qt.MouseButton.LeftButton and self._view is not None
                and self._target_rect().contains(event.position())):
            self._drag=(event.position(),self._view)
            self.setCursor(Qt.CursorShape.ClosedHandCursor);event.accept()
        else:super().mousePressEvent(event)
    def mouseMoveEvent(self,event):
        if self._drag is None:
            if self._view is not None and self._target_rect().contains(event.position()):
                self.setCursor(Qt.CursorShape.OpenHandCursor)
                tip="마우스 휠로 확대·축소, 끌어서 지도 이동"
                for rect,indices in reversed(self._hit_groups):
                    if rect.contains(event.position()):
                        from collections import Counter
                        counts=Counter(self._marker_labels[i] for i in indices if i<len(self._marker_labels))
                        lines=[f"{name or '이름 미확인'} × {n}" if n>1 else (name or "이름 미확인") for name,n in counts.most_common(12)]
                        if len(counts)>12:lines.append(f"외 {len(counts)-12}종")
                        tip=f"후보 {len(indices)}곳\n"+"\n".join(lines)
                        break
                if self.toolTip()!=tip:self.setToolTip(tip)
            else:
                self.unsetCursor()
                self.setToolTip("마우스 휠로 확대·축소, 끌어서 지도 이동")
            super().mouseMoveEvent(event);return
        pos,view=self._drag
        left,top,span,extent=view
        delta=event.position()-pos
        scale=span/self._target_rect().width()
        self._set_view(left-delta.x()*scale,top-delta.y()*scale,span,extent)
        event.accept()
    def mouseReleaseEvent(self,event):
        if self._drag is not None:
            self._drag=None;self.unsetCursor();event.accept()
        else:super().mouseReleaseEvent(event)
    def set_coverage(self,db,group,radius_m):
        token=(id(db),group,radius_m)
        if self._coverage_db is db and self._coverage_key==token and self._markers_ready:
            return len(self._all_points),True
        if self._coverage_db is not db:self._coverage_cache.clear()
        self._coverage_key=None;self._markers_ready=False;self._inventory_rows=None
        self._marker_coords=None;self._render_key=None
        self._markers=();self._radius=0.;self._marker_labels=();self._hit_groups=[]
        self._all_points=();self._coverage_db=db
        if group!=self._coverage_group:self._kind_filter=set()
        self._coverage_group=group
        if self._route is None or self._entry is None:return 0,False
        base=_native_preview_viewport(self._route,self._entry) if self._map_image is not None else None
        self._fit_view=base
        if not self._user_view:self._view=base
        if not group or base is None:
            self.update();return 0,False
        cached=self._coverage_cache.get(token)
        if cached is None:
            points,radius=coverage.candidates(db,self._route,self._entry,group,radius_m)
            cached=(tuple(points),radius)
            self._coverage_cache[token]=cached
            if len(self._coverage_cache)>8:self._coverage_cache.popitem(last=False)
        else:self._coverage_cache.move_to_end(token)
        points,radius=cached
        if radius<=0:
            self.update();return 0,False
        self._all_points=tuple(points);self._radius=radius
        self._fit_view=_native_preview_viewport(self._route,self._entry,pad=radius)
        if not self._user_view:self._view=self._fit_view
        self._kind_filter.intersection_update(k for p in points for k in inventory.keys_for(p,group))
        self.set_kind_filter(self._kind_filter)
        self._coverage_key=token
        return len(points),True
    def kind_inventory(self):
        if self._coverage_db is None:return []
        if self._inventory_rows is None:
            self._inventory_rows=inventory.inventory(self._coverage_db,self._all_points,self._coverage_group)
        return self._inventory_rows
    def set_kind_filter(self,selected):
        selected=set(selected)
        if self._markers_ready and selected==self._kind_filter:return len(self._markers)
        self._kind_filter=selected
        db=self._coverage_db;group=self._coverage_group
        from .native_map_dialog import _near_icon,_small_icon,_near_label
        markers=[];labels=[]
        for p in inventory.filtered_points(self._all_points,group,self._kind_filter):
            try:
                if group=="kibo" and self._kind_filter:
                    kinds=[s for s in inventory.keys_for(p,group) if s in self._kind_filter]
                    urls=tuple(db._kibo_species.get(s,{}).get("icon_url","/assets/icon/kibo.png") for s in kinds)
                    im=_small_icon(urls[0] if len(urls)==1 else urls)
                    label=" / ".join(db.kibo_display_label(s) if s!=inventory.UNKNOWN_KIBO else "종류 미확인" for s in kinds)
                else:
                    im=_small_icon(_near_icon(db,p));label=_near_label(db,p)
            except (OSError,ValueError,AttributeError,TypeError):
                im=None;label=p.name_ko or p.name
            markers.append((p.native_px,p.native_py,im));labels.append(label)
        self._markers=tuple(markers);self._marker_labels=tuple(labels);self._hit_groups=[]
        self._marker_coords=np.asarray([(x,y) for x,y,_ in markers],dtype=np.float64).reshape(-1,2)
        self._markers_ready=True;self._render_key=None
        self.update()
        return len(markers)
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#10202A"))
        if self._route is None:
            painter.setPen(QColor("#A9BFC6"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter.value | Qt.TextFlag.TextWordWrap.value, self._message)
            return
        if self._view is not None and self._map_image is not None and self._radius>0:
            corridor_key=(self._radius,self._view[3],min(2048,self._map_image.width()))
            if corridor_key!=self._corridor_key:
                self._corridor_image=_coverage_layer(self._route,*corridor_key)
                self._corridor_key=corridor_key
        else:self._corridor_key=None;self._corridor_image=None
        dpr=self.devicePixelRatioF()
        key=(self.width(),self.height(),dpr,self._view,self._radius,self._icon_size(),id(self._markers),self.font().toString())
        # One bounded frame only; no additional polling or full-map texture cache.
        if key==self._render_key and self._render_image is not None:
            painter.drawImage(0,0,self._render_image);return
        if self.width()*self.height()*dpr*dpr<=4_194_304:
            frame=QImage(math.ceil(self.width()*dpr),math.ceil(self.height()*dpr),QImage.Format.Format_ARGB32_Premultiplied)
            frame.setDevicePixelRatio(dpr)
            frame.fill(QColor("#10202A"))
            fp=QPainter(frame);fp.setFont(painter.font())
            try:
                self._hit_groups=_paint_route(fp,self.width(),self.height(),self._route,self._view,self._map_image,markers=self._markers,radius=self._radius,icon_size=self._icon_size(),marker_labels=self._marker_labels,marker_coords=self._marker_coords,corridor_image=self._corridor_image)
            finally:fp.end()
            self._render_key=key;self._render_image=frame
            painter.drawImage(0,0,frame)
        else:
            self._render_key=None;self._render_image=None
            self._hit_groups=_paint_route(painter,self.width(),self.height(),self._route,self._view,self._map_image,markers=self._markers,radius=self._radius,icon_size=self._icon_size(),marker_labels=self._marker_labels,marker_coords=self._marker_coords,corridor_image=self._corridor_image)

class _CatalogControlsScroll(QScrollArea):
    def sizeHint(self):
        w=self.widget()
        return QSize(0,min(self.maximumHeight(),w.sizeHint().height() if w else 180))

    def minimumSizeHint(self):
        # A zero-height minimum clips all controls, leaving visible labels
        # below the scroll area at the apparent coordinates of the buttons.
        # Reserve space for at least the first row; the rest stays scrollable.
        return QSize(0, max(64, 3*self.fontMetrics().height()+12))


class PublicRouteCatalogDialog(QDialog):
    def __init__(self,parent=None,*,preset_alias=None,gps=None,on_imported=None,db=None,mine_only=False,on_open_builder=None,workshop_sync=None):
        super().__init__(parent)
        self.setWindowTitle("경로 보관함")
        self.resize(1050,720)
        install_window_recovery(self)
        self.setObjectName("publicRouteCatalog")
        self.setStyleSheet(desktop_qss("""
            QDialog#publicRouteCatalog { background: #0E1A22; color: #EAF2F4; }
            QDialog#publicRouteCatalog QWidget { font-family: @UI_FONT@; }
            QDialog#publicRouteCatalog QLabel { color: #C8DCE2; }
            QDialog#publicRouteCatalog QMessageBox { background: #192630; color: #EDF3F6; }
            QDialog#publicRouteCatalog QMessageBox QLabel { background: transparent; color: #E5EEF2; }
            QDialog#publicRouteCatalog QScrollArea { background: #13212A; border: 1px solid #38505E; }
            QDialog#publicRouteCatalog QWidget#catalogControlViewport, QDialog#publicRouteCatalog QWidget#catalogControlContent { background: #0E1A22; }
            QDialog#publicRouteCatalog QWidget#routeCardContainer { background: #13212A; }
            QDialog#publicRouteCatalog QWidget#routeCard { background: #182B34; border: 1px solid #38505E; border-radius: 4px; }
            QDialog#publicRouteCatalog QToolButton, QDialog#publicRouteCatalog QPushButton {
                background: @UI_BUTTON@; color: #EAF2F4; border: 1px solid @UI_BORDER@; border-radius: 6px; padding: 3px 5px; font-weight: 500;
            }
            QDialog#publicRouteCatalog QToolButton:hover, QDialog#publicRouteCatalog QPushButton:hover { background: @UI_HOVER@; border-color: @UI_FOCUS@; }
            QDialog#publicRouteCatalog QToolButton:checked, QDialog#publicRouteCatalog QPushButton:checked { background: @UI_SELECTED@; border-color: @UI_ACCENT@; }
            QDialog#publicRouteCatalog QToolButton:pressed, QDialog#publicRouteCatalog QPushButton:pressed { background: @UI_PRESSED@; }
            QDialog#publicRouteCatalog QToolButton:focus, QDialog#publicRouteCatalog QPushButton:focus { border-color: @UI_FOCUS@; }
            QDialog#publicRouteCatalog QPushButton#catalogBatch:enabled, QDialog#publicRouteCatalog QPushButton#catalogStart:enabled { background: @UI_ACCENT@; color: @UI_ACCENT_INK@; border-color: @UI_ACCENT@; font-weight: 600; }
            QDialog#publicRouteCatalog QPushButton#catalogStart:enabled:pressed { background: @UI_ACCENT_PRESSED@; }
            QDialog#publicRouteCatalog QPushButton#catalogStart:enabled:focus { border-color: #EDF8F4; }
            QDialog#publicRouteCatalog QPushButton:disabled { color: @UI_DISABLED_INK@; background: @UI_DISABLED@; border-color: @UI_DISABLED_BORDER@; }
            QDialog#publicRouteCatalog QLineEdit, QDialog#publicRouteCatalog QComboBox {
                background: #172832; color: #EAF2F4; border: 1px solid #486270; border-radius: 3px; padding: 2px 5px;
            }
            QDialog#publicRouteCatalog QComboBox QAbstractItemView { background: #172832; color: #EAF2F4; selection-background-color: #255347; }
            QDialog#publicRouteCatalog QScrollBar:vertical { background: #14252E; width: 12px; }
            QDialog#publicRouteCatalog QScrollBar::handle:vertical { background: @UI_SCROLL@; min-height: 24px; border-radius: 4px; }
            QDialog#publicRouteCatalog QScrollBar::add-line:vertical, QDialog#publicRouteCatalog QScrollBar::sub-line:vertical { height: 0; }
            QDialog#publicRouteCatalog QListWidget { background: #13212A; color: #EAF2F4; border: 1px solid #38505E; }
            QDialog#publicRouteCatalog QListWidget::item { padding: 2px; border: 1px solid transparent; }
            QDialog#publicRouteCatalog QListWidget::item:selected { color: #F4FFF9; background: @UI_SELECTED@; border-color: @UI_ACCENT@; }
            QDialog#publicRouteCatalog QListWidget::item:hover:!selected { background: #1D3642; }
            QDialog#publicRouteCatalog QTableWidget { background: #13212A; alternate-background-color: #172832; color: #EAF2F4; gridline-color: #24343D; border: 1px solid #24343D; selection-background-color: #255347; selection-color: #F4FFF9; }
            QDialog#publicRouteCatalog QHeaderView::section { background: #1B303A; color: #EAF2F4; border: 0; border-bottom: 1px solid #38505E; padding: 5px; }
        """))
        from .ui_text_scale import register_window,make_text_selector
        register_window(self,deferred=True)
        self._preset_alias = preset_alias
        self._gps=gps
        self._db=db
        self._on_open_builder=on_open_builder
        self._workshop_sync=workshop_sync
        self._opening_profile_revision=getattr(db,"profile_revision",None)
        self._profile_stale=False
        self._on_imported=on_imported
        self._selected_key=None
        self._aliases = _load_workshop_aliases()
        self._guide_meta=catalog_meta.read_guide_metadata()
        from . import workshop_cache
        cached=workshop_cache.load()
        self._online_list_known=cached is not None
        self._online_meta=catalog_meta.online_metadata(cached) if cached is not None else {}
        self._online_pending=None
        self._batch_context=None
        self._batch_cancel_requested=False
        self._importing=False
        self._provider_error=""
        self._remote_by_key={}
        from . import route_catalog_bookmarks as bookmarks
        self._bookmarks=bookmarks.load()
        self._root = None
        self._index = None
        self._rows = []
        self._broken_cached_keys={}
        self._unmatched_versions={}
        self._filtered_rows = []
        self._task_filter = ""
        self._page = 0
        self._cards = []
        self._card_columns = None
        self._atlas_cache = {}
        self._card_timer = QTimer(self)
        self._card_timer.setSingleShot(True)
        self._card_timer.setInterval(130)
        self._card_timer.timeout.connect(self._load_card_page)
        self._selected = None
        self._selected_remote=None
        col = QVBoxLayout(self)
        self.catalog_controls=QWidget();self.catalog_controls.setObjectName("catalogControlContent")
        catalog_layout=QVBoxLayout(self.catalog_controls);catalog_layout.setContentsMargins(0,0,0,0);catalog_layout.setSpacing(4)
        self.controls_scroll=_CatalogControlsScroll(self)
        self.controls_scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        self.controls_scroll.setWidgetResizable(True)
        self.controls_scroll.viewport().setObjectName("catalogControlViewport")
        self.controls_scroll.setAccessibleName("경로 검색 및 필터")
        self.controls_scroll.setToolTip("창이 작으면 이 영역을 스크롤해 지역과 필터를 확인하세요.")
        self.controls_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.controls_scroll.setWidget(self.catalog_controls)
        self.controls_scroll.setMaximumHeight(max(110,round(self.height()*.43)))
        col.addWidget(self.controls_scroll)
        header = QHBoxLayout()
        self.open_button = QPushButton("목록 파일 열기…")
        self.open_button.clicked.connect(self.choose_index)
        header.addWidget(self.open_button)
        self.shared_import_button = QPushButton("경로 파일 가져오기…")
        self.shared_import_button.setToolTip("내 PC에 저장된 StarAtlas·가이드·바이브 JSON 루트 파일을 기존 목록에 추가합니다. 웹 주소 자동 가져오기는 지원하지 않습니다.")
        self.shared_import_button.clicked.connect(self.open_shared_import)
        header.addWidget(self.shared_import_button)
        self.merge_catalog_button=QPushButton("기존 경로 목록 추가…")
        self.merge_catalog_button.setToolTip("가이드·바이브 등 내 PC에 저장한 index.json 목록을 현재 목록과 합칩니다.")
        self.merge_catalog_button.clicked.connect(self.choose_merge_index)
        if self._db is not None:
            self.ai_route_button=QPushButton("새 루트 만들기")
            self.ai_route_button.clicked.connect(self.open_ai_route)
            header.addWidget(self.ai_route_button)
        self.name = QLabel("저장된 목록 없음 · 경로 파일 가져오기 또는 목록 파일 열기")
        self.name.setWordWrap(True)
        self.name.setSizePolicy(QSizePolicy.Policy.Preferred,QSizePolicy.Policy.Minimum)
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        header.addStretch(1)
        catalog_layout.addLayout(header)
        source_row=QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._source_row=source_row
        self._source_info=QVBoxLayout();self._source_info.setSpacing(2)
        self._source_info.addWidget(self.name)
        self._source_actions=QHBoxLayout();self._source_actions.setSpacing(4)
        self._source_actions.addWidget(self.merge_catalog_button)
        if self._workshop_sync is not None:
            self.online_button=QPushButton("중국 창작마당 갱신")
            self.online_button.setMinimumHeight(30)
            self.online_button.setMaximumWidth(220)

            self.online_button.setToolTip("중국 창작마당의 최신 목록만 갱신합니다. 가이드·바이브는 저장된 자료입니다.")
            self.online_button.clicked.connect(self.refresh_public_list)
            self._source_actions.addWidget(self.online_button)
            self._workshop_sync.completed.connect(self._online_completed)
            self._workshop_sync.changed.connect(self._online_changed)
            self._workshop_sync.batch_progress.connect(self._batch_progress)
            self.batch_button=QPushButton("지도 한꺼번에 받기")
            self.batch_button.setObjectName("catalogBatch")
            self.batch_button.setMinimumHeight(30)
            self.batch_button.setToolTip("현재 검색 결과의 아직 받지 않은 지도 전부를 저장합니다. 기존 지도와 진행 기록은 유지됩니다.")
            self.batch_button.clicked.connect(self._fetch_online_batch)
        self.online_status=QLabel("다른 유저가 만든 공유 경로")
        self.online_status.setWordWrap(True)
        self.online_status.setTextFormat(Qt.TextFormat.PlainText)
        self.online_status.setToolTip("가이드·바이브 자료는 기존 저장본입니다. 새로고침은 중국 창작마당 공개 목록만 갱신합니다.")
        self._source_info.insertWidget(0,self.online_status)
        source_row.addLayout(self._source_info,1)
        source_row.addLayout(self._source_actions)
        catalog_layout.addLayout(source_row)
        filters = QGridLayout()
        self._filter_layout=filters
        self.search = QLineEdit()
        self.search.setPlaceholderText("경로 이름·작성자 검색")
        self.search.setToolTip("루트 이름 · 원문 · 작성자 · 태그 검색")
        self.source = QComboBox(); self.region = QComboBox(); self.category = QComboBox()
        for combo, caption in ((self.source,"모든 플랫폼"),(self.region,"모든 지역"),(self.category,"모든 분류")):
            combo.addItem(caption,"")
            combo.currentIndexChanged.connect(self._source_changed if combo is self.source else self._filter)
        self.sort_order=QComboBox()
        for label,value in (("정렬: 골고루 보기","balanced"),("최근 등록","latest"),("추천 많은 순","likes"),("조회 많은 순","views"),("다운로드 많은 순","downloads")):
            self.sort_order.addItem(label,value)
        self.sort_order.setAccessibleName("경로 정렬")
        self.sort_order.setToolTip("골고루 보기는 플랫폼별 경로를 고르게 섞습니다. 추천·조회·다운로드 수치가 없는 경로는 뒤에 표시됩니다.")
        self.sort_order.currentIndexChanged.connect(self._filter)
        self.source.setAccessibleName("플랫폼 선택")
        self.region.setAccessibleName("지역 선택")
        self.category.setAccessibleName("분류 선택")
        self.search.setAccessibleName("경로 검색")
        self.platform_label=QLabel("플랫폼")
        self._filter_widgets=(self.search,self.platform_label,self.source,self.category,self.sort_order)
        for column,w in enumerate(self._filter_widgets):filters.addWidget(w,0,column)
        filters.setColumnStretch(0,2)
        for column in range(1,5):filters.setColumnStretch(column,1)
        self._filter_narrow=False
        self.search.textChanged.connect(self._filter)
        catalog_layout.addLayout(filters)
        region_row=QHBoxLayout()
        region_row.addWidget(QLabel("지역"))
        self.region_panel=QWidget()
        self.region_layout=QHBoxLayout(self.region_panel)
        self.region_layout.setContentsMargins(0,0,0,0)
        self.region_layout.setSpacing(5)
        self._region_signature=None
        self._region_buttons={}
        region_row.addWidget(self.region_panel,1)
        region_row.addWidget(self.region,1)
        catalog_layout.addLayout(region_row)
        chips=QHBoxLayout();chips.setSpacing(4)
        self.task_group=QButtonGroup(self);self.task_group.setExclusive(True)
        self.task_buttons={}
        for i,name in enumerate(("전체",*(genre for genre,_ in TASK_GENRES))):
            chip=QPushButton(name);chip.setCheckable(True)
            chip.setAccessibleName("루트 종류 "+name)
            chip.setToolTip("제작자가 지정한 분류 또는 확인된 기본 루트만 표시합니다.")
            self.task_group.addButton(chip,i);self.task_buttons[name]=chip
            chip.clicked.connect(lambda _=False,n=name:self._set_task_filter("" if n=="전체" else n))
            chips.addWidget(chip,1)
        self.task_buttons["전체"].setChecked(True)
        catalog_layout.addLayout(chips)
        shortcuts=QHBoxLayout();self.bookmark_view=QComboBox();self.bookmark_view.addItem("전체 경로","all");self.bookmark_view.addItem("내 즐겨찾기","favorites");self.bookmark_view.addItem("최근 사용","recent");self.bookmark_view.currentIndexChanged.connect(self._bookmark_view_changed)
        self.mine_button=QPushButton("내 루트");self.reset_filters_button=QPushButton("필터 초기화")
        self.mine_button.setCheckable(True);self.mine_button.setToolTip("직접 만들어 이 목록에 저장한 루트만 표시합니다.");self.mine_button.toggled.connect(self._toggle_mine)
        self.history_toggle=QCheckBox("창작마당 이전 버전 보기")
        self.history_toggle.setStyleSheet("QCheckBox { color: #EAF2F4; spacing: 6px; } "
                                          "QCheckBox:focus { color: #A4E3BD; }")
        self.history_toggle.setToolTip("같은 경로의 이전 저장본도 표시합니다. 저장된 경로는 삭제하지 않습니다.")
        self.history_toggle.toggled.connect(self._filter)
        self.reset_filters_button.clicked.connect(self.reset_filters);shortcuts.addWidget(self.bookmark_view);shortcuts.addWidget(self.mine_button);shortcuts.addWidget(self.history_toggle);shortcuts.addWidget(self.reset_filters_button);shortcuts.addStretch(1)
        size_controls=QHBoxLayout();size_controls.setSpacing(4)
        size_controls.addWidget(QLabel("창 크기"))
        self.window_size_select=make_size_selector(self,"catalog",QSize(850,610))
        self.window_size_select.setMinimumWidth(88)
        size_controls.addWidget(self.window_size_select)
        size_controls.addWidget(QLabel("글자 크기"));self.text_scale_select=make_text_selector(self);size_controls.addWidget(self.text_scale_select)
        self._shortcut_row=QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._shortcut_row.addLayout(shortcuts,1);self._shortcut_row.addLayout(size_controls)
        self._shortcut_actions=shortcuts;self._size_controls=size_controls
        catalog_layout.addLayout(self._shortcut_row)
        nav = QHBoxLayout()
        self._count_base = "0개 루트"
        self.count = QLabel(self._count_base)
        self.count.setWordWrap(True);self.count.setTextFormat(Qt.TextFormat.PlainText)
        self._count_actions=QHBoxLayout()
        self._count_actions.addWidget(self.count,1)
        if self._workshop_sync is not None:self._count_actions.addWidget(self.batch_button)
        self.prev_page = QPushButton("이전")
        self.next_page = QPushButton("다음")
        self.page_label = QLabel("0 / 0")
        self.prev_page.clicked.connect(lambda: self._move_page(-1))
        self.next_page.clicked.connect(lambda: self._move_page(1))
        for widget in (self.prev_page, self.page_label, self.next_page):
            nav.addWidget(widget)
        self.table_toggle = QPushButton("자세히 보기")
        self.table_toggle.setCheckable(True)
        self.table_toggle.toggled.connect(self._change_view)
        nav.addWidget(self.table_toggle)
        self._nav_row=QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._nav_row.addLayout(self._count_actions,1);self._nav_row.addLayout(nav)
        self._page_actions=nav
        self.nav_panel=QWidget()
        nav_layout=QVBoxLayout(self.nav_panel);nav_layout.setContentsMargins(0,0,0,0);nav_layout.setSpacing(4)
        nav_layout.addLayout(self._nav_row)
        self.batch_hint=QLabel("현재 검색 결과의 미저장 지도를 한 번에 받습니다.")
        self.batch_hint.setWordWrap(True)
        self.batch_progress_bar=QProgressBar()
        self.batch_progress_bar.setAccessibleName("지도 받기 진행률")
        self.batch_hint.hide();self.batch_progress_bar.hide()
        nav_layout.addWidget(self.batch_hint)
        nav_layout.addWidget(self.batch_progress_bar)
        col.addWidget(self.nav_panel)
        self.card_scroll = QScrollArea(self)
        self.card_scroll.setWidgetResizable(True)
        self.card_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.card_scroll.setMinimumHeight(125)
        self.card_container = QWidget()
        self.card_container.setObjectName("routeCardContainer")
        self.card_grid = QGridLayout(self.card_container)
        self.card_grid.setContentsMargins(3, 3, 3, 3)
        self.card_grid.setSpacing(5)
        self.card_grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.card_scroll.setWidget(self.card_container)
        self.browser_split=QSplitter(Qt.Orientation.Horizontal)
        self.browser_split.setChildrenCollapsible(False)
        self.list_panel=QWidget()
        list_layout=QVBoxLayout(self.list_panel);list_layout.setContentsMargins(0,0,0,0);list_layout.setSpacing(0)
        list_layout.addWidget(self.card_scroll,1)
        self.browser_split.addWidget(self.list_panel)
        col.addWidget(self.browser_split,1)
        self.table = QTableWidget(0,7)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels(["경로","출처","지역","분류","작성자","등록·이용 정보","상태"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        for i,w in enumerate((112,100,105,92,100,83),1):
            self.table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(i,w)
        self.table.itemSelectionChanged.connect(self._select)
        list_layout.addWidget(self.table,1)
        self.table.hide()
        self.preview_panel=QWidget()
        preview_layout=QVBoxLayout(self.preview_panel);preview_layout.setContentsMargins(4,0,0,0);preview_layout.setSpacing(5)
        self.detail = QLabel("경로를 선택해 주세요.")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        desc_scroll=QScrollArea();desc_scroll.setWidgetResizable(True)
        desc_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        desc_scroll.setMinimumHeight(40);desc_scroll.setMaximumHeight(90)
        self.preview_description=desc_scroll
        self.detail.setStyleSheet("background:#182B34;color:#EAF2F4;padding:6px;")
        desc_scroll.viewport().setStyleSheet("background:#182B34;")
        desc_scroll.setWidget(self.detail)
        preview_layout.addWidget(desc_scroll)
        self.preview_title=QLabel();self.preview_title.setWordWrap(True);self.preview_title.setTextFormat(Qt.TextFormat.PlainText)
        self.preview_title.hide();preview_layout.addWidget(self.preview_title)
        controls=QHBoxLayout();controls.setSpacing(3)
        self.preview_group=QComboBox(self.preview_panel);self.preview_group.addItem("표시 대상 선택","")
        for key,(caption,_) in coverage.GROUPS.items():self.preview_group.addItem(caption,key)
        self.preview_radius=QComboBox(self.preview_panel)
        for n in (50,80,100):self.preview_radius.addItem(f"{n}m",n)
        # Keep the existing selection model (including programmatic selection)
        # while replacing the two visible dropdowns with direct buttons.
        self.preview_group.hide();self.preview_radius.hide()
        self.preview_group_buttons=QButtonGroup(self);self.preview_group_buttons.setExclusive(True)
        self.preview_radius_buttons=QButtonGroup(self);self.preview_radius_buttons.setExclusive(True)
        icon_root=resource_root()/"raw_apbm"/"maps"/"poi"/"icons"
        icons={"":"", "kibo":"kibo.png","egg":"egg.png","chest":"chest.png","boss":"boss.svg","collect":""}
        names={"":"경로만","collect":"채집","kibo":"키보","chest":"상자","egg":"알","boss":"보스"}
        from .native_map_dialog import _small_icon
        for i in range(self.preview_group.count()):
            key=self.preview_group.itemData(i)
            btn=QToolButton();btn.setText(names[key]);btn.setCheckable(True)
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
            btn.setIconSize(QSize(20,20));btn.setMinimumHeight(32)
            btn.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            icon=QIcon(str(icon_root/icons[key])) if icons[key] else QIcon()
            if key=="collect" and self._db is not None:
                for v in getattr(self._db,"_collect_items",{}).values():
                    im=_small_icon(v.get("icon_url",""))
                    if im is not None:icon=QIcon(QPixmap.fromImage(im));break
            if key=="":
                im=QImage(24,24,QImage.Format.Format_ARGB32_Premultiplied);im.fill(Qt.GlobalColor.transparent)
                painter=QPainter(im);painter.setRenderHint(QPainter.RenderHint.Antialiasing)
                painter.setPen(QPen(QColor("#7EF5D2"),2.5))
                path=QPainterPath(QPointF(4,19));path.lineTo(10,7);path.lineTo(16,14);path.lineTo(21,4);painter.drawPath(path);painter.end()
                icon=QIcon(QPixmap.fromImage(im))
            btn.setIcon(icon);btn.setAccessibleName(names[key]+" 표시")
            btn.setToolTip(self.preview_group.itemText(i))
            self.preview_group_buttons.addButton(btn,i);controls.addWidget(btn,1)
        self.preview_group_buttons.idClicked.connect(self.preview_group.setCurrentIndex)
        self.preview_group.currentIndexChanged.connect(self._sync_preview_controls)
        self.preview_group.currentIndexChanged.connect(self._update_coverage)
        preview_layout.addLayout(controls)
        radius_row=QHBoxLayout();radius_row.setSpacing(3);radius_row.addWidget(QLabel("범위"))
        for i in range(self.preview_radius.count()):
            btn=QToolButton();btn.setText(self.preview_radius.itemText(i));btn.setCheckable(True);btn.setMinimumHeight(28)
            self.preview_radius_buttons.addButton(btn,i);radius_row.addWidget(btn)
        self.preview_radius_buttons.idClicked.connect(self.preview_radius.setCurrentIndex)
        self.preview_radius.currentIndexChanged.connect(self._sync_preview_controls)
        self.preview_radius.currentIndexChanged.connect(self._update_coverage)
        radius_row.addStretch()
        self.preview_large=QPushButton("지도 크게");self.preview_large.setCheckable(True)
        self.preview_large.toggled.connect(self._preview_large_changed)
        self.sketch=RouteSketch()
        for caption,tip,action in (("−","지도 축소",lambda:self.sketch.zoom(1.25)),("+","지도 확대",lambda:self.sketch.zoom(.8)),("맞춤","전체 경로에 지도 맞추기",self.sketch.fit)):
            btn=QPushButton(caption);btn.setMinimumSize(28,28);btn.setToolTip(tip);btn.setAccessibleName(tip);btn.clicked.connect(action)
            radius_row.addWidget(btn)
        radius_row.addWidget(self.preview_large)
        preview_layout.addLayout(radius_row)
        self._sync_preview_controls()
        self.coverage_info=QLabel("지도에 표시된 후보 위치를 기준으로 계산합니다.")
        self.coverage_info.setWordWrap(True);preview_layout.addWidget(self.coverage_info)
        self.map_kinds_layout=QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self.map_kinds_layout.setSpacing(4);self.map_kinds_layout.addWidget(self.sketch,1)
        preview_layout.addLayout(self.map_kinds_layout,1)
        self.kind_panel=QWidget()
        kinds=QVBoxLayout(self.kind_panel);kinds.setContentsMargins(0,0,0,0);kinds.setSpacing(3)
        self.kind_header=QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.kind_summary=QLabel("종류별 후보");self.kind_header.addWidget(self.kind_summary)
        self.kind_search=QLineEdit();self.kind_search.setPlaceholderText("이름 검색");self.kind_search.setClearButtonEnabled(True)
        self.kind_header.addWidget(self.kind_search,1)
        self.kind_all=QPushButton("전체 표시");self.kind_header.addWidget(self.kind_all)
        kinds.addLayout(self.kind_header)
        self.kind_list=QListWidget();self.kind_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.kind_list.setFlow(QListWidget.Flow.LeftToRight);self.kind_list.setWrapping(True)
        self.kind_list.setResizeMode(QListWidget.ResizeMode.Adjust);self.kind_list.setMovement(QListWidget.Movement.Static)
        self.kind_list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.kind_list.setIconSize(QSize(28,28));self.kind_list.setGridSize(QSize(104,57))
        self.kind_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.kind_list.setMinimumHeight(60);self.kind_list.setMaximumHeight(100)
        self.kind_list.setWordWrap(True);self.kind_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.kind_list.setToolTip("여러 종류를 선택하거나 다시 눌러 해제. 선택 없음은 전체 표시.")
        kinds.addWidget(self.kind_list,1)
        self.kind_search.textChanged.connect(self._search_kinds)
        self.kind_list.itemSelectionChanged.connect(self._filter_kinds)
        self.kind_all.clicked.connect(self._clear_kind_filter)
        self.kind_panel.hide();self.map_kinds_layout.addWidget(self.kind_panel)
        self.browser_split.addWidget(self.preview_panel)
        self.browser_split.setStretchFactor(0,3);self.browser_split.setStretchFactor(1,2)
        self.preview_panel.hide()
        self.preview_toggle=QPushButton("상세 지도·설명 보기")
        self.preview_toggle.setCheckable(True);self.preview_toggle.setEnabled(False)
        self.preview_toggle.toggled.connect(self._toggle_preview)
        self.warning = QLabel("로컬 미리보기 전용 · 인터넷 연결과 현재 안내 변경 없음 · 원저작자 표시 유지")
        self.warning.setWordWrap(True)
        col.addWidget(self.warning)
        actions = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        actions.addWidget(self.preview_toggle)
        self.fetch_online_button=QPushButton("지도 받기")
        self.fetch_online_button.hide()
        self.fetch_online_button.clicked.connect(self._fetch_online_selected)
        actions.addWidget(self.fetch_online_button)
        self.favorite_button=QPushButton("즐겨찾기 추가");self.favorite_button.setToolTip("이 PC에 저장하는 즐겨찾기입니다. 외부 사이트의 하트·추천은 변경하지 않습니다.");self.favorite_button.setEnabled(False);self.favorite_button.clicked.connect(self.toggle_favorite);actions.addWidget(self.favorite_button)
        self.recent_remove_button=QPushButton("최근 기록 제거");self.recent_remove_button.setEnabled(False);self.recent_remove_button.clicked.connect(self.remove_recent);self.recent_remove_button.hide();actions.addWidget(self.recent_remove_button)
        self.export_button = QPushButton("경로 내보내기…")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_selected)
        actions.addWidget(self.export_button)
        actions.addStretch()
        self._secondary_actions=actions
        col.addLayout(actions)
        primary=QHBoxLayout()
        primary.addStretch()
        self.close_button = close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        primary.addWidget(close)
        self.import_button=QPushButton("안내 시작")
        self.import_button.setObjectName("catalogStart")
        self.import_button.setAccessibleName("선택 경로 안내 시작")
        self.import_button.setMinimumSize(155,42)
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self.import_selected)
        primary.addWidget(self.import_button)
        actions=primary
        col.addLayout(actions)
        self._render_view()
        remembered = _saved_index(_catalog_preference())
        self._last_index = remembered
        missing = False
        from .portable_catalog import default_catalog_candidates
        for candidate in dict.fromkeys((self._last_index,*default_catalog_candidates())):
            if not candidate:continue
            try:
                self.open_index(candidate,remember=False)
                break
            except (OSError, ValueError, TypeError, KeyError, RecursionError):
                if candidate==remembered:missing=True
                self._last_index = ""
        if missing:
            self.name.setText("기억한 목록을 열 수 없어요 · 목록 파일 열기로 다시 선택"+(" (기본 목록 표시 중)" if self._index is not None else ""))
            self.name.setToolTip(remembered)
        if self._index is None:self._merge_remote_rows()
        self._refresh_filter_choices()
        self._filter()
        if mine_only:
            self.mine_button.setChecked(True)
    def open_ai_route(self):
        if self._on_open_builder is not None:
            return self._on_open_builder(current_root=self._root,current_index=self._index)
        from .easy_route_dialog import EasyRouteDialog
        started=[]
        def imported(snapshot):
            started.append(snapshot)
            if self._on_imported is not None:self._on_imported(snapshot)
        dialog=EasyRouteDialog(self,self._db,self._root,self._index,gps=self._gps,on_imported=imported)
        dialog.exec()
        if dialog.saved_index is not None:
            try:self.open_index(dialog.saved_index)
            except (OSError,ValueError,TypeError,KeyError) as err:
                QMessageBox.warning(self,"새 경로 목록 열기 실패",str(err))
        if started:self.accept();return
    def _with_metadata(self,rows):
        for r in rows:r["meta"]=catalog_meta.metadata(r["entry"],self._guide_meta,self._online_meta)
        return rows

    def _merge_remote_rows(self):
        # Metadata-only new rows. No coordinate/identity fabrication and no
        # network until an explicit refresh or "지도 받기".
        self._rows=[r for r in self._rows if not r.get("remote")]
        self._remote_by_key={}
        # Health is checked on opening the catalog, not on each filter/list refresh.
        known=set()
        for row in self._rows:
            entry=row["entry"]
            if row["key"] in self._broken_cached_keys:
                if entry["source"]=="staratlas-workshop":
                    suffix=("받은 버전과 다름 · 원본 필요" if row["key"] in self._unmatched_versions else
                            "공개 목록에서 확인 안 됨 · 다시 받기 시도" if self._online_list_known and
                            entry["route_id"] not in self._online_meta else "다시 받기 가능")
                else:suffix="원본 파일 필요"
                row["status"]="저장 파일 손상 · "+suffix
            if entry["source"]=="staratlas-workshop":
                known.add((entry["route_id"],entry["name"],entry["provenance"].get("description",""),
                           entry["vertices"],entry["region"],catalog_meta.date_value(entry["provenance"].get("updated_at"))))
        self._mark_workshop_versions()
        for rid,raw in self._online_meta.items():
            if (rid,raw["title"],raw["summary"],raw["stop_count"],raw["area_id"],
                    catalog_meta.date_value(raw.get("updated_at"))) in known:continue
            key="online:"+rid
            entry={"source":"staratlas-workshop","route_id":rid,"name":raw["title"],"region":raw["area_id"],
                   "vertices":raw["stop_count"],"strokes":1,"provenance":{"description":raw["summary"],"author":raw["author"],"tags":raw["tags"]}}
            title=display_title(entry,self._aliases,self._preset_alias)
            tags=_tags(entry);region=REGIONS[entry["region"]]
            source=SOURCES[entry["source"]]
            row={"key":key,"title":title,"original":entry["name"],"source":source,"region":region,
                 "category":", ".join(tags) or "분류 없음","categories":tags or ["분류 없음"],"author":raw["author"],
                 "status":"지도 받기","count":f'{raw["stop_count"]}곳',"entry":entry,"remote":True,
                 "search":" ".join((title,entry["name"],source,region,raw["author"],*tags,raw["summary"],display_description(entry,self._aliases))).casefold(),
                 "meta":catalog_meta.metadata(entry,self._guide_meta,self._online_meta)}
            self._remote_by_key[key]=row;self._rows.append(row)

    def _mark_workshop_versions(self):
        # Workshop versions are content hashes, not sortable revision numbers.
        # Prefer a uniquely dated revision; otherwise label the most recently
        # downloaded copy as such. Ambiguous groups remain visible.
        groups={}
        for row in self._rows:
            row.pop("history",None)
            row.pop("version_label",None)
            entry=row["entry"]
            if entry["source"]=="staratlas-workshop":
                groups.setdefault(entry["route_id"],[]).append(row)
        for group in groups.values():
            if len(group)<2:continue
            prov=[r["entry"]["provenance"] for r in group]
            stamps=[catalog_meta.date_value(p.get("updated_at")) for p in prov]
            basis="수정일"
            if not all(stamps):
                stamps=[catalog_meta.date_value(p.get("retrieved_at")) for p in prov]
                basis="저장일"
            newest=max(stamps) if all(stamps) else ""
            unique=bool(newest and stamps.count(newest)==1)
            for row,stamp in zip(group,stamps):
                entry=row["entry"]
                label=("최근 "+basis if unique and stamp==newest else
                       "이전 저장본" if unique else "버전 순서 미확인")
                row["version_label"]=label+" · "+entry["version"][:8]
                row["history"]=unique and stamp!=newest

    def _refresh_filter_choices(self,*,preserve=True):
        sources={r["source"] for r in self._rows}|{SOURCES[k] for k in ("promilia-guide","vibe-curated-local","staratlas-workshop","apbettermap-builtin")}
        for widget,caption,values in ((self.source,"모든 플랫폼",sources),
                (self.region,"모든 지역",{r["region"] for r in self._rows}),
                (self.category,"모든 분류",{t for r in self._rows for t in r["categories"]})):
            previous=widget.currentData();widget.blockSignals(True)
            try:
                widget.clear();widget.addItem(caption,"")
                if preserve and previous:values=values|{previous}
                for v in sorted(values):widget.addItem(v,v)
                widget.setCurrentIndex(max(0,widget.findData(previous)) if preserve else 0)
            finally:widget.blockSignals(False)

    def _online_changed(self):
        if self._workshop_sync is None:return
        self.online_button.setEnabled(not self._workshop_sync.busy)
        if self._workshop_sync.message:self.online_status.setText(self._workshop_sync.message)
        if self._download_entry():self.fetch_online_button.setEnabled(not self._workshop_sync.busy)
        self._update_batch_button()

    def _online_allowed(self):
        from . import workshop_cache as cache
        if cache.permitted():return True
        pref=cache.ws.local_access()
        if pref is None or os.environ.get("AP_DISABLE_WORKSHOP")=="1":
            self.online_status.setText("인터넷 연결이 꺼져 있어요. 저장된 경로는 계속 볼 수 있습니다.")
            return False
        from .workshop_cache_dialog import confirm_public_access
        if not confirm_public_access(self):return False
        try:pref.select(cache.ws.PUBLIC)
        except (OSError,ValueError):
            self.online_status.setText("설정을 저장하지 못했어요.");return False
        return True

    def refresh_public_list(self):
        if self._workshop_sync is not None and self._online_allowed():
            self._workshop_sync.refresh()

    def _online_completed(self,kind,value,error):
        if kind=="batch":
            self._complete_batch(value,error)
            return
        if error:
            self._online_pending=None
            if kind=="list":self._provider_error="중국 창작마당 갱신 실패 · 기존 저장본 유지"
            self.online_status.setText(self._provider_error if kind=="list" else "선택 지도 받기 실패 · 다시 시도할 수 있어요.")
            self._update_batch_button()
            if kind=="list" and self.source.currentData()==SOURCES["staratlas-workshop"] and not self._filtered_rows:self._filter()
            return
        if kind=="list":
            self._online_list_known=True
            self._online_meta=catalog_meta.online_metadata(value)
            self._with_metadata([r for r in self._rows if not r.get("remote")])
            self._merge_remote_rows()
            self._provider_error=""
            self._refresh_filter_choices()
            self.online_status.setText("중국 창작마당 갱신 완료 · 가이드·바이브는 저장본")
            self._filter()
        elif kind=="detail":
            pending=self._online_pending;self._online_pending=None
            if (pending is None or not isinstance(value,dict) or value.get("route_id")!=pending
                    or value.get("source")!="staratlas-workshop"):return
            target=self._download_entry()
            if target is None or target["route_id"]!=pending:return
            from .shared_route_snapshot import preview_changes,save_snapshot,recover_snapshot,needs_recovery
            try:
                changes=preview_changes(self._index,[value])
                if changes["conflict"]:
                    self.online_status.setText("기존 경로와 충돌해 저장하지 않았어요.");return
                key=route_catalog.validate(value)["key"]
                repair=key in self._broken_cached_keys and bool(changes["same"])
                recover=needs_recovery(self._index,[value],self._broken_cached_keys,changes)
                if changes["add"] or changes["revised"] or recover:
                    folder=state_dir()/"catalog_imports";folder.mkdir(parents=True,exist_ok=True)
                    path=(recover_snapshot(folder,self._root,self._index,[value]) if recover else
                          save_snapshot(folder,self._root,self._index,[value],expected=changes))
                    self.open_index(path,preserve_filters=True)
                visible=self._reveal_visible_key(key)
                if visible and self._selected is not None:
                    self.preview_toggle.setChecked(True)
                self.online_status.setText("지도 복구 완료" if repair else "지도 저장 완료" if
                                           changes["add"] or changes["revised"] else "이미 저장된 지도예요.")
                if self._broken_cached_keys:
                    self.online_status.setText(self.online_status.text()+f" · 미복구 {len(self._broken_cached_keys)}개")
                if not visible:
                    self.online_status.setText(self.online_status.text()+" · 현재 필터 밖의 경로")
            except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
                self.online_status.setText("경로 저장 실패: "+str(err))

    def _batch_ids(self):
        return tuple(dict.fromkeys(r["entry"]["route_id"] for r in self._filtered_rows
                     if r.get("remote") or (r["key"] in self._broken_cached_keys and
                     r["entry"]["source"]=="staratlas-workshop" and
                     r["key"] not in self._unmatched_versions)))
    def _update_batch_button(self):
        if self._workshop_sync is None:return
        active=self._batch_context is not None
        remaining=len(self._batch_ids())
        cached=any(r["entry"]["source"]=="staratlas-workshop" and not r.get("remote")
                   and r["key"] not in self._broken_cached_keys
                   for r in self._filtered_rows)
        self.batch_button.setText("지도 받기 중단" if active else
                                  f"지도 한꺼번에 받기 ({remaining}개)" if remaining else
                                  "지도 준비 완료" if cached else "받을 지도 없음")
        self.batch_button.setAccessibleName(self.batch_button.text())
        self.batch_button.setEnabled(not self._importing and ((active and not self._batch_cancel_requested) or
                                    (not active and remaining>0 and not self._workshop_sync.busy)))
        self.batch_hint.setVisible(bool(remaining and not active))
        self.batch_progress_bar.setVisible(active)
        if active and self.batch_progress_bar.maximum()==0:
            self.batch_progress_bar.setRange(0,max(1,remaining))
        can_replace=not active and not self._workshop_sync.busy and not self._importing
        self.merge_catalog_button.setEnabled(can_replace)
        self.open_button.setEnabled(can_replace)
        self.shared_import_button.setEnabled(can_replace)
        if hasattr(self,"ai_route_button"):self.ai_route_button.setEnabled(can_replace)
    def _fetch_online_batch(self):
        if self._importing:return
        if self._batch_context is not None:
            if self._batch_cancel_requested:return
            self._batch_cancel_requested=True
            self._workshop_sync.cancel_batch()
            self.batch_button.setEnabled(False)
            self.online_status.setText("받은 지도는 저장하고 중단합니다…")
            return
        ids=self._batch_ids()
        if not ids or not self._online_allowed():return
        self._batch_cancel_requested=False
        self.batch_progress_bar.setRange(0,len(ids));self.batch_progress_bar.setValue(0)
        self._batch_context=(self._root,self._index)
        if not self._workshop_sync.details(ids):self._batch_context=None
        self._update_batch_button()
    def _batch_progress(self,done,total):
        if self._batch_context is not None:
            self.batch_progress_bar.setRange(0,max(1,total));self.batch_progress_bar.setValue(done)
            self.online_status.setText(f"{'중단 요청 · 받은 지도 저장' if self._batch_cancel_requested else '지도 받는 중'} · {done}/{total}")
    def _complete_batch(self,value,error):
        context=self._batch_context
        if context is None:return
        self._batch_context=None
        self._batch_cancel_requested=False
        self.controls_scroll.setVisible(not self.preview_large.isChecked())
        self.nav_panel.setVisible(not self.preview_large.isChecked())
        self._update_batch_button()
        if error or not isinstance(value,dict):
            self.online_status.setText(error or "지도를 받지 못했어요. 기존 목록 유지");return
        if context!=(self._root,self._index):
            self.online_status.setText("목록이 변경되어 받기를 중단했어요. 기존 목록은 유지됩니다.");return
        from .shared_route_snapshot import preview_changes,save_snapshot,recover_snapshot,needs_recovery
        try:
            routes=value["routes"]
            changes=preview_changes(self._index,routes)
            added=len(changes["add"])+len(changes["revised"])
            repairs=len(set(self._broken_cached_keys)&{e["key"] for e in changes["same"]})
            recover=needs_recovery(self._index,routes,self._broken_cached_keys,changes)
            if added or recover:
                folder=state_dir()/"catalog_imports";folder.mkdir(parents=True,exist_ok=True)
                path=(recover_snapshot(folder,self._root,self._index,routes) if recover or self._broken_cached_keys else
                      save_snapshot(folder,self._root,self._index,routes,expected=changes))
                self.open_index(path,preserve_filters=True)
            skipped=value["total"]-value["done"]
            msg=f"지도 {added}개 저장 완료" if added or not repairs else f"지도 복구 {repairs}개 완료"
            if repairs and added:msg+=f" · 복구 {repairs}개"
            if self._broken_cached_keys:msg+=f" · 미복구 {len(self._broken_cached_keys)}개"
            if changes["same"]:msg+=f" · 이미 있음 {len(changes['same'])}"
            if changes["conflict"]:msg+=f" · 충돌 {len(changes['conflict'])}"
            if value["failed"]:msg+=f" · 실패 {value['failed']}"
            if skipped:msg+=f" · 중단 {skipped}"
            self.online_status.setText(msg)
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError):
            self.online_status.setText("지도 저장 실패 · 기존 목록 유지")
    def _select_remote(self,key):
        row=self._remote_by_key[key];self._selected_remote=row
        self.preview_toggle.setEnabled(True)
        self.detail.setText(row["title"]+" · "+row["author"]+"\n"+row["source"]+"\n"+display_description(row["entry"],self._aliases)+"\n"+catalog_meta.detail(row["meta"]))
        self.sketch.clear("아직 지도 파일을 받지 않은 경로예요.")
        self.warning.setText("지도 받기 또는 목록의 지도 한꺼번에 받기로 저장할 수 있어요.")
        self.fetch_online_button.show()
        self.fetch_online_button.setText("지도 받기")
        self.fetch_online_button.setEnabled(self._workshop_sync is not None and not self._workshop_sync.busy)
        self._update_coverage()

    def _download_entry(self):
        if self._selected_remote is not None:return self._selected_remote["entry"]
        return (self._index or {}).get("entries",{}).get(self._selected_key)

    def _fetch_online_selected(self):
        entry=self._download_entry()
        if not entry or entry["source"]!="staratlas-workshop" or self._workshop_sync is None or not self._online_allowed():return
        rid=entry["route_id"]
        if self._workshop_sync.detail(rid):self._online_pending=rid

    def _sync_preview_controls(self,*_):
        for group,combo in ((self.preview_group_buttons,self.preview_group),(self.preview_radius_buttons,self.preview_radius)):
            btn=group.button(combo.currentIndex())
            if btn is not None:btn.setChecked(True)

    def _preview_large_changed(self,on):
        self.list_panel.setVisible(not on)
        self.controls_scroll.setVisible(not on or self._batch_context is not None)
        self.nav_panel.setVisible(not on or self._batch_context is not None)
        self.preview_description.setVisible(not on)
        self.preview_title.setText(self.detail.text().split("\n",1)[0])
        self.preview_title.setVisible(on)
        self.preview_large.setText("목록 함께" if on else "지도 크게")
        self.map_kinds_layout.setDirection(QBoxLayout.Direction.LeftToRight if on else QBoxLayout.Direction.TopToBottom)
        self.kind_header.setDirection(QBoxLayout.Direction.TopToBottom if on else QBoxLayout.Direction.LeftToRight)
        self.kind_header.setStretch(1,0 if on else 1)
        self.kind_panel.setMaximumWidth(300 if on else 16777215)
        self.kind_panel.setMinimumWidth(200 if on else 0)
        self.kind_list.setViewMode(QListWidget.ViewMode.ListMode if on else QListWidget.ViewMode.IconMode)
        self.kind_list.setFlow(QListWidget.Flow.TopToBottom if on else QListWidget.Flow.LeftToRight)
        self.kind_list.setWrapping(not on)
        self.kind_list.setMaximumHeight(16777215 if on else 100)
        self.kind_list.setGridSize(QSize() if on else QSize(110,68))
        self._update_kind_layout()
        if not on:self.browser_split.setSizes([max(280,self.width()*2//5),max(280,self.width()*3//5)])
        self._reflow_cards()

    def _update_kind_layout(self):
        large=self.preview_large.isChecked()
        if not large:
            fm=self.kind_list.fontMetrics()
            width=max(110,min(180,max((fm.horizontalAdvance(self.kind_list.item(i).text().splitlines()[0])+12 for i in range(self.kind_list.count())),default=110)))
            height=self.kind_list.iconSize().height()+2*fm.height()+10
            self.kind_list.setGridSize(QSize(width,height))
            self.kind_list.setMinimumHeight(height+3)
            self.kind_list.setMaximumHeight(max(100,height+3))
        else:
            self.kind_list.setMinimumHeight(60)

    def _toggle_preview(self,on):
        self.preview_toggle.setText("상세 지도 접기" if on else "상세 지도·설명 보기")
        self.preview_panel.setVisible(on)
        if not on:self.preview_large.setChecked(False)
        if on and not self.preview_large.isChecked():self.browser_split.setSizes([max(280,self.width()*2//5),max(280,self.width()*3//5)])
        self._reflow_cards()
        self._update_coverage()

    def _search_kinds(self,*_):
        q=self.kind_search.text().strip().casefold()
        for i in range(self.kind_list.count()):
            item=self.kind_list.item(i)
            item.setHidden(bool(q and q not in (item.text()+" "+str(item.data(Qt.ItemDataRole.UserRole))).casefold()))
        self.kind_all.setEnabled(bool(q) or bool(self.kind_list.selectedItems()))

    def _clear_kind_filter(self):
        self.kind_list.clearSelection();self.kind_search.clear();self._filter_kinds()

    def _filter_kinds(self):
        keys={item.data(Qt.ItemDataRole.UserRole) for item in self.kind_list.selectedItems()}
        n=self.sketch.set_kind_filter(keys)
        total=len(self.sketch._all_points)
        self.kind_summary.setText(f"{self.kind_list.count()}종 · {len(keys)}종 선택" if keys else f"{self.kind_list.count()}종 · 전체")
        self.coverage_info.setText(f"{self.preview_group.currentText()} 후보 {n}/{total}곳 · {self.preview_radius.currentData()}m · 실제 출현·획득 보장 아님")
        self.kind_all.setEnabled(bool(keys) or bool(self.kind_search.text()))

    def _populate_kinds(self,key):
        rows=self.sketch.kind_inventory() if key in ("kibo","collect") else []
        signature=(key,tuple(rows))
        if getattr(self,"_kind_signature",None)==signature:
            self.kind_list.blockSignals(True)
            for i in range(self.kind_list.count()):
                item=self.kind_list.item(i);item.setSelected(item.data(Qt.ItemDataRole.UserRole) in self.sketch._kind_filter)
            self.kind_list.blockSignals(False)
            self.kind_panel.setVisible(bool(rows))
            if rows:self._filter_kinds()
            return
        self._kind_signature=signature
        self.kind_list.blockSignals(True)
        self.kind_list.clear()
        from .native_map_dialog import _small_icon
        for raw,label,count,url in rows:
            item=QListWidgetItem(f"{label}\n{count}곳")
            item.setData(Qt.ItemDataRole.UserRole,raw)
            item.setToolTip(f"{label} · 후보 {count}곳 (출현 수 아님)")
            im=_small_icon(url)
            if im is not None:item.setIcon(QIcon(QPixmap.fromImage(im)))
            self.kind_list.addItem(item);item.setSelected(raw in self.sketch._kind_filter)
        self.kind_list.blockSignals(False)
        self.kind_panel.setVisible(bool(rows))
        self._update_kind_layout()
        self._search_kinds()
        if rows:self._filter_kinds()

    def _update_coverage(self,*_):
        if not self.preview_toggle.isChecked():return
        key=self.preview_group.currentData()
        if not key:
            self.sketch.set_coverage(self._db,"",50)
            self.kind_panel.hide()
            self.coverage_info.setText("아이콘을 눌러 경로 주변 후보를 확인하세요.");return
        try:
            count,ok=self.sketch.set_coverage(self._db,key,self.preview_radius.currentData())
            self.coverage_info.setText(f'{self.preview_group.currentText()} 후보 {count}곳 · {self.preview_radius.currentData()}m · 숫자는 겹친 위치 수 · 실제 출현·획득 보장 아님' if ok else "이 경로의 좌표나 지도 정보로는 범위를 계산할 수 없어요.")
            self._populate_kinds(key if ok else "")
        except (ValueError,TypeError,AttributeError) as err:
            self.kind_panel.hide();self.sketch.update();self.coverage_info.setText(str(err))

    def open_online_workshop(self):
        if self._workshop_sync is None:return False
        from .workshop_cache_dialog import WorkshopCacheDialog
        from .shared_route_snapshot import preview_changes,save_snapshot
        dialog=WorkshopCacheDialog(self,self._workshop_sync)
        if dialog.exec()!=QDialog.DialogCode.Accepted or dialog.route is None:
            dialog.deleteLater();return False
        route=dialog.route;dialog.deleteLater()
        try:
            changes=preview_changes(self._index,[route])
            if not (changes["add"] or changes["revised"]):
                if changes["same"]:
                    self.reset_filters()
                    self._select_key(changes["same"][0]["key"])
                    return True
                QMessageBox.information(self,"가져오기","기존 경로와 충돌하여 변경하지 않았습니다.")
                return False
            folder=state_dir()/"catalog_imports"
            folder.mkdir(parents=True,exist_ok=True)
            path=save_snapshot(folder,self._root,self._index,[route],expected=changes)
            self.open_index(path)
            self.reset_filters()
            self._select_key(route_catalog.validate(route)["key"])
            return True
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
            QMessageBox.warning(self,"경로 가져오기 실패",str(err))
            return False

    def done(self,result):
        if self._importing:return
        if self._batch_context is not None:
            if not self._batch_cancel_requested:self._fetch_online_batch()
            self.online_status.setText("받은 지도 저장 후 닫을 수 있어요.")
            return
        super().done(result)

    def open_shared_import(self):
        if self._batch_context is not None or self._importing:return
        from .shared_route_import_dialog import import_shared_catalog
        index_path=import_shared_catalog(self,self._root,self._index)
        if index_path is not None:
            try: self.open_index(index_path)
            except (OSError,ValueError,TypeError,KeyError) as err:
                QMessageBox.warning(self,"새 경로 목록 열기 실패",str(err))
    def choose_index(self):
        path,_ = QFileDialog.getOpenFileName(self,"오프라인 경로 목록 열기",self._last_index,"목록 파일 (index.json);;JSON 파일 (*.json)")
        if path:
            try: self.open_index(path)
            except (OSError,ValueError,TypeError,KeyError) as err:
                QMessageBox.warning(self,"목록 열기 실패",str(err))
    def choose_merge_index(self):
        if self._workshop_sync is not None and self._workshop_sync.busy:return
        path,_=QFileDialog.getOpenFileName(self,"기존 경로 목록 추가",self._last_index,"경로 목록 (index.json)")
        if not path:return
        try:
            selected=Path(path)
            if selected.name!="index.json":raise ValueError("index.json 파일을 선택하세요.")
            root=selected.parent.resolve()
            index=route_catalog.read_index(root)
            from .shared_route_snapshot import preview_changes,save_snapshot,MAX_COMBINED_BYTES
            if self._index is None:
                self.open_index(selected);self.online_status.setText("기존 경로 목록 연결 완료");return
            routes=[];total=0
            for key in index["entries"]:
                route,_=route_catalog.load_selected(root,index,key)
                total+=len(route_catalog._encode(route))
                if total>MAX_COMBINED_BYTES:raise ValueError("경로 목록 크기 제한")
                routes.append(route)
            changes=preview_changes(self._index,routes)
            added=len(changes["add"])+len(changes["revised"])
            repairs=len(set(self._broken_cached_keys)&{e["key"] for e in changes["same"]})
            from .shared_route_snapshot import needs_recovery
            recover=needs_recovery(self._index,routes,self._broken_cached_keys,changes)
            if added or recover:
                folder=state_dir()/"catalog_imports";folder.mkdir(parents=True,exist_ok=True)
                from .shared_route_snapshot import recover_snapshot
                dest=(recover_snapshot(folder,self._root,self._index,routes) if recover or self._broken_cached_keys else
                      save_snapshot(folder,self._root,self._index,routes,expected=changes))
                self.open_index(dest,preserve_filters=True)
            self.online_status.setText(f"기존 경로 {added}개 추가 · 복구 {repairs}개 · 충돌 {len(changes['conflict'])}")
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
            QMessageBox.warning(self,"경로 목록 추가 실패",str(err))

    def open_index(self,path,*,remember=True,preserve_filters=False):
        path=Path(path)
        if path.name != "index.json":
            raise ValueError("경로 카탈로그의 index.json 파일을 선택하세요.")
        root=path.parent.resolve()
        index=route_catalog.read_index(root)
        rows=_entry_rows(index,self._aliases,self._preset_alias)
        rows=self._with_metadata(rows)
        from .shared_route_snapshot import scan_snapshot,known_unmatched
        broken=scan_snapshot(root,index)
        from . import route_catalog_bookmarks as bookmarks
        self._bookmarks=bookmarks.load()
        # Commit only after metadata and bounded payload verification succeed.
        self._root,self._index,self._rows=root,index,rows
        self._broken_cached_keys=broken
        self._unmatched_versions=known_unmatched(index,broken)
        self._merge_remote_rows()
        rows=self._rows
        self._atlas_cache.clear()
        self._last_index=str(path.resolve())
        if remember:
            saved=_save_index(_catalog_preference(),self._last_index)
        else:
            saved=_saved_index(_catalog_preference())==self._last_index
        self.name.setText(f"저장된 경로 {len(index['entries'])}개 · "+("다음에 자동으로 열림" if saved else "목록 위치 저장 실패 · 다음에 다시 열기 필요" if remember else "기본 목록"))
        self.name.setToolTip(str(path))
        self._refresh_filter_choices(preserve=preserve_filters)
        mine_only = self.mine_button.isChecked()
        if preserve_filters:
            self._filter()
        else:
            self.reset_filters()
            if mine_only:self.mine_button.setChecked(True)
    def _clear_selection(self):
        self._selected=None
        self._selected_key=None
        self.export_button.setEnabled(False)
        self.import_button.setEnabled(False)
        self.favorite_button.setEnabled(False);self.favorite_button.setText("즐겨찾기 추가")
        self.recent_remove_button.setEnabled(False)
        self.warning.setText("프로필이 변경되었습니다. 경로 창을 닫고 다시 열어 주세요." if self._profile_stale else "로컬 미리보기 · 인터넷 연결 없음 · 원저작자 표시 유지")
        self.detail.setText("경로를 선택해 주세요.")
        self.sketch.clear()
        self.kind_panel.hide()
        self.detail.setToolTip("")
        self.preview_toggle.setChecked(False)
        self.preview_toggle.setEnabled(False)
        self.fetch_online_button.hide()
        self.fetch_online_button.setText("지도 받기")
        self._selected_remote=None
    def _bookmark_view_changed(self,*_):
        from . import route_catalog_bookmarks as bookmarks
        self._bookmarks=bookmarks.load();self._filter()
    def _toggle_mine(self,on):
        if on:self.source.blockSignals(True);self.source.setCurrentIndex(0);self.source.blockSignals(False)
        self._filter()
    def _source_changed(self,*_):
        if self.source.currentIndex()>0 and self.mine_button.isChecked():
            self.mine_button.blockSignals(True);self.mine_button.setChecked(False);self.mine_button.blockSignals(False)
        self._filter()
    def _set_task_filter(self,name):
        self._task_filter=name
        self._filter()
    def reset_filters(self):
        self._task_filter=""
        self.task_buttons["전체"].setChecked(True)
        for w in (self.search,self.source,self.region,self.category,self.mine_button,self.bookmark_view,self.sort_order):w.blockSignals(True)
        self.search.clear()
        for w in (self.source,self.region,self.category):w.setCurrentIndex(0)
        self.mine_button.setChecked(False);self.bookmark_view.setCurrentIndex(0);self.sort_order.setCurrentIndex(0)
        for w in (self.search,self.source,self.region,self.category,self.mine_button,self.bookmark_view,self.sort_order):w.blockSignals(False)
        self.history_toggle.blockSignals(True);self.history_toggle.setChecked(False);self.history_toggle.blockSignals(False)
        self._filter()
    def _sync_platforms(self):
        # The source combo is the single platform selector. Region buttons
        # share the existing combo's value and filtering signals.
        if not hasattr(self,"region_layout"):return
        signature=tuple((self.region.itemText(i),self.region.itemData(i)) for i in range(self.region.count()))
        required=sum(self.fontMetrics().horizontalAdvance(title)+30 for title,_ in signature)
        compact=1<len(signature)<=4 and required<=max(1,self.width()-80)
        signature=(compact,signature)
        self.region_panel.setVisible(compact)
        self.region.setVisible(not compact)
        if signature!=self._region_signature:
            self._region_signature=signature
            while self.region_layout.count():
                old=self.region_layout.takeAt(0).widget()
                if old is not None:old.hide();old.deleteLater()
            self._region_buttons={}
            if compact:
                for i,(title,value) in enumerate(signature[1]):
                    b=QPushButton(title)
                    b.setCheckable(True);b.setMinimumHeight(34)
                    b.setAccessibleName("지역 "+title)
                    b.setToolTip("모든 지역 보기" if not value else title+" 경로 보기")
                    b.clicked.connect(lambda _=False,n=i:self.region.setCurrentIndex(n))
                    self.region_layout.addWidget(b,1)
                    self._region_buttons[i]=b
        for i,b in self._region_buttons.items():
            b.setChecked(i==self.region.currentIndex())

    def _filter(self,*unused):
        self._sync_platforms()
        self._clear_selection()
        q=self.search.text().strip().casefold()
        sf,rf,cf = self.source.currentData(),self.region.currentData(),self.category.currentData()
        rows=[r for r in self._rows if (not q or all(t in r["search"] for t in q.split()))
              and (not sf or sf==r["source"]) and (not rf or rf==r["region"])
              and (not cf or cf in r["categories"])
              and (not self._task_filter or self._task_filter in _task_genres(r))
              and (not self.mine_button.isChecked() or r["entry"]["source"] in ("local-route-draft","ai-user-draft"))]
        from . import route_catalog_bookmarks as bookmarks
        view=self.bookmark_view.currentData()
        self.recent_remove_button.setVisible(view=="recent")
        rows=bookmarks.filter_rows(rows,self._bookmarks,view)
        if view=="all" and not self.history_toggle.isChecked():
            # Keep damaged copies visible so they can be repaired or inspected.
            rows=[r for r in rows if not r.get("history") or r["key"] in self._broken_cached_keys]
        if view=="all":rows=catalog_meta.order_rows(rows,self.sort_order.currentData())
        self._filtered_rows=rows
        self._update_batch_button()
        self._page=0
        empty={"favorites":"이 목록에 즐겨찾기한 경로 없음 · 다른 목록의 기록은 보존","recent":"이 목록에 최근 시작한 경로 없음 · 다른 목록의 기록은 보존"}.get(view,"검색 결과 없음 · 필터 초기화를 눌러 전체 경로 보기")
        if self._task_filter and not rows and view=="all":
            empty="이 종류로 분류된 루트 없음 · 전체에서 다른 루트 검색 가능"
        if self.mine_button.isChecked() and view=="all" and not rows:
            empty="이 목록에 해당하는 내가 저장한 경로 없음 · 다른 목록을 열거나 필터를 초기화하세요."
        if not rows and view=="all" and not self.mine_button.isChecked():
            if sf and not any(r["source"]==sf for r in self._rows):
                if sf==SOURCES["staratlas-workshop"]:
                    empty=self._provider_error or ("저장된 공개 목록에 경로 없음 · 새로고침 가능" if self._online_list_known else "저장된 중국 창작마당 경로 없음 · 새로고침으로 확인")
                else:empty="이 출처의 저장된 경로 없음 · 로컬 루트 파일 또는 기존 목록 추가 (온라인 조회 아님)"
            elif not self._rows:empty="저장된 경로 없음 · 경로 파일 가져오기 또는 기존 목록 추가"
        self._count_base = empty if not rows else f'{len(rows):,} / {len(self._rows):,}개 경로'
        self._render_view()
    def _clear_cards(self):
        self._card_timer.stop()
        for _, frame, _, _ in self._cards:
            self.card_grid.removeWidget(frame)
            frame.hide()
            frame.deleteLater()
        self._cards.clear()
        self._card_columns = None
        self.card_container.setMinimumHeight(0)
    def _change_view(self, detailed):
        self.table_toggle.setText("카드 보기" if detailed else "자세히 보기")
        self._clear_selection()
        self._render_view()
    def _move_page(self, delta):
        pages = (len(self._filtered_rows) + CARD_PAGE_SIZE - 1)//CARD_PAGE_SIZE
        page = min(max(0, self._page + delta), max(0, pages - 1))
        if page != self._page:
            self._page = page
            self._clear_selection()
            self._render_view()
    def _render_view(self):
        self._clear_cards()
        detailed = self.table_toggle.isChecked()
        # File import must remain discoverable even when a default list exists.
        # Existing-list replacement stays in detailed view or recovery.
        self.open_button.setVisible(detailed or self._index is None or self.name.text().startswith("기억한 목록") or "목록 위치 저장 실패" in self.name.text())
        self.shared_import_button.show()
        self.name.show()
        if hasattr(self,"ai_route_button"):self.ai_route_button.setVisible(detailed or self._index is None)
        self.source.show();self._sync_platforms()
        self.category.show()
        self.export_button.setVisible(detailed)
        self.preview_toggle.setVisible(detailed)
        self.count.setText(self._count_base + (f' · 처음 {MAX_VISIBLE_ROWS:,}개 표시, 검색 범위를 좁혀 주세요'
                                               if detailed and len(self._filtered_rows)>MAX_VISIBLE_ROWS else ""))
        self.table.setVisible(detailed)
        self.card_scroll.setVisible(not detailed)
        self._reflow_controls()
        for widget in (self.page_label, self.prev_page, self.next_page):
            widget.setVisible(not detailed)
        if detailed:
            self._render_table(self._filtered_rows[:MAX_VISIBLE_ROWS])
            return
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        self.table.blockSignals(False)
        pages=(len(self._filtered_rows)+CARD_PAGE_SIZE-1)//CARD_PAGE_SIZE
        self._page=min(self._page,max(0,pages-1))
        self.page_label.setText(f"{self._page+1 if pages else 0} / {pages}")
        self.prev_page.setEnabled(self._page>0)
        self.next_page.setEnabled(self._page+1<pages)
        shown=self._filtered_rows[self._page*CARD_PAGE_SIZE:(self._page+1)*CARD_PAGE_SIZE]
        for row in shown:
            frame = QWidget(self.card_container)
            frame.setObjectName("routeCard")
            frame.setMinimumWidth(0)
            frame.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            card = QVBoxLayout(frame)
            card.setContentsMargins(4,4,4,4)
            card.setSpacing(2)
            button = QToolButton(frame)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
            button.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
            button.setMinimumWidth(0)
            button.setText("")
            button.setToolTip(row["title"]+"\n"+row["original"]+"\n"+row["author"])
            button.setAccessibleName(row["title"]+" · 상세 지도 열기 또는 접기")
            button.setCheckable(True)
            button.clicked.connect(lambda _checked=False, key=row["key"]:self._click_card(key))
            card.addWidget(button)
            short_source={"프로밀리아 가이드":"프로밀리아 가이드","아주르 바이브":"아주르 바이브","중국 StarAtlas 창작마당":"중국 창작마당","APbetterMap":"APbetterMap 기본 제공"}
            # Color supports, but never replaces, explicit labels.
            for name,value,color in (
                ("region",row["region"],"#ACD8FF"),
                ("category",row["category"],"#A4E3BD"),
                ("source",short_source.get(row["source"],row["source"]),"#E8C982"),
                ("author",row["author"],"#C9B9F2")):
                text=QLabel(value);text.setObjectName("card_"+name)
                text.setTextFormat(Qt.TextFormat.PlainText)
                text.setAlignment(Qt.AlignmentFlag.AlignCenter)
                text.setStyleSheet(f"color:{color};")
                text.setSizePolicy(QSizePolicy.Policy.Ignored,QSizePolicy.Policy.Fixed)
                text.setMinimumWidth(0);text.setToolTip(value)
                card.addWidget(text)
            status=QLabel(f'{row["entry"]["vertices"]}곳 · {row["status"]}'+
                          (" · "+row["version_label"] if row.get("version_label") else ""))
            status.setTextFormat(Qt.TextFormat.PlainText)
            status.setWordWrap(True);status.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if row["status"]=="검토 필요" or row["key"] in self._broken_cached_keys:
                status.setStyleSheet("color:#F2C46D")
            card.addWidget(status)
            meta=QLabel(catalog_meta.compact(row["meta"]))
            meta.setWordWrap(True);meta.setTextFormat(Qt.TextFormat.PlainText);meta.setAlignment(Qt.AlignmentFlag.AlignCenter)
            meta.setToolTip(catalog_meta.detail(row["meta"]))
            card.addWidget(meta)
            note=QLabel("지도 미리보기 준비 중…")
            note.setWordWrap(True);note.hide()
            card.addWidget(note)
            self._cards.append((row,frame,button,note))
        self._reflow_cards()
        self.card_scroll.verticalScrollBar().setValue(0)
        if self._cards:
            self._card_timer.start()
    def _reflow_controls(self):
        # Wrap existing controls, not duplicate them. Font metrics are in
        # logical pixels; Windows DPI and app text scale can both be active.
        width=max(1,self.width()-24)
        widgets=getattr(self,"_filter_widgets",())
        if widgets:
            needed=sum(w.sizeHint().width() for w in widgets)+24
            narrow=needed>width
            if narrow!=self._filter_narrow:
                self._filter_narrow=narrow
                for w in widgets:self._filter_layout.removeWidget(w)
                for col in range(5):self._filter_layout.setColumnStretch(col,0)
                positions=((0,0,1,2),(1,0,1,1),(1,1,1,1),(1,2,1,1),(0,2,1,1)) if narrow else tuple((0,i,1,1) for i in range(5))
                for w,(r,c,rs,cs) in zip(widgets,positions):self._filter_layout.addWidget(w,r,c,rs,cs)
                self._filter_layout.setColumnStretch(0,2)
                for col in range(1,2 if narrow else 5):self._filter_layout.setColumnStretch(col,1)
            self._sync_platforms()
        self.name.setMinimumHeight(self.name.fontMetrics().height()+4)
        for button in (self.reset_filters_button,self.mine_button,self.merge_catalog_button,
                       self.prev_page,self.next_page,self.table_toggle,
                       getattr(self,"batch_button",None),getattr(self,"online_button",None)):
            if button is not None:
                minimum=button.fontMetrics().horizontalAdvance(button.text())+12
                if button.minimumWidth()!=minimum:button.setMinimumWidth(minimum)
        for combo in (self.bookmark_view,self.window_size_select,self.text_scale_select):
            minimum=max(combo.fontMetrics().horizontalAdvance(combo.itemText(i)) for i in range(combo.count()))+28
            if combo.minimumWidth()!=minimum:combo.setMinimumWidth(minimum)
        shortcut_width=sum(w.sizeHint().width() for w in
                           (self.bookmark_view,self.mine_button,self.history_toggle,self.reset_filters_button))+24
        direction=(QBoxLayout.Direction.TopToBottom if shortcut_width>width else QBoxLayout.Direction.LeftToRight)
        if self._shortcut_actions.direction()!=direction:self._shortcut_actions.setDirection(direction)
        secondary=self._secondary_actions
        direction=QBoxLayout.Direction.TopToBottom if secondary.sizeHint().width()>width else QBoxLayout.Direction.LeftToRight
        if secondary.direction()!=direction:secondary.setDirection(direction)
        pairs=((self._source_row,self._source_actions.sizeHint().width()+self.online_status.fontMetrics().horizontalAdvance("공개 목록 갱신 실패")+28),
               (self._shortcut_row,self._shortcut_actions.sizeHint().width()+self._size_controls.sizeHint().width()+8),
               (self._nav_row,self._count_actions.sizeHint().width()+self._page_actions.sizeHint().width()+8))
        for layout,needed in pairs:
            direction=QBoxLayout.Direction.TopToBottom if needed>width or width<max(560,34*self.fontMetrics().height()) else QBoxLayout.Direction.LeftToRight
            if layout.direction()!=direction:layout.setDirection(direction)

    def _reflow_cards(self):
        self._reflow_controls()
        width=self.card_scroll.viewport().width()
        font_w=max(1,self.fontMetrics().horizontalAdvance("가나다라마바사아"))
        columns=max(1,min(8,width//max(170,font_w+58)))
        rearrange=columns!=self._card_columns
        self._card_columns=columns
        if rearrange:
            for col in range(8):
                self.card_grid.setColumnStretch(col,1 if col<columns else 0)
        # Reserve grid gaps, frame margins and button padding. Elide by font pixels,
        # not character count: Korean and Latin titles vary with font/DPI.
        cell=max(40,(width-6-(columns-1)*5)//columns)
        available=max(16,cell-32)
        max_height=0
        for i,(row,frame,button,_) in enumerate(self._cards):
            if rearrange:
                self.card_grid.addWidget(frame,i//columns,i%columns)
            font=button.fontMetrics()
            icon_width=min(CARD_SIZE.width(),available)
            icon_height=max(1,icon_width*CARD_SIZE.height()//CARD_SIZE.width())
            button.setIconSize(QSize(icon_width,icon_height))
            button.setFixedHeight(icon_height+font.height()+22)
            button.setText(font.elidedText(_short_card_title(row),Qt.TextElideMode.ElideMiddle,available))
            for name in ("region","category","source","author"):
                label=frame.findChild(QLabel,"card_"+name)
                if label is not None:
                    label.setText(label.fontMetrics().elidedText(label.toolTip(),Qt.TextElideMode.ElideRight,available))
                    label.setFixedHeight(label.fontMetrics().height()+4)
            # QGridLayout must not shrink cards below their contents on a
            # narrow scroll viewport, even before thumbnail loading completes.
            card_height=button.height()+6*(font.height()+5)+font.height()*2+30
            frame.setFixedHeight(card_height)
            max_height=max(max_height,card_height)
        rows=(len(self._cards)+columns-1)//columns
        self.card_container.setMinimumHeight(rows*max_height+max(0,rows-1)*5+6 if rows else 0)
    def showEvent(self,event):
        super().showEvent(event)
        if self._cards and not self.table_toggle.isChecked():
            self._reflow_cards()
            self._card_timer.start()
    def hideEvent(self,event):
        self._card_timer.stop()
        if self._batch_context is not None:self._workshop_sync.cancel_batch()
        super().hideEvent(event)
    def resizeEvent(self,event):
        super().resizeEvent(event)
        if hasattr(self,"controls_scroll"):
            self.controls_scroll.setMaximumHeight(max(110,round(self.height()*.43)))
            self.controls_scroll.updateGeometry()
        if hasattr(self,"card_grid"):
            self._reflow_cards()
    def _load_card_page(self):
        # One coalesced pass after a user view/filter change; never a poll.
        if not self.isVisible() or self.table_toggle.isChecked():
            return
        self._reflow_cards()
        budget=CARD_PAGE_BYTES
        for row,_,button,note in self._cards:
            button.setIcon(QIcon())  # Never keep a stale successful image on refresh or fallback.
            note.hide()
            if row.get("remote"):
                note.setText("미리보기 지도 미수신");note.show();continue
            size=_card_payload_size(self._root,row) if self._root is not None else None
            if size is None or size>budget:
                note.setText("선택하면 큰 미리보기");note.show()
                continue
            budget-=size
            try:
                route,entry=route_catalog.load_selected(self._root,self._index,row["key"],max_bytes=size)
                thumb,label=_card_image(route,entry,self._atlas_cache)
                if thumb is not None:
                    button.setIcon(QIcon(QPixmap.fromImage(thumb)))
                note.setText(label)
            except (OSError,ValueError,TypeError,KeyError,OverflowError):
                note.setText("미리보기 불가 · 선택해 확인");note.show()
    def _render_table(self, shown):
        self.table.blockSignals(True)
        self.table.clearSelection();self.table.setRowCount(len(shown))
        for i,r in enumerate(shown):
            status=r["status"]+(" · "+r["version_label"] if r.get("version_label") else "")
            vals=(r["title"],r["source"],r["region"],r["category"],r["author"],catalog_meta.compact(r["meta"]),status)
            for j,value in enumerate(vals):
                item=QTableWidgetItem(value)
                item.setToolTip(value)
                if j==0:
                    item.setData(Qt.ItemDataRole.UserRole,r["key"])
                    item.setToolTip(r["original"])
                if j==6 and (r["status"]=="검토 필요" or r["key"] in self._broken_cached_keys):
                    item.setForeground(QColor("#F2C46D"))
                self.table.setItem(i,j,item)
        self.table.setCurrentCell(-1,-1)
        self.table.clearSelection()
        self.table.blockSignals(False)
    def _select(self):
        self._clear_selection()
        cells=self.table.selectedItems()
        if not cells:return
        item=self.table.item(cells[0].row(),0)
        key=item.data(Qt.ItemDataRole.UserRole)
        self._select_key(key)
        if self._selected is not None or self._selected_remote is not None or key in self._broken_cached_keys:
            self.preview_toggle.setChecked(True)
    def focus_saved_key(self,key):
        """Reveal the exact saved entry in card view, even with old filters."""
        entry=(self._index or {}).get("entries",{}).get(key)
        if entry is None:raise ValueError("저장한 경로가 이 목록에 없습니다.")
        self.reset_filters()
        self.table_toggle.setChecked(False)
        self.search.setText(entry["route_id"])
        if not any(r["key"]==key for r in self._filtered_rows):
            self.history_toggle.setChecked(True)
        if not self._reveal_visible_key(key):
            raise ValueError("저장한 경로를 목록에서 찾지 못했습니다.")
        if self._selected is None:raise ValueError("저장한 경로를 확인하지 못했습니다.")
        self.preview_toggle.setChecked(True)
        for row,frame,_,_ in self._cards:
            if row["key"]==key:
                self.card_scroll.ensureWidgetVisible(frame)
                break

    def _reveal_visible_key(self,key):
        """Select an exact key without changing the user's filters or sort."""
        i=next((i for i,r in enumerate(self._filtered_rows) if r["key"]==key),None)
        if i is None:return False
        self._page=i//CARD_PAGE_SIZE
        self._render_view()
        self._select_key(key)
        return True

    def _click_card(self,key):
        same=(self._selected_key==key or (self._selected_remote is not None and self._selected_remote["key"]==key))
        if same:
            self.preview_toggle.setChecked(not self.preview_toggle.isChecked())
            for row,_,button,_ in self._cards:button.setChecked(row["key"]==key)
            return
        self._select_key(key)
        if self._selected is not None or self._selected_remote is not None or key in self._broken_cached_keys:
            self.preview_toggle.setChecked(True)

    def _select_key(self,key):
        self._clear_selection()
        for row,_,button,_ in self._cards:
            button.setChecked(row["key"]==key)
        if key in self._remote_by_key:
            self._select_remote(key);return
        if self._root is None:return
        if key in self._broken_cached_keys:
            entry=self._index["entries"][key]
            self._selected_key=key
            self.detail.setText(display_title(entry,self._aliases,self._preset_alias)+" · 저장 파일 손상")
            self.sketch.clear("저장 파일이 손상되었거나 없습니다.")
            self.warning.setText("원본은 변경하지 않습니다. 창작마당 경로는 다시 받거나 원본 파일을 가져오세요."
                                 if entry["source"]=="staratlas-workshop" else "원본 경로 파일을 다시 가져오세요.")
            self.preview_toggle.setEnabled(True)
            if entry["source"]=="staratlas-workshop":
                self.fetch_online_button.setText("지도 다시 받기")
                self.fetch_online_button.show()
                self.fetch_online_button.setEnabled(self._workshop_sync is not None and not self._workshop_sync.busy)
            return
        try:
            route,entry=route_catalog.load_selected(self._root,self._index,key)
            info=route_catalog.preview(route)
            if info["entry"]!=entry:raise ValueError("검증 정보가 일치하지 않습니다.")
        except (OSError,ValueError,TypeError,KeyError,RecursionError) as err:
            if key in (self._index or {}).get("entries",{}):
                self._broken_cached_keys[key]=self._index["entries"][key]["route_id"]
                self._merge_remote_rows()
                self._select_key(key)
                return
            for _,_,button,_ in self._cards:button.setChecked(False)
            self.detail.setText("선택 경로 검증 실패: "+str(err));return
        prov=entry["provenance"]
        w=entry.get("warnings",[])
        warning=("검토 필요: "+"; ".join(w)) if w else (
            "검토 필요: 좌표 보정 또는 검증 정보가 불충분합니다." if prov.get("geometry_status")!="verified_exact"
            else "파일 무결성 및 좌표 검사 상태 확인 · 실제 이동 가능성 별도 확인 필요."
        )
        title=display_title(entry,self._aliases,self._preset_alias)
        description=display_description(entry,self._aliases)
        self.detail.setText(f'{title} · 작성자: {_text(prov.get("author"),"미기재")}\n출처: {SOURCES.get(entry["source"],entry["source"])}\n{description}' if description else f'{title} · 작성자: {_text(prov.get("author"),"미기재")}\n출처: {SOURCES.get(entry["source"],entry["source"])}')
        meta=catalog_meta.metadata(entry,self._guide_meta,self._online_meta)
        self.detail.setText(self.detail.text()+"\n"+catalog_meta.detail(meta))
        version_label=next((r.get("version_label") for r in self._rows if r["key"]==key),None)
        if version_label:self.detail.setText(self.detail.text()+"\n"+version_label)
        self.detail.setToolTip(f'원문 제목: {entry["name"]}\n원문 설명: {_text(prov.get("description"))}\n원본 주소: {_text(prov.get("url"))}\n{warning}')
        self._selected=route
        self._selected_key=key
        if entry["source"]=="staratlas-workshop":
            self.fetch_online_button.setText("지도 다시 받기")
            self.fetch_online_button.show()
            self.fetch_online_button.setEnabled(self._workshop_sync is not None and not self._workshop_sync.busy)
        self.export_button.setEnabled(True)
        self._refresh_bookmark_actions(entry)
        self.kind_search.clear()
        self.sketch.set_route(route,entry)
        self.preview_toggle.setEnabled(True)
        self.preview_group.blockSignals(True)
        self.preview_group.setCurrentIndex(max(0,self.preview_group.findData(coverage.default_group(_tags(entry)))))
        self.preview_group.blockSignals(False)
        self._sync_preview_controls()
        self._update_coverage()
        if self._gps is not None and self._profile_current():
            from .exact_route_import import prepare_exact_import
            from .manual_warp_route import has_manual_warp_metadata
            try:
                # Eligibility probe only; token is not approval or a write.
                prep=prepare_exact_import(self._gps,route,allow_one_pass=True,
                                          allow_coordinate_only=self._requires_coordinate_only(route),allow_manual_warps=has_manual_warp_metadata(route))
            except (OSError,ValueError,TypeError,KeyError) as err:
                self.warning.setText("안내 불가: "+_reason(err))
            else:
                self.import_button.setEnabled(True)
                self.warning.setText("안내 가능 · 새 경로로 시작하기 전에 별도 확인합니다."+
                                     (" 원본 순서 1회 안내, 자동 반복 없음." if prep["requires_one_pass"] else "")+
                                     (" 원본 지점 ID는 보존하되 완료 연결 없이 좌표 안내만 사용합니다." if prep["requires_coordinate_only"] else "")+
                                     (f" 목표 {prep['goal_count']}곳 · 직접 순간이동 {prep['anchor_count']}회, 해금 상태를 별도로 확인하세요." if prep.get("requires_manual_warps") else ""))
    def _refresh_bookmark_actions(self,entry):
        from . import route_catalog_bookmarks as bookmarks
        key=bookmarks.identity(entry)
        self.favorite_button.setEnabled(key is not None)
        self.favorite_button.setText("즐겨찾기 해제" if key in self._bookmarks["favorites"] else "즐겨찾기 추가")
        self.recent_remove_button.setEnabled(key in self._bookmarks["recent"])
    def _change_bookmark(self,action):
        if self._selected is None:return
        from . import route_catalog_bookmarks as bookmarks
        try:
            route,entry=route_catalog.load_selected(self._root,self._index,self._selected_key)
            if route!=self._selected:raise ValueError("선택한 경로가 변경되었습니다.")
            self._bookmarks=bookmarks.change(entry,action)
        except (OSError,ValueError,TypeError,KeyError) as err:
            QMessageBox.warning(self,"경로 목록 변경 실패",str(err));return
        if self.bookmark_view.currentData()!="all":self._filter()
        else:self._refresh_bookmark_actions(entry)
    def toggle_favorite(self):self._change_bookmark("toggle")
    def remove_recent(self):self._change_bookmark("remove_recent")
    def _profile_current(self):
        # Match the existing route activation guard; reject stale actions without a retry loop.
        expected=self._opening_profile_revision
        if self._profile_stale or (expected is not None and getattr(getattr(self._gps,"_db",None),"profile_revision",None)!=expected):
            self._profile_stale=True
            self.import_button.setEnabled(False)
            self.warning.setText("프로필이 변경되었습니다. 경로 창을 닫고 다시 열어 주세요.")
            return False
        return True
    def import_selected(self):
        if self._importing or self._batch_context is not None:return
        if self._selected is None or self._gps is None or not self.import_button.isEnabled():return
        if not self._profile_current():return
        root,index,key=self._root,self._index,self._selected_key
        selected=self._selected
        def validate_selection():
            if (self._root,self._index,self._selected_key)!=(root,index,key) or self._selected!=selected:
                raise ValueError("확인 중 선택 경로가 변경되었습니다. 다시 선택하세요.")
            if route_catalog.read_index(root)!=index:raise ValueError("확인 중 경로 목록이 변경되었습니다.")
            current,_=route_catalog.load_selected(root,index,key)
            if current!=selected:raise ValueError("확인 중 원본 경로가 변경되었습니다.")
        self._importing=True
        self.import_button.setEnabled(False)
        self._update_batch_button()
        result=None
        try:
            validate_selection()
            route,entry=route_catalog.load_selected(root,index,key)
            result=activate_route_ui(self,self._gps,route,display_title(entry,self._aliases,self._preset_alias),confirm=self._confirm_import,expected_profile_revision=self._opening_profile_revision,validate_selection=validate_selection)
        except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
            if self._profile_current():QMessageBox.warning(self,"안내 시작 실패",_reason(err))
            return
        finally:
            if result is None:
                self._importing=False
                self._update_batch_button()
                if self._profile_current() and self._selected_key==key:self.import_button.setEnabled(True)
        if result is None:
            self._profile_current();return
        # Hold the guard through post-commit callbacks, including nested
        # warning dialogs. A committed route must not be started twice.
        from . import route_catalog_bookmarks as bookmarks
        try:
            try:self._bookmarks=bookmarks.change(entry,"started")
            except (OSError,ValueError,TypeError):pass
            if self._on_imported is not None:
                try:self._on_imported(result)
                except Exception:
                    import logging
                    logging.getLogger(__name__).exception("Catalog import committed; UI refresh failed")
                    QMessageBox.warning(self,"안내 시작 완료","경로는 저장되었습니다. 화면 갱신에 실패했어요. 경로 창을 닫고 다시 확인하세요.")
        finally:
            self._importing=False
            self.accept()
    @staticmethod
    def _requires_coordinate_only(route):
        return any(p is not None for stroke in route.get("strokes",[]) for p in stroke.get("poi_ids",[]))
    def _confirm_import(self,detail,requires_one_pass,requires_coordinate_only=False,requires_manual_warps=False):
        return confirm_route_dialog(self,detail,requires_one_pass,requires_coordinate_only,requires_manual_warps)
    def export_selected(self):
        route=self._selected
        if route is None:return
        path,_=QFileDialog.getSaveFileName(self,"선택 경로 원본 JSON 저장","공유 경로.json","JSON 경로 (*.json)")
        if not path:return
        try:
            target=Path(path).resolve()
            # A catalog payload or index must never be overwritten by a preview export.
            if self._root==target.parent or self._root in target.parents:
                raise ValueError("원본 카탈로그 폴더 밖에 저장하세요.")
            if route_catalog.read_index(self._root)!=self._index:
                raise ValueError("경로 목록이 변경되었습니다. 다시 열어 주세요.")
            current,_=route_catalog.load_selected(self._root,self._index,self._selected_key)
            if current!=route:raise ValueError("선택한 경로가 변경되었습니다. 다시 선택하세요.")
            route_catalog.validate(current)
            with target.open("xb") as stream:
                stream.write(route_catalog._encode(current))
        except (OSError,ValueError,TypeError,KeyError,RecursionError) as err:
            QMessageBox.warning(self,"저장 실패",str(err));return
        QMessageBox.information(self,"저장 완료","StarAtlas 경로 JSON을 저장했습니다. 다른 PC에서 경로 파일 가져오기로 열 수 있습니다. 현재 안내는 변경하지 않았습니다.")
