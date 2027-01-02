"""Build-scoped desktop startup recovery. Pending is not evidence of a crash."""
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
import uuid
from . import diagnostics

VERSION = 5
log = logging.getLogger("ap_map_overlay.startup")

def build_identity():
    info = diagnostics._reported_build_identity()
    if info.get("build_identity_source") == "local_package_manifest":
        return info["candidate_build_id"]
    try:
        path = Path(sys.executable if getattr(sys,"frozen",False) else __file__).resolve()
        st = path.stat()
        return hashlib.sha256(f"{path}|{st.st_size}|{st.st_mtime_ns}".encode()).hexdigest()
    except OSError:
        return "unknown"

def load(path, *, build=None):
    build = build_identity() if build is None else build
    try:
        if path.stat().st_size > 16384:
            raise ValueError("oversized guard")
        d = json.loads(path.read_text(encoding="utf-8"))
        if (isinstance(d,dict) and d.get("guard_ver")==VERSION and build!="unknown"
                and d.get("build")==build and type(d.get("failures")) is int
                and 0<=d["failures"]<=100
                and all(type(d.get(k)) is bool for k in ("pending","compat_ui","web_hub"))):
            return d
    except (OSError,ValueError,TypeError):
        pass
    return dict(guard_ver=VERSION,build=build,pending=False,failures=0,
                compat_ui=False,web_hub=False,last_stage="")

def save(path,d):
    temp=None
    try:
        path.parent.mkdir(parents=True,exist_ok=True)
        payload=json.dumps({**d,"guard_ver":VERSION},ensure_ascii=False).encode("utf-8")
        with tempfile.NamedTemporaryFile("wb",dir=path.parent,prefix=".ui-guard-",delete=False) as f:
            temp=Path(f.name);f.write(payload);f.flush();os.fsync(f.fileno())
        os.replace(temp,path)
        return True
    except OSError:
        log.warning("UI recovery record write failed",exc_info=True)
        return False
    finally:
        if temp is not None:
            try:temp.unlink(missing_ok=True)
            except OSError:pass

def clear(path):
    try:
        path.unlink(missing_ok=True)
        return True
    except OSError:
        log.warning("UI recovery record clear failed",exc_info=True)
        return False

def crash_evidence(guard,log_dir):
    """Only new fatal output in this exact attempt, not historical log offsets."""
    attempt=guard.get("attempt")
    if not guard.get("pending") or not isinstance(attempt,str) or not re.fullmatch(r"[0-9a-f]{32}",attempt):
        return "unknown"
    try:
        with (Path(log_dir)/"fatal_native.log").open("rb") as f:
            f.seek(0,2);f.seek(max(0,f.tell()-1024*1024))
            tail=f.read().decode("utf-8",errors="replace").replace("\r\n","\n")
        marker="[UIAttemptBegin] "+attempt
        pos=tail.rfind("[UIAttemptBegin] ")
        if pos<0 or tail[pos:].splitlines()[0]!=marker:
            return "unknown"
        fresh=tail[pos+len(marker):]
        if "[UIAttemptEnd] "+attempt in fresh:return "normal"
        low=fresh.lower()
        if not any(x in low for x in ("windows fatal exception: access violation","fatal python error:","[qtfatal]")):
            return "unknown"
        current=low.rsplit("current thread ",1)
        stack=re.split(r"\n\s*\n|\nthread ",current[1],maxsplit=1)[0] if len(current)==2 else ""
        # Worker crash or incomplete dump is not evidence of UI failure.
        if not any(x in stack for x in ("run_overlay.py","control_hub_window.py","workspace_windows.py")):
            return "unknown"
        if "direct3dcreate9" in low and any(x in low for x in ("d3d9on12","igd12um","igdum","igd9")):
            return "driver"
        return "native"
    except (OSError,ValueError):
        return "unknown"

