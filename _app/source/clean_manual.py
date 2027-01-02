"""Clean-source manual installation. Local verified input only, never official updater."""
from __future__ import annotations
import argparse,hashlib,json,os,re,shutil,stat,sys,tempfile
from pathlib import Path,PurePosixPath
from scripts.local_asset_import import Entry,_verify_stream
ROOT=Path(__file__).resolve().parent
PINS="scripts/manual_resource_pins.json"
MANIFEST="clean-source-manifest.json"
RECEIPT=".staratlas-clean-manual.json"
OPTIONAL_TRANSLATIONS={"ap_map_overlay/static/localized_"+n+"_ko.json" for n in ("exhaustive_map","names","poi_names")}
OPTIONAL_ROUTES={'raw_apbm/assets/routes/gzhzr-fls-1-full.apbroute.json', 'raw_apbm/assets/routes/gzhzr-fls-2-mini.apbroute.json', 'raw_apbm/assets/routes/gzhzr-fls-3-boss.apbroute.json', 'raw_apbm/assets/routes/gzhzr-xysg-1-full.apbroute.json', 'raw_apbm/assets/routes/gzhzr-xysg-2-mini.apbroute.json', 'raw_apbm/assets/routes/gzhzr-xysg-3-boss.apbroute.json', 'raw_apbm/assets/routes/gzhzr-xysg-4-butterfly-bat.apbroute.json'}
OPTIONAL=OPTIONAL_TRANSLATIONS|OPTIONAL_ROUTES
PUBLIC_UI = frozenset(('ap_map_overlay/static/assets/ai_check.svg', 'ap_map_overlay/static/assets/ai_chevron_down.svg', 'ap_map_overlay/static/assets/ai_chevron_up.svg'))
MAX=512*1024**2
class ImportErrorLocal(ValueError):pass
def require(v,m):
    if not v:raise ImportErrorLocal(m)
def plain(p):
    try:info=p.lstat()
    except FileNotFoundError:return True
    return (not stat.S_ISLNK(info.st_mode) and not getattr(info,"st_file_attributes",0)&0x400
            and (not stat.S_ISREG(info.st_mode) or info.st_nlink==1))
def chain(p):
    p=Path(os.path.abspath(p))
    require(all(plain(x) for x in reversed((p,*p.parents))),"연결된 폴더/파일은 사용할 수 없습니다.")
    return p
def relpath(s):
    require(isinstance(s,str) and 0<len(s)<=512,"잘못된 파일 경로")
    parts=s.split("/")
    require(all(x not in ("",".","..") and not x.endswith(("."," ")) and not any(ord(c)<32 or c in '\\:<>"|?*' for c in x) and not re.fullmatch(r"(?i)(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?",x) for x in parts),"잘못된 파일 경로")
    return PurePosixPath(s)
def safe(root,rel):
    p=root
    for x in rel.parts:
        p=p/x
        require(plain(p),"링크 파일 거부: "+str(rel))
    require(p.resolve().is_relative_to(root.resolve()),"외부 파일 경로 거부")
    return p
def bounded_json_bytes(p):
    p=chain(p)
    with p.open("rb") as f:b=f.read(2*1024*1024+1)
    require(len(b)<=2*1024*1024,"목록 파일 크기 초과")
    return b
def json_file(p):
    return json.loads(bounded_json_bytes(p))
