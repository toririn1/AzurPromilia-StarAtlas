"""Native route-only export. A saved slot can be exported without switching."""
from pathlib import Path
import os
import tempfile
from PyQt6.QtWidgets import QInputDialog,QDialog,QFileDialog,QMessageBox
from PyQt6.QtCore import Qt
from .ai_dialog_theme import apply_ai_theme
from .guidance_route_export import export_payload
from . import route_catalog as rc

def _publish_no_overwrite(source,target):
    """Same-directory atomic publication, never replace an existing path."""
    if os.name=="nt":
        # Windows rename refuses existing destinations (unlike POSIX rename).
        os.rename(source,target)
        return True  # the temporary name no longer belongs to us
    # POSIX link atomically creates a new destination or fails if it exists.
    # Unsupported filesystems fail safely; never fall back to replace.
    os.link(source,target)
    return False

def _write_export_file(target,payload):
    """Write and sync our private temporary file before exposing the final name.

    Returns an optional leftover-temp path only if final publication succeeded
    but unlink failed. This is not a guarantee of power-loss durability.
    """
    temp=None
    try:
        with tempfile.NamedTemporaryFile(mode="wb",prefix=".StarAtlas-export-",suffix=".tmp",
                                         dir=target.parent,delete=False) as stream:
            temp=Path(stream.name)
            if stream.write(payload)!=len(payload):raise OSError("JSON 파일을 모두 쓰지 못했습니다.")
            stream.flush()
            os.fsync(stream.fileno())
        if _publish_no_overwrite(temp,target):
            temp=None
    except BaseException as err:
        if temp is not None:
            try:temp.unlink(missing_ok=True)
            except OSError as cleanup:
                raise OSError(f"저장 실패 후 임시 파일을 제거하지 못했습니다.\n{temp}\n{err}\n{cleanup}") from err
        raise
    if temp is not None:
        try:temp.unlink(missing_ok=True)
        except OSError:return temp
    return None

