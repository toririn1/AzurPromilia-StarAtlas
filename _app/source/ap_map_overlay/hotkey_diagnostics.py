"""Explicit local hotkey diagnosis; no key injection or privilege changes."""
from __future__ import annotations

import ctypes
from ctypes import wintypes

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
TOKEN_QUERY = 0x0008
TOKEN_ELEVATION = 20


class _TokenElevation(ctypes.Structure):
    _fields_ = [("TokenIsElevated", wintypes.DWORD)]


class _WinTokenMetadata:
    """Only token elevation metadata; handles are closed on every path."""
    def __init__(self):
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        for fn, args, result in (
            (self.kernel.GetCurrentProcess, [], wintypes.HANDLE),
            (self.kernel.OpenProcess, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            (self.kernel.CloseHandle, [wintypes.HANDLE], wintypes.BOOL),
            (self.advapi.OpenProcessToken, [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)], wintypes.BOOL),
            (self.advapi.GetTokenInformation, [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
            (self.user.GetWindowThreadProcessId, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
        ):
            fn.argtypes, fn.restype = args, result

    def _elevation(self, process):
        if not process:
            return None
        token = wintypes.HANDLE()
        if not self.advapi.OpenProcessToken(process, TOKEN_QUERY, ctypes.byref(token)):
            return None
        try:
            value = _TokenElevation()
            size = wintypes.DWORD()
            if not self.advapi.GetTokenInformation(token, TOKEN_ELEVATION, ctypes.byref(value),
                                                   ctypes.sizeof(value), ctypes.byref(size)):
                return None
            if size.value != ctypes.sizeof(value) or value.TokenIsElevated not in (0, 1):
                return None
            return bool(value.TokenIsElevated)
        finally:
            self.kernel.CloseHandle(token)

    def self_elevation(self):
        # GetCurrentProcess returns a pseudo-handle, not an owned handle.
        return self._elevation(self.kernel.GetCurrentProcess())

    def _pid(self, hwnd):
        pid = wintypes.DWORD()
        if not hwnd or not self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
            return 0
        return pid.value

    def target_elevation(self, hwnd):
        pid = self._pid(hwnd)
        if not pid:
            return None
        process = self.kernel.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not process:
            return None
        try:
            result = self._elevation(process)
            # A disappearing or reassigned HWND is not a reliable observation.
            return result if self._pid(hwnd) == pid else None
        finally:
            self.kernel.CloseHandle(process)


def bound_hwnd(capture):
    try:
        return int(capture.last_hwnd or 0) if capture is not None and capture.binding_current() else 0
    except (OSError, RuntimeError, AttributeError, TypeError, ValueError):
        return 0


def _read(callback):
    try:
        value = callback()
        return value if type(value) is bool else None
    except (OSError, RuntimeError, AttributeError, TypeError, ValueError):
        return None


def inspect_privileges(capture=None, *, check_target=False, metadata_factory=None):
    """One explicit observation; no enumeration, retries, or background query."""
    try:
        api = (metadata_factory or _WinTokenMetadata)()
    except (OSError, RuntimeError, AttributeError):
        return None, None, "unknown"
    own = _read(api.self_elevation)
    if not check_target:
        return own, None, "unchecked"
    hwnd = bound_hwnd(capture)
    if not hwnd:
        return own, None, "unbound"
    target = _read(lambda: api.target_elevation(hwnd))
    if bound_hwnd(capture) != hwnd:
        return own, None, "unknown"
    return own, target, "checked" if target is not None else "unknown"


def describe_privileges(own, target, state):
    name = {True: "관리자 실행", False: "일반 실행", None: "확인 불가"}
    first = "StarAtlas: " + name[own]
    if state == "unchecked":
        return first, "대상 창 권한은 점검 버튼으로 확인하세요. 일반 권한 실행을 권장합니다."
    if state == "unbound":
        return first + " · 대상 창: 미연결", "게임 창을 연결한 뒤 다시 점검하세요. 제어판과 지도 버튼은 그대로 사용할 수 있습니다."
    first += " · 대상 창: " + name[target]
    if own is False and target is True:
        return first, ("실행 권한이 다릅니다. 게임 중 단축키 입력이 제한될 수 있습니다. "
                       "가능하면 게임을 일반 권한으로 실행하세요. 게임이 관리자 실행을 요구할 때만 "
                       "StarAtlas를 정상 종료한 뒤 실행 파일을 우클릭해 관리자 권한으로 다시 실행하세요.")
    if own is True and target is False:
        return first, "실행 권한이 다릅니다. 권한 부족으로 단정할 수 없습니다. 특별한 이유가 없다면 다음 실행은 일반 권한을 권장합니다."
    if own is None or target is None:
        return first, "권한을 비교할 수 없습니다. 관리자 실행이 필요하다고 단정할 수 없습니다. 제어판과 지도 버튼을 이용하거나 다시 점검하세요."
    return first, "관리자 실행 여부가 같습니다. 단축키 충돌이나 게임 창 인식 상태를 확인하세요. 이 점검은 실제 키 입력 성공을 보장하지 않습니다."


def describe_registration(events, bindings):
    if events is None:
        return "단축키 등록: 확인 전"
    fixed = getattr(events, "fixed_registration_failures", None)
    report = getattr(events, "custom_registration_report", None)
    custom = report() if callable(report) else None
    parts = []
    if fixed is None:
        parts.append("고정키 등록: 확인 전")
    elif fixed:
        parts.append("시작 시 고정키 등록 실패: " + ", ".join(fixed))
    else:
        parts.append("시작 시 고정키 등록 성공")
    if custom is not None and custom[0] == tuple(bindings):
        if custom[1]:
            parts.append("최근 사용자 단축키 등록 실패: " + ", ".join(custom[1]) + " (기존 대체 입력 사용)")
        else:
            parts.append("최근 사용자 단축키 등록 성공")
    else:
        parts.append("사용자 단축키 등록: 확인 전")
    return "\n".join(parts)