def parse_rows(obj,resources=False):
    rows=obj["files"];seen=set();out=[];total=0
    require(isinstance(rows,list) and 0<len(rows)<=2000,"잘못된 파일 목록")
    for row in rows:
        p=relpath(row["path"]);k=str(p);n=row["size"];h=row["sha256"]
        require(k.casefold() not in seen and type(n)==int and 0<=n<=MAX and isinstance(h,str) and re.fullmatch(r"[0-9a-f]{64}",h),"중복/잘못된 파일 정보")
        if resources:
            require((k.startswith(("raw_apbm/","native_atlas/","ap_map_overlay/static/assets/")) or k in OPTIONAL) and k not in PUBLIC_UI,"허용되지 않는 지도 자료: "+k)
            require(type(row["required"]) is bool and row["required"]==(k not in OPTIONAL) and n>0,"잘못된 필수 자료 분류")
        else:
            require((k in PUBLIC_UI or not k.startswith(("raw_apbm/","native_atlas/","ap_map_overlay/static/assets/","ap_map_overlay/static/localized_","state/",".git/"))) and not any(x.startswith(".") for x in p.parts) and k!="ap_map_overlay/launcher_payload.py","검토 범위 밖 소스")
            require(p.suffix.lower() in (".py",".cs",".md",".txt",".js",".html",".css",".json",".toml",".yaml",".yml",".cmd") or k=="LICENSE" or k in PUBLIC_UI,"소스 파일 형식 거부")
        total+=n;require(total<=MAX,"총 파일 크기 초과")
        seen.add(k.casefold());out.append((Entry(p,n,h),row.get("required",True)))
    return out
def resources(root):
    o=json_file(root/PINS)
    require(o["schema"]=="staratlas-manual-local-resources-v1","지원하지 않는 자료 목록")
    return parse_rows(o,True)
def source_rows(manifest):
    return parse_source_manifest(bounded_json_bytes(manifest))
def parse_source_manifest(raw):
    o=json.loads(raw)
    require(o["schema"]=="staratlas-clean-source-v1" and o["update_policy"]=="manual","지원하지 않는 소스 목록")
    return o,parse_rows(o)
def copy_exact(p,entry,dest=None,normalize=False):
    require(p.is_file(),"파일 없음: "+str(entry.path))
    if normalize:
        with p.open("rb") as inp:
            if dest is None:_verify_stream(inp,entry)
            else:
                dest.parent.mkdir(parents=True,exist_ok=True)
                with dest.open("xb") as f:_verify_stream(inp,entry,f)
    else:
        h=hashlib.sha256();n=0
        if dest is not None:dest.parent.mkdir(parents=True,exist_ok=True)
        with p.open("rb") as inp:
            out=dest.open("xb") if dest is not None else None
            try:
                for b in iter(lambda:inp.read(1024*1024),b""):
                    n+=len(b);require(n<=entry.size,"크기 불일치: "+str(entry.path));h.update(b)
                    if out:out.write(b)
            finally:
                if out:out.close()
        require((n,h.hexdigest())==(entry.size,entry.sha256),"해시 불일치: "+str(entry.path))
MAX_WRAPPER_ENTRIES=128
class FolderSelectionError(ImportErrorLocal):
    def __init__(self,code,message):
        super().__init__(message);self.code=code

def select_root(source,rows):
    # Only selected directory, direct _internal, immediate child/_internal.
    # A partial resource-bearing candidate also counts for ambiguity.
    try:
        source=chain(source)
        if not source.is_dir():raise FolderSelectionError("wrong_folder",'원본 StarAtlas v1.2.0 자료가 없습니다. 압축을 푼 원본 폴더, 그 안의 프로그램 폴더 또는 _internal을 선택하세요. 다시 실행하면 준비된 실행 환경을 재사용합니다.')
        candidates=[source,source/"_internal"]
        with os.scandir(source) as entries:
            for i,entry in enumerate(entries):
                if i>=MAX_WRAPPER_ENTRIES:raise FolderSelectionError("too_many_entries",'선택한 폴더가 너무 넓습니다. 원본 프로그램 폴더 또는 _internal을 직접 선택하세요.')
                child=Path(entry.path)
                if child.name.casefold()=="_internal" or not plain(child) or not entry.is_dir(follow_symlinks=False):continue
                candidates.append(child/"_internal")
        matches=[]
        for r in sorted(candidates,key=lambda p:str(p).casefold()):
            if not all(plain(x) for x in reversed((r,*r.parents))) or not r.is_dir():continue
            if any(safe(r,e.path).is_file() for e,required in rows if required):matches.append(r)
        if not matches:raise FolderSelectionError("wrong_folder",'원본 StarAtlas v1.2.0 자료가 없습니다. 압축을 푼 원본 폴더, 그 안의 프로그램 폴더 또는 _internal을 선택하세요. 다시 실행하면 준비된 실행 환경을 재사용합니다.')
        if len(matches)!=1:raise FolderSelectionError("ambiguous_folder",'자료 폴더가 여러 개입니다. 원하는 원본의 _internal 폴더 하나를 직접 선택하세요.')
        return matches[0]
    except FolderSelectionError:raise
    except (ValueError,OSError) as err:
        raise FolderSelectionError("unreadable_folder",'선택한 폴더를 읽을 수 없습니다. 연결 폴더가 아닌 원본 폴더를 선택하세요.') from err
