"""Windows-owned SMB connections. Passwords never cross the application API."""
from dataclasses import dataclass
import ctypes
import ntpath
import os
import time
import socket
import ipaddress
import threading
from urllib.parse import urlsplit
from ..errors import ConfigurationError,SearchError,UserCancelled


def inventory_unavailable(error,*,source):
    """Optional Windows evidence must not turn a readable path into a failure."""
    from ..diagnostics import event
    event('share_inventory_unavailable',source=source,code=getattr(error,'code',None) or getattr(error,'winerror',None) or getattr(error,'errno',None) or 'unavailable')

ERRORS={5:'Zugriff verweigert. Rechte des Ordners in File Station prüfen.',53:'NAS nicht gefunden. Im Heimnetz oder per VPN verbinden; DSM → Systemsteuerung → Dateidienste → SMB prüfen.',67:'Ordner nicht gefunden. Freigabename und SMB-Dienst in DSM prüfen.',1219:'Windows ist am selben Server bereits mit einem anderen Konto angemeldet. Bestehende Anmeldung verwenden oder die andere Verbindung in Windows trennen.',1223:'Verbindung durch den Benutzer abgebrochen. Bei Bedarf erneut verbinden.',2401:'Es sind noch Dateien oder Fenster geöffnet.',2250:'Keine Verbindung mit diesem Namen.'}

@dataclass(frozen=True)
class Connection:
    remote:str
    local:str=''
    username:str=''
    remembered:bool=False
    connected:bool=True


def share_root(path):
    drive,rest=ntpath.splitdrive(path)
    return drive if drive.startswith('\\\\') and len(drive.strip('\\').split('\\'))==2 else ''


def server_of(path):
    root=share_root(path)
    return root.strip('\\').split('\\')[0].casefold() if root else ''


def nas_server(address):
    return (urlsplit(address if '://' in address else '//'+address).hostname or '').casefold()


CONNECT_INTERACTIVE = 8
CONNECT_PROMPT = 16
CONNECT_UPDATE_PROFILE = 1
# Zugriff verweigert, falsches Kennwort, Anmeldefehler, Benutzer nicht
# authentifiziert, abgebrochen: ohne Kennwort fehlt die Anmeldung.
CREDENTIAL_CODES = frozenset({5, 86, 1223, 1244, 1326})


def connect_flags(local, interactive, retry=False):
    """Flags für ``WNetAddConnection3W``: Abfrage nur mit Kennwort oder ohne Benutzer (Teil P3)."""
    flags = CONNECT_UPDATE_PROFILE if local else 0
    if interactive:
        flags |= CONNECT_INTERACTIVE | (CONNECT_PROMPT if retry else 0)
    return flags


def missing_credentials_text(server='', account=''):
    """Runde nach 0461b (12): Beide Wege gescheitert (Windows-Anmeldedaten und Kennwort der App)."""
    where = f'für {server} ' if server else ''
    whom = f'für {account} ' if account else ''
    return (f'Windows hat {where}keine Anmeldedaten gespeichert, und in der App ist {whom}kein Kennwort gespeichert. '
            'Die Freigabe einmal im Explorer mit „Anmeldedaten speichern“ verbinden oder in der App „Kennwort merken“ wählen.')


class MissingPassword(ConfigurationError):
    """Für das Konto ist kein Kennwort gespeichert; Windows wurde nicht gefragt (oder hat keine Anmeldedaten)."""

    def __init__(self, username, server=''):
        self.username = username
        self.server = server
        if username:
            text = (f'Für „{username}“ ist in der App kein Kennwort gespeichert, deshalb fragt Windows nicht nach. '
                    'Beim Anmelden „Kennwort merken“ wählen oder die Freigabe einmal in Windows mit diesem Benutzer verbinden.')
        else:
            # Ohne Benutzer verbunden (Weg „windows“, 0461b, 9): kein leeres „Für „““.
            text = missing_credentials_text(server)
        super().__init__(text)


