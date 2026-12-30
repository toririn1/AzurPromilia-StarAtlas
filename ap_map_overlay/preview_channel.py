"""Opt-in owner preview channel; same release checker, bytes and installer as public."""
from pathlib import Path
import hashlib,json,os,tempfile
from . import portable_activation as a,portable_delta as d,release_channel as c

FLAG='update_preview_enabled.txt'
FOLDER='.staratlas-private-preview'
DESCRIPTOR='StarAtlas-update.json'


def available(root):
    try:return d._safe(Path(root)/FOLDER,directory=True).is_dir()
    except (OSError,ValueError):return False


def enabled(root):
    try:
        f=d._safe(a._root(root)/'state'/FLAG)
        return f.stat().st_size==2 and f.read_bytes()==b'on'
    except (OSError,ValueError):return False


def set_enabled(root,on):
    root=a._root(root);path=root/'state'/FLAG
    if on and not available(root):raise c.UpdateError('preview directory unavailable')
    tmp=None
    try:
        if path.exists():d._safe(path)
        with tempfile.NamedTemporaryFile(dir=path.parent,prefix='.preview-mode-',delete=False) as f:
            tmp=Path(f.name);f.write(b'on' if on else b'off');f.flush();os.fsync(f.fileno())
        os.replace(tmp,path)
    finally:
        if tmp is not None and tmp.exists():tmp.unlink()


def _files(root,current):
    folder=Path(root)/FOLDER
    if not available(root):return None
    p=folder/DESCRIPTOR
    if not p.exists():return None
    d._safe(p);n=p.stat().st_size
    if not 0<n<=32768:raise c.UpdateError('invalid preview descriptor size')
    with p.open('rb') as f:raw=f.read(32769)
    obj=json.loads(raw)
    tag=obj.get('tag') if isinstance(obj,dict) else None
    if c._key(tag)<=c._key(current):return None
    name=obj.get('archive_name');release=c.parse_descriptor(obj,c._asset_url(tag,name),current_tag=current)
    expected=release.archive_name or c._archive_names(tag,release.format=='delta',release.base_tag)[0]
    if name!=expected:raise c.UpdateError('invalid preview archive name')
    archive=d._safe(folder/expected)
    if archive.stat().st_size!=release.archive_size:raise c.UpdateError('preview archive size mismatch')
    return raw,release,archive


def check(root,current):
    result=_files(root,current)
    if result is None:return None
    raw,release,archive=result;tag=release.tag
    desc_name=c.direct_descriptor_name(current) if release.archive_name else DESCRIPTOR
    desc_url=c._asset_url(tag,desc_name)
    def asset(name,size,digest):return {'name':name,'state':'uploaded','size':size,'digest':'sha256:'+digest,'browser_download_url':c._asset_url(tag,name)}
    listing=json.dumps([{'tag_name':tag,'draft':False,'prerelease':not bool(c._key(tag)[3]),'assets':[asset(desc_name,len(raw),hashlib.sha256(raw).hexdigest()),asset(archive.name,release.archive_size,release.archive_sha256)]}]).encode()
    # The exact same production checker validates descriptor metadata, identity,
    # compatible base and archive name. Only transport is local, never spoofed DNS.
    def fetch(url,limit):
        data=listing if url==c.API else raw if url==desc_url else None
        if data is None or len(data)>limit:raise c.UpdateError('unexpected preview request')
        return data
    return c.check_release(current,fetch=fetch)


def download(root,release,progress):
    current=a.read_pointer(root).current.tag;result=_files(root,current)
    if result is None or result[1]!=release:raise c.UpdateError('preview offer changed')
    archive=result[2]
    def opener(url):
        if url!=release.archive_url:raise c.UpdateError('unexpected preview archive')
        return d._safe(archive).open('rb')
    # Reuse the real updater's bounded stream, SHA256 and cache handling.
    return c.download_verified(root,release,opener=opener,progress=progress)
