"""User-opened, local-only public route reference catalog dialog."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from PyQt6.QtCore import Qt, QPointF
from PyQt6.QtGui import QColor, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget, QAbstractItemView,
)
from . import route_catalog
from .app_meta import state_dir

REGIONS = {100000: "새싹 골짜기", 101000: "플리스 성방", 200000: "샤루루 마을"}
MAX_VISIBLE_ROWS = 1000
MAX_DRAW_VERTICES = 10000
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
    except OSError:
        pass
    finally:
        if tmp is not None:
            try: tmp.unlink(missing_ok=True)
            except OSError: pass

SOURCES={"promilia-guide":"프로밀리아 가이드","staratlas-workshop":"StarAtlas 창작마당",
         "vibe-curated-local":"Vibe","apbettermap-builtin":"APbetterMap"}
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

def display_title(entry, aliases, preset_alias=None):
    name = _text(entry.get("name"), "이름 없음")
    source = _text(entry.get("source")).casefold()
    rid = _text(entry.get("route_id"))
    if "staratlas" in source and ("workshop" in source or "창작" in source):
        rec = aliases.get(rid)
        pair = rec.get("title") if isinstance(rec, dict) else None
        if isinstance(pair, list) and len(pair) == 2 and pair[0] == name and isinstance(pair[1], str):
            return pair[1]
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
        search = " ".join((title, entry["name"], source,raw_source, region, author, category,raw_tags,entry["route_id"])).casefold()
        rows.append({"key":key,"title":title,"original":entry["name"],"source":source,"region":region,
                     "category":category,"categories":tags or ["분류 없음"],"author":author,"status":status,
                     "count":f'{entry["vertices"]}점 / {entry["strokes"]}구간',"search":search,"entry":entry})
    return sorted(rows,key=lambda r:(r["source"].casefold(),r["region"],r["title"].casefold(),r["key"]))

class RouteSketch(QWidget):
    """Pure on-demand polyline; no atlas image, no texture allocation or timers."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(155)
        self._route = None
        self._message = "경로를 선택하세요."
    def clear(self, message="경로를 선택하세요."):
        self._route = None
        self._message = message
        self.update()
    def set_route(self, route, entry):
        if entry["coord_frame"] != route_catalog.NATIVE:
            return self.clear("좌표계 미확인 · 원본 JSON으로 확인하세요.")
        if entry["vertices"] > MAX_DRAW_VERTICES:
            return self.clear("지점 수가 많아 선 미리보기를 생략했습니다. 원본은 모두 저장됩니다.")
        self._route = route
        self._message = ""
        self.update()
    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#10202A"))
        if self._route is None:
            painter.setPen(QColor("#A9BFC6"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._message)
            return
        # Fit unaltered point coordinates into the preview pane. Never join
        # strokes or close an implicit/unknown loop.
        strokes = self._route["strokes"]
        all_points = [p for st in strokes for p in st["points"]]
        xs, ys = [p[0] for p in all_points], [p[1] for p in all_points]
        x0,y0,x1,y1 = min(xs),min(ys),max(xs),max(ys)
        s = min(max(1.0,self.width()-28)/max(1.0,x1-x0),max(1.0,self.height()-28)/max(1.0,y1-y0))
        cx,cy = (x0+x1)/2,(y0+y1)/2
        map_point = lambda p: QPointF(self.width()/2+(p[0]-cx)*s,self.height()/2+(p[1]-cy)*s)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        palette = ("#7EF5D2","#F2C46D","#79A9FF","#D2A3E6")
        for i,st in enumerate(strokes):
            color = QColor(palette[i%len(palette)])
            pen = QPen(color,2)
            painter.setPen(pen)
            pts = st["points"]
            path = QPainterPath(map_point(pts[0]))
            for pt in pts[1:]:
                path.lineTo(map_point(pt))
            painter.drawPath(path)
            painter.setPen(QPen(QColor("#FFFFFF"),1))
            painter.setBrush(QColor("#62D6A5"))
            painter.drawEllipse(map_point(pts[0]),3,3)
            painter.setBrush(QColor("#F2C46D"))
            painter.drawEllipse(map_point(pts[-1]),3,3)
        painter.setPen(QColor("#B6CBD1"))
        painter.drawText(8,15,f'{len(strokes)}구간 · 지도 없는 경로 모양')

class PublicRouteCatalogDialog(QDialog):
    def __init__(self,parent=None,*,preset_alias=None,gps=None,on_imported=None):
        super().__init__(parent)
        self.setWindowTitle("오프라인 공유 경로 목록")
        self.resize(850,610)
        self.setObjectName("publicRouteCatalog")
        self.setStyleSheet("""
            QDialog#publicRouteCatalog { background: #0E1A22; color: #EAF2F4; }
            QDialog#publicRouteCatalog QLabel { color: #C8DCE2; }
            QDialog#publicRouteCatalog QTableWidget { background: #13212A; alternate-background-color: #172832; color: #EAF2F4; gridline-color: #24343D; border: 1px solid #24343D; selection-background-color: #255347; selection-color: #F4FFF9; }
            QDialog#publicRouteCatalog QHeaderView::section { background: #1B303A; color: #EAF2F4; border: 0; border-bottom: 1px solid #38505E; padding: 5px; }
        """)
        self._preset_alias = preset_alias
        self._gps=gps
        self._on_imported=on_imported
        self._selected_key=None
        self._aliases = _load_workshop_aliases()
        self._root = None
        self._index = None
        self._rows = []
        self._selected = None
        col = QVBoxLayout(self)
        header = QHBoxLayout()
        self.open_button = QPushButton("목록 파일 열기…")
        self.open_button.clicked.connect(self.choose_index)
        header.addWidget(self.open_button)
        self.name = QLabel("index.json 파일을 선택하세요.")
        self.name.setTextFormat(Qt.TextFormat.PlainText)
        header.addWidget(self.name,1)
        col.addLayout(header)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("경로명 · 원문 · 작성자 · 태그 검색")
        self.source = QComboBox(); self.region = QComboBox(); self.category = QComboBox()
        for combo, caption in ((self.source,"모든 출처"),(self.region,"모든 지역"),(self.category,"모든 분류")):
            combo.addItem(caption,"")
            combo.currentIndexChanged.connect(self._filter)
        filters.addWidget(self.search,2)
        for w in (self.source,self.region,self.category): filters.addWidget(w,1)
        self.search.textChanged.connect(self._filter)
        col.addLayout(filters)
        self.count = QLabel("0개 경로")
        col.addWidget(self.count)
        self.table = QTableWidget(0,7)
        self.table.setAlternatingRowColors(True)
        self.table.setHorizontalHeaderLabels(["경로","출처","지역","분류","작성자","지점 / 구간","상태"])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(0,QHeaderView.ResizeMode.Stretch)
        for i,w in enumerate((112,100,105,92,100,83),1):
            self.table.horizontalHeader().setSectionResizeMode(i,QHeaderView.ResizeMode.Interactive)
            self.table.setColumnWidth(i,w)
        self.table.itemSelectionChanged.connect(self._select)
        col.addWidget(self.table,2)
        self.detail = QLabel("목록에서 경로를 선택하면 그 경로만 읽고 검증합니다.")
        self.detail.setWordWrap(True)
        self.detail.setTextFormat(Qt.TextFormat.PlainText)
        self.detail.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        col.addWidget(self.detail)
        self.sketch = RouteSketch()
        col.addWidget(self.sketch,1)
        self.warning = QLabel("로컬 미리보기 전용 · 인터넷 연결과 현재 안내 변경 없음 · 원저작자 표시 유지")
        self.warning.setWordWrap(True)
        col.addWidget(self.warning)
        actions = QHBoxLayout()
        self.export_button = QPushButton("선택 경로 원본 JSON 저장…")
        self.export_button.setEnabled(False)
        self.export_button.clicked.connect(self.export_selected)
        actions.addWidget(self.export_button)
        self.import_button=QPushButton("선택 경로 안내 시작…")
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self.import_selected)
        actions.addWidget(self.import_button)
        actions.addStretch()
        close = QPushButton("닫기")
        close.clicked.connect(self.accept)
        actions.addWidget(close)
        col.addLayout(actions)
        self._last_index = _saved_index(_catalog_preference())
        if self._last_index:
            try:
                self.open_index(self._last_index)
            except (OSError, ValueError, TypeError, KeyError):
                self._last_index = ""
    def choose_index(self):
        path,_ = QFileDialog.getOpenFileName(self,"오프라인 경로 목록 열기",self._last_index,"목록 파일 (index.json);;JSON 파일 (*.json)")
        if path:
            try: self.open_index(path)
            except (OSError,ValueError,TypeError,KeyError) as err:
                QMessageBox.warning(self,"목록 열기 실패",str(err))
    def open_index(self,path):
        path=Path(path)
        if path.name != "index.json":
            raise ValueError("경로 카탈로그의 index.json 파일을 선택하세요.")
        root=path.parent.resolve()
        index=route_catalog.read_index(root)
        rows=_entry_rows(index,self._aliases,self._preset_alias)
        # Commit only after metadata succeeds; no route geometry opened here.
        self._root,self._index,self._rows=root,index,rows
        self._last_index=str(path.resolve())
        _save_index(_catalog_preference(),self._last_index)
        self.name.setText(path.name)
        self.name.setToolTip(str(path))
        for widget,caption,values in ((self.source,"모든 출처",{r["source"] for r in rows}),
                (self.region,"모든 지역",{r["region"] for r in rows}),
                (self.category,"모든 분류",{t for r in rows for t in r["categories"]})):
            widget.blockSignals(True)
            widget.clear();widget.addItem(caption,"")
            for item in sorted(values): widget.addItem(item,item)
            widget.blockSignals(False)
        self.search.clear()
        self._filter()
    def _clear_selection(self):
        self._selected=None
        self._selected_key=None
        self.export_button.setEnabled(False)
        self.import_button.setEnabled(False)
        self.warning.setText("로컬 미리보기 · 인터넷 연결 없음 · 원저작자 표시 유지")
        self.detail.setText("목록에서 경로를 선택하면 그 경로만 읽고 검증합니다.")
        self.sketch.clear()
    def _filter(self,*unused):
        self._clear_selection()
        q=self.search.text().strip().casefold()
        sf,rf,cf = self.source.currentData(),self.region.currentData(),self.category.currentData()
        rows=[r for r in self._rows if (not q or all(t in r["search"] for t in q.split()))
              and (not sf or sf==r["source"]) and (not rf or rf==r["region"])
              and (not cf or cf in r["categories"])]
        shown=rows[:MAX_VISIBLE_ROWS]
        self.count.setText(f'{len(rows):,} / {len(self._rows):,}개 경로' +
                           (f' · 처음 {MAX_VISIBLE_ROWS:,}개 표시, 검색 범위를 좁혀 주세요' if len(rows)>len(shown) else ""))
        self.table.blockSignals(True)
        self.table.clearSelection();self.table.setRowCount(len(shown))
        for i,r in enumerate(shown):
            vals=(r["title"],r["source"],r["region"],r["category"],r["author"],r["count"],r["status"])
            for j,value in enumerate(vals):
                item=QTableWidgetItem(value)
                item.setToolTip(value)
                if j==0:
                    item.setData(Qt.ItemDataRole.UserRole,r["key"])
                    item.setToolTip(r["original"])
                if j==6 and r["status"]=="검토 필요":
                    item.setForeground(QColor("#F2C46D"))
                self.table.setItem(i,j,item)
        self.table.setCurrentCell(-1,-1)
        self.table.clearSelection()
        self.table.blockSignals(False)
    def _select(self):
        self._clear_selection()
        cells=self.table.selectedItems()
        if not cells or self._root is None:return
        item=self.table.item(cells[0].row(),0)
        key=item.data(Qt.ItemDataRole.UserRole)
        try:
            route,entry=route_catalog.load_selected(self._root,self._index,key)
            info=route_catalog.preview(route)
            if info["entry"]!=entry:raise ValueError("검증 정보가 일치하지 않습니다.")
        except (OSError,ValueError,TypeError,KeyError) as err:
            self.detail.setText("선택 경로 검증 실패: "+str(err));return
        prov=entry["provenance"]
        w=entry.get("warnings",[])
        warning=("검토 필요: "+"; ".join(w)) if w else (
            "검토 필요: 좌표 보정 또는 검증 정보가 불충분합니다." if prov.get("geometry_status")!="verified_exact"
            else "파일 무결성 및 좌표 검사 상태 확인 · 실제 이동 가능성 별도 확인 필요."
        )
        self.detail.setText(f'{display_title(entry,self._aliases,self._preset_alias)}\n원문: {entry["name"]} · 작성자: {_text(prov.get("author"),"미기재")}\n출처: {_text(prov.get("url"))}\n{warning}')
        self._selected=route
        self._selected_key=key
        self.export_button.setEnabled(True)
        self.sketch.set_route(route,entry)
        if self._gps is not None:
            from .exact_route_import import prepare_exact_import
            try:
                # Eligibility probe only; token is not approval or a write.
                prep=prepare_exact_import(self._gps,route,allow_one_pass=True,
                                          allow_coordinate_only=self._requires_coordinate_only(route))
            except (OSError,ValueError,TypeError,KeyError) as err:
                self.warning.setText("안내 불가: "+_reason(err))
            else:
                self.import_button.setEnabled(True)
                self.warning.setText("안내 가능 · 새 경로로 시작하기 전에 별도 확인합니다."+
                                     (" 원본 순서 1회 안내, 자동 반복 없음." if prep["requires_one_pass"] else "")+
                                     (" 원본 지점 ID는 보존하되 완료 연결 없이 좌표 안내만 사용합니다." if prep["requires_coordinate_only"] else ""))
    def import_selected(self):
        if self._selected is None or self._gps is None or not self.import_button.isEnabled():return
        from .exact_route_import import prepare_exact_import,confirm_exact_import
        try:
            # Reopen only the selected payload; reject external edit or selection drift.
            route,entry=route_catalog.load_selected(self._root,self._index,self._selected_key)
            if route!=self._selected:raise ValueError("선택한 경로가 변경되었습니다.")
            coordinate_only=self._requires_coordinate_only(route)
            token=prepare_exact_import(self._gps,route,allow_one_pass=True,allow_coordinate_only=coordinate_only)
            if not token["requires_one_pass"]:
                token=prepare_exact_import(self._gps,route,allow_one_pass=False,allow_coordinate_only=coordinate_only)
        except (OSError,ValueError,TypeError,KeyError) as err:
            QMessageBox.warning(self,"안내 준비 실패",_reason(err));return
        title=display_title(entry,self._aliases,self._preset_alias)
        detail=f'「{title}」 · {token["vertices"]}개 지점 / {token["strokes"]}개 구간\n새 경로로 안내를 시작합니다. 현재 안내 중인 경로는 내 경로에 보존하고, GPS 기록 백업과 원본 경로 영수증을 저장합니다. 원본 좌표나 기존 완료 기록은 변경하지 않습니다.'
        if token["requires_one_pass"]:
            detail+="\n원본에 닫힌 경로 또는 불명확한 닫힘 정보가 있습니다. 원본 순서대로 한 번만 안내합니다. 자동 반복이나 닫는 연결선을 추가하지 않습니다."
        if token["requires_coordinate_only"]:
            detail+="\n원본 경로에는 지점 ID가 있지만 확인되지 않은 지점 연결로 완료 기록을 만들지 않습니다. 원본 ID와 모든 좌표는 영수증에 보존하며, 좌표 안내만 사용합니다."
        if not self._confirm_import(detail,token["requires_one_pass"],token["requires_coordinate_only"]):
            return
        try:
            snapshot,receipt=confirm_exact_import(self._gps,route,confirmation=token)
        except (OSError,ValueError,TypeError,KeyError) as err:
            QMessageBox.warning(self,"안내 시작 실패",_reason(err));return
        if self._on_imported is not None:
            self._on_imported(snapshot)
        self.accept()
    @staticmethod
    def _requires_coordinate_only(route):
        return any(p is not None for stroke in route.get("strokes",[]) for p in stroke.get("poi_ids",[]))
    def _confirm_import(self,detail,requires_one_pass,requires_coordinate_only=False):
        if not (requires_one_pass or requires_coordinate_only):
            msg=QMessageBox(QMessageBox.Icon.Question,"선택 경로 안내 시작",detail,
                            QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel,self)
            msg.setTextFormat(Qt.TextFormat.PlainText)
            msg.setDefaultButton(QMessageBox.StandardButton.Cancel)
            return msg.exec()==QMessageBox.StandardButton.Yes
        dialog=QDialog(self)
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
        for check in checks: box.addWidget(check)
        buttons=QHBoxLayout()
        buttons.addStretch()
        cancel=QPushButton("취소")
        cancel.setDefault(True)
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        yes=QPushButton("안내 시작")
        yes.setEnabled(False)
        yes.clicked.connect(dialog.accept)
        buttons.addWidget(yes)
        box.addLayout(buttons)
        for check in checks:
            check.toggled.connect(lambda _v:yes.setEnabled(all(c.isChecked() for c in checks)))
        return dialog.exec()==QDialog.DialogCode.Accepted and all(c.isChecked() for c in checks)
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
            route_catalog.validate(route)
            with target.open("x",encoding="utf-8") as stream:
                json.dump(route,stream,ensure_ascii=False,indent=2,allow_nan=False)
        except (OSError,ValueError,TypeError) as err:
            QMessageBox.warning(self,"저장 실패",str(err));return
        QMessageBox.information(self,"저장 완료","원본 경로 JSON을 저장했습니다. 현재 안내는 변경하지 않았습니다.")
