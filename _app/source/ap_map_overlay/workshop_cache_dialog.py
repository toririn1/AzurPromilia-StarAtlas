"""Native cached public-workshop browser. Network only on explicit refresh/detail or opt-in startup."""
from threading import Thread, Event
from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog,QVBoxLayout,QHBoxLayout,QLabel,QPushButton,
                             QLineEdit,QListWidget,QListWidgetItem,QComboBox,QMessageBox)
from . import workshop_cache as cache, route_catalog as rc
from .ai_dialog_theme import apply_ai_theme

def confirm_public_access(parent):
    box=QMessageBox(parent)
    box.setWindowTitle("공유 경로 사용하기")
    box.setText("다른 유저가 올린 경로를 인터넷에서 받아 볼까요?")
    box.setInformativeText("내 경로와 게임 기록은 보내지 않아요. 중국 원본 창작마당 서버에 인터넷 주소(IP)와 앱 버전이 전달됩니다. 웹 화면에서 검색하는 경우 검색어도 전달될 수 있어요. 언제든 설정에서 연결을 끌 수 있습니다.")
    yes=box.addButton("경로 보기 허용",QMessageBox.ButtonRole.AcceptRole)
    no=box.addButton("지금은 안 함",QMessageBox.ButtonRole.RejectRole)
    box.setDefaultButton(no)
    box.exec()
    return box.clickedButton() is yes

class WorkshopSync(QObject):
    changed=pyqtSignal()
    completed=pyqtSignal(str,object,str)
    batch_progress=pyqtSignal(int,int)
    _result=pyqtSignal(str,object,str)
    def __init__(self,db,parent=None):
        super().__init__(parent)
        self.db=db
        self.data=None
        self.loaded=False
        self.busy=False
        self.message=""
        self._startup_attempted=False
        self._batch_cancel=Event()
        self._result.connect(self._finished,Qt.ConnectionType.QueuedConnection)
    def read_local(self):
        if not self.loaded:
            self.data=cache.load();self.loaded=True
        return self.data
    def startup(self):
        if self._startup_attempted:return
        self._startup_attempted=True
        pref=cache.ws.local_access()
        if pref is not None and pref.startup_refresh and cache.permitted():
            self.refresh()
    def _start(self,kind,fn):
        if self.busy or not cache.permitted():return False
        self.busy=True;self.message={"list":"공개 목록 갱신 중…","batch":"지도 한꺼번에 받는 중…"}.get(kind,"선택 경로 읽는 중…")
        self.changed.emit()
        def work():
            try:value=fn();error=""
            except Exception:value=None;error="연결 또는 자료 검증에 실패했어요. 기존 목록은 유지됩니다."
            try:self._result.emit(kind,value,error)
            except RuntimeError:pass # window/app has closed
        try:Thread(target=work,daemon=True,name="staratlas-public-workshop").start()
        except RuntimeError:
            self.busy=False;self.message="갱신을 시작하지 못했어요.";self.changed.emit();return False
        return True
    def refresh(self):
        return self._start("list",lambda:cache.refresh(self.db))
    def detail(self,identifier):
        return self._start("detail",lambda:cache.fetch_selected(self.db,identifier))
    def details(self,identifiers):
        if self.busy:return False
        self._batch_cancel.clear()
        return self._start("batch",lambda:cache.fetch_many(
            self.db,identifiers,cancelled=self._batch_cancel.is_set,progress=self.batch_progress.emit))
    def cancel_batch(self):
        self._batch_cancel.set()
    def _finished(self,kind,value,error):
        self.busy=False
        if not error and kind=="list":
            self.data=value;self.loaded=True
        self.message=error or {"list":"공개 목록 갱신 완료","batch":"지도 읽기 완료"}.get(kind,"선택 경로 확인 완료")
        self.changed.emit()
        self.completed.emit(kind,value,error)