def resolve(path,*,no_gui=False,force_compat=False,force_web_hub=False,force_normal=False,
            evidence="unknown",build=None):
    build=build_identity() if build is None else build
    def plan(mode="gui",compat=False,persist=False,failures=0,recovered=False,reason=""):
        return dict(mode=mode,compat_ui=compat,persist_compat=persist,failures=failures,
                    recovered_from_crash=recovered,reason=reason,build=build)
    if no_gui:return plan("headless")
    if force_normal:
        clear(path);return plan()
    if force_web_hub:return plan("web_hub",reason="manual")
    d=load(path,build=build)
    failures=d["failures"];compat=d["compat_ui"];web=d["web_hub"];reason=""
    if d["pending"]:
        if evidence in ("native","driver"):
            failures=min(100,failures+1)
            web=evidence=="driver" or failures>=2
            save(path,dict(build=build,pending=False,failures=failures,
                compat_ui=not web,web_hub=web,last_stage="recovery",reason=evidence))
            if not force_compat:
                return plan("web_hub" if web else "gui",not web,not web,failures,True,evidence)
            return plan(compat=True,reason="manual")
        compat=d.get("persist_compat") is True
        failures=0;web=False
        if compat:
            save(path,dict(build=build,pending=False,failures=0,compat_ui=True,
                web_hub=False,last_stage="interrupted",reason="prior_recovery"))
        else:clear(path)
        reason="interrupted" if evidence!="normal" else ""
    if force_compat:return plan(compat=True,reason="manual")
    if web:return plan("web_hub",failures=failures,reason="saved_recovery")
    if os.environ.get("AP_WEB_HUB","").strip().lower() in ("1","true","yes"):
        return plan("web_hub",reason="manual")
    if compat:return plan(compat=True,persist=True,failures=failures,reason="saved_recovery")
    if os.environ.get("AP_COMPAT_UI","").strip().lower() in ("1","true","yes"):
        return plan(compat=True,reason="manual")
    return plan(reason=reason)

def mark_pending(path,*,failures,compat_ui,persist_compat=False,build=None,attempt=None,stage="hub_show"):
    build=build_identity() if build is None else build
    attempt=uuid.uuid4().hex if attempt is None else attempt
    return attempt if save(path,dict(build=build,attempt=attempt,pending=True,failures=failures,
        compat_ui=bool(compat_ui),persist_compat=bool(persist_compat),web_hub=False,last_stage=stage)) else None

def mark_succeeded(path,*,persist_compat,attempt,build=None,stage="ok"):
    if not attempt:return False
    build=build_identity() if build is None else build
    d=load(path,build=build)
    if not d["pending"] or d.get("attempt")!=attempt:return False
    if persist_compat:
        return save(path,dict(build=build,pending=False,failures=d["failures"] if stage in ("qt_ready","background_ready","restore_interrupted") else 0,
            compat_ui=True,web_hub=False,last_stage=stage,reason="prior_recovery"))
    return clear(path)

def resume_flags(env):
    """Launcher health token alone means readiness monitoring, not an update."""
    quiet=env.pop("AP_UPDATE_RESUME_QUIET","")=="1"
    updated=quiet and bool(re.fullmatch(r"[0-9a-f]{32}",env.get("AP_UPDATE_HEALTH_TOKEN","")))
    return quiet,updated

def recovery_notice(plan):
    if plan["reason"] not in ("native","driver","saved_recovery"):return None
    mode="웹 제어판" if plan["mode"]=="web_hub" else "호환 제어판"
    return (f"StarAtlas가 {mode} 복구 모드로 실행되었습니다.\n\n"
            "지도와 진행 기록은 그대로 유지됩니다.\n"
            "작업 표시줄 오른쪽 StarAtlas 아이콘을 우클릭하고 ‘기본 제어판 복구 (다음 실행)’를 선택하면 "
            "기본 화면으로 돌아갈 수 있습니다.\n"
            "문제가 반복되면 ‘진단 로그 내보내기’ 또는 ‘지원 로그 저장’을 선택해 제작자에게 전달해 주세요. "
            "새 버전에서는 기본 화면을 다시 시도합니다.")

def guard_restore(path,session,action,*,build,compat_ui):
    current=load(path,build=build)
    # A nested synchronous restore remains part of its outer attempt.
    if current["pending"]:
        return action()
    persist=bool(compat_ui and current["compat_ui"])
    attempt=uuid.uuid4().hex
    session.write_native_note("[UIAttemptBegin] "+attempt)
    token=mark_pending(path,failures=current["failures"],compat_ui=compat_ui,
        persist_compat=persist,build=build,attempt=attempt,stage="hub_restore")
    try:
        result=action()
    except Exception:
        if token:
            session.write_native_note("[UIAttemptEnd] "+token)
            mark_succeeded(path,persist_compat=persist,attempt=token,build=build,stage="restore_interrupted")
        raise
    if token:
        session.write_native_note("[UIAttemptEnd] "+token)
        mark_succeeded(path,persist_compat=persist,attempt=token,build=build,stage="hub_ready")
    return result
