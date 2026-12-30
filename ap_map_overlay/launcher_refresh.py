"""One-shot upgrade of a known, previously released root launcher after safe startup."""
from __future__ import annotations
import base64,hashlib,os,tempfile,zlib
from pathlib import Path
from . import launcher_payload as payload,portable_activation as activation,portable_delta as delta

# Exact prior executable bytes, not merely a matching filename or a PE signature.
KNOWN_ROOT_LAUNCHERS=frozenset({
    '85460035709069dd180913d334c5dcf4d67ce714babf1bd5fc60525c972d4d2e',
    '44b1ee5591f121f374378652b51de508f0c151e592170f8a7fb216b43f5100e7',
    '16310a7701217fe0a97de454cf2fd62e84e0a4b0b8b26ddfd7e10b48bc1e9327',
    '170d93721c7ab8551d1895ebb8ab9f241bd31de5f8eb24d904905be679bbd106',
})


def refresh_root_launcher(root, *, known=KNOWN_ROOT_LAUNCHERS):
    root=delta._chain(activation._root(root));pointer=activation.read_pointer(root)
    launcher=delta._safe(root/'StarAtlas.exe')
    if launcher.stat().st_size>1024*1024:return False
    original=activation._hash(launcher)
    if original==payload.LAUNCHER_SHA256 or original not in known:return False
    data=zlib.decompress(base64.b64decode(payload.LAUNCHER_ZLIB_BASE64,validate=True))
    if not data.startswith(b'MZ') or len(data)>1024*1024 or hashlib.sha256(data).hexdigest()!=payload.LAUNCHER_SHA256:raise ValueError('invalid embedded launcher')
    tmp=None
    try:
        with tempfile.NamedTemporaryFile(dir=root,prefix='.staratlas-launcher-',suffix='.tmp',delete=False) as f:
            tmp=Path(f.name);f.write(data);f.flush();os.fsync(f.fileno())
        if activation.read_pointer(root)!=pointer or activation._hash(delta._safe(launcher))!=original:raise ValueError('install changed while upgrading launcher')
        os.replace(tmp,launcher)
        return True
    finally:
        if tmp is not None and tmp.exists():tmp.unlink()