class WindowsShares:
    _session_lock=threading.Lock()
    _session_cache=None
    _session_checked=0.
    _session_generation=0
    @classmethod
    def invalidate_sessions(cls):
        with cls._session_lock:cls._session_cache=None;cls._session_checked=0.;cls._session_generation+=1
    def _mpr(self):
        if os.name!='nt':raise ConfigurationError('Windows-Netzwerkverbindungen sind nur unter Windows verfügbar.')
        return ctypes.WinDLL('mpr',use_last_error=True)
    def resolve(self,path):
        drive,rest=ntpath.splitdrive(path)
        if drive.startswith('\\\\'):return path
        if not drive:return ''
        from ctypes import wintypes
        size=wintypes.DWORD(32768);buffer=ctypes.create_unicode_buffer(size.value)
        code=self._mpr().WNetGetConnectionW(ctypes.c_wchar_p(drive),buffer,ctypes.byref(size))
        return buffer.value+rest if code==0 else ''
    def connect(self,remote,local='',*,owner=0,username='',password=None,interactive=None):
        """Verbindet mit dem Benutzer des gewählten Kontos (Teil L6).

        Ohne ``username`` nähme Windows die vorhandene Anmeldung des PCs. Das
        Kennwort bleibt in diesem Aufruf und erscheint in keinem Protokoll.
        """
        if not share_root(remote):raise ConfigurationError('Eine UNC-Freigabe auswählen.')
        if local:
            for previous in self.remembered_connections():
                if previous.local.casefold()==local.casefold() and previous.remote.rstrip('\\').casefold()!=remote.rstrip('\\').casefold():
                    self.forget_remembered(previous)
        from ctypes import wintypes
        class Resource(ctypes.Structure):
            _fields_=[('scope',wintypes.DWORD),('type',wintypes.DWORD),('display',wintypes.DWORD),('usage',wintypes.DWORD),('local',wintypes.LPWSTR),('remote',wintypes.LPWSTR),('comment',wintypes.LPWSTR),('provider',wintypes.LPWSTR)]
        resource=Resource(0,1,0,0,local or None,remote,None,None)
        from .. import diagnostics
        self.invalidate_sessions()
        # Teil P3: Ohne Kennwort des Kontos keine Windows-Abfrage (07:54/07:55
        # Fehler 1223 nach rund 10 s Abfrage); vorhandene Windows-Anmeldedaten
        # wirken weiter, sonst folgt eine klare Meldung.
        # Runde nach 0461b (9): ``interactive=False`` ohne Benutzer und Kennwort verbindet still mit den in
        # Windows für den Server gespeicherten Anmeldedaten (bzw. der bestehenden Sitzung, kein 1219).
        interactive=(password is not None or not username) if interactive is None else bool(interactive)
        for retry in ((False,True) if interactive else (False,)):
            started=time.perf_counter()
            code=self._mpr().WNetAddConnection3W(wintypes.HWND(owner),ctypes.byref(resource),password or None,username or None,connect_flags(local,interactive,retry))
            diagnostics.event('share_connect',code=int(code),letter=bool(local),retry_prompt=retry,user=bool(username),password=password is not None,interactive=interactive,elapsed_ms=round((time.perf_counter()-started)*1000,2))
            if code and not interactive and code in CREDENTIAL_CODES:
                raise MissingPassword(username,server_of(remote))
            if not code:
                self.invalidate_sessions()
                from .explorer_labels import update_explorer_label
                update_explorer_label(remote,local)
                from .explorer_labels import notify_drive
                notify_drive(local,added=True)
                return
            if not retry and code in (5,86,1326):continue
            raise WindowsShareError(code)
    def disconnect(self,connection,*,force=False):
        from .. import diagnostics
        started=time.perf_counter()
        code=self._mpr().WNetCancelConnection2W(ctypes.c_wchar_p(connection.local or connection.remote),1,bool(force))
        self.invalidate_sessions()
        diagnostics.event('share_disconnect',code=int(code),force=bool(force),remembered=connection.remembered,elapsed_ms=round((time.perf_counter()-started)*1000,2))
        if code==2250:
            self.forget_remembered(connection)
            return 2250
        if code:raise WindowsShareError(code,connection.local)
        from .explorer_labels import notify_drive
        notify_drive(connection.local,added=False)
    def forget_remembered(self,connection):
        # WNetCancelConnection2 removes a disconnected profile too. Some Windows
        # versions return 2250 even after the remembered profile has been removed.
        code=self._mpr().WNetCancelConnection2W(ctypes.c_wchar_p(connection.local or connection.remote),1,False)
        if code not in (0,2250):raise WindowsShareError(code,connection.local)
        from .explorer_labels import notify_drive
        notify_drive(connection.local,added=False)
    def native_connections(self,server='',cancelled=None):
        if cancelled and cancelled.is_set():
            from ..errors import UserCancelled
            raise UserCancelled()
        connected=self.connected_connections();remembered=self.remembered_connections()
        rows=list(connected)
        for row in remembered:
            index=next((i for i,r in enumerate(rows) if (r.local.casefold(),r.remote.casefold())==(row.local.casefold(),row.remote.casefold())),None)
            if index is None:rows.append(row)
            else:
                from dataclasses import replace
                rows[index]=replace(rows[index],remembered=True)
        return tuple(row for row in rows if not server or server_of(row.remote)==server.casefold())
    def sessions(self,cancelled):
        if cancelled.is_set():raise UserCancelled()
        cls=type(self)
        with cls._session_lock:
            if cls._session_cache is not None and time.monotonic()-cls._session_checked<30:return cls._session_cache
            generation=cls._session_generation
        try:
            # RESOURCE_CONNECTED also contains connections without lpLocalName;
            # unlike Get-SmbConnection it needs no administrator privileges.
            rows=tuple(row for row in self.connected_connections() if not row.local)
        except UserCancelled:raise
        except (SearchError,OSError) as error:
            inventory_unavailable(error,source='sessions')
            return ()
        if cancelled.is_set():raise UserCancelled()
        with cls._session_lock:
            if generation==cls._session_generation:cls._session_cache=rows;cls._session_checked=time.monotonic()
        return rows
    def connections(self,server,cancelled):
        rows=list(self.native_connections(server,cancelled))
        try:sessions=self.sessions(cancelled)
        except UserCancelled:raise
        except (SearchError,OSError) as error:
            inventory_unavailable(error,source='sessions');sessions=()
        for session in sessions:
            if server and server_of(session.remote)!=server.casefold():continue
            matches=[i for i,row in enumerate(rows) if row.remote.casefold()==session.remote.casefold() and row.connected]
            if matches:
                from dataclasses import replace
                for i in matches:rows[i]=replace(rows[i],username=session.username)
            else:rows.append(session)
        return tuple(rows)

    def remembered_connections(self):return self._resources(3)
    def connected_connections(self):return self._resources(1)
    def _resources(self,scope):
        if os.name!='nt':return ()
        from ctypes import wintypes
        class Resource(ctypes.Structure):
            _fields_=[('scope',wintypes.DWORD),('type',wintypes.DWORD),('display',wintypes.DWORD),('usage',wintypes.DWORD),('local',wintypes.LPWSTR),('remote',wintypes.LPWSTR),('comment',wintypes.LPWSTR),('provider',wintypes.LPWSTR)]
        mpr=self._mpr();handle=wintypes.HANDLE()
        code=mpr.WNetOpenEnumW(scope,1,0,None,ctypes.byref(handle))
        if code:raise WindowsShareError(code)
        rows=[]
        try:
            while True:
                capacity=65536
                while True:
                    count=wintypes.DWORD(0xffffffff);size=wintypes.DWORD(capacity);buffer=ctypes.create_string_buffer(capacity)
                    code=mpr.WNetEnumResourceW(handle,ctypes.byref(count),buffer,ctypes.byref(size))
                    if code!=234:break
                    capacity=int(size.value)
                    if capacity>1024*1024:raise ConfigurationError('Windows-Verbindungsliste ist zu groß.')
                if code==259:break
                if code:raise WindowsShareError(code)
                entries=ctypes.cast(buffer,ctypes.POINTER(Resource))
                for index in range(count.value):
                    item=entries[index]
                    if item.remote and share_root(item.remote):rows.append(Connection(item.remote,item.local or '',remembered=scope==3,connected=scope==1))
        finally:mpr.WNetCloseEnum(handle)
        return tuple(rows)

    def occupied_letters(self,connections=()):
        if os.name!='nt':return occupied_descriptions(connections)
        mask=ctypes.windll.kernel32.GetLogicalDrives()
        local=tuple(chr(value)+':' for value in range(ord('D'),ord('Z')+1) if mask&(1<<(value-ord('A'))))
        # QueryDosDevice covers SUBST even when a drive is not a network mapping.
        subst={}
        for value in range(ord('D'),ord('Z')+1):
            letter=chr(value)+':'
            buffer=ctypes.create_unicode_buffer(32768)
            if ctypes.windll.kernel32.QueryDosDeviceW(ctypes.c_wchar_p(letter),buffer,len(buffer)) and buffer.value.startswith('\\??\\'):
                subst[letter]=buffer.value[4:]
        return occupied_descriptions(connections or self.native_connections(),local=local,subst=subst)

    def free_letters(self):
        occupied=self.occupied_letters()
        return tuple(chr(value)+':' for value in range(ord('Z'),ord('D')-1,-1) if chr(value)+':' not in occupied)


