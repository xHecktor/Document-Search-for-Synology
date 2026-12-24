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

from ..config.legacy_names import CREDENTIAL_DEVICE, CREDENTIAL_PASSWORD, CREDENTIAL_PREFIX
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


def describe(target,kind,user,comment,changed='',*,current=None):
    if not allowed(target):return None
    legacy=LEGACY in target.lower();nas=account=created='';mapped=False
    if legacy:
        for value in (user,target.split('@'+LEGACY,1)[0],target.split(LEGACY+'/',1)[-1]):
            pieces=value.split('|')
            if len(pieces) in {3,4} and endpoint(pieces[0]):nas,account=pieces[:2];break
        label='legacy_device' if CREDENTIAL_DEVICE in user+'|'+target else 'legacy_password' if CREDENTIAL_PASSWORD in user+'|'+target else 'legacy_login'
    elif target.startswith('SynologyDocumentSearch/GitHub/'):label='github_token'
    elif target.startswith('SynologyDocumentSearch/InstallerTest/'):label='installer_test'
    else:
        label=APP_LABELS.get(target.rsplit('/',1)[-1],'app_entry') if len(target.split('/'))==3 else 'app_entry'
        try:
            data=json.loads(comment) if isinstance(comment,str) and len(comment)<=4096 else None
            if isinstance(data,dict) and set(data)=={'schema','nas','user','created'} and data['schema']==1:
                candidate=endpoint(data['nas']);username=data['user'];date=data['created']
                if (candidate and isinstance(username,str) and 0<len(username)<=512 and
                        target.startswith((namespace(candidate,username)+'/', legacy_namespace(candidate,username)+'/')) and isinstance(date,str) and len(date)<=50 and
                        (not date or datetime.fromisoformat(date).tzinfo is not None)):nas,account,created,mapped=candidate,username,date,True
        except (ConfigurationError,ValueError,TypeError,KeyError):pass
        if not mapped and current and current.dsm_url and current.username and target.startswith((namespace(current.dsm_url,current.username)+'/', legacy_namespace(current.dsm_url,current.username)+'/')):
            nas,account,mapped=current.dsm_url,current.username,True
    return CredentialMetadata(target,kind,label,nas,account,created,changed,legacy,mapped)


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
