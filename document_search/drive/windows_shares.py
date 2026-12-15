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
from PySide6.QtCore import QObject
from ..errors import ConfigurationError,SearchError,UserCancelled


class WindowsShareTexts(QObject):
    pass


def text_of(message):
    """Displayed text of a message that may be translated later (a callable); call it in the GUI thread."""
    return message() if callable(message) else str(message or '')


def inventory_unavailable(error,*,source):
    """Optional Windows evidence must not turn a readable path into a failure."""
    from ..diagnostics import event
    event('share_inventory_unavailable',source=source,code=getattr(error,'code',None) or getattr(error,'winerror',None) or getattr(error,'errno',None) or 'unavailable')

# Windows error codes and their messages; each is translated when it is shown.
ERRORS={
    5:lambda:WindowsShareTexts.tr("Access denied. Check the folder permissions in File Station."),
    53:lambda:WindowsShareTexts.tr("NAS not found. Connect in the home network or through a VPN; check DSM → Control Panel → File Services → SMB."),
    67:lambda:WindowsShareTexts.tr("Folder not found. Check the share name and the SMB service in DSM."),
    1219:lambda:WindowsShareTexts.tr("Windows is already signed in to the same server with another account. Use the existing sign-in or disconnect the other connection in Windows."),
    1223:lambda:WindowsShareTexts.tr("Connection cancelled by the user. Connect again if needed."),
    2401:lambda:WindowsShareTexts.tr("Files or windows are still open."),
    2250:lambda:WindowsShareTexts.tr("No connection with this name."),
}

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
    if server and account:
        #: %1 server name, %2 account name.
        text = WindowsShareTexts.tr("Windows has no saved credentials for %1, and the app has no saved password for %2. Connect the share once in Explorer with “Remember my credentials” or choose “Remember password” in the app.")
    elif server:
        #: %1 server name.
        text = WindowsShareTexts.tr("Windows has no saved credentials for %1, and the app has no saved password. Connect the share once in Explorer with “Remember my credentials” or choose “Remember password” in the app.")
    elif account:
        #: %2 account name.
        text = WindowsShareTexts.tr("Windows has no saved credentials, and the app has no saved password for %2. Connect the share once in Explorer with “Remember my credentials” or choose “Remember password” in the app.")
    else:
        text = WindowsShareTexts.tr("Windows has no saved credentials, and the app has no saved password. Connect the share once in Explorer with “Remember my credentials” or choose “Remember password” in the app.")
    return text.replace('%1', server).replace('%2', account)


class MissingPassword(ConfigurationError):
    """Für das Konto ist kein Kennwort gespeichert; Windows wurde nicht gefragt (oder hat keine Anmeldedaten)."""

    def __init__(self, username, server=''):
        self.username = username
        self.server = server
        if username:
            #: %1 user name of the account.
            text = lambda: WindowsShareTexts.tr("The app has no saved password for “%1”, so Windows does not ask. Choose “Remember password” when signing in or connect the share once in Windows with this user.").replace('%1', username)
        else:
            # Ohne Benutzer verbunden (Weg „windows“, 0461b, 9): kein leeres „Für „““.
            text = lambda: missing_credentials_text(server)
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
        if os.name!='nt':raise ConfigurationError(lambda:WindowsShareTexts.tr("Windows network connections are only available on Windows."))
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
        if not share_root(remote):raise ConfigurationError(lambda:WindowsShareTexts.tr("Choose a UNC share."))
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
                    if capacity>1024*1024:raise ConfigurationError(lambda:WindowsShareTexts.tr("The list of Windows connections is too large."))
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
    """Occupied drive letters: local drives of this PC, connections, then SUBST drives.

    Values are data, made into text by ``occupied_text`` when a window shows them:
    ``('local',)``, ``('connection', remote, remembered)`` or ``('subst', target)``.
    """
    occupied={letter:('local',) for letter in local}
    for row in connections:
        if row.local:occupied[row.local.upper()]=('connection',row.remote,not row.connected)
    for letter,target in (subst or {}).items():occupied[letter]=('subst',target)
    return occupied


def occupied_text(value):
    """Why a drive letter is occupied, in the interface language; other values pass unchanged."""
    if not isinstance(value,tuple) or not value:return text_of(value)
    if value[0]=='local':return WindowsShareTexts.tr("occupied · drive of this PC")
    if value[0]=='subst':
        #: %1 folder of a SUBST drive.
        return WindowsShareTexts.tr("occupied · %1 (SUBST)").replace('%1',value[1])
    if value[2]:
        #: %1 network path of a remembered connection that is not connected.
        return WindowsShareTexts.tr("occupied · %1 (remembered)").replace('%1',value[1])
    #: %1 network path of the connection.
    return WindowsShareTexts.tr("occupied · %1").replace('%1',value[1])


class WindowsShareError(ConfigurationError):
    def __init__(self,code,letter=''):
        self.code=int(code)
        code=self.code
        def text():
            if code==2401 and letter:
                #: %1 drive letter.
                message=WindowsShareTexts.tr("Files or windows are still open on %1.").replace('%1',letter)
            elif code in ERRORS:message=ERRORS[code]()
            else:message=WindowsShareTexts.tr("Windows could not complete the action. Check the connection and access rights.")
            #: %1 message, %2 Windows error code.
            return WindowsShareTexts.tr("%1 (Windows error %2)").replace('%2',str(code)).replace('%1',message)
        super().__init__(text)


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
    other=bound.get(server)
    def signed_in_as():
        #: Stands for the name of another account in “… is already signed in as another user”.
        return other or WindowsShareTexts.tr("another user")
    for name in alternatives:
        name=name.casefold()
        if name==server or name in bound:continue
        candidate=with_server(remote,name)
        try:backend.connect(candidate,local,owner=owner,username=username,password=password)
        except WindowsShareError as error:
            if error.code==1219:continue
            raise
        # The note is shown by the window; it is translated there.
        #: %1 server name used instead, %2 server name already in use, %3 account or “another user”.
        return candidate,lambda:WindowsShareTexts.tr("Connected through “%1” because “%2” is already signed in as %3.").replace('%1',name).replace('%2',server).replace('%3',signed_in_as())
    #: %1 server name, %2 account or “another user”.
    raise ConfigurationError(lambda:WindowsShareTexts.tr("Windows allows only one sign-in per server name; “%1” is already connected as %2.").replace('%1',server).replace('%2',signed_in_as()))


def related_mappings(config,remote,backend):
    root=share_root(remote).casefold()
    return tuple(mapping for mapping in config.smb_mappings if share_root(backend.resolve(mapping.windows_root) or mapping.windows_root).casefold()==root)


def change_connection(backend,connection,local,*,server,owner=0):
    if server_of(connection.remote)!=server.casefold():raise ConfigurationError(lambda:WindowsShareTexts.tr("This connection belongs to another NAS."))
    backend.disconnect(connection)
    try:backend.connect(connection.remote,local,owner=owner)
    except Exception:
        # Restore the original route if replacing it failed; report original failure.
        try:backend.connect(connection.remote,connection.local,owner=owner)
        except ConfigurationError:pass
        raise
