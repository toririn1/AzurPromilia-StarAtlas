"""On-demand local route import. No automatic network access, profile/GPS writes."""
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFileDialog,QInputDialog,QMessageBox,QDialog
from . import route_catalog as rc, app_meta
from .ai_dialog_theme import apply_ai_theme
from .shared_route_snapshot import preview_changes,save_snapshot
from .vibe_shared_routes import load_vibe_shared_routes
from .staratlas_route_files import load_route_files,MAX_FILES

STARATLAS = "StarAtlas에서 내보낸 경로 JSON (여러 파일 선택 가능)"
VIBE = "Vibe 4.8.7 공유 경로 카드 JSON (직접 확보한 파일)"
GUIDE = "프로밀리아 가이드 공개 경로 목록 JSON (직접 확보한 파일)"

def _bounded(path, maximum=rc.MAX_BYTES):
    with Path(path).open("rb") as f: raw=f.read(maximum+1)
    if len(raw)>maximum:raise ValueError("파일 크기 제한을 초과했습니다.")
    return raw

def _pick(parent, caption):
    path,_=QFileDialog.getOpenFileName(parent,caption,"","JSON (*.json)")
    return path

def _choose_source(parent):
    dialog=QInputDialog(parent)
    dialog.setWindowTitle("경로 파일 가져오기")
    dialog.setLabelText("가져올 경로 파일 종류를 선택하세요.\n보유한 JSON 파일만 열 수 있어요. 웹 주소 자동 가져오기는 지원하지 않습니다.")
    dialog.setComboBoxItems([STARATLAS,VIBE,GUIDE])
    dialog.setComboBoxEditable(False)
    dialog.setOkButtonText("선택")
    dialog.setCancelButtonText("취소")
    apply_ai_theme(dialog)
    accepted=dialog.exec()==QDialog.DialogCode.Accepted
    return dialog.textValue(),accepted

def _import_recovery(source):
    if source==GUIDE:
        return ("가이드에서 직접 확보한 공개 경로 목록 JSON을 선택해 주세요. "
                "웹 지도 주소나 다른 종류의 파일은 열 수 없어요. "
                "정확한 변환에 필요한 기준 지도 2개(guide-map-data.json, atlas-static-catalog.json)도 준비해야 합니다. "
                "앱에서 새 경로를 자동으로 내려받지는 않습니다.")
    if source==VIBE:
        return ("직접 확보한 Vibe 4.8.7 공유 경로 카드 JSON을 선택해 주세요. "
                "웹 주소, 전체 설정 또는 계정 데이터는 가져올 수 없어요.")
    return ("StarAtlas에서 내보낸 경로 JSON을 선택해 주세요. "
            "경로 목록(index.json)은 목록 열기에서 열 수 있어요.")


def _show_import_failure(parent,source,error):
    msg=QMessageBox(parent)
    apply_ai_theme(msg);msg.setWindowTitle("경로 파일을 열 수 없어요")
    msg.setIcon(QMessageBox.Icon.Warning);msg.setTextFormat(Qt.TextFormat.PlainText)
    msg.setText(_import_recovery(source)+"\n기존 경로와 진행 기록은 바뀌지 않았습니다.")
    msg.setDetailedText(str(error)[:1000]);msg.setStandardButtons(QMessageBox.StandardButton.Ok)
    msg.exec()