def export_guidance_dialog(parent,gps):
    snapshot=gps.get_snapshot()
    rows=[]
    if snapshot.waypoints:rows.append((snapshot.route_id,snapshot.route_name,len(snapshot.waypoints),True))
    rows.extend((r.route_id,r.name,len(r.waypoints),False) for r in snapshot.saved_routes)
    if not rows:
        _notice(parent,"내보낼 안내 경로 없음","먼저 파밍 경로에서 새 경로를 만들거나 저장한 경로를 불러와 안내를 시작하세요.")
        return None
    picker=QInputDialog(parent)
    picker.setWindowTitle("\uc548\ub0b4 \uacbd\ub85c \ub0b4\ubcf4\ub0b4\uae30")
    picker.setLabelText("\uc800\uc7a5\ud560 \uc548\ub0b4 \uacbd\ub85c\ub97c \uc120\ud0dd\ud558\uc138\uc694. \ud604\uc7ac \uc548\ub0b4\ub294 \uc720\uc9c0\ub429\ub2c8\ub2e4.")
    names=[f"{i+1}. {'\ud604\uc7ac' if current else '\uc800\uc7a5'} \u00b7 {name} \u00b7 {count}\uac1c" for i,(_,name,count,current) in enumerate(rows)]
    picker.setComboBoxItems(names)
    picker.setComboBoxEditable(False)
    picker.setOkButtonText("\ubbf8\ub9ac\ubcf4\uae30")
    picker.setCancelButtonText("\ucde8\uc18c")
    apply_ai_theme(picker)
    if picker.exec()!=QDialog.DialogCode.Accepted:return None
    chosen=picker.textValue()
    if chosen not in names:return None
    try:
        route=export_payload(gps,rows[names.index(chosen)][0])
        entry=rc.validate(route)
    except (OSError,ValueError,TypeError,KeyError,OverflowError,RecursionError) as err:
        _notice(parent,"\ub0b4\ubcf4\ub0b4\uae30 \ubd88\uac00",str(err))
        return None
    prompt=QMessageBox(parent)
    apply_ai_theme(prompt)
    prompt.setWindowTitle("\uacbd\ub85c JSON \ubbf8\ub9ac\ubcf4\uae30")
    prompt.setTextFormat(Qt.TextFormat.PlainText)
    prompt.setText(f"{entry['name']}\n{entry['vertices']}\uac1c \uc9c0\uc810 \u00b7 {entry['strokes']}\uac1c \uad6c\uac04\n"
                   "\uc88c\ud45c\uc640 \uad6c\uac04, \uc6d0\ubcf8 \uc791\uc131\uc790\u00b7\ucd9c\ucc98\uac00 \ud3ec\ud568\ub429\ub2c8\ub2e4.\n"
                   "\ud604\uc7ac \uc548\ub0b4 \uc704\uce58, \uc644\ub8cc \uae30\ub85d, \uacc4\uc815 \ub370\uc774\ud130\ub294 \ud3ec\ud568\ud558\uc9c0 \uc54a\uc2b5\ub2c8\ub2e4.\n"
                   "\uacf5\uc720 \uad8c\ud55c\uc740 \ubcc4\ub3c4\ub85c \ud655\uc778\ud558\uc138\uc694.")
    save=prompt.addButton("JSON \uc800\uc7a5",QMessageBox.ButtonRole.AcceptRole)
    cancel=prompt.addButton("\ucde8\uc18c",QMessageBox.ButtonRole.RejectRole)
    prompt.setDefaultButton(cancel)
    prompt.exec()
    if prompt.clickedButton()!=save:return None
    path,_=QFileDialog.getSaveFileName(parent,"\uacbd\ub85c JSON \uc800\uc7a5","StarAtlas-route.json","JSON (*.json)",options=QFileDialog.Option.DontConfirmOverwrite)
    if not path:return None
    try:
        chosen_target=Path(path).absolute()
        target=chosen_target if chosen_target.suffix.lower()==".json" else chosen_target.with_suffix(".json")
    except (OSError,ValueError) as err:
        _notice(parent,"저장 실패","유효한 JSON 파일 이름을 선택하세요.\n"+str(err))
        return None
    changed=target!=chosen_target
    if changed and not _confirm_json_path(parent,target):return None
    try:
        leftover=_write_export_file(target,rc._encode(route))
    except FileExistsError:
        _notice(parent,"저장 실패",f"이미 파일이 있습니다. 기존 파일은 덮어쓰지 않습니다. 다른 파일 이름을 선택하세요.\n{target}")
        return None
    except OSError as err:
        _notice(parent,"저장 실패",f"기존 파일은 덮어쓰지 않습니다. 저장 공간과 폴더 권한을 확인하거나 다른 위치를 선택하세요.\n{target}\n{err}")
        return None
    message="경로 JSON을 저장했습니다. 다른 PC에서 경로 파일 가져오기로 열 수 있습니다."
    if changed:message+="\n선택한 파일 이름의 확장자를 .json으로 변경했습니다."
    if leftover is not None:message+=f"\n저장은 완료했지만 임시 파일을 제거하지 못했습니다.\n{leftover}"
    _notice(parent,"저장 완료",f"{message}\n저장 위치: {target}")
    return target

def _confirm_json_path(parent,target):
    msg=QMessageBox(parent)
    apply_ai_theme(msg)
    msg.setWindowTitle("JSON 파일 이름 확인")
    msg.setTextFormat(Qt.TextFormat.PlainText)
    msg.setText(f"파일 확장자를 .json으로 바꾸어 다음 위치에 저장할까요?\n{target}")
    msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.TextSelectableByKeyboard)
    save=msg.addButton("JSON 저장",QMessageBox.ButtonRole.AcceptRole)
    cancel=msg.addButton("취소",QMessageBox.ButtonRole.RejectRole)
    msg.setDefaultButton(cancel)
    msg.exec()
    return msg.clickedButton()==save

def _notice(parent,title,text):
    msg=QMessageBox(parent)
    apply_ai_theme(msg)
    msg.setWindowTitle(title)
    msg.setTextFormat(Qt.TextFormat.PlainText)
    msg.setText(text)
    msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse|Qt.TextInteractionFlag.TextSelectableByKeyboard)
    msg.addButton("\ud655\uc778",QMessageBox.ButtonRole.AcceptRole)
    msg.exec()