def inspect(source,rows,cancel=lambda:None):
    root=select_root(source,rows);found=[];missing=[];bad=[];optional=[];optional_bad=[]
    for e,required in rows:
        cancel()
        try:
            p=safe(root,e.path)
            if not p.exists():
                (missing if required else optional).append(str(e.path));continue
            copy_exact(p,e,normalize=True);found.append(e)
        except (ValueError,OSError) as err:
            (bad if required else optional_bad).append({"path":str(e.path),"reason":("read_error" if isinstance(err,OSError) else str(err)[:240])})
    return root,found,dict(missing=missing,invalid=bad,optional_missing=optional,optional_invalid=optional_bad)
def format_optional(r):
    missing=r["optional_missing"];invalid=r.get("optional_invalid",[])
    mt=[p for p in missing if p in OPTIONAL_TRANSLATIONS];bt=[x for x in invalid if x["path"] in OPTIONAL_TRANSLATIONS]
    mr=[p for p in missing if p in OPTIONAL_ROUTES];br=[x for x in invalid if x["path"] in OPTIONAL_ROUTES]
    lines=[f"선택 번역표 없음: {len(mt)}개 · 불일치/읽기 불가: {len(bt)}개"]
    if mt or bt:lines.append("해당 번역표는 가져오지 않았습니다. 원본 이름과 일반 한국어 분류를 사용합니다.")
    lines += ["선택 번역표 없음: "+p for p in mt]+["선택 번역표 제외: "+x["path"]+" — "+x["reason"] for x in bt]
    lines.append(f"선택 제작자 경로 없음: {len(mr)}개 · 불일치/읽기 불가: {len(br)}개")
    if mr or br:lines.append("해당 제작자 경로는 가져오지 않았습니다. 지도에서 직접 경로를 만들 수 있습니다.")
    lines += ["선택 경로 없음: "+p for p in mr]+["선택 경로 제외: "+x["path"]+" — "+x["reason"] for x in br]
    return "\n".join(lines)
def format_report(r):
    lines=['원본 자료 일부가 없거나 버전이 다릅니다. 원본 v1.2.0 폴더를 다시 선택하세요. 준비된 실행 환경은 재사용합니다.',f"\n\ud544\uc218 \ub204\ub77d: {len(r['missing'])} / \ud544\uc218 \ubd88\uc77c\uce58: {len(r['invalid'])}"]
    lines+=["\ub204\ub77d: "+p for p in r["missing"][:12]]+["\ubd88\uc77c\uce58: "+x["path"] for x in r["invalid"][:12]]
    return "\n".join(lines)
def receipt_paths(values):
    require(isinstance(values,list) and all(isinstance(p,str) for p in values),"자료 확인 정보 형식 불일치")
    paths=set(values)
    require(len(paths)==len(values),"중복 자료 확인 정보")
    return paths
def receipt_invalid(values):
    require(isinstance(values,list) and all(isinstance(x,dict) and isinstance(x.get("path"),str) and isinstance(x.get("reason"),str) and 0<len(x["reason"])<=240 for x in values),"선택 번역표 제외 정보 불일치")
    return receipt_paths([x["path"] for x in values])
