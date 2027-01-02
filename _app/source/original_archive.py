"""User-consented import of exactly one official upstream archive; never execute it."""
from __future__ import annotations

import hashlib
import os
import shutil
import ssl
import stat
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path

from scripts.local_asset_import import _verify_stream

@dataclass(frozen=True)
class ArchiveSpec:
    url: str
    size: int
    sha256: str
    prefix: str

OFFICIAL = ArchiveSpec(
    "https://github.com/hikari1995/AzurPromilia-StarAtlas/releases/download/v1.2.0/AzurPromilia-StarAtlas-v1.2.0-win64.zip",
    174576936,
    "2083f9671d57291e5f3246b09d00f37e616b863014250e9f496fe25dd92c3fd1",
    "\u84dd\u8272\u661f\u539f\u9886\u822a\u53f0/_internal/",
)
ASSET_HOSTS = frozenset(("release-assets.githubusercontent.com", "objects.githubusercontent.com"))
ALLOWED_SUFFIXES = frozenset((".png", ".jpg", ".jpeg", ".webp", ".ico", ".svg", ".json", ".js"))
CHUNK = 1024 * 1024
MAX_MEMBERS = 4096
READ_TIMEOUT = 15
TOTAL_TIMEOUT = 900

class OriginalError(ValueError):
    pass

class Cancelled(RuntimeError):
    pass

def need(value, code):
    if not value:
        raise OriginalError(code)

def no_cancel():
    pass

def quiet_progress(done, total):
    pass

def quiet_status(event, **counts):
    pass

def checked_url(url, spec, first=False):
    try:
        u = urllib.parse.urlsplit(url)
        need(u.scheme == "https" and u.username is None and u.password is None
             and u.port in (None, 443) and not u.fragment
             and not any(ord(c) < 33 or c == "\\" for c in url), "redirect_rejected")
        if first or u.hostname == "github.com":
            need(url == spec.url, "redirect_rejected")
        else:
            need(u.hostname in ASSET_HOSTS and u.path.startswith("/") and len(u.path) > 1,
                 "redirect_rejected")
        return url
    except (ValueError, TypeError) as err:
        raise OriginalError("redirect_rejected") from err

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def official_opener():
    # Default trusted TLS roots; no cookies, custom credentials, or proxy settings.
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}), NoRedirect(),
        urllib.request.HTTPSHandler(context=ssl.create_default_context()),
    )

def download(destination, spec=OFFICIAL, *, cancel=no_cancel, progress=quiet_progress, opener=None):
    """Stream to an exclusive file, enforce exact size and digest, delete only own partial."""
    opener = official_opener() if opener is None else opener
    url = checked_url(spec.url, spec, first=True)
    deadline = time.monotonic() + TOTAL_TIMEOUT
    created = False
    complete = False
    def check():
        cancel()
        need(time.monotonic() <= deadline, "download_timeout")
    try:
        for _ in range(6):
            check()
            req = urllib.request.Request(url, headers={"User-Agent": "StarAtlas-Portable", "Accept-Encoding": "identity"})
            try:
                response = opener.open(req, timeout=READ_TIMEOUT)
            except urllib.error.HTTPError as err:
                with err:
                    if err.code in (301,302,303,307,308):
                        target = err.headers.get("Location")
                        need(isinstance(target, str) and len(target)<=8192, "redirect_rejected")
                        url = checked_url(target, spec)
                        continue
                    raise OriginalError("download_failed") from err
            with response:
                need(response.status == 200 and response.geturl() == url, "download_failed")
                need(response.headers.get("Content-Encoding", "identity").lower() == "identity", "download_failed")
                length = response.headers.get("Content-Length")
                if length is not None:
                    need(length.isdecimal() and int(length) == spec.size, "archive_size")
                h = hashlib.sha256()
                n = 0
                with Path(destination).open("xb") as out:
                    created = True
                    progress(0, spec.size)
                    while True:
                        check()
                        b = response.read1(min(CHUNK, spec.size-n+1))
                        if not b:
                            break
                        n += len(b)
                        need(n <= spec.size, "archive_size")
                        h.update(b)
                        out.write(b)
                        progress(n, spec.size)
                check()
                need(n == spec.size and h.hexdigest() == spec.sha256, "archive_digest")
                complete = True
                return
        raise OriginalError("redirect_rejected")
    finally:
        if created and not complete:
            Path(destination).unlink(missing_ok=True)

class CheckedReader:
    def __init__(self, source, cancel):
        self.source, self.cancel = source, cancel
    def read(self, n):
        self.cancel()
        return self.source.read(n)