class WorkshopCacheDialog(QDialog):
    def __init__(self,parent,sync):
        super().__init__(parent)
        self.sync=sync;self.route=None;self._pending=None;self._preview=None
        from .public_route_catalog_dialog import _load_workshop_aliases
        self._aliases=_load_workshop_aliases()
        self.setWindowTitle("온라인 공유 경로");self.resize(850,620)
        apply_ai_theme(self)
        outer=QVBoxLayout(self)
        heading=QLabel("중국 창작마당 · 온라인 최신 경로");heading.setObjectName("aiHeading")
        outer.addWidget(heading)
        note=QLabel("경로를 고르면 지도가 바로 표시돼요. 받아 둔 목록은 인터넷 없이 검색할 수 있습니다.")
        note.setWordWrap(True);outer.addWidget(note)
        controls=QHBoxLayout()
        self.refresh_button=QPushButton("새로고침");self.refresh_button.setObjectName("aiPrimary")
        self.refresh_button.clicked.connect(self._refresh);controls.addWidget(self.refresh_button)
        self.enable_button=QPushButton("인터넷으로 경로 받기")
        self.enable_button.clicked.connect(self._enable_access);controls.addWidget(self.enable_button)
        self.stamp=QLabel();self.stamp.setWordWrap(True);self.stamp.setTextFormat(Qt.TextFormat.PlainText)
        controls.addWidget(self.stamp,1);outer.addLayout(controls)
        self.status=QLabel();self.status.setWordWrap(True);self.status.setTextFormat(Qt.TextFormat.PlainText)
        outer.addWidget(self.status)
        filters=QHBoxLayout();self.search=QLineEdit();self.search.setPlaceholderText("경로·작성자·지역 검색")
        self.search.textChanged.connect(self._render);filters.addWidget(self.search,1)
        self.sort=QComboBox();self.sort.addItem("최근 등록 순","latest");self.sort.addItem("다운로드 순","popular")
        self.sort.currentIndexChanged.connect(self._render);filters.addWidget(self.sort);outer.addLayout(filters)
        self.listing=QListWidget();self.listing.currentItemChanged.connect(self._selection)
        outer.addWidget(self.listing,2)
        self.detail_label=QLabel("목록에서 경로를 선택하세요.");self.detail_label.setTextFormat(Qt.TextFormat.PlainText)
        self.detail_label.setWordWrap(True);outer.addWidget(self.detail_label)
        from .public_route_catalog_dialog import RouteSketch
        self.sketch=RouteSketch();outer.addWidget(self.sketch,2)
        row=QHBoxLayout();self.load_button=QPushButton("지도 다시 불러오기");self.load_button.clicked.connect(self._load)
        self.save_button=QPushButton("내 보관함에 저장");self.save_button.setObjectName("aiPrimary")
        self.save_button.clicked.connect(self._accept_route);close=QPushButton("닫기");close.clicked.connect(self.reject)
        for b in (self.load_button,self.save_button,close):row.addWidget(b)
        outer.addLayout(row)
        self.sync.changed.connect(self._changed);self.sync.completed.connect(self._completed)
        self.sync.read_local();self._render();self._changed()
    def _selected(self):
        item=self.listing.currentItem()
        return item.data(Qt.ItemDataRole.UserRole) if item is not None else None
    def _title(self,r):
        from .public_route_catalog_dialog import workshop_display_text
        return workshop_display_text(self._aliases,r["id"],"title",r["title"])
    def _summary(self,r):
        from .public_route_catalog_dialog import workshop_display_text
        return workshop_display_text(self._aliases,r["id"],"summary",r["summary"])
    def _refresh(self):
        self.sync.refresh()
    def _enable_access(self):
        pref=cache.ws.local_access()
        if pref is None or cache.ws.access_mode()!=cache.ws.OFF:return
        import os
        if os.environ.get("AP_DISABLE_WORKSHOP")=="1":return
        if not confirm_public_access(self):return
        try:pref.select(cache.ws.PUBLIC)
        except (OSError,ValueError):
            self.status.setText("설정을 저장하지 못했어요. 다시 시도해 주세요.");return
        self._changed()
        self.sync.refresh()
    def _render(self,*_):
        prior=self._selected()
        data=self.sync.data or {}
        rows=data.get("items",[])
        q=self.search.text().strip().casefold()
        from .public_route_catalog_dialog import TAG_LABELS,REGIONS
        rows=[r for r in rows if not q or all(t in " ".join((self._title(r),r["title"],r["author"],r["area_name"],REGIONS.get(r["area_id"],""),self._summary(r),r["summary"],*r["tags"],*(TAG_LABELS.get(tag,tag) for tag in r["tags"]))).casefold() for t in q.split())]
        if self.sort.currentData()=="popular":rows=sorted(rows,key=lambda r:r["downloads"],reverse=True)
        self.listing.blockSignals(True)
        try:
            self.listing.clear()
            for r in rows:
                item=QListWidgetItem(f'{self._title(r)} · {REGIONS.get(r["area_id"],r["area_name"])} · {r["stop_count"]}곳 · {r["author"]}')
                item.setToolTip(r["title"])
                item.setData(Qt.ItemDataRole.UserRole,r);self.listing.addItem(item)
                if prior and r["id"]==prior["id"]:self.listing.setCurrentItem(item)
        finally:self.listing.blockSignals(False)
        self._selection(auto=False)
    def _changed(self):
        data=self.sync.data
        if data:
            from datetime import datetime
            stamp=datetime.fromisoformat(data["updated_at"]).astimezone().strftime("%m/%d %H:%M")
            self.stamp.setText(f'{stamp} 저장 · {len(data["items"])} / {data["total"]}개'+(" (최근 100개 제한)" if data["has_more"] else ""))
        else:self.stamp.setText("저장된 온라인 목록 없음")
        enabled=cache.permitted()
        self.refresh_button.setEnabled(enabled and not self.sync.busy)
        import os
        self.enable_button.setVisible(not enabled and cache.ws.local_access() is not None and os.environ.get("AP_DISABLE_WORKSHOP")!="1")
        self.status.setText(self.sync.message if enabled and self.sync.message else
                            ("새로고침을 누르면 최신 목록을 받을 수 있어요." if enabled else
                             "인터넷 연결이 꺼져 있어요. 받아 둔 목록과 지도는 계속 볼 수 있습니다."))
        self.listing.setEnabled(not self.sync.busy)
        self.load_button.setVisible(self._selected() is not None and enabled)
        self.load_button.setText("최신 지도 확인" if self._preview is not None else "지도 다시 불러오기")
        self.load_button.setEnabled(enabled and not self.sync.busy and self._selected() is not None)
        self.save_button.setEnabled(self._preview is not None and not self.sync.busy)
    def _local_route(self,r):
        # Existing validated geometry is immediately usable offline. Only exact
        # source/title/description/stop-count matches; do not infer a new revision.
        parent=self.parent()
        index=getattr(parent,"_index",None)
        root=getattr(parent,"_root",None)
        if root is None or not index:return None
        for key,e in index.get("entries",{}).items():
            if (e.get("source")==cache.SOURCE and e.get("route_id")==r["id"]
                and e.get("name")==r["title"] and e.get("provenance",{}).get("description","")==r["summary"]
                and e.get("vertices")==r["stop_count"] and e.get("region")==r["area_id"]):
                try:
                    route,_=rc.load_selected(root,index,key)
                    return route
                except (OSError,ValueError,TypeError,KeyError):pass
        return None
    def _selection(self,*_,auto=True):
        self._preview=None;self.sketch.clear()
        r=self._selected()
        if r:
            self.detail_label.setText(f'{self._title(r)}\n중국 StarAtlas 창작마당 · {r["author"]} · 다운로드 {r["downloads"]}회\n{self._summary(r)}')
            self.detail_label.setToolTip(f'원문 제목: {r["title"]}\n원문 설명: {r["summary"]}\n원본 주소: {cache.ws.OFFICIAL_ORIGIN}/v1/workshop/routes/{r["id"]}')
            local=self._local_route(r)
            if local is not None:
                self._preview=local;self.sketch.set_route(local,rc.validate(local))
                self.detail_label.setText(self.detail_label.text()+"\n저장된 지도 · 최신 변경은 새로 받아야 반영됩니다.")
            elif auto and cache.permitted():
                self._load()
        else:
            self.detail_label.setText("목록에서 경로를 선택하세요.")
            self.detail_label.setToolTip("")
        self._changed()
    def _load(self):
        r=self._selected()
        if r and self.sync.detail(r["id"]):
            self._pending=r["id"]
            self._preview=None
            self.sketch.clear("지도를 불러오는 중…")
    def _completed(self,kind,value,error):
        if kind=="list" and not error:self._render();self._changed()
        if kind=="detail":
            r=self._selected();pending=self._pending;self._pending=None
            if not error and value is not None and r and pending==r["id"]==value["route_id"]:
                self._preview=value
                self.sketch.set_route(value,rc.validate(value))
                actual={**r,"title":value["name"],"summary":value["provenance"].get("description",""),"author":value["provenance"].get("author",r["author"])}
                self.detail_label.setText(f'{self._title(actual)}\n중국 StarAtlas 창작마당 · {actual["author"]}\n{self._summary(actual)}')
                self.detail_label.setToolTip(f'원문 제목: {actual["title"]}\n원문 설명: {actual["summary"]}\n원본 주소: {value["provenance"].get("url","")}')
            elif error and r and pending==r["id"]:
                self.sketch.clear("지도를 받지 못했어요. 다시 불러올 수 있습니다.")
            self._changed()
    def _accept_route(self):
        if self._preview is not None:
            self.route=self._preview
            self.accept()