def install(code_root,source,dest,manifest,*,authorized=False,status=None,cancel=lambda:None):
    require(authorized,"직접 사용할 권리가 있는 자료만 가져올 수 있습니다. 확인이 필요합니다.")
    code_root=chain(code_root);source=chain(source);dest=chain(dest);manifest=chain(manifest)
    require(not dest.exists() and dest.parent.is_dir(),"새 설치 폴더를 선택하세요. 기존 폴더는 덮어쓰지 않습니다.")
    require(not any(dest.is_relative_to(p) or p.is_relative_to(dest) for p in (code_root,source)),"원본/설치 폴더를 분리하세요.")
    manifest_raw=bounded_json_bytes(manifest)
    m,code=parse_source_manifest(manifest_raw);rows=resources(code_root)
    require(not {str(e.path) for e,_ in code}&{str(e.path) for e,_ in rows},"소스와 자료 경로 충돌")
    require(PINS in {str(e.path) for e,_ in code} and "clean_manual.py" in {str(e.path) for e,_ in code},"필수 소스 목록 누락")
    if status:status("verify_started")
    cancel()
    root,found,report=inspect(source,rows,cancel)
    if status:status("verify_finished",missing=len(report["missing"]),invalid=len(report["invalid"]),found=len(found))
    require(not report["missing"] and not report["invalid"],format_report(report))
    require(shutil.disk_usage(dest.parent).free>=sum(e.size for e in found)+sum(e.size for e,_ in code)+1024**2,"저장 공간 부족")
    if status:status("copy_started")
    stage=Path(tempfile.mkdtemp(prefix=".staratlas-manual-",dir=dest.parent))
    try:
        for e,_ in code:
            cancel();copy_exact(safe(code_root,e.path),e,stage/e.path)
        for e in found:
            cancel();copy_exact(safe(root,e.path),e,stage/e.path,normalize=True)
        # Preserve the same bounded, parsed manifest bytes. The portable
        # launcher pins their SHA256, including formatting and line endings.
        with (stage/MANIFEST).open("xb") as f:f.write(manifest_raw)
        receipt={"schema":"staratlas-clean-manual-v1","update_policy":"manual","source_commit":m["commit"],"resources":[str(e.path) for e in found],"optional_missing":report["optional_missing"],"optional_invalid":report["optional_invalid"]}
        (stage/RECEIPT).write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding="utf8")
        # This local-only runtime choice is never part of the source archive.
        (stage/".manual-python-path.txt").write_text(str(Path(sys.executable).absolute()),encoding="utf8")
        if status:status("validate_started")
        validate(stage)
        cancel()
        require(not dest.exists(),"설치 폴더가 이미 존재합니다.")
        stage.rename(dest)
        if status:status("installed")
        return receipt
    finally:
        if stage.exists() and stage.parent==dest.parent and stage.name.startswith(".staratlas-manual-") and plain(stage):shutil.rmtree(stage)
def validate(root):
    root=chain(root);m,code=source_rows(root/MANIFEST);r=json_file(root/RECEIPT)
    require(r["schema"]=="staratlas-clean-manual-v1" and r["update_policy"]=="manual" and r["source_commit"]==m["commit"],"수동 설치 확인 정보 불일치")
    require(not any((root/p).exists() for p in ("active-version.json",".staratlas-portable.json","BUILD_PROVENANCE.json","staratlas-versions")),"공식 설치 폴더에서는 수동 설치를 실행하지 않습니다.")
    for e,_ in code:copy_exact(safe(root,e.path),e)
    rows=resources(root);required={str(e.path) for e,k in rows if k};expected={str(e.path) for e,_ in rows}
    seen=receipt_paths(r["resources"]);missing=receipt_paths(r["optional_missing"])
    invalid=receipt_invalid(r.get("optional_invalid",[]))
    require(required<=seen<=expected and not (missing&invalid) and (missing|invalid)==expected-seen,"자료 확인 정보 불일치")
    for e,_ in rows:
        p=safe(root,e.path)
        if str(e.path) in seen:copy_exact(p,e)
        else:require(not p.exists(),"검증되지 않은 선택 자료: "+str(e.path))
    for p in (root/"ap_map_overlay/static").glob("localized_*.json"):
        require(p.relative_to(root).as_posix() in seen and plain(p),"검증되지 않은 번역표")
    # Unknown files in asset namespaces are not silently loaded by glob().
    for name in ("raw_apbm","native_atlas","ap_map_overlay/static/assets"):
        base=root/name
        if base.exists():
            for p in base.rglob("*"):
                require(plain(p),"연결 자료 거부")
                if p.is_file():require(p.relative_to(root).as_posix() in seen or p.relative_to(root).as_posix() in (PUBLIC_UI & {str(e.path) for e,_ in code}),"검증되지 않은 자료: "+p.relative_to(root).as_posix())
    return r
