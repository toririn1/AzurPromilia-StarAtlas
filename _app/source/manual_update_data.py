"""Recognized manual portable local data and exact interpreter binding.

No guessing unknown program paths. Preparation never enumerates these data
trees; their contents are inspected only by the quiescent swap coordinator.
"""
from pathlib import Path
import os
import clean_manual as cm

LOCAL_DIRS=("state","logs","route_catalog")
RUNTIME_POINTER=".manual-python-path.txt"

def binding(root):
    root=cm.chain(root)
    exe=cm.chain(root/"_runtime/python/python.exe")
    cm.require(exe.is_file() and cm.plain(exe),"기존 실행 환경 확인 필요")
    return str(exe.absolute()).encode("utf8")

def bind_stage(root,installed):
    # Only call on a freshly created verified stage, never on live old root.
    p=cm.chain(installed/RUNTIME_POINTER)
    cm.require(p.is_file() and cm.plain(p),"준비 실행 환경 정보 없음")
    raw=binding(root)
    # Exclusive temporary file followed by replace in the private stage.
    tmp=p.with_name(RUNTIME_POINTER+".binding-pending")
    with tmp.open("xb") as f:
        f.write(raw);f.flush();os.fsync(f.fileno())
    os.replace(tmp,p)

def verify_binding(root,installed):
    p=cm.chain(installed/RUNTIME_POINTER)
    cm.require(p.is_file() and cm.plain(p) and p.stat().st_size<=4096,"실행 환경 정보 불일치")
    cm.require(p.read_bytes()==binding(root),"준비된 실행 환경 경로 불일치")
