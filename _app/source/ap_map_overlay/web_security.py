"""Loopback dashboard browser boundary; not authorization against a local process."""
import re

LOCAL_HEADER = "X-StarAtlas-Local"
LOCAL_HEADER_VALUE = "1"
_HOST = re.compile(r"^(127\.0\.0\.1|localhost|\[::1\])(?::([1-9][0-9]{0,4}))?$", re.I)
_SAFE = {"GET", "HEAD", "OPTIONS"}

def rejection(scope):
    """Returns (status, reason) or None; only literal local HTTP hosts permitted.

    Browser JS cannot set our non-simple header cross-origin without a CORS
    preflight; no CORS approval is implemented. CLI users on this host set the
    same explicit header. Origin/Fetch-Metadata and Host checks also prevent
    cross-origin requests and DNS rebinding. Does not protect from malicious
    local processes, user-installed browser extensions or same-origin XSS.
    """
    headers = {}
    for k,v in scope.get("headers",()):
        headers.setdefault(k.lower(), []).append(v)
    host_values = headers.get(b"host", [])
    if len(host_values) != 1:
        return 403,"Invalid local Host"
    try:
        host = host_values[0].decode("ascii").lower()
    except UnicodeError:
        return 403,"Invalid local Host"
    match = _HOST.fullmatch(host)
    if not match:
        return 403,"Invalid local Host"
    port = int(match.group(2) or 80)
    server = scope.get("server")
    if not 1 <= port <= 65535 or not server or server[1] != port:
        return 403,"Invalid local Host port"
    # No proxy/reverse tunnel is part of the dashboard contract.
    if any(key in headers for key in (b"forwarded",b"x-forwarded-host",b"x-forwarded-proto",b"x-forwarded-for",b"x-forwarded-port")):
        return 403,"Local direct access only"
    api = scope.get("path","") == "/api" or scope.get("path","").startswith("/api/")
    method = scope.get("method","GET").upper()
    if api or method not in _SAFE or scope.get("type")=="websocket":
        origin = headers.get(b"origin",[])
        # Origin serialisation omits :80 for standard HTTP; canonicalise it.
        canonical_host = match.group(1).lower() + (f":{port}" if port != 80 else "")
        allowed_origin = ("http://"+canonical_host).encode("ascii")
        if origin and (len(origin)!=1 or origin[0].lower()!=allowed_origin):
            return 403,"Cross-origin local API access refused"
        site = headers.get(b"sec-fetch-site",[])
        if site and (len(site)!=1 or site[0] not in (b"same-origin",b"none")):
            return 403,"Cross-site local API access refused"
    if method not in _SAFE:
        if headers.get(LOCAL_HEADER.lower().encode("ascii"),[]) != [LOCAL_HEADER_VALUE.encode("ascii")]:
            return 403,"Explicit local request header required"
    # No WebSocket endpoints currently; fail closed if added accidentally.
    if scope.get("type")=="websocket":
        return 403,"WebSocket unavailable"
    return None
