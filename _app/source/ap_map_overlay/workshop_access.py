"""Local workshop opt-in state and exact public-request allowlist."""
from __future__ import annotations
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit, parse_qsl

OFF, PUBLIC, SHARE = "off", "public", "share"
MODES = (OFF, PUBLIC, SHARE)
OFFICIAL_ORIGIN = "https://xingtu.lucidmaple.cc"
FILENAME = "workshop_access.json"


class WorkshopAccess:
    def __init__(self, path: Path):
        self.path = path
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            value = raw.get("mode") if isinstance(raw, dict) else None
            startup = isinstance(raw,dict) and raw.get("startup_refresh") is True
        except (OSError, ValueError):
            value = None
            startup = False
        self.mode = value if value in MODES else OFF
        self.startup_refresh = bool(startup and self.mode != OFF)

    @property
    def effective_mode(self):
        return OFF if os.environ.get("AP_DISABLE_WORKSHOP") == "1" else self.mode

    def select(self, mode):
        if mode not in MODES:
            raise ValueError("Unknown workshop access mode")
        self._save(mode,self.startup_refresh and mode != OFF)

    def select_startup_refresh(self, enabled):
        if type(enabled) is not bool or (enabled and self.mode == OFF):
            raise ValueError("공개 열람을 먼저 허용하세요.")
        self._save(self.mode,enabled)

    def _save(self,mode,startup):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = None
        try:
            with NamedTemporaryFile("w", encoding="utf-8", dir=self.path.parent,
                                    prefix=".workshop-access-", suffix=".tmp", delete=False) as stream:
                temp = Path(stream.name)
                json.dump({"mode": mode, "startup_refresh": startup}, stream)
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temp, self.path)
            temp = None
            self.mode = mode
            self.startup_refresh = startup
        finally:
            if temp is not None:
                try:
                    temp.unlink()
                except OSError:
                    pass


def is_official_url(url):
    try:
        u = urlsplit(url)
        return u.scheme == "https" and u.netloc == "xingtu.lucidmaple.cc" and not u.fragment
    except ValueError:
        return False


def public_request_allowed(method, url, *, payload=None, headers=None):
    """No credentials, device ID, state, writes, redirects or unknown API paths."""
    if method != "GET" or payload is not None or headers or not is_official_url(url):
        return False
    u = urlsplit(url)
    if u.path == "/v1/workshop/routes":
        try:
            pairs = parse_qsl(u.query, keep_blank_values=True, strict_parsing=True, max_num_fields=6)
        except ValueError:
            return False
        keys = [k for k, v in pairs]
        return len(set(keys)) == len(keys) and set(keys) <= {"area", "tag", "q", "sort", "page", "limit"}
    return bool(re.fullmatch(r"/v1/workshop/routes/[A-Za-z0-9_-]{1,128}", u.path)) and not u.query