def occupied_descriptions(connections=(),*,local=(),subst=None):
    """Occupied drive letters: local drives of this PC, connections, then SUBST drives."""
    occupied={letter:'belegt · Laufwerk dieses PCs' for letter in local}
    for row in connections:
        if row.local:occupied[row.local.upper()]='belegt · '+row.remote+(' (gemerkt)' if not row.connected else '')
    for letter,target in (subst or {}).items():occupied[letter]='belegt · '+target+' (SUBST)'
    return occupied


class WindowsShareError(ConfigurationError):
    def __init__(self,code,letter=''):
        self.code=int(code)
        text=ERRORS.get(self.code,'Windows konnte die Aktion nicht abschließen. Verbindung und Zugriffsrechte prüfen.')
        if self.code==2401 and letter:text='Auf '+letter+' sind noch Dateien oder Fenster geöffnet.'
        super().__init__(f'{text} (Windows-Fehler {self.code})')


def known_servers(address,confirmed=(),resolver=socket.getaddrinfo):
    server=nas_server(address);values={server,*[str(value).casefold() for value in confirmed]}
    try:values.update(row[4][0].casefold() for row in resolver(server,None))
    except OSError:pass
    return values


def private_candidate(connection,shares):
    try:private=ipaddress.ip_address(server_of(connection.remote)).is_private
    except ValueError:return False
    return private and share_root(connection.remote).strip('\\').split('\\')[-1].casefold() in {path.strip('/').split('/')[0].casefold() for path in shares}