def import_shared_catalog(parent,current_root,current_index):
    source,ok=_choose_source(parent)
    if not ok or source not in (STARATLAS,VIBE,GUIDE):return None
    own=source==STARATLAS
    rejected=[]
    try:
        if own:
            paths,_=QFileDialog.getOpenFileNames(parent,"StarAtlas 경로 JSON 선택 (최대 16개)","","JSON (*.json)")
            if not paths:return None
            if len(paths)>MAX_FILES:raise ValueError("최대 16개 파일을 선택하세요.")
            data=[];remaining=rc.MAX_BYTES
            for path in paths:
                raw=_bounded(path,remaining)
                data.append(raw);remaining-=len(raw)
            routes=load_route_files(data,db=getattr(parent,"_db",None))
        else:
            path=_pick(parent,"가이드 공개 경로 목록 JSON 선택" if source==GUIDE else "보유한 Vibe 사용자 경로 카드 JSON 선택")
            if not path:return None
        if source==VIBE:
            routes=load_vibe_shared_routes(_bounded(path))
        elif source==GUIDE:
            from .guide_shared_import import convert_guide_shared_list,validate_guide_public_list
            # Fail malformed/wrong/private source files before asking a novice
            # to locate two pinned map references. Validate same bytes again during conversion.
            public_list=_bounded(path)
            validate_guide_public_list(public_list)
            from .guide_reference_dialog import choose_guide_references
            from .guide_reference_preferences import save_preferences
            chosen=choose_guide_references(parent)
            if chosen is None:return None
            refs,remember=chosen
            result=convert_guide_shared_list(public_list,refs["guide"].data,refs["atlas"].data)
            try:
                save_preferences(refs,remember)
            except (OSError,ValueError,TypeError):
                QMessageBox.warning(parent,"기준 지도 설정","파일 위치를 기억하지 못했어요. 이번 가져오기는 계속합니다.")
            routes=result["routes"]
            rejected=result["rejected"]
        changes=preview_changes(current_index,routes,exact_payload=own)
    except (ImportError,OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
        _show_import_failure(parent,source,err)
        return None
    count=len(changes["add"])+len(changes["revised"])
    entries=[e for e,_ in changes["add"]+changes["revised"]]
    lines=[f'[{e["source"]}] {e["name"]} · {e["provenance"].get("author","") or "작성자 미상"} · {e["vertices"]}점 · {e["strokes"]}구간'
           for e in entries]
    lines += [f'[검토 필요] {e["name"]}: {"; ".join(e["warnings"])}' for e in entries if e["warnings"]]
    lines += [f'[충돌: 기존 유지] {e["name"]}' for e in changes["conflict"]]
    lines += ["[변환 거부] "+str(e)[:1000] for e in rejected]
    msg=QMessageBox(parent)
    apply_ai_theme(msg)
    msg.setWindowTitle("가져올 공유 경로 미리보기")
    msg.setIcon(QMessageBox.Icon.Information)
    msg.setTextFormat(Qt.TextFormat.PlainText)
    integrity_note=("StarAtlas 파일의 좌표·구간·작성자·순간이동 정보를 그대로 보존합니다. 파일 제공자가 적은 출처와 권한은 별도 확인하세요."
                    if own else ("가이드 경로의 작성자와 출처는 제공된 공개 목록 기준입니다. 사용 권한은 별도로 확인하세요." if source==GUIDE else "Vibe 카드의 게시 출처/작성자는 파일에 제공된 값이며 직접 검증하지 않았습니다."))
    msg.setText(f"신규 {len(changes['add'])}개 · 추가 버전 {len(changes['revised'])}개 · 기존 유지 {len(changes['same'])}개 · 충돌 {len(changes['conflict'])}개 · 변환 거부 {len(rejected)}개\n"
                "기존 목록과 신규 경로를 앱에 함께 저장하고 다음에 다시 열어요. 원본은 변경하지 않습니다.\n"
                "좌표·출처를 확인하세요. 안내 시작이나 완료 기록 변경은 하지 않습니다. "
                +integrity_note)
    msg.setDetailedText("\n".join(lines))
    for button in msg.buttons():
        if msg.buttonRole(button)==QMessageBox.ButtonRole.ActionRole:
            button.setText("\uc0c1\uc138 \ubcf4\uae30")
    if not count:
        msg.setStandardButtons(QMessageBox.StandardButton.Ok)
        msg.exec()
        return None
    save=msg.addButton("저장하고 열기",QMessageBox.ButtonRole.AcceptRole)
    custom=msg.addButton("다른 폴더에 저장…",QMessageBox.ButtonRole.ActionRole)
    cancel=msg.addButton("취소",QMessageBox.ButtonRole.RejectRole)
    msg.setDefaultButton(cancel)
    msg.exec()
    choice=msg.clickedButton()
    if choice not in (save,custom):return None
    try:
        if choice==custom:
            folder=QFileDialog.getExistingDirectory(parent,"새 경로 목록을 저장할 폴더 선택")
            if not folder:return None
        else:
            folder=app_meta.state_dir()/"catalog_imports"
            folder.mkdir(parents=True,exist_ok=True)
        return save_snapshot(folder,current_root,current_index,routes,expected=changes,exact_payload=own)
    except (OSError,ValueError,TypeError,KeyError,OverflowError) as err:
        QMessageBox.warning(parent,"경로 목록 저장 실패","저장하지 못했어요. 기존 경로와 진행 기록은 유지됩니다. 다시 가져오거나 다른 폴더를 선택하세요.\n"+str(err))
        return None