def missing_dialog(message):
    from PyQt6.QtWidgets import QDialog,QVBoxLayout,QLabel,QPlainTextEdit,QPushButton
    d=QDialog();d.setWindowTitle("StarAtlas 자료 확인");d.resize(680,420)
    l=QVBoxLayout(d);h=QLabel('지도 자료를 준비하지 못했습니다. 아래 안내를 확인하세요. 원본과 기존 기록은 변경하지 않았습니다.');h.setWordWrap(True);l.addWidget(h)
    t=QPlainTextEdit(message);t.setReadOnly(True);t.setAccessibleName("누락 및 불일치 파일 목록");l.addWidget(t)
    b=QPushButton("닫기");b.clicked.connect(d.accept);l.addWidget(b)
    return d
class SetupStatus:
    EVENTS=frozenset(("setup_started","consent_cancelled","original_download_chosen","original_manual_chosen","original_download_started","original_local_archive","original_extract_started","original_extract_finished","original_cancelled","original_failed","picker_initial_ready","picker_initial_unavailable","folder_picker_open","folder_cancelled","folder_selected","existing_preserved","verify_started","verify_finished","copy_started","validate_started","installed","wrong_folder","ambiguous_folder","too_many_entries","unreadable_folder","validation_failed","import_failed"))
    def __init__(self,work):self.work=work
    def __call__(self,event,*,reset=False,**counts):
        if event not in self.EVENTS or set(counts)-{"missing","invalid","found"} or any(type(v) is not int or v<0 for v in counts.values()):return
        try:
            work=chain(self.work);work.mkdir(exist_ok=True)
            p=work/"setup-status.log"
            if not plain(p):return
            with p.open("w" if reset else "a",encoding="utf8",newline="\n") as f:f.write(json.dumps({"stage":event,**counts},ensure_ascii=True)+"\n")
        except (OSError,ValueError):pass