def matching_connection(prefix,connections):
    """Longest NAS folder wins, including a drive mapped directly to a subfolder."""
    candidates=[]
    for row in connections:
        parts=row.remote.strip('\\').split('\\')[1:]
        nas='/'+ '/'.join(parts)
        if prefix.casefold()==nas.casefold() or prefix.casefold().startswith(nas.casefold()+'/'):
            suffix=prefix[len(nas):].replace('/','\\')
            candidates.append((len(nas),row,(row.local or row.remote)+suffix))
    return max(candidates,key=lambda value:(value[0],value[1].connected,bool(value[1].local)))[1:] if candidates else (None,'')


def mapping_connection(backend,path):
    """Windows-Verbindung hinter einem Speicherort, mit Laufwerksbuchstaben (Teil L8).

    ``disconnect`` trennt über ``local or remote``; ohne Buchstaben bliebe ein
    Laufwerk wie ``X:`` bestehen.
    """
    drive,_=ntpath.splitdrive(path)
    remote=backend.resolve(path) if os.name=='nt' or drive and not drive.startswith('\\\\') else path
    root=share_root(remote or path)
    if not root:return None
    local=drive.upper() if drive and not drive.startswith('\\\\') else ''
    if not local:
        try:
            if hasattr(backend,'native_connections'):rows=backend.native_connections()
            elif hasattr(backend,'connections'):rows=backend.connections('',threading.Event())
            else:rows=()
        except (SearchError,OSError) as error:
            inventory_unavailable(error,source='mapping_remove');rows=()
        local=next((row.local for row in rows if row.local and share_root(row.remote).casefold()==root.casefold()),'')
    return Connection(root,local)


def with_server(remote,server):
    root=share_root(remote)
    if not root:return remote
    share=root.strip('\\').split('\\')[1]
    return '\\\\'+server+'\\'+share+remote[len(root):]


def connect_as_account(backend,remote,local,*,owner=0,username='',password=None,alternatives=(),bound=None):
    """Verbinden mit dem Kontobenutzer; bei Fehler 1219 über einen freien Namen derselben NAS.

    Windows erlaubt je Servername nur eine Anmeldung. ``alternatives`` sind
    weitere Namen derselben NAS (IP, bestätigte Namen), ``bound`` ordnet Namen,
    die einem anderen Konto gehören, dessen Namen zu. Rückgabe: tatsächlicher Pfad und ein
    Hinweis für den Dialog (leer, wenn der gewählte Name verwendet wurde).
    """
    bound={key.casefold():value for key,value in (bound or {}).items()}
    server=server_of(remote)
    try:
        backend.connect(remote,local,owner=owner,username=username,password=password)
        return remote,''
    except WindowsShareError as error:
        if error.code!=1219:raise
    other=bound.get(server,'einem anderen Benutzer')
    for name in alternatives:
        name=name.casefold()
        if name==server or name in bound:continue
        candidate=with_server(remote,name)
        try:backend.connect(candidate,local,owner=owner,username=username,password=password)
        except WindowsShareError as error:
            if error.code==1219:continue
            raise
        return candidate,f'Verbunden über „{name}“, weil „{server}“ schon als {other} angemeldet ist.'
    raise ConfigurationError(f'Windows erlaubt je Servername nur eine Anmeldung; „{server}“ ist schon als {other} verbunden.')


def related_mappings(config,remote,backend):
    root=share_root(remote).casefold()
    return tuple(mapping for mapping in config.smb_mappings if share_root(backend.resolve(mapping.windows_root) or mapping.windows_root).casefold()==root)


def change_connection(backend,connection,local,*,server,owner=0):
    if server_of(connection.remote)!=server.casefold():raise ConfigurationError('Diese Verbindung gehört zu einer anderen NAS.')
    backend.disconnect(connection)
    try:backend.connect(connection.remote,local,owner=owner)
    except Exception:
        # Restore the original route if replacing it failed; report original failure.
        try:backend.connect(connection.remote,connection.local,owner=owner)
        except ConfigurationError:pass
        raise
