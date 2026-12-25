"""Bounded readable-directory probe with Windows route evidence.

The probe runs in a worker thread and keeps keys only: ``state`` and ``reason``
(see ``REASONS``). ``text`` and ``reason_text`` translate them when a window shows
them, in the GUI thread.
"""
from dataclasses import dataclass
import os,json,subprocess,ntpath
from PySide6.QtCore import QObject
from ..errors import SearchError,UserCancelled
from .windows_shares import WindowsShares,share_root,server_of,inventory_unavailable


class ShareProbeTexts(QObject):
    pass


REASONS={
    'drive_disconnected':lambda:ShareProbeTexts.tr("Drive not connected in Windows"),
    'server_unreachable':lambda:ShareProbeTexts.tr("Server not reachable"),
    'access_denied':lambda:ShareProbeTexts.tr("Access denied"),
    'path_not_found':lambda:ShareProbeTexts.tr("Path not found"),
    'folder_unreadable':lambda:ShareProbeTexts.tr("Could not read the folder"),
    'timeout':lambda:ShareProbeTexts.tr("Timeout"),
    'timeout_or_unavailable':lambda:ShareProbeTexts.tr("Timeout or Windows check not available"),
    'check_unavailable':lambda:ShareProbeTexts.tr("Could not check the Windows connection"),
    'path_or_server_unreachable':lambda:ShareProbeTexts.tr("Path or server not reachable"),
}


def reason_text(reason):
    """Display text of a probe reason; unknown values (older callers) are shown as they are."""
    text=REASONS.get(reason)
    return text() if text else str(reason or '')


@dataclass(frozen=True)
class ShareProbe:
    state:str='unchecked'
    route:str=''
    username:str=''
    reason:str=''
    @property
    def readable(self):return self.state=='ready'
    def __bool__(self):return self.readable
    @property
    def reason_text(self):return reason_text(self.reason)
    @property
    def text(self):
        if self.readable:
            #: %1 is a drive letter such as Z:.
            if self.route:return ShareProbeTexts.tr("Reachable via %1").replace('%1',self.route)
            #: %1 is the Windows user name of the connection.
            if self.username:return ShareProbeTexts.tr("Reachable without drive letter (Windows sign-in as %1)").replace('%1',self.username)
            return ShareProbeTexts.tr("Reachable without drive letter")
        if self.state=='disconnected':
            # Drive saved, not connected since Windows started.
            #: %1 is a drive letter such as Z:.
            return ShareProbeTexts.tr("%1 not connected").replace('%1',self.route) if self.route else ShareProbeTexts.tr("Not connected")
        if self.state=='unchecked':return ShareProbeTexts.tr("Not checked")
        if self.state=='denied':return ShareProbeTexts.tr("No access")
        return ShareProbeTexts.tr("Not reachable")


def disconnected_letter(path,backend,cancelled):
    """Drive of ``path`` if Windows has saved it but not connected it; otherwise ``''``."""
    drive=ntpath.splitdrive(path)[0]
    if not drive or drive.startswith('\\\\'):return ''
    try:
        inventory=getattr(backend,'native_connections',None) or backend.connections
        rows=inventory('',cancelled)
    except UserCancelled:raise
    except (SearchError,OSError,ValueError,TypeError,subprocess.TimeoutExpired):return ''
    return drive.upper() if any((row.local or '').upper()==drive.upper() and not row.connected for row in rows) else ''


def probe_share(path,cancelled,*,backend=None,reader=None):
    result=_probe_share(path,cancelled,backend=backend,reader=reader)
    if result.state=='unreachable':
        letter=disconnected_letter(path,backend or WindowsShares(),cancelled)
        if letter:return ShareProbe('disconnected',letter,reason='drive_disconnected')
    return result


PROBE_SCRIPT="try { $items=[IO.Directory]::EnumerateFileSystemEntries($env:SDS_MAPPING_PROBE_PATH); $e=$items.GetEnumerator(); try { [void]$e.MoveNext() } finally { $e.Dispose() }; @{ok=$true} | ConvertTo-Json -Compress } catch { $cause=$_.Exception; while ($cause.InnerException) { $cause=$cause.InnerException }; @{ok=$false;code=($cause.HResult -band 65535)} | ConvertTo-Json -Compress }"
# Windows error code → reason of the failed check.
PROBE_ERRORS={5:'access_denied',2:'path_not_found',3:'path_not_found',53:'server_unreachable',67:'path_not_found'}


def _windows_failure(path,cancelled):
    """Read the folder in a separate process that can be ended; None if that worked."""
    from ..powershell import run_powershell

    environment=dict(os.environ,SDS_MAPPING_PROBE_PATH=path)
    code,text,_=run_powershell(PROBE_SCRIPT,cancelled,env=environment,timeout=8)
    if code:
        return ShareProbe('unreachable',reason='server_unreachable')
    result=json.loads(text)
    if result.get('ok'):
        return None
    code=result.get('code')
    return ShareProbe('denied' if code==5 else 'unreachable',reason=PROBE_ERRORS.get(code,'folder_unreadable'))


def _read_failure(path,cancelled,reader):
    """Why the folder cannot be read; None if it can."""
    try:
        if reader is not None:
            reader(path,cancelled)
        elif os.name=='nt':
            failure=_windows_failure(path,cancelled)
            if failure is not None:
                return failure
        else:
            with os.scandir(path) as entries:
                next(entries,None)
        if cancelled.is_set():
            raise UserCancelled()
    except PermissionError:
        return ShareProbe('denied',reason='access_denied')
    except (TimeoutError,subprocess.TimeoutExpired):
        return ShareProbe('unreachable',reason='timeout')
    except UserCancelled:
        raise
    except SearchError as error:
        return ShareProbe('unreachable',reason='timeout_or_unavailable' if getattr(error,'timeout',False) else 'check_unavailable')
    except (OSError,ValueError,TypeError):
        return ShareProbe('unreachable',reason='path_or_server_unreachable')
    return None


def _readable_route(path,cancelled,backend,*,resolve):
    """Drive letter and user of a readable folder.

    Directory access is conclusive. Route and session metadata are only evidence for the label
    and must never revoke a successful read.
    """
    fallback=ntpath.splitdrive(path)[0]
    if fallback.startswith('\\\\'):
        fallback=''
    try:
        resolved=backend.resolve(path) if resolve else path
        root=share_root(resolved)
        if not root:
            return ShareProbe('ready',fallback or path)
        inventory=getattr(backend,'native_connections',backend.connections)
        routes=[row for row in inventory(server_of(root),cancelled) if row.connected and matching_route(resolved,row)]
        route=max((row for row in routes if row.local),key=lambda row:len(row.remote),default=None)
        if cancelled.is_set():
            raise UserCancelled()
        return ShareProbe('ready',route.local if route else fallback,routes[0].username if routes else '')
    except UserCancelled:
        raise
    except (SearchError,OSError,ValueError,TypeError,subprocess.TimeoutExpired) as error:
        inventory_unavailable(error,source='probe_route')
        if cancelled.is_set():
            raise UserCancelled()
        return ShareProbe('ready',fallback)


def _probe_share(path,cancelled,*,backend=None,reader=None):
    if cancelled.is_set():
        raise UserCancelled()
    backend=backend or WindowsShares()
    failure=_read_failure(path,cancelled,reader)
    if failure is not None:
        return failure
    return _readable_route(path,cancelled,backend,resolve=os.name=='nt' or reader is not None)


def matching_route(path,row):
    remote=row.remote.rstrip('\\').casefold();path=path.rstrip('\\').casefold()
    return path==remote or path.startswith(remote+'\\')
