"""Credential Manager metadata only. Enumeration never reads credential values."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
from dataclasses import dataclass,field
from datetime import datetime,timezone
import json
import os
from urllib.parse import urlsplit

from PySide6.QtCore import QObject

from ..config.legacy_names import CREDENTIAL_DEVICE, CREDENTIAL_SIGN_IN, CREDENTIAL_PREFIX
from ..errors import ConfigurationError, CredentialError
from .credentials import _CREDENTIALW, legacy_namespace, namespace

# Windows accepts prefix filters only; application namespaces have no common prefix.
LEGACY=CREDENTIAL_PREFIX
# Last part of the target → kind key; ``ui.credential_panel`` translates kinds when it shows them.
# Keys: session, device, password, legacy_device, legacy_password, legacy_login, github_token,
# installer_test, app_entry.
APP_LABELS=dict((('session','session'),('device','device'),('password','password')))


# Messages are translated when shown; credential work runs in worker threads.
class CredentialMetadataTexts(QObject):
    pass


def allowed(target):return isinstance(target,str) and (target.startswith('SynologyDocumentSearch/') or LEGACY in target.lower())


def endpoint(value):
    if not isinstance(value,str) or len(value)>2048:return ''
    parts=urlsplit(value)
    if parts.scheme!='https' or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:return ''
    return value


@dataclass(frozen=True)
class CredentialMetadata:
    target:str=field(repr=False)
    credential_type:int
    kind:str
    nas:str=field(default='',repr=False)
    user:str=field(default='',repr=False)
    created:str=''
    changed:str=''
    legacy:bool=False
    mapped:bool=False


def _spaces(nas, user):
    return namespace(nas, user) + '/', legacy_namespace(nas, user) + '/'


def _legacy_owner(target, user):
    for value in (user, target.split('@' + LEGACY, 1)[0], target.split(LEGACY + '/', 1)[-1]):
        pieces = value.split('|')
        if len(pieces) in {3, 4} and endpoint(pieces[0]):
            return pieces[0], pieces[1]
    return '', ''


def _legacy_kind(target, user):
    text = user + '|' + target
    if CREDENTIAL_DEVICE in text:
        return 'legacy_device'
    return 'legacy_password' if CREDENTIAL_SIGN_IN in text else 'legacy_login'


def _commented_owner(target, comment):
    """NAS, user and date from the comment of an entry; None unless they fit its target."""
    try:
        data = json.loads(comment) if isinstance(comment, str) and len(comment) <= 4096 else None
        if not isinstance(data, dict) or set(data) != {'schema', 'nas', 'user', 'created'} or data['schema'] != 1:
            return None
        nas, user, created = endpoint(data['nas']), data['user'], data['created']
        if not nas or not isinstance(user, str) or not 0 < len(user) <= 512 or not target.startswith(_spaces(nas, user)):
            return None
        if not isinstance(created, str) or len(created) > 50:
            return None
        if created and datetime.fromisoformat(created).tzinfo is None:
            return None
        return nas, user, created
    except (ConfigurationError, ValueError, TypeError, KeyError):
        return None


def _kind(target):
    if target.startswith('SynologyDocumentSearch/GitHub/'):
        return 'github_token'
    if target.startswith('SynologyDocumentSearch/InstallerTest/'):
        return 'installer_test'
    parts = target.split('/')
    return APP_LABELS.get(parts[-1], 'app_entry') if len(parts) == 3 else 'app_entry'


def describe(target, credential_type, user, comment, changed='', *, current=None):
    if not allowed(target):
        return None
    if LEGACY in target.lower():
        nas, account = _legacy_owner(target, user)
        return CredentialMetadata(target, credential_type, _legacy_kind(target, user), nas, account,
                                  changed=changed, legacy=True)
    kind = _kind(target)
    owner = None
    if kind not in {'github_token', 'installer_test'}:
        owner = _commented_owner(target, comment)
        if (owner is None and current and current.dsm_url and current.username
                and target.startswith(_spaces(current.dsm_url, current.username))):
            owner = current.dsm_url, current.username, ''
    nas, account, created = owner or ('', '', '')
    return CredentialMetadata(target, credential_type, kind, nas, account, created, changed, mapped=owner is not None)


class WindowsMetadataStore:
    """Bind only enumerate, delete and free. No CredRead or blob dereference."""
    def __init__(self):
        if os.name!='nt':raise CredentialError(lambda: CredentialMetadataTexts.tr("The sign-in overview requires the Windows Credential Manager."))
        self.api=ctypes.WinDLL('Advapi32.dll',use_last_error=True)
        self.api.CredEnumerateW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,ctypes.POINTER(wintypes.DWORD),ctypes.POINTER(ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)))]
        self.api.CredEnumerateW.restype=wintypes.BOOL
        self.api.CredDeleteW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD];self.api.CredDeleteW.restype=wintypes.BOOL
        self.api.CredFree.argtypes=[ctypes.c_void_p];self.api.CredFree.restype=None
    def domain_users(self):
        """Return target and user from domain-password records without reading blobs."""
        with self.records() as records:
            return tuple((record.TargetName, record.UserName)
                         for record in records
                         if record.Type == 2 and record.TargetName and record.UserName)

    @contextmanager
    def records(self):
        count=wintypes.DWORD();pointer=ctypes.POINTER(ctypes.POINTER(_CREDENTIALW))()
        if not self.api.CredEnumerateW(None,0,ctypes.byref(count),ctypes.byref(pointer)):
            if ctypes.get_last_error()==1168:
                yield ()
                return
            raise CredentialError(lambda: CredentialMetadataTexts.tr("Could not list the Windows sign-ins."))
        try:
            if count.value>4096:raise CredentialError(lambda: CredentialMetadataTexts.tr("Too many sign-ins for a safe overview."))
            yield (pointer[index].contents for index in range(count.value))
        finally:self.api.CredFree(pointer)

    def enumerate(self,*,current=None,only_targets=None):
        found={}
        with self.records() as records:
            for record in records:
                target=record.TargetName
                if not allowed(target) or only_targets is not None and target not in only_targets:continue
                # Foreign records leave immediately; never dereference a blob.
                ticks=(record.LastWritten.dwHighDateTime<<32)|record.LastWritten.dwLowDateTime
                try:changed=datetime.fromtimestamp(ticks/10000000-11644473600,timezone.utc).isoformat() if ticks else ''
                except (ValueError,OverflowError,OSError):changed=''
                item=describe(target,record.Type,record.UserName or '',record.Comment or '',changed,current=current)
                if item is not None:found[item.target]=item
        return tuple(sorted(found.values(),key=lambda item:(item.kind,item.nas,item.user)))
    def delete(self,item):
        if not isinstance(item,CredentialMetadata) or not allowed(item.target):raise CredentialError(lambda: CredentialMetadataTexts.tr("This sign-in does not belong to the app or the old lab."))
        if not self.api.CredDeleteW(item.target,item.credential_type,0) and ctypes.get_last_error()!=1168:
            raise CredentialError(lambda: CredentialMetadataTexts.tr("Could not remove the Windows sign-in."))


def remove_entries(entries,store,logout,event):
    """Explicit removal may log out mapped NAS sessions; enumeration never does."""
    failures=0;deleted=0;sessions=set()
    for item in entries:
        if event.is_set():break
        if not allowed(item.target):raise CredentialError(lambda: CredentialMetadataTexts.tr("Foreign sign-ins are kept."))
        if item.kind=='session' and not item.mapped:failures+=1
        if item.kind=='session' and item.mapped and (item.nas,item.user) not in sessions:
            sessions.add((item.nas,item.user))
            try:logout(item.nas,item.user)
            except Exception:failures+=1
        try:store.delete(item);deleted+=1
        except CredentialError:failures+=1
    return dict(deleted=deleted,unconfirmed=failures)
