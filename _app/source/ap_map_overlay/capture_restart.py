"""Same-executable capture preference restart, separate from update activation.

Only the ordinary frozen GUI session can arm. Launch after settled shutdown,
with the existing inherited-parent wait and default single-instance mutex.
No pointer writes, updater activation, forced termination or success claim.
"""
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys
from . import app_meta, portable_update_controller as updater
from .capture_visibility import MODES, FILENAME
from .update_restart_wait import launch_after_parent_exit, ENV as WAIT_ENV

RESUME_ENV="AP_CAPTURE_RESTART_RESUME"

def _saved_mode(state):
    path=state/FILENAME
    if not path.is_file() or path.is_symlink() or path.is_junction() or path.stat().st_size>4096:
        raise RuntimeError("캡처 설정 파일을 확인할 수 없습니다.")
    obj=json.loads(path.read_text("utf-8"))
    return obj.get("mode") if isinstance(obj,dict) else None

def _sha(path):
    with path.open("rb") as stream:return hashlib.file_digest(stream,"sha256").hexdigest()

@dataclass(frozen=True)
class Plan:
    exe:Path
    sha:str
    state:Path
    mode:str
    portable_root:Path|None
    flags:tuple
    keep_map:bool

def make_plan(args,mode,keep_map,diagnostic,*,explicit_port=False):
    if (sys.platform!="win32" or not getattr(sys,"frozen",False)
            or explicit_port or args.no_gui or args.web_hub
            or mode not in MODES or updater.pending_restart()):
        raise RuntimeError("현재 실행 방식은 자동 재시작을 지원하지 않습니다. 완전히 종료한 뒤 같은 StarAtlas를 다시 실행해 주세요.")
    exe=Path(sys.executable)
    if exe.name.lower()!="staratlas.exe" or not exe.is_file() or exe.is_symlink() or exe.is_junction():
        raise RuntimeError("현재 실행 파일을 확인할 수 없습니다.")
    exe=exe.resolve()
    state=app_meta.state_dir()
    root=updater.installed_root()
    if exe.parent.parent.name=="staratlas-versions" and root is None:
        raise RuntimeError("현재 설치 버전을 확인할 수 없습니다. 기존 실행기를 이용해 주세요.")
    if _saved_mode(state)!=mode:
        raise RuntimeError("다음 실행의 캡처 설정이 저장되지 않았습니다.")
    flags=tuple(flag for enabled,flag in ((args.debug,"--debug"),(args.compat_ui,"--compat-ui"),
        (args.no_vision_loop,"--no-vision-loop"),(diagnostic,"--ls-diagnostic")) if enabled)
    return Plan(exe,_sha(exe),state,mode,root,flags,bool(keep_map))

class Restart:
    def __init__(self):
        self.plan=None
        self.settled=False
        self.repeat=None

    @property
    def armed(self):return self.plan is not None

    def arm(self,plan):
        if self.armed or updater.pending_restart():raise RuntimeError("이미 재시작 또는 업데이트를 준비 중입니다.")
        self.plan=plan;self.settled=False;self.repeat=None

    def cancel(self):
        self.plan=None;self.settled=False;self.repeat=None

    def settle(self,engine,gps,thread,overlay):
        """Called only after ordinary server/overlay stop in main's finally."""
        stopped=engine.stop(wait=True)
        gpu_thread=getattr(overlay,"_thread",None)
        if (not self.armed or not stopped or (thread is not None and thread.is_alive())
            or (gpu_thread is not None and gpu_thread.is_alive()) or not gps.restart_ready()
            or updater.pending_restart()):
            self.settled=False;return False
        try:engine.db.flush_for_capture_restart()
        except (OSError,ValueError,TypeError):
            self.settled=False;return False
        self.repeat=gps.update_resume_session()
        self.settled=True
        return True

    def finish(self,exit_code,*,launch=launch_after_parent_exit,shutdown=None):
        p=self.plan
        if p is None:return False
        try:
            if exit_code!=0 or not self.settled or updater.pending_restart():
                raise RuntimeError("종료 또는 기록 저장을 확인하지 못했습니다.")
            if (Path(sys.executable).resolve()!=p.exe or _sha(p.exe)!=p.sha
                or app_meta.state_dir()!=p.state or updater.installed_root()!=p.portable_root
                or _saved_mode(p.state)!=p.mode):
                raise RuntimeError("실행 파일 또는 저장된 설정이 변경되었습니다.")
            if shutdown is not None and not shutdown():raise RuntimeError("로그 저장 종료를 확인하지 못했습니다.")
            env={k:v for k,v in os.environ.items() if not k.startswith("AP_UPDATE_")
                and k not in (WAIT_ENV,RESUME_ENV)}
            # PyInstaller onedir same EXE restart uses a fresh bootloader context.
            env["PYINSTALLER_RESET_ENVIRONMENT"]="1"
            env[RESUME_ENV]="1"
            if p.keep_map:env["AP_UPDATE_RESUME_MAP"]="1"
            if self.repeat is not None:
                env["AP_UPDATE_REPEAT_CONTEXT"]=json.dumps(self.repeat,separators=(",",":"))
                env["AP_UPDATE_REPEAT_RESUME"]=json.dumps({k:self.repeat[k] for k in ("route_id","gps_version","lap")},separators=(",",":"))
            launch([str(p.exe),*p.flags],cwd=str(p.exe.parent),env=env)
            return True # request issued; child health is NOT verified
        finally:self.cancel()

restart=Restart()