def extract_verified(archive, target, rows, spec=OFFICIAL, *, cancel=no_cancel, progress=quiet_progress):
    """Verify the same open file before ZIP parsing, extract pinned resources only."""
    from clean_manual import chain, relpath, safe
    archive = chain(archive)
    target = chain(target)
    need(not target.exists() and target.parent.is_dir(), "target_exists")
    with archive.open("rb") as inp:
        need(os.fstat(inp.fileno()).st_size == spec.size, "archive_size")
        h = hashlib.sha256()
        n = 0
        while True:
            cancel()
            b = inp.read(CHUNK)
            if not b:
                break
            n += len(b)
            need(n <= spec.size, "archive_size")
            h.update(b)
        need(n == spec.size and h.hexdigest() == spec.sha256, "archive_digest")
        inp.seek(0)
        with zipfile.ZipFile(inp) as z:
            infos = z.infolist()
            need(0 < len(infos) <= MAX_MEMBERS, "archive_members")
            names, seen = {}, set()
            for i in infos:
                cancel()
                name = i.filename.rstrip("/") if i.is_dir() else i.filename
                need(i.orig_filename == i.filename, "archive_member_unsafe")
                relpath(name)
                key = name.casefold()
                need(key not in seen and not i.flag_bits & 1 and not i.external_attr & 0x400
                     and stat.S_IFMT(i.external_attr >> 16) in ((0,stat.S_IFDIR) if i.is_dir() else (0,stat.S_IFREG)),
                     "archive_member_unsafe")
                need(i.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "archive_member_unsafe")
                seen.add(key)
                names[name] = i
            # Exact publisher prefix only. Ignore all other members, including binaries.
            selected = []
            for entry, required in rows:
                name = spec.prefix + entry.path.as_posix()
                i = names.get(name)
                need(entry.path.suffix.lower() in ALLOWED_SUFFIXES, "resource_type")
                if i is None:
                    need(not required, "resource_missing")
                    continue
                need(not i.is_dir() and 0 < i.file_size <= 2 * entry.size, "resource_size")
                selected.append((entry, i))
            target.mkdir()
            total = sum(e.size for e,_ in selected)
            n = 0
            progress(0,total)
            for entry, info in selected:
                cancel()
                dst = safe(target,entry.path)
                dst.parent.mkdir(parents=True, exist_ok=True)
                with z.open(info) as data, dst.open("xb") as out:
                    _verify_stream(CheckedReader(data,cancel),entry,out)
                n += entry.size
                progress(n,total)
            cancel()
    return len(selected)

def install_official(code_root, dest, manifest, work, *, authorized=False,
                     cancel=no_cancel, progress=quiet_progress, status=quiet_status,
                     local_archive=None):
    """Production uses the fixed official URL; local_archive is an offline QA input,
    still subject to the same exact publisher size/hash and resource pins."""
    from clean_manual import chain, resources, install, source_rows
    need(authorized, "consent_required")
    code_root, dest, manifest, work = map(chain,(code_root,dest,manifest,work))
    need(not dest.exists() and dest.parent.is_dir(), "target_exists")
    need(work == chain(code_root.parent.parent/"_work"), "work_location")
    need(dest == chain(code_root.parent/"StarAtlas-Manual"), "target_location")
    need(manifest == chain(code_root.parent/"clean-source-manifest.json"), "manifest_location")
    rows = resources(code_root)
    _, source = source_rows(manifest)
    # Archive + selective temp + installed resources + code + conservative margin.
    peak = OFFICIAL.size + 2*sum(e.size for e,_ in rows) + sum(e.size for e,_ in source) + 64*1024**2
    need(shutil.disk_usage(work.parent).free >= peak, "disk_space")
    cancel()
    work.mkdir(exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix="original-",dir=work))
    try:
        archive = stage/"original.zip" if local_archive is None else chain(local_archive)
        status("original_download_started" if local_archive is None else "original_local_archive")
        if local_archive is None:
            download(archive,cancel=cancel,progress=progress)
        status("original_extract_started")
        extract_verified(archive,stage/"resources",rows,cancel=cancel,progress=progress)
        status("original_extract_finished")
        cancel()
        return install(code_root,stage/"resources",dest,manifest,authorized=True,status=status,cancel=cancel)
    finally:
        # Only this invocation's private temporary directory, never selected originals.
        if stage.exists():
            chain(stage)
            shutil.rmtree(stage)
