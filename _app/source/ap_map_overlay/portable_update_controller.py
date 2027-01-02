"""One-click portable update transaction. No user data or game process changes."""
from __future__ import annotations
from dataclasses import dataclass,replace
from pathlib import Path
import subprocess,sys,threading,os,time,secrets,re
from . import portable_activation as activation
from . import portable_update as staging
from . import release_channel as channel
from . import portable_delta as delta
from .portable_delta import RecoveryRequired
from . import update_error_state as errors
from . import preview_channel as preview
from . import build_lineage as identity
from .update_restart_wait import launch_after_parent_exit
class RejectedRelease(RecoveryRequired):pass

@dataclass(frozen=True)
class PendingUpdate:
    root:Path
    current:activation.Version
    target:activation.Version
    release:channel.Release
    lineage:identity.Lineage=identity.OFFICIAL
    source_manifest_sha256:str|None=None

_lock=threading.Lock()
_pending:PendingUpdate|None=None
_deferred=None

def installed_root(exe=None, *, raise_access_errors=False):
    """Only the explicit, already initialized portable layout is eligible."""
    if exe is None:
        if not getattr(sys,'frozen',False):return None
        exe=Path(sys.executable)
    else:exe=Path(exe)
    try:
        exe=exe.resolve();version=exe.parent
        if exe.name!='StarAtlas.exe' or version.parent.name!='staratlas-versions':return None
        root=version.parent.parent
        p=activation.read_pointer(root)
        if p.current.tag!=version.name or activation.executable(root,p.current)!=exe:return None
        return root
    except FileNotFoundError:return None
    except OSError:
        if raise_access_errors:raise
        return None
    except ValueError:return None

def checked_installed_root():
    """Update UI can report confirmed access failures instead of 'unsupported'."""
    return installed_root(raise_access_errors=True)

def check_available():
    root=checked_installed_root()
    if root is None:return None
    try:eligible,_=identity.require_official(root)
    except OSError:raise
    except (ValueError,KeyError,TypeError):return None
    try:pointer,_=identity.require_official(root,verify=True)
    except (OSError,ValueError,KeyError,TypeError) as error:raise RecoveryRequired("official package changed") from error
    if pointer!=eligible:raise RecoveryRequired("install changed before update check")
    current=pointer.current.tag
    selected=preview.read(root)
    def authorize():
        preview.require_selection(root,selected)
        if activation.read_pointer(root)!=pointer:raise RecoveryRequired('install changed during update check')
    offer=channel.check_release(current,selected_channel=selected.channel,authorize=authorize)
    authorize()
    if offer is not None:
        identity.require_release(offer)
        if offer.selection_epoch!=selected.epoch:offer=replace(offer,selection_epoch=selected.epoch)
        preview.require_offer(root,offer)
        if errors.is_failed(root,offer):raise RejectedRelease("known failed update")
    return offer

