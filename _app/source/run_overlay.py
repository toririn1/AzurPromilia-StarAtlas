"""Start the local desktop control hub, frame-locked overlay and offline atlas."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
from functools import partial
import json
import logging
import os
from pathlib import Path
import socket
import sys
import threading
import uuid
import webbrowser

# OpenBLAS's default host-wide worker pool reserves around 32 MiB per
# worker in this runtime. The overlay runs small vision operations; keep
# the default pool bounded before NumPy/OpenCV imports. Explicit user
# overrides are respected and no system environment is changed.
if __name__ == "__main__":
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("AP_PAIRED_SECTOR", "1")

# A standalone packaged launch must use the same proven navigation/UI
# profile as the source trial launcher. Apply before importing app modules;
# source runs remain opt-in and explicit diagnostic overrides win.
if __name__ == "__main__" and getattr(sys, "frozen", False):
    for _flag in (
        "AP_DISPLAY_PERSISTENCE",
        "AP_MAP_QUICK_TOOLS",
        "AP_FLOATING_MENU",
        "AP_COMPACT_HOME",
    ):
        os.environ.setdefault(_flag, "1")

# Guard installed manual sources BEFORE importing any application module.
if not getattr(sys,"frozen",False):
    from manual_update_entry import reserve
    try:reserve(Path(__file__).absolute().parent)
    except (ValueError,OSError) as error:
        if __name__=="__main__":
            print("StarAtlas manual launch refused: "+str(error),file=sys.stderr)
            raise SystemExit(32)
        raise

from ap_map_overlay import diagnostics
from ap_map_overlay.app_meta import APP_NAME, APP_DISPLAY_NAME, state_dir
from ap_map_overlay.update_checker import schedule_headless_check

UI_STARTUP_GUARD_NAME = "ui_startup_guard.json"
from ap_map_overlay import startup_recovery as recovery
UI_GUARD_VERSION = recovery.VERSION
ACTIVE_INSTANCE_NAME = "active_instance.json"
SINGLE_INSTANCE_MUTEX_NAME = "Local\\APStarAtlasOverlay_SingleInstance_v1"


def _configure_qt_lifetime(qt):
    # Both desktop and fallback are resident tray apps. Closing a route
    # confirmation/catalog while the hub is hidden is not an application quit.
    qt.setQuitOnLastWindowClosed(False)


def _enable_per_monitor_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass


def _active_instance_path() -> Path:
    return state_dir() / ACTIVE_INSTANCE_NAME


def _write_active_instance(port: int, mode: str) -> None:
    try:
        p = _active_instance_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(
            json.dumps({"pid": os.getpid(), "port": int(port), "mode": str(mode)}, ensure_ascii=False),
            encoding="utf-8",
        )
    except OSError:
        pass


def _remove_active_instance() -> None:
    try:
        _active_instance_path().unlink(missing_ok=True)
    except OSError:
        pass


def _acquire_single_instance_mutex():
    """Return (mutex_handle, already_running) for normal desktop launches on Windows."""
    if sys.platform != "win32" or os.environ.get("AP_ALLOW_MULTI_INSTANCE", "").strip() == "1":
        return None, False
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    ctypes.set_last_error(0)
    handle = k32.CreateMutexW(None, False, SINGLE_INSTANCE_MUTEX_NAME)
    if not handle:
        return None, False
    already = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    return handle, already


def _close_mutex_handle(handle) -> None:
    if handle and sys.platform == "win32":
        try:
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.restype = wintypes.BOOL
            k32.CloseHandle(handle)
        except OSError:
            pass


def _activate_existing_instance(default_port: int = 18765) -> None:
    """Bring the running ControlHubWindow to foreground, or open the active web_hub page."""
    port=int(default_port);mode="";instance_pid=0
    try:
        with _active_instance_path().open("rb") as instance_file:raw=instance_file.read(4097)
        info=json.loads(raw) if len(raw)<=4096 else {}
        if isinstance(info,dict):
            if type(info.get("pid")) is int and info["pid"]>0:instance_pid=info["pid"]
            if type(info.get("port")) is int and 0<info["port"]<=65535:port=info["port"]
            mode=str(info.get("mode",""))
    except (OSError,ValueError,TypeError):pass
    if sys.platform == "win32" and mode!="web_hub":
        try:
            u32 = ctypes.WinDLL("user32", use_last_error=True)
            enum_proc_t = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            u32.EnumWindows.argtypes = [enum_proc_t, wintypes.LPARAM]
            u32.EnumWindows.restype = wintypes.BOOL
            u32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
            u32.GetWindowTextLengthW.restype = ctypes.c_int
            u32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
            u32.GetWindowTextW.restype = ctypes.c_int
            u32.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
            u32.GetWindowThreadProcessId.restype=wintypes.DWORD
            u32.RegisterWindowMessageW.argtypes=[wintypes.LPCWSTR]
            u32.RegisterWindowMessageW.restype=wintypes.UINT
            u32.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
            u32.PostMessageW.restype=wintypes.BOOL
            u32.IsWindowVisible.argtypes = [wintypes.HWND]
            u32.IsWindowVisible.restype = wintypes.BOOL
            u32.IsIconic.argtypes = [wintypes.HWND]
            u32.IsIconic.restype = wintypes.BOOL
            u32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            u32.GetWindowLongW.restype = ctypes.c_long
            u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            u32.ShowWindow.restype = wintypes.BOOL
            u32.SetForegroundWindow.argtypes = [wintypes.HWND]
            u32.SetForegroundWindow.restype = wintypes.BOOL
            found = []

            @enum_proc_t
            def _visit(hwnd, _lparam):
                owner=wintypes.DWORD()
                u32.GetWindowThreadProcessId(hwnd,ctypes.byref(owner))
                # Quiet updater restarts deliberately hide the Qt hub. Include
                # that hidden window ONLY when the running app's PID matches.
                if instance_pid and owner.value!=instance_pid:return True
                if not instance_pid and not (u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd)):return True
                length = u32.GetWindowTextLengthW(hwnd)
                if length <= 0 or length > 64:
                    return True
                buf = ctypes.create_unicode_buffer(length + 2)
                u32.GetWindowTextW(hwnd, buf, length + 1)
                if buf.value in (APP_NAME, APP_DISPLAY_NAME):
                    exstyle = u32.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
                    if not (exstyle & 0x00000020):  # Skip click-through overlay (WS_EX_TRANSPARENT)
                        found.append(hwnd)
                        return False
                return True

            u32.EnumWindows(_visit, 0)
            if found:
                target = found[0]
                # Restore via the application's own GUI thread, preserving
                # tray state and window recovery. The legacy native show is a
                # fallback for older already-running builds.
                if instance_pid:
                    msg=u32.RegisterWindowMessageW("StarAtlasOverlay.RestoreHub.v1")
                    if msg:u32.PostMessageW(target,msg,0,0)
                u32.ShowWindow(target, 9 if u32.IsIconic(target) else 5)
                u32.SetForegroundWindow(target)
                return
        except Exception:
            pass

    if mode == "web_hub":
        try:
            webbrowser.open(f"http://127.0.0.1:{port}/")
        except Exception:
            pass
    else:
        for cand in [port, *range(default_port, default_port + 5)]:
            try:
                with socket.create_connection(("127.0.0.1", cand), timeout=0.25):
                    webbrowser.open(f"http://127.0.0.1:{cand}/")
                    return
            except OSError:
                continue


def _ui_guard_path() -> Path:
    return state_dir() / UI_STARTUP_GUARD_NAME


_load_ui_guard = recovery.load
_save_ui_guard = recovery.save
_clear_ui_guard = recovery.clear
_resolve_ui_startup_mode = recovery.resolve
_mark_ui_show_pending = recovery.mark_pending
_mark_ui_show_succeeded = recovery.mark_succeeded


def _fatal_log_size(log_dir: Path) -> int:
    # Retained for legacy diagnostic helper tests; not used for recovery decisions.
    try: return (Path(log_dir)/"fatal_native.log").stat().st_size
    except OSError: return 0


def _detect_d3d9_driver_crash(log_dir: Path, *, since_offset: int = 0) -> bool:
    """Detect the known Intel D3D9on12 (igd12um* + Direct3DCreate9) crash signature in fatal_native.log."""
    try:
        native = Path(log_dir) / "fatal_native.log"
        if not native.is_file():
            return False
        size = native.stat().st_size
        start = max(0, int(since_offset))
        if size <= start:
            return False
        read_from = max(start, size - 24576)
        with open(native, "rb") as handle:
            if read_from > 0:
                handle.seek(read_from)
            tail = handle.read().decode("utf-8", errors="ignore").lower()
        return ("direct3dcreate9" in tail) and any(
            token in tail for token in ("d3d9on12", "igd12um", "igdum", "igd9")
        )
    except OSError:
        return False


def _create_web_hub_tray(qt, port: int, guard_path: Path, db=None):
    """Pure Win32 tray icon & native popup menu for web_hub mode (zero QWidget / zero d3d9.dll)."""
    from PyQt6.QtCore import QMetaObject, Qt
    from ap_map_overlay import app_meta, update_checker
    from ap_map_overlay.win32_tray import Win32TrayIcon

    web_url = f"http://127.0.0.1:{port}/"
    update_url = f"http://127.0.0.1:{port}/?update=1"
    workshop_url = f"http://127.0.0.1:{port}/?tab=workshop"
    ico_path = app_meta.STATIC_DIR / "assets" / "lumi_icon.ico"

    def _update_label() -> str:
        info = update_checker.get_cached_update(db) if db is not None else None
        return f"★ 새 버전 출시: {info['version']} (업데이트 확인)" if info else ""

    def _export_logs():
        def finished(path,error):
            if error is None:
                try:diagnostics.reveal_zip(path);return
                except OSError:pass
            tray.notify(APP_DISPLAY_NAME,"진단 로그 저장 결과를 로그 폴더에서 확인해 주세요.")
        try:diagnostics.start_support_export(finished,include_crops=False)
        except (OSError,RuntimeError):
            tray.notify(APP_DISPLAY_NAME,"진단 로그를 저장 중이거나 준비되지 않았습니다. 로그 폴더를 확인해 주세요.")

    def _open_logs():
        try:
            diagnostics.open_log_directory()
        except Exception:
            pass

    def _quit_app():
        QMetaObject.invokeMethod(qt, "quit", Qt.ConnectionType.QueuedConnection)

    def _restore_desktop():
        # Schedule a normal UI attempt for the next launch; never quit an
        # active route just because the user requested recovery.
        if _clear_ui_guard(guard_path):
            tray.notify(APP_DISPLAY_NAME,"다음 실행에서 기본 제어판을 다시 시도합니다. 현재 안내와 진행 기록은 유지됩니다.")
        else:
            ctypes.windll.user32.MessageBoxW(None,"복구 설정을 저장하지 못했습니다. 진단 로그를 내보내 주세요.",APP_DISPLAY_NAME,0x30)

    from ap_map_overlay.overlay_visibility import display_label,toggle_display
    tray = Win32TrayIcon(
        on_toggle_display=(lambda:toggle_display(db)) if db is not None else None,
        get_display_label=(lambda:display_label(db)) if db is not None else None,
        tooltip=f"{APP_DISPLAY_NAME} (웹 제어판 모드)",
        icon_path=ico_path,
        on_open_web=lambda: webbrowser.open(web_url),
        on_open_workshop=lambda: webbrowser.open(workshop_url),
        on_export_logs=_export_logs,
        on_open_logs=_open_logs,
        on_restore_desktop=_restore_desktop,
        on_quit=_quit_app,
        get_update_label=_update_label,
        on_open_update=lambda: webbrowser.open(update_url),
    )
    tray.start()
    return tray


def bind_local(port):
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        listener.bind(("127.0.0.1", port))
        listener.listen(128)
        return listener
    except OSError:
        listener.close()
        raise


from ap_map_overlay.kibo_chime import _build_kibo_chime_wav, request_kibo_chime, close_kibo_chime

def play_kibo_chime(allowed=lambda:True):
    return request_kibo_chime(allowed)


def register_hotkeys(app, overlay, hub=None, *, resume_notice=False,resume_failed=False):
    from PyQt6.QtCore import QAbstractNativeEventFilter, QTimer, Qt
    import win32con
    log = logging.getLogger("ap_map_overlay.hotkeys")
    u32 = ctypes.WinDLL("user32", use_last_error=True)
    u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    u32.RegisterHotKey.restype = wintypes.BOOL
    u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    u32.UnregisterHotKey.restype = wintypes.BOOL
    floating_poll=None
    if hub is not None:
        import win32gui
        from ap_map_overlay.floating_map import FloatingHotkeyPoll
        def eligible():
            try:
                fg=win32gui.GetForegroundWindow()
                capture=overlay.engine.capture
                game=capture.last_hwnd
                context=(game,hub.db.capture_binding())
                if game and fg==game and capture.binding_current():return context
                if fg and fg==overlay._hwnd:return context
                if hub.isVisible() and fg==int(hub.winId()):return context
                d=hub._native_map_dialog
                return context if d is not None and d.isVisible() and fg==int(d.winId()) else None
            except (OSError,RuntimeError,AttributeError):
                return False
            except win32gui.error:
                return False
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.GetTickCount64.argtypes=[]
        kernel.GetTickCount64.restype=ctypes.c_ulonglong
        def request_f9(*,source,context,generation):
            hub.floating_hotkey_requested.emit(lambda: eligible()==context and floating_poll.generation==generation)
        floating_poll=FloatingHotkeyPoll(u32.GetAsyncKeyState,eligible,request_f9,kernel.GetTickCount64)
    entries = (
        ("F6", 0, win32con.VK_F6, partial(overlay.request_set_gps_draw, None, source="wm_hotkey:F6")),
        ("F8", 0, win32con.VK_F8, partial(overlay.request_set_interactive, None, source="wm_hotkey:F8")),
        ("Alt+M", win32con.MOD_ALT, ord("M"), partial(overlay.request_set_interactive, None, source="wm_hotkey:Alt+M")),
        ("Ctrl+Alt+Z", win32con.MOD_ALT | win32con.MOD_CONTROL, ord("Z"), overlay.undo_last_auto),
        ("F9", 0, win32con.VK_F9, floating_poll.native if floating_poll is not None else partial(overlay.request_floating_map,source="wm_hotkey:F9")),
    )
    handlers = {}
    registered_names = []
    failed_names = []
    for index, (name, modifiers, key, handler) in enumerate(entries, 0xA100):
        ctypes.set_last_error(0)
        if u32.RegisterHotKey(None, index, modifiers | 0x4000, key):
            handlers[index] = handler
            registered_names.append(name)
        else:
            err = ctypes.get_last_error()
            failed_names.append(f"{name}(err={err})")
    if registered_names:
        log.info("全局热键已注册: %s", ", ".join(registered_names))
    if failed_names:
        log.warning("部分全局热键注册被占用，已自动启用前台硬件按键兜底: %s", ", ".join(failed_names))

    class NativeFilter(QAbstractNativeEventFilter):
        def nativeEventFilter(self, event_type, message):
            if bytes(event_type) in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == win32con.WM_HOTKEY and msg.wParam in handlers:
                    if floating_poll is not None and msg.wParam==0xA104:
                        if ((msg.lParam>>16)&0xffff)==win32con.VK_F9 and not (msg.lParam&0x000f):
                            floating_poll.native(msg.time)
                    else:handlers[msg.wParam]()
                    return True, 0
            return False, 0

    events = NativeFilter()
    # Ctrl+Alt+Z is deliberately removed by the hub and handled by
    # custom keys; do not present its startup registration as current.
    events.fixed_registration_failures = tuple(
        name.split("(", 1)[0] for name in failed_names if not name.startswith("Ctrl+Alt+Z(")
    )
    events.custom_registration_report = lambda: getattr(getattr(overlay, "_custom_keys", None), "registration_report", None)
    app.installNativeEventFilter(events)
    if floating_poll is not None:
        timer=QTimer(app)
        timer.setTimerType(Qt.TimerType.PreciseTimer)
        timer.setInterval(25)
        from ap_map_overlay.update_hud import UpdateShortcutPoll
        update_poll=UpdateShortcutPoll(
            u32.GetAsyncKeyState, eligible,
            lambda: hub.update_strip.controller,
            lambda: hub.db.auto_check_update and hub.update_preferences.notify,
            hub.db.hotkey_bindings,
            overlay.set_update_hud,
            completion_until=__import__("time").monotonic()+5 if resume_notice or resume_failed else 0,
            resume_failed=resume_failed,
            preferred=lambda:hub.update_preferences.shortcut,
        )
        def service_floating():
            floating_poll.poll()
            update_poll.poll()
            navigation=getattr(hub,"_navigation_hud",None)
            if navigation is not None:navigation.service()
            d=hub._native_map_dialog
            if d is not None and d.isVisible():d.update_float_hover()
        timer.timeout.connect(service_floating)
        timer.start()
        events.floating_timer=timer
        app.aboutToQuit.connect(timer.stop)
        log.info("Floating map F9 UI arbitration enabled (25ms; native event-time and sampled edges)")
    app.aboutToQuit.connect(lambda: [u32.UnregisterHotKey(None, i) for i in handlers])
    return events


def _prepare_update_shutdown(engine,gps,thread,overlay,updater):
    """No activation while any existing writer may still be active."""
    os.environ.pop("AP_UPDATE_REPEAT_CONTEXT",None)
    os.environ.pop("AP_UPDATE_REPEAT_RESUME",None)
    stopped=engine.stop(wait=True)
    overlay_thread=getattr(overlay,"_thread",None)
    if (not stopped or (thread is not None and thread.is_alive())
            or (overlay_thread is not None and overlay_thread.is_alive())
            or not gps.restart_ready()):
        updater.defer_restart_after_exit("writer_not_settled")
        return False
    session=gps.update_resume_session()
    if session is not None:
        os.environ["AP_UPDATE_REPEAT_CONTEXT"]=json.dumps(session,separators=(",", ":"))
        os.environ["AP_UPDATE_REPEAT_RESUME"]=json.dumps(
            {k:session[k] for k in ("route_id","gps_version","lap")},separators=(",", ":"))
    return True


def main(argv=None):
    # Manual installed sources have explicit ports and previously bypassed
    # the global desktop instance mutex. Guard every supported main entry,
    # including clean_manual.run and direct invocation, for process lifetime.
    if not getattr(sys, "frozen", False):
        from manual_update_entry import claim
        from manual_update_gate import Busy
        try:
            claim(Path(__file__).absolute().parent)
        except (Busy, OSError) as error:
            print("StarAtlas manual launch refused: " + str(error), file=sys.stderr)
            return 32
    code=_main(argv)
    if not getattr(sys,"frozen",False):
        import manual_update_public as public_update
        if public_update.pending_restart():
            try:public_update.finish_after_normal_exit(code)
            except (OSError,ValueError,RuntimeError,TypeError) as error:
                print("업데이트 재시작 보류: "+str(error),file=sys.stderr)
                return 1
    return code


def _main(argv=None):
    manual_profile=not getattr(sys,"frozen",False) and (Path(__file__).resolve().parent/"scripts/manual_resource_pins.json").is_file()
    if manual_profile:
        from clean_manual import validate,ROOT
        try:validate(ROOT)
        except (OSError,ValueError,KeyError,TypeError) as error:
            print("수동 설치 자료를 확인하세요: "+str(error)+"\nSETUP-MANUAL.cmd에서 직접 사용할 권리가 있는 호환 자료 폴더를 선택하고 새 수동 설치 폴더를 만든 뒤 START-MANUAL.cmd로 실행하세요. 기존 폴더는 덮어쓰지 않습니다.",file=sys.stderr)
            return 1
        os.environ.update(AP_DISABLE_UPDATE_CHECK="1",AP_DISABLE_WORKSHOP="1",AP_DISABLE_RELEASE_NOTES="1",
            AP_COMPACT_HOME="1",AP_FLOATING_MENU="1",AP_MAP_QUICK_TOOLS="1",
            AP_LOCAL_KIBO_ICON_DIR="",AP_LOCAL_KIBO_PORTRAIT_DIR="")
    from ap_map_overlay.update_restart_wait import wait_for_parent_exit,ENV as WAIT_ENV
    from ap_map_overlay.capture_restart import restart as capture_restart,make_plan,RESUME_ENV
    has_parent=bool(os.environ.get(WAIT_ENV))
    capture_resume=os.environ.pop(RESUME_ENV,"")=="1" and has_parent
    try:ready=wait_for_parent_exit()
    except OSError:ready=False
    if not ready:
        if os.name=="nt":
            ctypes.windll.user32.MessageBoxW(None,"기존 프로그램의 종료를 확인하지 못했어요. 종료된 뒤 다시 실행해 주세요.","StarAtlas",0x10)
        return 1
    parser = argparse.ArgumentParser(description=APP_DISPLAY_NAME)
    parser.add_argument("--debug", action="store_true", help="이번 실행에서 상세 진단 로그 사용")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--no-gui", "--headless-server", action="store_true", help="로컬 지도 서비스와 화면 인식만 시작")
    parser.add_argument("--compat-ui", action="store_true", help="불투명 네이티브 호환 창과 GDI 소프트웨어 렌더링으로 제어판 시작")
    parser.add_argument("--web-hub", action="store_true", help="데스크톱 제어판 대신 웹 제어판 사용(165Hz 게임 오버레이 유지)")
    parser.add_argument("--normal-ui", action="store_true", help="호환 창 기록 초기화 및 기본 UI 복구 시도")
    parser.add_argument("--no-vision-loop", action="store_true", help="오프라인 지도만 사용")
    parser.add_argument("--open-browser", action="store_true", help="웹 지도도 함께 열기")
    parser.add_argument("--record-demo", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--capture-visibility", choices=("pc", "moonlight"), default=None,
                        help="화면 공유 방식 직접 지정 (생략: 저장된 설정)")
    parser.add_argument("--ls-diagnostic",action="store_true",help="이번 실행에서만 LS 화면 합성 상태를 로컬 로그에 기록 (이미지 없음)")
    args = parser.parse_args(argv)
    if not getattr(sys,"frozen",False) and (Path(__file__).resolve().parent/"scripts/manual_resource_pins.json").is_file() and args.port is None:
        args.port=18795
    # Before state, logging, mutex activation, capture or server startup.
    from ap_map_overlay.asset_readiness import frozen_ready, NOTICE
    if not frozen_ready():
        if os.name=="nt":
            ctypes.windll.user32.MessageBoxW(None,NOTICE,"StarAtlas",0x10)
        return 1
    if args.ls_diagnostic:
        from ap_map_overlay.ls_diagnostic import trace
        trace.enabled=True
    quiet_resume, updated_resume = recovery.resume_flags(os.environ)
    resume_failed=os.environ.pop("AP_UPDATE_RESUME_FAILED","")=="1"
    repeat_resume=os.environ.pop("AP_UPDATE_REPEAT_RESUME","")
    repeat_context=os.environ.pop("AP_UPDATE_REPEAT_CONTEXT","")
    resume_map_flag=os.environ.pop("AP_UPDATE_RESUME_MAP","")=="1"
    resume_map=(quiet_resume or capture_resume) and resume_map_flag
    _enable_per_monitor_dpi_awareness()
    explicit_port = args.port is not None
    req_port = 18765 if args.port is None else args.port
    if not 1 <= req_port <= 65535:
        parser.error("포트는 1~65535 사이의 값이어야 합니다.")
    args.port = req_port
    for stream in ("stdout", "stderr"):
        if getattr(sys, stream) is None:
            setattr(sys, stream, open(os.devnull, "w", encoding="utf-8"))

    instance_mutex = None
    startup_loading = None
    if not args.no_gui and not explicit_port:
        instance_mutex, already_running = _acquire_single_instance_mutex()
        if already_running:
            _activate_existing_instance(req_port)
            _close_mutex_handle(instance_mutex)
            return 0

    try:
        # Inspect before this startup writes progress, logs or preferences.
        from ap_map_overlay.first_use import should_offer
        offer_first_use = (not args.no_gui and not quiet_resume and not capture_resume
                           and should_offer(state_dir()))
        guard_path = _ui_guard_path()
        pre_log_dir = diagnostics.log_directory()
        build = recovery.build_identity()
        prev_guard = _load_ui_guard(guard_path,build=build)
        evidence = recovery.crash_evidence(prev_guard,pre_log_dir)
        ui_plan = _resolve_ui_startup_mode(
            guard_path,no_gui=args.no_gui,force_compat=args.compat_ui,
            force_web_hub=args.web_hub,force_normal=args.normal_ui,
            evidence=evidence,build=build)
        web_hub_mode = ui_plan["mode"] == "web_hub"
        if web_hub_mode:
            args.open_browser = not quiet_resume
        # Offer before diagnostics, UI guards or database initialization can
        # create state. The manual writer lease is already held by main().
        if (manual_profile and not args.no_gui and not quiet_resume and not capture_resume
                and ROOT.name=="StarAtlas-Manual" and ROOT.parent.name=="_app"
                and not os.path.lexists(ROOT/"state")):
            from PyQt6.QtCore import Qt
            from PyQt6.QtWidgets import QApplication
            if ui_plan["compat_ui"]:
                os.environ.setdefault("QT_OPENGL","software")
                os.environ.setdefault("QT_QUICK_BACKEND","software")
                if not os.environ.get("QT_QPA_PLATFORM"):
                    os.environ["QT_QPA_PLATFORM"]="windows:fontengine=gdi"
            if QApplication.instance() is None and not ui_plan["compat_ui"]:
                QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
            first_qt=QApplication.instance() or QApplication([sys.argv[0]])
            first_qt.setQuitOnLastWindowClosed(False)
            from legacy_migration import startup_window
            from legacy_migration_ui import offer
            with startup_window(ROOT):
                if not offer(ROOT):return 0
        session = diagnostics.initialize(debug=args.debug,gui=not args.no_gui)
        log = logging.getLogger("ap_map_overlay.startup")
        fallback_notice_detail = recovery.recovery_notice(ui_plan)
        log.info("UI startup mode=%s compat=%s reason=%s prior_evidence=%s failures=%s quiet=%s",
                 ui_plan["mode"],ui_plan["compat_ui"],ui_plan["reason"],evidence,ui_plan["failures"],quiet_resume)
        if fallback_notice_detail:
            session.write_native_note(f"[UIRecovery] mode={ui_plan['mode']} reason={ui_plan['reason']}")

        try:
            is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
        except Exception:
            is_admin = False
        summary_info = session.summary()
        summary_info.update(diagnostics._reported_build_identity())
        log.info("启动环境 %s admin=%s", summary_info, is_admin)
        real_b = summary_info.get("real_windows_build", 0)
        rep_b = summary_info.get("reported_windows_build", 0)
        compat_env = summary_info.get("compat_layer", "")
        if (rep_b and real_b and rep_b != real_b) or compat_env:
            log.warning(
                "检测到 Windows 兼容层或系统版本伪装 (real_build=%s, reported_build=%s, compat_layer=%r)，已按真实内核版本运行",
                real_b, rep_b, compat_env,
            )
        import uvicorn
        from ap_map_overlay.database import MapDatabase, ProgressRecoveryRequired
        from ap_map_overlay.gps_router import GpsNavigator
        from ap_map_overlay.vision_engine import VisionEngine
        from ap_map_overlay.web_server import create_web_app
        qt = None
        ui_attempt = None
        def _begin_ui_attempt(stage):
            attempt = uuid.uuid4().hex
            session.write_native_note("[UIAttemptBegin] " + attempt)
            return _mark_ui_show_pending(guard_path,failures=ui_plan["failures"],
                compat_ui=ui_plan["compat_ui"],persist_compat=ui_plan["persist_compat"],
                build=build,attempt=attempt,stage=stage)

        def _end_ui_attempt(attempt,stage):
            if attempt:
                session.write_native_note("[UIAttemptEnd] " + attempt)
                return _mark_ui_show_succeeded(guard_path,persist_compat=ui_plan["persist_compat"],
                    attempt=attempt,build=build,stage=stage)
            return False

        if not args.no_gui and not web_hub_mode:
            ui_attempt = _begin_ui_attempt("qt_init")
        if not args.no_gui:
            if ui_plan["compat_ui"]:
                os.environ.setdefault("QT_OPENGL", "software")
                os.environ.setdefault("QT_QUICK_BACKEND", "software")
                if not os.environ.get("QT_QPA_PLATFORM"):
                    os.environ["QT_QPA_PLATFORM"] = "windows:fontengine=gdi"
            session.install_qt_handler()
            from PyQt6.QtCore import QTimer, Qt
            from PyQt6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance() is None and not ui_plan["compat_ui"]:
                QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
            qt = QApplication.instance() or QApplication([sys.argv[0]])
            from ap_map_overlay.font_ko import install_application_font
            if not install_application_font(qt):
                log.warning("Local Pretendard font unavailable; using system font fallback")
            qt.setApplicationName(APP_DISPLAY_NAME)
            qt.setApplicationDisplayName(APP_DISPLAY_NAME)
            if ui_plan["compat_ui"]:
                qt.setStyle("Fusion")
            _configure_qt_lifetime(qt)
            if not web_hub_mode:
                _end_ui_attempt(ui_attempt,"qt_ready")
                ui_attempt = None
        listener = None
        last_error = None
        candidate_ports = [args.port] if explicit_port else list(range(args.port, args.port + 11))
        for cand in candidate_ports:
            try:
                listener = bind_local(cand)
                session.port = args.port = cand
                log.info("本地服务监听 127.0.0.1:%d", cand)
                break
            except OSError as error:
                log.warning("本地端口 %d 绑定失败 (%s)", cand, error.errno)
                last_error = error
        if listener is None:
            message = f"无法启动本地星图服务（127.0.0.1:{args.port}）。请检查端口占用或使用 --port 指定其他端口。"
            message_ko = f"로컬 지도 서비스를 시작할 수 없습니다 (127.0.0.1:{args.port}). 포트 사용 여부를 확인하거나 --port로 다른 포트를 지정하세요."
            if qt and not web_hub_mode:
                QMessageBox.warning(None, APP_DISPLAY_NAME, message_ko)
            elif web_hub_mode:
                try:
                    ctypes.windll.user32.MessageBoxW(None, message_ko, APP_DISPLAY_NAME, 0x30 | 0x40000 | 0x10000)
                except Exception:
                    pass
            print(message, last_error, file=sys.stderr)
            return 1

        from ap_map_overlay import workshop_client
        from ap_map_overlay.workshop_access import FILENAME as WORKSHOP_ACCESS_FILE
        workshop_client.configure_private_access(state_dir() / WORKSHOP_ACCESS_FILE)
        _write_active_instance(args.port, ui_plan["mode"])
        with listener:
            from ap_map_overlay.capture_visibility import CaptureVisibilityPreference, FILENAME
            capture_preference = CaptureVisibilityPreference(
                state_dir() / FILENAME, record_demo=args.record_demo, override=args.capture_visibility,
            )
            from ap_map_overlay import portable_update_controller,build_lineage
            portable_root = portable_update_controller.installed_root()
            update_identity=build_lineage.status(portable_root)
            first_portable_run = update_identity["official_auto_update"] and portable_root is not None and not (state_dir() / "user_progress.json").exists() and not (state_dir() / "progress.json").exists()
            try:
                db = MapDatabase()
            except ProgressRecoveryRequired as error:
                _remove_active_instance()
                if qt and not web_hub_mode:
                    QMessageBox.warning(None, APP_DISPLAY_NAME, str(error))
                elif web_hub_mode:
                    try:
                        ctypes.windll.user32.MessageBoxW(None, str(error), APP_DISPLAY_NAME, 0x30 | 0x40000 | 0x10000)
                    except Exception:
                        pass
                print(str(error), file=sys.stderr)
                return 1
            if first_portable_run:
                db.update_filters(auto_check_update=True)
            gps = GpsNavigator(db, state_dir() / "gps_route.json")
            if (quiet_resume or capture_resume) and repeat_resume and len(repeat_resume)<=512:
                try:
                    token=json.loads(repeat_resume)
                    if repeat_context:
                        context=json.loads(repeat_context) if len(repeat_context)<=1024 else None
                        if (not isinstance(context,dict) or not isinstance(token,dict)
                                or any(context.get(k)!=v for k,v in token.items())):
                            token=None
                        else:token=context
                    gps.restore_update_session(token)
                except (ValueError,TypeError):pass
            ctrl, gpu_status = {}, {}
            overlay = hub = engine = None
            parallel_desktop = bool(qt and not web_hub_mode and not quiet_resume and not ui_plan["compat_ui"])
            web_hub_tray = hotkey_filter = None
            if qt and not web_hub_mode:
                ui_attempt = _begin_ui_attempt("background_start" if quiet_resume else "hub_start")
                from ap_map_overlay.control_hub_window import ControlHubWindow
                def make_hub():
                    return ControlHubWindow(
                        db, None, gps, web_port=args.port, gpu_info=lambda: gpu_status,
                        compat_ui=ui_plan["compat_ui"], capture_preference=capture_preference,
                        on_restore_normal_ui=lambda: _clear_ui_guard(guard_path),
                        show_startup_notes=False if quiet_resume else None,
                        defer_startup_tasks=parallel_desktop,
                        offer_first_use=offer_first_use,
                    )
                if parallel_desktop:
                    from ap_map_overlay.startup_readiness import prepare_desktop_startup
                    from ap_map_overlay.vision_engine import StartupAtlasJob, StartupPreparationError
                    try:
                        prepared = prepare_desktop_startup(
                            qt,make_hub,
                            lambda atlases:VisionEngine(db,gps=gps,
                                on_special_kibo=lambda:play_kibo_chime(lambda:db.special_kibo_sound_enabled),
                                prepared_atlases=atlases),
                            lambda:StartupAtlasJob(db.areas))
                    except StartupPreparationError:
                        log.exception("Startup atlas preparation failed")
                        _end_ui_attempt(ui_attempt,"restore_interrupted")
                        _remove_active_instance()
                        return 1
                    except BaseException:
                        _remove_active_instance()
                        raise
                    if prepared is None:
                        log.info("Startup cancelled before engine activation")
                        _end_ui_attempt(ui_attempt,"restore_interrupted")
                        _remove_active_instance()
                        return 0
                    hub,engine,startup_loading = prepared
                    hub.bind_engine(engine)
                    hub._resume_float_after_update=resume_map
                    # The hub stays hidden until capture/service and restart
                    # callbacks are ready. No early GUI/health publication.
                else:
                    hub = make_hub()
                    hub._resume_float_after_update=resume_map
                    log.info("Preparing desktop control hub (compat_ui=%s)", ui_plan["compat_ui"])
                    if quiet_resume:
                        hub.start_background()
                    else:
                        hub.show()
                    if portable_root is not None:
                        hub.enable_portable_update(channel_enabled=update_identity["official_auto_update"])
                    elif manual_profile:hub.enable_manual_public_update()
                    qt.processEvents()
                    _end_ui_attempt(ui_attempt,"background_ready" if quiet_resume else "hub_ready")
                    ui_attempt = None
                    log.info("UI background ready" if quiet_resume else "UI desktop display returned")
                hub._ui_recovery_restore = lambda action: recovery.guard_restore(
                    guard_path,session,action,build=build,compat_ui=ui_plan["compat_ui"])
            elif qt and web_hub_mode:
                try:
                    web_hub_tray = _create_web_hub_tray(qt, args.port, guard_path, db=db)
                    if not web_hub_tray.icon_registered:
                        log.warning("浏览器主控模式原生托盘首次注册未就绪，后台已启动自动重试")
                except Exception as error:
                    log.warning("浏览器主控模式原生托盘初始化失败，继续运行悬浮层: %s", error)
            if engine is None:
                engine = VisionEngine(db, gps=gps, on_special_kibo=(lambda:play_kibo_chime(lambda:db.special_kibo_sound_enabled)) if qt else None)
                if qt:
                    from ap_map_overlay.rare_estimate_ui import RareEstimateBridge
                    engine.rare_estimates = RareEstimateBridge(db)
                if hub:
                    hub.bind_engine(engine)
            if qt and not args.no_vision_loop:
                from ap_map_overlay.gpu_overlay_controller import D3D11FrameLockedOverlay
                overlay = D3D11FrameLockedOverlay(
                    db, engine, web_port=args.port, gps=gps, allow_capture=capture_preference.allow_capture
                )
                if hub is not None:
                    overlay.floating_map_request=hub.floating_map_requested.emit
                    hub.floating_overlay_hwnd=lambda:overlay._hwnd
                if overlay.start():
                    if hub is not None and not hub.compat_ui:
                        from ap_map_overlay.navigation_hud import NavigationHud
                        hub._navigation_hud=NavigationHud(hub,overlay.set_navigation_hud_visible)
                    ctrl.update(get_interactive=lambda: overlay.interactive, get_gps_draw=lambda: overlay.gps_draw_mode,
                                set_interactive=overlay.request_set_interactive, set_gps_draw=overlay.request_set_gps_draw,
                                gpu_active=lambda: True, gpu_adapter=lambda: overlay.gpu_adapter_name,
                                gpu_vram_mb=lambda: overlay.gpu_vram_mb, gpu_present_ms=lambda: overlay.gpu_present_ms,
                                gpu_fps=lambda: overlay.gpu_fps_ema, wgc_info=lambda: overlay.wgc_info)
                    hotkey_filter = register_hotkeys(qt, overlay, hub, resume_notice=updated_resume,resume_failed=resume_failed)
                    if hub:
                        hub.gpu_info = lambda: {"fps": overlay.gpu_fps_ema}
                        hub.capture_backend_info=lambda:overlay.wgc_info
                        hub.hotkeys = hotkey_filter
                    else:
                        ctypes.windll.user32.UnregisterHotKey(None, 0xA103)
                else:
                    gpu_status["error"] = overlay.init_error
            elif not args.no_vision_loop:
                engine.start_background_loop()
            app = create_web_app(db, engine, gps=gps, overlay_ctrl=ctrl)
            server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port, log_level="warning"))
            thread = None
            headless_check = None
            normal_return = False
            try:
                if hub is None:
                    headless_check = schedule_headless_check(db)
                if qt:
                    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
                    thread.start()
                    if hub is not None:
                        def arm_capture(mode,keep_map):
                            from ap_map_overlay.ls_diagnostic import trace
                            capture_restart.arm(make_plan(args,mode,keep_map,trace.enabled,explicit_port=explicit_port))
                        hub.capture_restart_callback=arm_capture
                        hub.capture_restart_cancel=capture_restart.cancel
                    if parallel_desktop:
                        if portable_root is not None:
                            hub.enable_portable_update(channel_enabled=update_identity["official_auto_update"])
                        elif manual_profile:hub.enable_manual_public_update()
                        hub.start_startup_tasks()
                        startup_loading.finish()
                        startup_loading = None
                        hub.show()
                    if args.open_browser:
                        webbrowser.open(f"http://127.0.0.1:{args.port}/")
                    if fallback_notice_detail and not quiet_resume and os.environ.get("AP_SUPPRESS_FALLBACK_MSGBOX") != "1":
                        # Never wait for the notice; the game/service startup continues.
                        tray = web_hub_tray if web_hub_mode else getattr(hub,"tray",None)
                        try:
                            if web_hub_mode and tray and tray.icon_registered:
                                tray.notify(APP_DISPLAY_NAME,fallback_notice_detail)
                            elif not web_hub_mode and tray and tray.isVisible():
                                tray.showMessage(APP_DISPLAY_NAME,fallback_notice_detail)
                            else:
                                raise RuntimeError("recovery tray unavailable")
                        except Exception:
                            threading.Thread(
                                target=lambda text=fallback_notice_detail: ctypes.windll.user32.MessageBoxW(
                                    None,text,APP_DISPLAY_NAME,0x40 | 0x40000 | 0x10000),
                                name="APFallbackNoticeThread",daemon=True).start()
                    from ap_map_overlay.portable_update_controller import mark_startup_ready
                    def report_manual_ready():
                        if manual_profile:
                            from manual_update_entry import schedule_ready
                            schedule_ready(hub,server,thread,listener,schedule=QTimer.singleShot)
                    if parallel_desktop:
                        def finish_desktop_startup():
                            _end_ui_attempt(ui_attempt,"hub_ready")
                            log.info("UI desktop display returned; atlas preparation complete")
                            mark_startup_ready()
                            report_manual_ready()
                        QTimer.singleShot(0,finish_desktop_startup)
                    else:
                        QTimer.singleShot(0, mark_startup_ready)
                        if manual_profile:QTimer.singleShot(0,report_manual_ready)
                    if portable_root is not None:
                        from ap_map_overlay.portable_cleanup import clean_after_startup
                        QTimer.singleShot(1500,lambda:threading.Thread(target=clean_after_startup,name="staratlas-update-cleanup",daemon=True).start())
                    code=qt.exec()
                    if code and portable_update_controller.pending_restart():
                        portable_update_controller.defer_restart_after_exit("nonzero_exit")
                    normal_return = code == 0
                    return code
                if args.open_browser:
                    webbrowser.open(f"http://127.0.0.1:{args.port}/")
                server.run(sockets=[listener])
                normal_return = True
                return 0
            finally:
                if headless_check:
                    headless_check.cancel()
                server.should_exit = True
                if thread:
                    thread.join(5)
                if overlay:
                    overlay.stop()
                if web_hub_tray is not None:
                    web_hub_tray.stop()
                if portable_update_controller.pending_restart():
                    if not _prepare_update_shutdown(engine,gps,thread,overlay,portable_update_controller):
                        log.error("Update deferred: route writer did not settle safely")
                elif capture_restart.armed:
                    capture_restart.settle(engine,gps,thread,overlay)
                elif manual_profile:
                    if normal_return and sys.exc_info()[0] is None:
                        from manual_update_lifecycle import settle_normal_exit
                        settle_normal_exit(engine,gps,db,thread,overlay,diagnostics.shutdown)
                        from manual_update_public import mark_settled
                        mark_settled()
                    else:
                        engine.stop(wait=True)
                else:engine.stop()
                # A failed or interrupted manual close must retain evidence.
                if not manual_profile or (normal_return and sys.exc_info()[0] is None):
                    _remove_active_instance()
                    log.info("领航台正常退出")
    finally:
        if startup_loading is not None:
            startup_loading.finish()
        close_kibo_chime()
        from ap_map_overlay import portable_update_controller
        if sys.exc_info()[0] is not None and portable_update_controller.pending_restart():
            portable_update_controller.defer_restart_after_exit("cleanup_exception")
            os.environ.pop("AP_UPDATE_REPEAT_RESUME",None)
            os.environ.pop("AP_UPDATE_REPEAT_CONTEXT",None)
        if not portable_update_controller.restart_deferred() and not capture_restart.armed:
            _close_mutex_handle(instance_mutex)
        # Deferred recovery retains the mutex handle until actual process exit.


def _entrypoint():
    from ap_map_overlay import portable_update_controller
    from ap_map_overlay.capture_restart import restart as capture_restart
    try:exit_code=main()
    except Exception:
        if capture_restart.armed:
            capture_restart.settled=False
            logging.getLogger("ap_map_overlay.startup").exception("Capture restart shutdown interrupted")
            exit_code=1
        elif not portable_update_controller.pending_restart():raise
        else:exit_code=1
        if portable_update_controller.pending_restart():
            portable_update_controller.defer_restart_after_exit("main_exception")
            logging.getLogger("ap_map_overlay.update").exception("Update exit interrupted")
    if capture_restart.armed:
        try:
            capture_restart.finish(exit_code,shutdown=diagnostics.shutdown)
        except (OSError,ValueError,RuntimeError,TypeError):
            exit_code=1
            if os.name=="nt":
                ctypes.windll.user32.MessageBoxW(None,"자동 재시작을 마치지 못했습니다. StarAtlas를 다시 실행해 주세요. 기존 진행 기록을 초기화하지 마세요.","StarAtlas",0x10)
        return exit_code
    if portable_update_controller.pending_restart():
        try:
            update_result=portable_update_controller.finish_after_exit(exit_code)
            if update_result is False:logging.getLogger("ap_map_overlay.update").warning("Update failed; prior verified overlay restart requested")
            elif update_result is None:logging.getLogger("ap_map_overlay.update").warning("Update startup not confirmed; no competing relaunch")
        except (OSError, ValueError):
            # Do not claim pointer/launch success after a recovery error.
            if os.name == "nt":
                ctypes.windll.user32.MessageBoxW(None, "자동 재실행을 마치지 못했어요. StarAtlas를 다시 실행하거나 복구 도구를 이용해 주세요. 진행 기록을 초기화하지 마세요.", "StarAtlas", 0x10)
    return exit_code


if __name__ == "__main__":
    sys.exit(_entrypoint())
