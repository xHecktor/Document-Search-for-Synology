"""Bounded readable-directory probe with Windows route evidence."""
from dataclasses import dataclass
import os,json,subprocess,ntpath
from pathlib import Path
from ..errors import SearchError,UserCancelled
from .windows_shares import WindowsShares,share_root,server_of,inventory_unavailable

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
    def text(self):
        if self.readable:
            if self.route:return 'Erreichbar über '+self.route
            return 'Erreichbar ohne Laufwerk'+(' (Windows-Anmeldung als '+self.username+')' if self.username else '')
        if self.state=='disconnected':
            # Runde nach 0460g (5d): Laufwerk gespeichert, seit dem Windows-Start nicht verbunden.
            return (self.route+' nicht verbunden') if self.route else 'Nicht verbunden'
        return {'unchecked':'Nicht geprüft','denied':'Kein Zugriff','unreachable':'Nicht erreichbar'}.get(self.state,'Nicht erreichbar')


def disconnected_letter(path,backend,cancelled):
    """Laufwerk von ``path``, wenn Windows es gespeichert, aber nicht verbunden hat; sonst ``''``."""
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
        if letter:return ShareProbe('disconnected',letter,reason='Laufwerk in Windows nicht verbunden')
    return result


def _probe_share(path,cancelled,*,backend=None,reader=None):
    if cancelled.is_set():raise UserCancelled()
    backend=backend or WindowsShares()
    try:
        if reader is not None:reader(path,cancelled)
        elif os.name!='nt':
            with os.scandir(path) as entries:next(entries,None)
        else:
            from ..powershell import run_powershell
            environment=dict(os.environ,SDS_MAPPING_PROBE_PATH=path)
            script="try { $items=[IO.Directory]::EnumerateFileSystemEntries($env:SDS_MAPPING_PROBE_PATH); $e=$items.GetEnumerator(); try { [void]$e.MoveNext() } finally { $e.Dispose() }; @{ok=$true} | ConvertTo-Json -Compress } catch { $cause=$_.Exception; while ($cause.InnerException) { $cause=$cause.InnerException }; @{ok=$false;code=($cause.HResult -band 65535)} | ConvertTo-Json -Compress }"
            code,text,_=run_powershell(script,cancelled,env=environment,timeout=8)
            if code:return ShareProbe('unreachable',reason='Server nicht erreichbar')
            result=json.loads(text)
            if not result.get('ok'):
                code=result.get('code');return ShareProbe('denied' if code==5 else 'unreachable',reason={5:'Zugriff verweigert',2:'Pfad nicht gefunden',3:'Pfad nicht gefunden',53:'Server nicht erreichbar',67:'Pfad nicht gefunden'}.get(code,'Ordner konnte nicht gelesen werden'))
        if cancelled.is_set():raise UserCancelled()
    except PermissionError:return ShareProbe('denied',reason='Zugriff verweigert')
    except (TimeoutError,subprocess.TimeoutExpired):return ShareProbe('unreachable',reason='Zeitüberschreitung')
    except UserCancelled:raise
    except SearchError as error:return ShareProbe('unreachable',reason='Zeitüberschreitung oder Windows-Prüfung nicht verfügbar' if 'Zeitlimit' in str(error) else 'Windows-Verbindung konnte nicht geprüft werden')
    except (OSError,ValueError,TypeError):return ShareProbe('unreachable',reason='Pfad oder Server nicht erreichbar')
    # Directory access is conclusive. Route/session metadata is only evidence
    # for the label, and must never revoke a successful read.
    fallback=ntpath.splitdrive(path)[0]
    if fallback.startswith('\\\\'):fallback=''
    try:
        resolved=backend.resolve(path) if os.name=='nt' or reader is not None else path
        root=share_root(resolved)
        if not root:return ShareProbe('ready',fallback or path)
        inventory=getattr(backend,'native_connections',backend.connections)
        routes=inventory(server_of(root),cancelled)
        route=max((row for row in routes if row.connected and matching_route(resolved,row) and row.local),key=lambda row:len(row.remote),default=None)
        session=next((row for row in routes if row.connected and matching_route(resolved,row)),None)
        if cancelled.is_set():raise UserCancelled()
        return ShareProbe('ready',route.local if route else fallback,session.username if session else '')
    except UserCancelled:raise
    except (SearchError,OSError,ValueError,TypeError,subprocess.TimeoutExpired) as error:
        inventory_unavailable(error,source='probe_route')
        if cancelled.is_set():raise UserCancelled()
        return ShareProbe('ready',fallback)


def matching_route(path,row):
    remote=row.remote.rstrip('\\').casefold();path=path.rstrip('\\').casefold()
    return path==remote or path.startswith(remote+'\\')