def prepare_update(release,*,progress=lambda n,total:None,root=None,downloader=channel.download_verified,stager=staging.stage_verified_zip):
    if root is None:root=installed_root()
    if root is None:raise activation.ActivationError('unsupported install layout')
    root=Path(root)
    try:pointer,source_manifest=identity.require_official(root,verify=True)
    except (OSError,ValueError,KeyError,TypeError) as error:raise RecoveryRequired("unverified local update lineage") from error
    identity.require_release(release)
    preview.require_offer(root,release)
    source_digest=delta.digest(source_manifest)
    if errors.is_failed(root,release):raise RejectedRelease("known failed update")
    if not channel.eligible(pointer.current.tag,release.tag,release.channel):raise activation.ActivationError('not a newer version in selected channel')
    if release.format not in ("full","delta"):raise activation.ActivationError("unsupported format")
    errors.record(root,"prepare","start",target=release)
    base=None
    if release.format=="delta":_,_,base=delta.verified_base(root,release)
    target=activation.Version(release.tag,release.exe_sha256)
    existing=root/'staratlas-versions'/release.tag
    if existing.exists():
        if not existing.is_dir() or existing.is_symlink() or existing.is_junction():raise activation.ActivationError('invalid staged directory')
        if release.format=="delta":delta.verify_target(existing,release,base)
        else:staging._verify_manifest(existing,release.tag,activation.EXE,release.source_commit)
        identity.require_target(existing,release)
        stage=existing
    else:
        def guarded_progress(n,total):
            preview.require_offer(root,release)
            progress(n,total)
        preview.require_offer(root,release)
        archive=Path(downloader(root,release,progress=guarded_progress))
        try:
            preview.require_offer(root,release)
            current,manifest=identity.require_official(root,verify=True)
            if current!=pointer or delta.digest(manifest)!=source_digest:raise activation.ActivationError("lineage changed during download")
            preview.require_offer(root,release)
            if release.format=="delta":stage=delta.stage_delta(archive,root,release)
            else:stage=stager(archive,root,tag=release.tag,digest=release.archive_sha256,commit=release.source_commit,exe_name=activation.EXE,release=release)
        finally:
            cache=root/'.staratlas-update-cache'
            if archive.parent==cache and archive.name.startswith('download-') and archive.suffix=='.zip' and archive.is_file() and not archive.is_symlink() and not archive.is_junction():
                try:archive.unlink()
                except OSError:pass
    # Bind the staged binary to the release descriptor as well as its manifest.
    if activation.executable(root,target).parent!=stage:raise activation.ActivationError('staged binary mismatch')
    identity.require_target(stage,release)
    current,manifest=identity.require_official(root,verify=True)
    if current!=pointer or delta.digest(manifest)!=source_digest:raise activation.ActivationError('install version changed')
    preview.require_offer(root,release)
    errors.record(root,"prepare","verified",target=target)
    return PendingUpdate(root,pointer.current,target,release,identity.OFFICIAL,source_digest)

def _validate_pending(pending,*,target=True,verify=True,selection=True):
    if selection:preview.require_offer(pending.root,pending.release)
    try:
        pointer,m=identity.require_official(pending.root,verify=verify)
        identity.require_release(pending.release)
        if pending.lineage!=identity.OFFICIAL or pointer.current!=pending.current or pending.source_manifest_sha256!=delta.digest(m):
            raise activation.ActivationError("queued source lineage changed")
        if pending.target!=activation.Version(pending.release.tag,pending.release.exe_sha256):
            raise activation.ActivationError("queued target changed")
        if target:identity.require_target(pending.root/"staratlas-versions"/pending.target.tag,pending.release,verify=verify)
    except (OSError,ValueError,TypeError,KeyError) as error:
        raise activation.ActivationError("queued update lineage not verified") from error

def arm_restart(pending):
    """UI calls only after explicit user's update action and staging success."""
    global _pending,_deferred
    with preview.LOCK,_lock:
        if _pending is not None:raise activation.ActivationError('update already queued')
        if installed_root()!=pending.root:raise activation.ActivationError('wrong install root')
        _validate_pending(pending,verify=False)
        _pending=pending;_deferred=None

def cancel_restart():
    """Cancellation before application quit; do not schedule another process."""
    global _pending,_deferred
    with _lock:_pending=None;_deferred=None

def defer_restart_after_exit(reason):
    """Shutdown began but clean activation cannot be proven."""
    global _deferred
    with _lock:
        if _pending is not None:_deferred=reason

def restart_deferred():
    with _lock:return _pending is not None and _deferred is not None

def pending_restart():
    with _lock:return _pending is not None

def mark_startup_ready():
    """One-shot acknowledgement after the updated app enters its UI event loop."""
    token=os.environ.pop('AP_UPDATE_HEALTH_TOKEN','')
    if not re.fullmatch(r'[0-9a-f]{32}',token):return
    root=installed_root()
    if root is None:return
    folder=root/'.staratlas-update-cache'
    if not folder.is_dir() or folder.is_symlink() or folder.is_junction():return
    path=folder/('ready-'+token)
    try:
        with path.open('x',encoding='ascii') as f:f.write(token)
    except OSError:pass

