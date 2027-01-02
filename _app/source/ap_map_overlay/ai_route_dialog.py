"""Manual copy/paste AI route dialog with local static POI filtering only."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QApplication,QCheckBox,QComboBox,QDialog,QFileDialog,QHBoxLayout,
    QLabel,QLineEdit,QMessageBox,QPlainTextEdit,QPushButton,QVBoxLayout,QDoubleSpinBox,
    QWidget,QFrame,QScrollArea,QToolButton,QLayout,QSizePolicy)
from .ai_route_prompt import make_prompt,preview_response,select_candidates,MAX_CANDIDATES
from .shared_route_snapshot import preview_changes,save_snapshot
from .gps_router import native_point_in_bounds
from . import route_catalog as rc

_ERROR_KO={
    "Enter a task (1-2000 characters)":"요청 내용을 1~2,000자로 입력해 주세요.",
    "Select 1 to 200 POIs; filter further":"후보를 1~200개로 좁혀 주세요.",
    "Flying mode supports 1–30 selected points":"비행 모드의 후보는 1~30개로 좁혀 주세요.",
    "Prompt exceeds 12000 characters; narrow the filter":"프롬프트가 너무 깁니다. 필터를 좁혀 주세요.",
    "Flight prompt too long; narrow selection":"비행 프롬프트가 너무 깁니다. 후보를 좁혀 주세요.",
    "Expected one unique adjacent CTX / ROUTE block":"CTX와 ROUTE가 연속된 두 줄을 한 번만 포함해야 합니다.",
    "Expected exactly one CTX and ROUTE marker":"CTX와 ROUTE를 각각 한 번만 입력해 주세요.",
    "Context mismatch; copy a new prompt":"복사한 프롬프트와 CTX가 일치하지 않습니다. 다시 복사해 주세요.",
    "Candidate context changed; copy a new prompt":"후보가 변경되었습니다. 프롬프트를 다시 복사해 주세요.",
    "Use only exact aliases separated by spaces":"별칭만 공백으로 구분해 입력해 주세요.",
    "Empty route":"경로에 지점이 없습니다.",
    "Empty segment":"빈 구간이 있습니다.",
    "Invalid or forbidden segment break":"허용되지 않은 구간 구분입니다.",
    "Response too large":"응답이 너무 깁니다.",
    "POI changed; copy a new prompt":"지도 지점 정보가 바뀌었습니다. 다시 복사해 주세요.",
    "POI outside strict map boundary":"지도 경계 밖의 지점입니다.",
    "ID outside candidate set":"선택한 후보에 없는 지점입니다.",
    "Missing verified map boundary":"검증된 지도 경계 정보가 없습니다.",
    "Preview changed; validate again":"미리보기가 변경되었습니다. 다시 검증해 주세요.",
    "AI route changed; preview again":"AI 응답이 변경되었습니다. 다시 미리보기해 주세요.",
    "Already exists or conflicting identity; existing route retained":"이미 있거나 충돌하는 경로입니다. 기존 목록은 유지됩니다.",
    "Invalid draft schema":"MCP 초안 JSON 형식이 올바르지 않습니다.",
    "Draft geometry/version changed":"MCP 초안의 지도 정보가 변경되었습니다.",
    "Draft exceeds size limit":"MCP 초안이 너무 깁니다.",
    "height unavailable: set penalty=0 explicitly for distance-only":"높이 정보가 없습니다. 거리만 사용하려면 상승 가중치를 0으로 설정하세요.",
}
def _terrain_label(raw):
    return {"endpoint_only":"높이맵 미사용 · 지점 고도 기준",
            "endpoint-only: no local height raster selected":"높이맵 미사용 · 지형 폴더 미선택",
            "endpoint-only: pinned height raster missing or invalid":"높이맵 미사용 · 자료 누락 또는 불일치",
            "raster_corridor_heuristic":"높이맵 기반 지형 비용 참고",
            "raster corridor proxy":"높이맵 기반 지형 비용 참고"}.get(raw,raw)

def _error_text(err):
    from json import JSONDecodeError
    if isinstance(err,JSONDecodeError):return "JSON 형식이 올바르지 않습니다."
    text=str(err)
    if text in _ERROR_KO:return _ERROR_KO[text]
    for prefix,ko in (("Unknown alias: ","알 수 없는 별칭: "),("Duplicate alias: ","중복 별칭: "),("Missing aliases: ","누락된 별칭: ")):
        if text.startswith(prefix):return ko+text[len(prefix):]
    if isinstance(err,OSError):return "로컬 파일을 읽거나 저장하지 못했습니다."
    return text

class AIRouteDialog(QDialog):
    def __init__(self,parent,db,current_root,current_index,*,preselected_ids=None,preselected_region=None,draft_order=None):
        super().__init__(parent)
        self.db=db
        self._preselected_ids=tuple(preselected_ids) if preselected_ids is not None else None
        self._preselected_region=preselected_region
        if self._preselected_ids is not None and (not self._preselected_ids or any(i not in db.poi_by_id or db.poi_by_id[i].area_id!=preselected_region for i in self._preselected_ids)):
            raise ValueError("선택 지점이 올바르지 않습니다. 같은 지역을 선택해 주세요.")
        self._draft_order=tuple(draft_order) if draft_order is not None else None
        if self._draft_order is not None and (len(self._draft_order)<2 or len(set(self._draft_order))!=len(self._draft_order) or self._preselected_ids is None or set(self._draft_order)!=set(self._preselected_ids)):
            raise ValueError("기존 경로와 선택 지점이 일치하지 않습니다.")
        self.draft_result=None
        self.current_root=current_root
        self.current_index=current_index
        self.saved_index=None
        self._context=None
        self._preview=None
        self._preview_kind=None
        self._effective_task=None
        self._terrain=None
        self._effective_flight=False
        self._terrain_status=""
        self._flight_override=None
        self._flight_compare=None
        from .ai_dialog_theme import apply_ai_theme
        apply_ai_theme(self)
        self.setWindowTitle("현재 경로 AI 순서 상담" if self._draft_order else "AI 경로 만들기")
        screen=self.screen()
        available=screen.availableGeometry() if screen else None
        self.setMinimumSize(560,420)
        self.resize(min(860,available.width()-30) if available else 860,
                    min(744,available.height()-40) if available else 744)
        outer=QVBoxLayout(self);outer.setContentsMargins(14,12,14,12);outer.setSpacing(8)
        heading=QLabel("현재 경로 AI 순서 상담" if self._draft_order else "AI 경로 만들기");heading.setObjectName("aiHeading");outer.addWidget(heading)
        intro=QLabel("지도 지점만 복사해 원하는 AI에서 동선을 제안받고, 여기에 응답을 붙여넣습니다. 계정·진행도·현재 위치는 전송하지 않습니다.")
        intro.setObjectName("aiMuted");intro.setWordWrap(True);outer.addWidget(intro)
        existing=len(current_index.get("entries",{})) if isinstance(current_index,dict) else 0
        catalog_note=QLabel(f"현재 목록 {existing:,}개 + 새 경로를 별도 목록으로 저장" if existing else "현재 선택한 경로 목록 없음 · 새 로컬 목록으로 저장")
        if self._draft_order:catalog_note.setText(f"현재 초안 {len(self._draft_order)}개 지점 · 기존 시작점 고정 · 적용 전에는 변경되지 않습니다.")
        catalog_note.setObjectName("aiMuted");catalog_note.setWordWrap(True);outer.addWidget(catalog_note)
        scroll=QScrollArea();self.scroll=scroll;scroll.setWidgetResizable(True);scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        content=QWidget();content.setObjectName("aiContent")
        flow=QVBoxLayout(content);flow.setContentsMargins(0,0,4,0);flow.setSpacing(8);flow.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
        scroll.setWidget(content);outer.addWidget(scroll,1)
        def card(title):
            frame=QFrame();frame.setObjectName("aiCard");frame.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Minimum)
            lay=QVBoxLayout(frame);lay.setContentsMargins(12,9,12,9);lay.setSpacing(6);lay.setSizeConstraint(QLayout.SizeConstraint.SetMinimumSize)
            label=QLabel(title);label.setObjectName("aiStepTitle");lay.addWidget(label)
            flow.addWidget(frame)
            return lay
        def field(label,widget):
            col=QVBoxLayout();col.setSpacing(3)
            text=QLabel(label);text.setObjectName("aiMuted");text.setBuddy(widget)
            col.addWidget(text);col.addWidget(widget)
            return col
        step=card("1. 지도 지점 선택")
        filters=QHBoxLayout();filters.setSpacing(8)
        self.region=QComboBox();self.category=QComboBox();self.query=QLineEdit()
        from .public_route_catalog_dialog import REGIONS,RouteSketch
        for aid,label in REGIONS.items():
            if aid in db.pois_by_area:self.region.addItem(label,aid)
        self.query.setPlaceholderText("예: 나이트폴, 채집 재료")
        filters.addLayout(field("지역",self.region),1);filters.addLayout(field("분류",self.category),1);filters.addLayout(field("이름 / 종 검색",self.query),2)
        step.addLayout(filters)
        self.count=QLabel();self.count.setObjectName("aiCount");self.count.setWordWrap(True);step.addWidget(self.count)
        self.flight=QCheckBox("지형 높낮이 참고 (최대 30 지점)");step.addWidget(self.flight)
        self.advanced_toggle=QToolButton();self.advanced_toggle.setText("고급 옵션 펼치기");self.advanced_toggle.setCheckable(True)
        self.advanced_toggle.setToolTip("일부 지점 선택, 구간 분리, 비행 지형 비용")
        step.addWidget(self.advanced_toggle,0,Qt.AlignmentFlag.AlignLeft)
        advanced=QWidget();adv=QVBoxLayout(advanced);adv.setContentsMargins(0,3,0,0);adv.setSpacing(4)
        self.subset=QCheckBox("일부 후보만 선택 허용")
        self.breaks=QCheckBox("독립 구간 분리 허용")
        opts=QHBoxLayout();opts.addWidget(self.subset);opts.addWidget(self.breaks);adv.addLayout(opts)
        from .flight_route_support import remembered_terrain
        self._terrain_folder=remembered_terrain()
        frow=QHBoxLayout();frow.setSpacing(6)
        self.flight_folder=QPushButton("지형 폴더 선택…")
        self.flight_folder.clicked.connect(self.choose_terrain)
        if self._terrain_folder:self.flight_folder.setToolTip(self._terrain_folder)
        self.flight_weight=QDoubleSpinBox();self.flight_weight.setRange(0,10);self.flight_weight.setValue(1)
        self.flight_clearance=QDoubleSpinBox();self.flight_clearance.setRange(0,100);self.flight_clearance.setValue(5);self.flight_clearance.setSuffix(" m")
        self.flight_folder.hide();self.flight_folder.setEnabled(False)
        frow.addLayout(field("상승 가중치",self.flight_weight),1);frow.addLayout(field("가정 여유",self.flight_clearance),1);adv.addLayout(frow)
        self.flight_note=QLabel("비행 비용은 가정치입니다. 실제 비행 가능성·충돌·이동 시간은 확인되지 않습니다.")
        self.flight_note.setObjectName("aiMuted");self.flight_note.setWordWrap(True);adv.addWidget(self.flight_note)
        if self._draft_order:
            self.subset.setEnabled(False);self.breaks.setEnabled(False)
            self.subset.setToolTip("현재 초안의 모든 지점을 유지합니다.")
            self.breaks.setToolTip("현재 초안의 단일 경로를 유지합니다.")
        step.addWidget(advanced);advanced.hide()
        self.advanced_toggle.toggled.connect(lambda on:(advanced.setVisible(on),self.advanced_toggle.setText("고급 옵션 접기" if on else "고급 옵션 펼치기")))
        step=card("2. 원하는 동선 요청")
        self.title=QLineEdit("AI 제안 경로");self.title.setMaxLength(120);step.addLayout(field("경로 이름",self.title))
        self.task=QPlainTextEdit();self.task.setPlaceholderText("예: 가까운 지점부터 방문하는 동선")
        self.task.setPlainText("선택한 지점 모두 한 번씩 방문하는 추천 동선을 만들어 주세요.")
        if self._draft_order:self.task.setPlainText("현재 추천 순서를 검토하고 더 효율적인 방문 순서를 제안해 주세요.")
        self.task.setFixedHeight(64);self.task.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed);step.addLayout(field("AI에게 요청할 내용",self.task))
        copyrow=QHBoxLayout()
        self.copy=QPushButton("AI용 프롬프트 복사");self.copy.setObjectName("aiPrimary");self.copy.clicked.connect(self.copy_prompt)
        self.copy_hint=QLabel("복사 후 원하는 AI에 붙여넣으세요.");self.copy_hint.setObjectName("aiMuted");self.copy_hint.setWordWrap(True)
        copyrow.addWidget(self.copy);copyrow.addWidget(self.copy_hint,1);step.addLayout(copyrow)
        self.prompt_toggle=QToolButton();self.prompt_toggle.setText("복사된 프롬프트 보기");self.prompt_toggle.setCheckable(True)
        self.prompt_toggle.setEnabled(False);step.addWidget(self.prompt_toggle,0,Qt.AlignmentFlag.AlignLeft)
        self.prompt=QPlainTextEdit();self.prompt.setReadOnly(True);self.prompt.setFixedHeight(100)
        step.addWidget(self.prompt);self.prompt.hide()
        self.prompt_toggle.toggled.connect(lambda on:(self.prompt.setVisible(on),self.prompt_toggle.setText("프롬프트 접기" if on else "복사된 프롬프트 보기")))
        step=card("3. AI 응답 붙여넣기")
        self.response=QPlainTextEdit();self.response.setPlaceholderText("AI 응답 전체 또는 CTX / ROUTE 두 줄을 붙여넣으세요.")
        self.response.setFixedHeight(68);step.addWidget(self.response)
        row=QHBoxLayout()
        self.preview_button=QPushButton("응답 검증 및 미리보기");self.preview_button.setObjectName("aiPrimary")
        self.preview_button.clicked.connect(self.preview);self.preview_button.setEnabled(False);row.addWidget(self.preview_button,2)
        self.mcp_preview_button=QPushButton("MCP 초안 검증");self.mcp_preview_button.setToolTip("MCP로 만든 로컬 JSON 초안을 직접 붙여넣을 때 사용")
        self.mcp_preview_button.clicked.connect(self.preview_mcp);row.addWidget(self.mcp_preview_button,1);step.addLayout(row)
        step=card("4. 경로 미리보기")
        self.status=QLabel("먼저 필터를 선택하고 프롬프트를 복사하세요.")
        self.status.setObjectName("aiStatus");self.status.setTextFormat(Qt.TextFormat.PlainText);self.status.setWordWrap(True);step.addWidget(self.status)
        self.sketch=RouteSketch();self.sketch.setMinimumHeight(112);self.sketch.setFixedHeight(124);step.addWidget(self.sketch)
        flow.addStretch(1)
        buttons=QHBoxLayout()
        note=QLabel("저장은 새 로컬 목록에만 적용됩니다.");note.setObjectName("aiMuted");note.setWordWrap(True)
        buttons.addWidget(note,1)
        self.save=QPushButton("새 경로 목록에 저장");self.save.setObjectName("aiPrimary");self.save.setEnabled(False);self.save.clicked.connect(self.save_route)
        if self._draft_order:
            self.title.setEnabled(False)
            note.setText("현재 경로에 순서만 적용합니다. 저장과 안내 시작은 원래 화면에서 합니다.")
            self.save.setText("현재 경로에 적용")
        close=QPushButton("취소 (기존 유지)" if self._draft_order else "닫기");close.clicked.connect(self.reject)
        buttons.addWidget(self.save);buttons.addWidget(close);outer.addLayout(buttons)
        if self._preselected_ids is not None:
            region_index=self.region.findData(self._preselected_region)
            if region_index>=0:self.region.setCurrentIndex(region_index)
            self.region.setEnabled(False);self.category.setEnabled(False);self.query.setEnabled(False)
            self.query.setText("추천 경로에서 선택한 지점 고정")
        self.region.currentIndexChanged.connect(self._region_changed)
        self.category.currentIndexChanged.connect(self._filter_changed)
        self.query.textChanged.connect(self._filter_changed)
        self.task.textChanged.connect(self._invalidate)
        self.subset.toggled.connect(self._invalidate);self.breaks.toggled.connect(self._invalidate)
        self.flight.toggled.connect(self._filter_changed)
        self.flight_weight.valueChanged.connect(self._invalidate)
        self.flight_clearance.valueChanged.connect(self._invalidate)
        self.title.textChanged.connect(self._invalidate_preview)
        self.response.textChanged.connect(self._invalidate_preview)
        self._region_changed()
    def _pois(self):
        aid=self.region.currentData()
        if aid is None:return []
        if self._preselected_ids is not None:
            return [self.db.poi_by_id[i] for i in self._preselected_ids if i in self.db.poi_by_id and self.db.poi_by_id[i].area_id==aid]
        return select_candidates(self.db.pois_by_area.get(aid,[]),aid,self.category.currentData() or "",self.query.text())
    def _region_changed(self,*_):
        aid=self.region.currentData()
        from .ui_text_ko import point_category_label
        from .localization_ko import category_label
        from .database import GROUP_META
        import re
        cats={}
        for p in self.db.pois_by_area.get(aid,[]):
            label=point_category_label(p)
            if not label or label=="미확인 분류":
                group=GROUP_META.get(getattr(p,"group_id",""),{})
                resolved=category_label(group.get("label",""))
                label=resolved if resolved and not re.search(r"[㐀-鿿]",resolved) else f"미확인 분류 ({p.category})"
            cats.setdefault(p.category,label)
        self.category.blockSignals(True);self.category.clear();self.category.addItem("모든 분류","")
        for key,label in sorted(cats.items(),key=lambda x:(x[1],x[0])):self.category.addItem(label,key)
        self.category.blockSignals(False);self._filter_changed()
    def choose_terrain(self):
        folder=QFileDialog.getExistingDirectory(self,"로컬 지형 자료 폴더 선택",self._terrain_folder)
        if folder:
            self._terrain_folder=folder
            self.flight_folder.setToolTip(folder)
            self._invalidate()
    def _filter_changed(self,*_):
        n=len(self._pois());limit=30 if self.flight.isChecked() else MAX_CANDIDATES
        self.count.setText(f"후보 {n:,}개 · 최대 {limit}개 (자동 생략 없음)")
        self.flight.setEnabled(n<=30 or self.flight.isChecked())
        self.copy.setEnabled(1<=n<=limit)
        self._invalidate()
        if n==0:self.copy_hint.setText("조건에 맞는 지점이 없습니다.")
        elif n>limit:self.copy_hint.setText("필터로 지점을 더 좁혀 주세요.")
        elif n==1:self.copy_hint.setText("지점 1개는 순서 비교 없이 안내만 가능합니다.")
        else:self.copy_hint.setText("복사 후 원하는 AI에 붙여넣으세요.")
        for w in (self.flight_weight,self.flight_clearance):w.setEnabled(self.flight.isChecked())
    def _invalidate(self,*_):
        if self._context is not None:self.copy_hint.setText("설정이 변경되었습니다. 다시 복사해 주세요.")
        self.prompt_toggle.setChecked(False);self.prompt_toggle.setEnabled(False)
        self._context=None;self._effective_task=None;self._terrain=None;self._effective_flight=False;self.prompt.clear();self.preview_button.setEnabled(False);self._invalidate_preview()
    def _invalidate_preview(self,*_):
        self._preview=None;self._preview_kind=None;self._flight_override=None;self._flight_compare=None;self.save.setEnabled(False);self.sketch.clear()
        self.status.setText("응답 검증이 필요합니다." if self._context else "먼저 프롬프트를 복사하세요.")
    def copy_prompt(self):
        try:
            task=self.task.toPlainText()
            if self._draft_order:
                by={p.id:f"A{i:03d}" for i,p in enumerate(sorted(self._pois(),key=lambda p:p.id),1)}
                prior=" ".join(by[pid] for pid in self._draft_order)
                task+=f"\n현재 방문 순서: {prior}. 첫 지점 {by[self._draft_order[0]]} 고정, 나머지 순서만 개선. 모든 지점 정확히 한 번, 구간 분리 금지. 개선이 없으면 기존 순서 유지."
            self._terrain=None;self._terrain_status="";self._effective_flight=False
            if self.flight.isChecked():
                from .flight_route_support import load_terrain,extra_prompt
                self._terrain,self._terrain_status=load_terrain(self._terrain_folder,self.region.currentData())
                self._effective_flight=self._terrain is not None
                if self._effective_flight:task+=f"\n지형 높낮이 참고: 상승 가중치 {self.flight_weight.value():g}, 가정 여유 {self.flight_clearance.value():g}m. 실제 이동 가능성/시간 아님."
                else:
                    self._terrain_status="높이 지도 없음 · 직선거리 기준"
                    task+="\n높이 지도 없음. 직선거리만 참고하세요."
            prompt,ctx=make_prompt(self._pois(),self.region.currentData(),task,
                                   allow_subset=self.subset.isChecked(),allow_breaks=self.breaks.isChecked())
            if self._effective_flight:
                prompt=extra_prompt(prompt,self._pois(),terrain=self._terrain,weight=self.flight_weight.value(),clearance=self.flight_clearance.value())
        except (ValueError,TypeError,OverflowError) as err:
            self.status.setText(_error_text(err));self.copy_hint.setText(_error_text(err));return
        self._context=ctx;self._effective_task=task;self._invalidate_preview()
        self.prompt.setPlainText(prompt);QApplication.clipboard().setText(prompt)
        self.prompt_toggle.setEnabled(True);self.copy_hint.setText(f"{len(prompt):,}자 복사 완료")
        self.preview_button.setEnabled(True)
        self.status.setText(f"{len(prompt):,}자 복사 완료. 원하는 AI에 직접 붙여넣으세요. "+_terrain_label(self._terrain_status))
    def _validated(self,now=None):
        if self._context is None:raise ValueError("먼저 프롬프트를 다시 복사해 주세요.")
        aid=self.region.currentData()
        kwargs=dict(pois=self._pois(),region=aid,expected_context=self._context,poi_by_id=self.db.poi_by_id,
              area=self.db.areas.get(aid),in_bounds=native_point_in_bounds,title=self.title.text(),task=self._effective_task,
              allow_subset=self.subset.isChecked(),allow_breaks=self.breaks.isChecked(),now=now)
        original=preview_response(self.response.toPlainText(),**kwargs)
        self._check_draft(original)
        if self._flight_override is None:return original
        old_ids,old_breaks,order=self._flight_override
        if original["ids"]!=old_ids or original["route"]["provenance"]["break_before"]!=old_breaks:
            raise ValueError("AI route changed; preview again")
        by={p.id:f"A{i:03d}" for i,p in enumerate(sorted(self._pois(),key=lambda p:p.id),1)}
        tokens=[]
        for i,pid in enumerate(order):
            if i in old_breaks:tokens.append("|")
            tokens.append(by[pid])
        result=preview_response("CTX: "+self._context[:16]+"\nROUTE: "+" ".join(tokens),**kwargs)
        self._check_draft(result)
        return result
    def preview(self):
        self._invalidate_preview()
        try:
            r=self._validated()
            if self._effective_flight:
                from .flight_route_support import compare_order
                breaks=r["route"]["provenance"]["break_before"]
                self._flight_compare=compare_order(self._pois(),r["ids"],breaks,terrain=self._terrain,
                       weight=self.flight_weight.value(),clearance=self.flight_clearance.value())
                c=self._flight_compare
                fmt=lambda x:"미확인" if x is None else f"{x:,.1f}"
                summary=f"{_terrain_label(c['terrain_status'])} · AI 비용 {fmt(c['ai_cost'])} / 로컬 비용 {fmt(c['local_cost'])}\n비용은 미터 환산 가정치이며 실제 이동 시간이나 안전 보장이 아닙니다. 각 구간 시작·지점·구간은 유지됩니다."
                peaks=[x["max_ground_y"] for x in c["legs"] if x["max_ground_y"] is not None]
                required=[x["required_height_proxy"] for x in c["legs"] if x["required_height_proxy"] is not None]
                grades=[abs(x["ground_endpoint_grade"]) for x in c["legs"] if x["ground_endpoint_grade"] is not None]
                if peaks and required:
                    summary+=f"\n로컬 지형 자료의 최고점 {max(peaks):.1f}m · 필요 비행 높이 추정치 {max(required):.1f}m"
                    if grades:summary+=f" · 양 끝 지면 경사 절댓값 최대 {max(grades)*100:.1f}%"
                if c["order"] is not None and c["order"]!=r["ids"]:
                    msg=QMessageBox(self);msg.setWindowTitle("비행 순서 비교");msg.setTextFormat(Qt.TextFormat.PlainText);msg.setText(summary)
                    orig=msg.addButton("AI 순서 유지",QMessageBox.ButtonRole.RejectRole)
                    local=msg.addButton("로컬 순서 선택",QMessageBox.ButtonRole.AcceptRole)
                    msg.setDefaultButton(orig);msg.exec()
                    if msg.clickedButton()==local:
                        self._flight_override=(list(r["ids"]),list(breaks),c["order"])
                        r=self._validated()
                elif c["order"] is None:
                    summary+="\n완전한 지형 경로를 확인하지 못했습니다. AI 순서는 미검증 직선 안내로만 보존됩니다."
            else:summary=""
            entry=rc.validate(r["route"])
        except (ValueError,TypeError,KeyError,OverflowError) as err:
            self.status.setText(_error_text(err));self.scroll.ensureWidgetVisible(self.status,4,8);return
        self._preview_kind="ai"
        self._show_preview(r,entry,len(self._pois()))
        if summary:self.status.setText(self.status.text()+"\n"+summary)
    def _check_draft(self,result):
        if self._draft_order is None:return
        ids=result["ids"]
        if result["route"]["region"]!=self._preselected_region or len(ids)!=len(self._draft_order) or set(ids)!=set(self._draft_order) or ids[0]!=self._draft_order[0] or result["strokes"]!=1:
            raise ValueError("현재 경로의 모든 지점과 시작점을 유지하고, 방문 순서만 변경해 주세요.")
    def _validated_mcp(self,now=None):
        from .mcp_draft import preview_draft
        r=preview_draft(self.response.toPlainText(),self.db.poi_by_id,self.db.areas,native_point_in_bounds,now=now)
        self._check_draft(r)
        return r
    def preview_mcp(self):
        self._invalidate_preview()
        try:
            r=self._validated_mcp()
            entry=rc.validate(r["route"])
        except (ValueError,TypeError,KeyError,OverflowError) as err:
            self.status.setText(_error_text(err));self.scroll.ensureWidgetVisible(self.status,4,8);return
        self._preview_kind="mcp"
        self._show_preview(r,entry,len(r["ids"]))
    def _show_preview(self,r,entry,total):
        self._preview=r
        self.sketch.set_route(r["route"],entry)
        self.status.setText(f'{r["route"]["name"]} · {len(r["ids"])} / {total}개 지점 · {r["strokes"]}개 구간 · 구간 내 직선거리 합계 약 {r["distance"]:,.0f}m\n'+
                            "→ ".join(r["labels"][:12])+(" …" if len(r["labels"])>12 else "")+
                            "\n실제 이동 가능한 최단 경로는 검증되지 않았습니다. 완료 체크 연동 없음.")
        if self._draft_order is not None:
            import math
            prior=[self.db.poi_by_id[i] for i in self._draft_order]
            previous=sum(math.hypot(b.world_x-a.world_x,b.world_z-a.world_z) for a,b in zip(prior,prior[1:]))
            delta=r["distance"]-previous
            change="동일" if abs(delta)<0.05 else f"{abs(delta):,.1f}m "+("증가" if delta>0 else "감소")
            self.status.setText(self.status.text()+f"\n직선거리 비교: 기존 {previous:,.1f}m → 제안 {r['distance']:,.1f}m ({change}). 지형 비용·실제 이동시간 비교는 아님.")
        self.save.setEnabled(True)
        self.scroll.ensureWidgetVisible(self.sketch,4,6)
    def save_route(self):
        if self._preview is None:return
        try:
            now=self._preview["route"]["provenance"]["retrieved_at"]
            r=self._validated_mcp(now) if self._preview_kind=="mcp" else self._validated(now)
            if r!=self._preview:raise ValueError("Preview changed; validate again")
            self._check_draft(r)
            if self._draft_order is not None:
                self.draft_result={"ids":list(r["ids"]),"kind":self._preview_kind}
                self.accept();return
            if self._preview_kind=="ai" and self._flight_compare is not None:
                r["route"]["provenance"]["flight_advisory"]={
                    "terrain_status":self._flight_compare["terrain_status"],
                    "weight":self.flight_weight.value(),"clearance_assumption_m":self.flight_clearance.value(),
                    "ai_cost":self._flight_compare["ai_cost"],"local_cost":self._flight_compare["local_cost"],
                    "local_order_chosen":self._flight_override is not None,
                    "original_ai_ids":self._flight_override[0] if self._flight_override is not None else r["ids"],
                    "terrain_revisions":sorted({leg["terrain_revision"] for leg in self._flight_compare["legs"] if leg.get("terrain_revision")}),
                    "verified_travel":False,"note":"Advisory order only; not ETA, collision or flight clearance proof."}
            changes=preview_changes(self.current_index,[r["route"]])
            if not (changes["add"] or changes["revised"]):raise ValueError("Already exists or conflicting identity; existing route retained")
        except (ValueError,TypeError,KeyError,OverflowError) as err:
            self.status.setText(_error_text(err));self.scroll.ensureWidgetVisible(self.status,4,8);return
        msg=QMessageBox(self);msg.setWindowTitle("AI 제안 경로 저장")
        msg.setIcon(QMessageBox.Icon.Question);msg.setTextFormat(Qt.TextFormat.PlainText)
        msg.setText("선택한 순서 그대로 기존 목록과 함께 새 로컬 경로 목록에 저장합니다. 원래 목록·현재 안내·완료 기록은 변경하지 않습니다.")
        msg.setStandardButtons(QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.Cancel)
        msg.setDefaultButton(QMessageBox.StandardButton.Cancel)
        if msg.exec()!=QMessageBox.StandardButton.Yes:return
        folder=QFileDialog.getExistingDirectory(self,"새 로컬 경로 목록 저장 폴더")
        if not folder:return
        try:
            self.saved_index=save_snapshot(folder,self.current_root,self.current_index,[r["route"]],expected=changes)
        except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:
            self.status.setText(_error_text(err));self.scroll.ensureWidgetVisible(self.status,4,8);return
        self.accept()