def setup_gui():
    from PyQt6.QtWidgets import QApplication,QFileDialog,QMessageBox
    app=QApplication.instance() or QApplication([])
    dest=ROOT.parent/"StarAtlas-Manual"
    status=SetupStatus(ROOT.parent.parent/"_work")
    status("setup_started",reset=True)
    from original_archive import install_official,OriginalError,Cancelled
    import threading
    if dest.exists():
        status("existing_preserved")
        missing_dialog("이미 준비된 자료가 있습니다. 기존 자료와 기록을 덮어쓰지 않습니다.").exec();return 1
    choice=QMessageBox()
    choice.setWindowTitle("StarAtlas 지도 자료 준비")
    choice.setText("직접 사용할 권리가 있는 원본 StarAtlas v1.2.0 자료를 준비합니다.")
    choice.setInformativeText("공식 GitHub에서 원본 ZIP을 내려받거나 이미 압축을 푼 원본 폴더를 선택하세요. 원본 프로그램은 실행하지 않고 검증된 지도 자료만 가져옵니다. 원본과 기존 기록은 변경하지 않습니다.")
    dl=choice.addButton("원본 자료 내려받기 (약 166 MiB)",QMessageBox.ButtonRole.AcceptRole)
    manual=choice.addButton("이미 받은 원본 폴더 선택",QMessageBox.ButtonRole.ActionRole)
    abort=choice.addButton(QMessageBox.StandardButton.Cancel)
    choice.setDefaultButton(abort);choice.setEscapeButton(abort);choice.exec()
    selected=choice.clickedButton()
    if selected not in (dl,manual):
        status("consent_cancelled");return 0
    use_download=selected==dl
    source=None
    status("original_download_chosen" if use_download else "original_manual_chosen")
    if not use_download:
        try:
            initial=chain(ROOT.parent.parent)
            require(initial.is_dir(),"Portable root unavailable")
        except (OSError,ValueError):
            status("picker_initial_unavailable")
            missing_dialog("압축을 푼 폴더를 확인한 후 StarAtlas.exe를 다시 실행해 주세요.").exec()
            return 1
        status("picker_initial_ready")
        status("folder_picker_open")
        source=QFileDialog.getExistingDirectory(None,"원본 StarAtlas v1.2.0 압축 해제 폴더 선택",str(initial))
        if not source:status("folder_cancelled");return 0
        status("folder_selected")
    from PyQt6.QtCore import QThread,Qt,QTimer,pyqtSignal
    from PyQt6.QtWidgets import QDialog,QVBoxLayout,QLabel,QProgressBar,QPushButton
    stop=threading.Event()
    def cancel():
        if stop.is_set():raise Cancelled()
    class Worker(QThread):
        error=None
        receipt=None
        progress=pyqtSignal(int,int)
        stage=pyqtSignal(str)
        def report(self,event,**counts):
            status(event,**counts)
            self.stage.emit(event)
        def run(self):
            try:
                if use_download:
                    self.receipt=install_official(ROOT,dest,ROOT.parent/MANIFEST,ROOT.parent.parent/"_work",authorized=True,cancel=cancel,progress=self.progress.emit,status=self.report)
                else:
                    self.receipt=install(ROOT,Path(source),dest,ROOT.parent/MANIFEST,authorized=True,status=self.report,cancel=cancel)
            except Exception as e:self.error=e
    class Busy(QDialog):
        def reject(self):request_cancel()
    busy=Busy();busy.setWindowTitle("StarAtlas 자료 준비");busy.setWindowFlag(Qt.WindowType.WindowCloseButtonHint,False)
    layout=QVBoxLayout(busy);label=QLabel("자료를 준비하고 있습니다.");label.setWordWrap(True);layout.addWidget(label)
    bar=QProgressBar();bar.setRange(0,0);bar.setAccessibleName("자료 준비 진행률");layout.addWidget(bar)
    cancel_btn=QPushButton("취소");layout.addWidget(cancel_btn)
    def request_cancel():
        stop.set();cancel_btn.setEnabled(False);label.setText("취소 요청 중… 안전한 작업 지점에서 중단합니다.")
    def show_progress(done,total):
        if total>0:bar.setRange(0,100);bar.setValue(min(100,done*100//total))
    def show_stage(event):
        if stop.is_set():return
        messages={"original_download_started":"공식 원본 ZIP 내려받는 중","original_extract_started":"원본 해시 검사 및 지도 자료 추출 중","original_extract_finished":"지도 자료 확인 중","verify_started":"지도 자료 확인 중","copy_started":"새 폴더에 자료 준비 중","validate_started":"최종 무결성 확인 중"}
        if event in messages:label.setText(messages[event]);bar.setRange(0,0)
    cancel_btn.clicked.connect(request_cancel)
    worker=Worker();worker.progress.connect(show_progress);worker.stage.connect(show_stage)
    worker.finished.connect(busy.accept);QTimer.singleShot(0,worker.start);busy.exec();worker.wait()
    if worker.error is not None:
        err=worker.error
        if isinstance(err,Cancelled):
            status("original_cancelled");return 0
        if isinstance(err,OriginalError):
            status("original_failed");message='원본 자료 다운로드 또는 검증에 실패했습니다. 다시 실행해 재시도하거나 이미 받은 원본 폴더를 선택하세요. 기존 실행 환경은 재사용합니다.'
        elif isinstance(err,FolderSelectionError):
            status(err.code);message=str(err)
        elif isinstance(err,ImportErrorLocal):
            status("validation_failed");message=str(err)
        else:
            status("import_failed");message='자료 확인 또는 복사에 실패했습니다. 다시 StarAtlas.exe를 실행하세요. 준비된 실행 환경은 재사용합니다.'
        missing_dialog(message+"\n\n"+'문제 신고 시 _work/setup-status.log만 보내 주세요. 선택 폴더 경로와 개인 정보는 기록하지 않습니다.').exec();return 1
    QMessageBox.information(None,"StarAtlas",'자료 준비가 완료되었습니다. StarAtlas를 시작합니다.'+"\n"+format_optional(worker.receipt))
    return 0
def main(argv=None):
    p=argparse.ArgumentParser(description="StarAtlas 독립 수동 설치 (공식 자동 업데이트 없음)")
    sub=p.add_subparsers(dest="action")
    a=sub.add_parser("import");a.add_argument("source",type=Path);a.add_argument("destination",type=Path);a.add_argument("--authorized",action="store_true")
    a=sub.add_parser("run");a.add_argument("--offline-map",action="store_true");a.add_argument("--port",type=int,default=None)
    a=sub.add_parser("check")
    args=p.parse_args(argv)
    try:
        if args.action is None or (args.action=="run" and not (ROOT/RECEIPT).exists() and (ROOT.parent/MANIFEST).is_file() and not (ROOT/"state").exists()):
            from manual_update_gate import hold_setup_lifetime
            hold_setup_lifetime(ROOT)
            return setup_gui()
        if args.action=="import":
            target=chain(args.destination)
            if target.name.casefold()=="staratlas-manual" and target.parent.name.casefold()=="_app":
                from manual_update_gate import hold_root_lifetime
                hold_root_lifetime(target.parent.parent)
            r=install(ROOT,args.source,args.destination,ROOT.parent/MANIFEST,authorized=args.authorized);print(json.dumps(r,ensure_ascii=False));return 0
        if args.action=="run":
            from manual_update_entry import reserve
            reserve(ROOT)
        receipt=validate(ROOT)
        if args.action=="check":print("수동 설치 자료 검증 완료\n"+format_optional(receipt));return 0
        # Source profile only; no official manifest/pointer or update activation.
        os.environ.update(AP_DISABLE_UPDATE_CHECK="1",AP_DISABLE_WORKSHOP="1",AP_DISABLE_RELEASE_NOTES="1",AP_COMPACT_HOME="1",AP_FLOATING_MENU="1",AP_MAP_QUICK_TOOLS="1",AP_LOCAL_KIBO_ICON_DIR="",AP_LOCAL_KIBO_PORTRAIT_DIR="")
        # Per-install isolated source state; explicit port avoids official mutex.
        args2=["--port",str(args.port if args.port is not None else 18795)]
        if args.offline_map:args2.append("--no-vision-loop")
        from ap_map_overlay import app_meta,portable_update_controller,build_lineage
        require(app_meta.resource_root()==ROOT and portable_update_controller.installed_root() is None and not build_lineage.status(None)["official_auto_update"],"공식 업데이트와 분리되지 않았습니다.")
        from run_overlay import main as start
        return start(args2)
    except (ValueError,OSError,KeyError,TypeError) as e:
        from manual_update_gate import Busy
        print(str(e),file=sys.stderr)
        if isinstance(e,Busy):return 32 if args.action=="run" else 1
        if args.action=="run":
            from PyQt6.QtWidgets import QApplication
            app=QApplication.instance() or QApplication([]);missing_dialog(str(e)).exec()
        return 1
if __name__=="__main__":raise SystemExit(main())