def _launch_and_check(path,root,*,monitor,popen=subprocess.Popen,clock=time.monotonic,sleep=time.sleep):
    if not monitor:
        popen([str(path)],cwd=str(path.parent),shell=False,env={**os.environ,"AP_UPDATE_RESUME_QUIET":"1","AP_UPDATE_RESUME_FAILED":"1"});return True
    folder=root/'.staratlas-update-cache';folder.mkdir(exist_ok=True)
    if not folder.is_dir() or folder.is_symlink() or folder.is_junction():raise OSError('unsafe health folder')
    token=secrets.token_hex(16);marker=folder/('ready-'+token)
    env={**os.environ,'AP_UPDATE_HEALTH_TOKEN':token,'AP_UPDATE_RESUME_QUIET':'1'}
    child=popen([str(path)],cwd=str(path.parent),shell=False,env=env)
    deadline=clock()+25
    expected=token.encode('ascii')
    while clock()<deadline:
        ready=False
        if marker.is_file() and not marker.is_symlink() and not marker.is_junction():
            try:
                with marker.open('rb') as f:ready=f.read(len(expected)+1)==expected
            except OSError:pass
        if ready:
            # A sharing violation during cleanup does not invalidate the ack.
            # The cache cleaner can remove a leftover token later.
            try:marker.unlink()
            except OSError:pass
        # The UI may acknowledge and then crash between two polls. Preserve a
        # clean exit after acknowledgement, but never report a known crash as ready.
        code=child.poll()
        if code is not None and (code!=0 or not ready):
            raise OSError(f'updated process exited during startup ({code})')
        if ready:return True
        sleep(.2)
    # A live process is not forcibly terminated. Native startup is unconfirmed,
    # but automatic rollback while it may still own the state would be unsafe.
    return False

def finish_after_exit(exit_code):
    """Entry script invokes after main() returns and all app cleanup finishes."""
    global _pending,_deferred
    with _lock:p=_pending;reason=_deferred;_pending=None;_deferred=None
    if p is None:return None
    _validate_pending(p,target=False,selection=False)
    try:preview.require_offer(p.root,p.release)
    except preview.ChannelChanged:reason='update channel changed'
    if exit_code!=0 or reason is not None:
        # No target activation and no pointer write. Hold the current process's
        # instance marker until OS exit; the child waits on our exact handle.
        errors.record(p.root,"shutdown","deferred",target=p.target,error=ValueError(reason or "nonzero exit"))
        pointer=activation.read_pointer(p.root)
        if pointer.current!=p.current:raise activation.ActivationError("version changed")
        old=activation.executable(p.root,p.current)
        if activation.read_pointer(p.root)!=pointer:raise activation.ActivationError("pointer changed")
        env={**os.environ,"AP_UPDATE_RESUME_QUIET":"1","AP_UPDATE_RESUME_FAILED":"1"}
        env.pop("AP_UPDATE_HEALTH_TOKEN",None)
        launch_after_parent_exit([str(old)],cwd=str(old.parent),env=env)
        errors.record(p.root,"shutdown","current_restart_requested",target=p.current)
        return False
    def verified(path,v):
        try:
            if p.release.format=="delta":
                _,_,base=delta.verified_base(p.root,p.release)
                delta.verify_target(path,p.release,base)
            else:staging._verify_manifest(path,v.tag,activation.EXE,p.release.source_commit)
            identity.require_target(path,p.release)
            return activation._hash(path/activation.EXE)==v.exe_sha256
        except (OSError,ValueError):return False
    health=[]
    def launch(path):
        target_launch=path.parent.name==p.target.tag
        errors.record(p.root,"startup","launch",target=p.target if target_launch else p.current)
        try:health.append(_launch_and_check(path,p.root,monitor=target_launch,popen=subprocess.Popen))
        except OSError as error:
            if target_launch:errors.mark_failed(p.root,p.target,error)
            raise
    try:
        with preview.LOCK:
            preview.require_offer(p.root,p.release)
            activated=activation.activate_after_clean_exit(p.root,expected_current=p.current,target=p.target,clean_exit=True,verify_stage=verified,launch=launch,authorize=lambda:preview.require_offer(p.root,p.release))
    except (OSError,ValueError) as error:
        errors.record(p.root,"activation","failed",target=p.target,error=error)
        # A verification failure before activation should not strand users with
        # a closed overlay. Only relaunch the still-current verified old build.
        _validate_pending(p,target=False,selection=False)
        old=activation.executable(p.root,p.current)
        if activation.read_pointer(p.root).current!=p.current:raise
        _launch_and_check(old,p.root,monitor=False,popen=subprocess.Popen)
        return False
    # Timed-out but running child: never terminate or launch a competing app.
    # Pointer is already committed, but startup must not be reported verified.
    result=None if activated and health and health[-1] is False else activated
    errors.record(p.root,"activation","unconfirmed" if result is None else "ready" if result else "rolled_back",target=p.target)
    return result
