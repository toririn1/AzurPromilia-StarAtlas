"""Wait only on an inherited handle to our exiting updater parent.

No game/process discovery, termination, or state I/O. A failed or timed-out
wait must stop startup before opening the portable state.
"""
import ctypes
from ctypes import wintypes
import os,re,subprocess,sys

ENV="AP_UPDATE_WAIT_PARENT_HANDLE"
TIMEOUT_MS=30000

def _kernel():
    k=ctypes.WinDLL("kernel32",use_last_error=True)
    k.GetCurrentProcess.argtypes=[];k.GetCurrentProcess.restype=wintypes.HANDLE
    k.DuplicateHandle.argtypes=[wintypes.HANDLE,wintypes.HANDLE,wintypes.HANDLE,
        ctypes.POINTER(wintypes.HANDLE),wintypes.DWORD,wintypes.BOOL,wintypes.DWORD]
    k.DuplicateHandle.restype=wintypes.BOOL
    k.GetProcessId.argtypes=[wintypes.HANDLE];k.GetProcessId.restype=wintypes.DWORD
    k.WaitForSingleObject.argtypes=[wintypes.HANDLE,wintypes.DWORD];k.WaitForSingleObject.restype=wintypes.DWORD
    k.CloseHandle.argtypes=[wintypes.HANDLE];k.CloseHandle.restype=wintypes.BOOL
    return k

def launch_after_parent_exit(argv,*,cwd,env,popen=subprocess.Popen):
    if sys.platform!="win32":raise OSError("parent-exit restart requires Windows")
    k=_kernel();parent=k.GetCurrentProcess();handle=wintypes.HANDLE()
    # SYNCHRONIZE and PROCESS_QUERY_LIMITED_INFORMATION, for this process only.
    if not k.DuplicateHandle(parent,parent,parent,ctypes.byref(handle),0x101000,True,0):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        si=subprocess.STARTUPINFO()
        si.lpAttributeList={"handle_list":[handle.value]}
        return popen(argv,cwd=cwd,env={**env,ENV:str(handle.value)},shell=False,
                     close_fds=True,startupinfo=si)
    finally:k.CloseHandle(handle)

def wait_for_parent_exit(env=None):
    env=os.environ if env is None else env
    raw=env.pop(ENV,None)
    if raw is None:return True
    if sys.platform!="win32" or not re.fullmatch(r"[1-9][0-9]{0,19}",raw):return False
    value=int(raw)
    if value>=1<<(8*ctypes.sizeof(ctypes.c_void_p)):return False
    k=_kernel();handle=wintypes.HANDLE(value)
    # Only the actual creator process's inherited handle is accepted.
    pid=k.GetProcessId(handle)
    if not pid or pid!=os.getppid():
        return False
    try:return k.WaitForSingleObject(handle,TIMEOUT_MS)==0
    finally:k.CloseHandle(handle)
