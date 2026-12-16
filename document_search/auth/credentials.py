"""Windows Credential Manager; no plaintext or non-Windows persistence fallback."""

import ctypes
import hashlib
import json
import math
import os
import time
from contextlib import contextmanager
from ctypes import wintypes

from PySide6.QtCore import QObject

from .session import Session
from ..config.accounts import account_id
from ..errors import ConfigurationError, CredentialError


# Messages are translated when shown (task 43 D2a); credential work runs in worker threads.
class CredentialTexts(QObject):
    pass


class _CREDENTIALW(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD),
        ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR),
        ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME),
        ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD),
        ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p),
        ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def _windows():
    if os.name != "nt":
        raise CredentialError(lambda: CredentialTexts.tr("Secure sign-in is only available on Windows."))


class WindowsCredentialStore:
    """Generic credentials scoped to the current Windows user, local-machine persistence."""

    def __init__(self):
        _windows()
        self.api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
        self.api.CredReadW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
            ctypes.POINTER(ctypes.POINTER(_CREDENTIALW)),
        ]
        self.api.CredReadW.restype = wintypes.BOOL
        self.api.CredWriteW.argtypes = [ctypes.POINTER(_CREDENTIALW), wintypes.DWORD]
        self.api.CredWriteW.restype = wintypes.BOOL
        self.api.CredDeleteW.argtypes = [
            wintypes.LPCWSTR,
            wintypes.DWORD,
            wintypes.DWORD,
        ]
        self.api.CredDeleteW.restype = wintypes.BOOL
        self.api.CredFree.argtypes = [ctypes.c_void_p]
        self.api.CredFree.restype = None

    def read(self, target: str) -> str | None:
        pointer = ctypes.POINTER(_CREDENTIALW)()
        if not self.api.CredReadW(target, 1, 0, ctypes.byref(pointer)):
            code = ctypes.get_last_error()
            if code == 1168:  # ERROR_NOT_FOUND
                return None
            raise CredentialError(lambda: CredentialTexts.tr("Could not read the Windows credential (code %1).").replace("%1", str(code)))
        try:
            record = pointer.contents
            raw = ctypes.string_at(record.CredentialBlob, record.CredentialBlobSize)
            return raw.decode("utf-16-le")
        except UnicodeError:
            raise CredentialError(lambda: CredentialTexts.tr("The saved Windows credential is invalid.")) from None
        finally:
            self.api.CredFree(pointer)

    def write(self, target: str, value: str):
        self._write(target,value)

    def _write(self,target,value,*,comment=None,user="Synology Document Search"):
        raw = value.encode("utf-16-le")
        if len(raw) > 2560:
            raise CredentialError(lambda: CredentialTexts.tr("The credential exceeds the Windows size limit."))
        blob = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        record = _CREDENTIALW()
        record.Type, record.TargetName, record.Persist = 1, target, 2
        record.UserName=user
        record.Comment=comment
        record.CredentialBlobSize, record.CredentialBlob = len(raw), blob
        try:
            if not self.api.CredWriteW(ctypes.byref(record), 0):
                code = ctypes.get_last_error()
                raise CredentialError(lambda: CredentialTexts.tr("Could not save the Windows credential (code %1).").replace("%1", str(code)))
        finally:
            ctypes.memset(blob, 0, len(raw))

    def write_with_metadata(self,target,value,nas,user):
        from datetime import datetime,timezone
        from .credential_metadata import WindowsMetadataStore
        try:
            previous=tuple(item for item in WindowsMetadataStore().enumerate() if item.target==target)
            old=next((item for item in previous if item.target==target),None)
            created=old.created if old else datetime.now(timezone.utc).isoformat()
            comment=json.dumps(dict(schema=1,nas=nas,user=user,created=created),ensure_ascii=False,separators=(',',':'))
            # CRED_MAX_STRING_LENGTH is 256 UTF-16 code units. Metadata must
            # never prevent an otherwise valid secure credential write.
            if len(comment.encode('utf-16-le'))>510:comment=None
        except CredentialError:comment=None
        self._write(target,value,comment=comment,user=user)

    def delete(self, target: str):
        if not self.api.CredDeleteW(target, 1, 0):
            code = ctypes.get_last_error()
            if code != 1168:
                raise CredentialError(lambda: CredentialTexts.tr("Could not delete the Windows credential (code %1).").replace("%1", str(code)))

    @contextmanager
    def lock(self, namespace: str, *, timeout_ms=0):
        """Named Windows mutex coordinates threads and separate application processes."""
        kernel = ctypes.WinDLL("Kernel32.dll", use_last_error=True)
        kernel.CreateMutexW.argtypes = [
            ctypes.c_void_p,
            wintypes.BOOL,
            wintypes.LPCWSTR,
        ]
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        kernel.WaitForSingleObject.restype = wintypes.DWORD
        kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
        kernel.ReleaseMutex.restype = wintypes.BOOL
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel.CloseHandle.restype = wintypes.BOOL
        name = (
            "Local\\SynologyDocumentSearch-"
            + hashlib.sha256(namespace.encode("utf-8")).hexdigest()
        )
        handle = kernel.CreateMutexW(None, False, name)
        if not handle:
            raise CredentialError(lambda: CredentialTexts.tr("Could not create the Windows session lock."))
        acquired = False
        try:
            status = kernel.WaitForSingleObject(handle, timeout_ms)
            if status == 0x102:  # WAIT_TIMEOUT
                raise CredentialError(lambda: CredentialTexts.tr("Another sign-in action is already running. Please wait a moment."))
            if status not in (0, 0x80):  # WAIT_OBJECT_0 / WAIT_ABANDONED
                raise CredentialError(lambda: CredentialTexts.tr("Could not take over the Windows session lock."))
            acquired = True
            yield
        finally:
            if acquired:
                kernel.ReleaseMutex(handle)
            kernel.CloseHandle(handle)


def legacy_namespace(dsm_url, username):
    identity = hashlib.sha256((dsm_url + "\0" + username).encode("utf-8")).hexdigest()
    return "SynologyDocumentSearch/" + identity


def namespace(dsm_url, username):
    try:
        return "SynologyDocumentSearch/" + account_id(dsm_url, username)
    except ConfigurationError:
        return legacy_namespace(dsm_url, username)


class CredentialVault:
    def __init__(self, store, dsm_url: str, username: str, *, clock=time.time):
        self.store, self.clock = store, clock
        self.nas,self.username=dsm_url,username
        self.prefix = namespace(dsm_url, username)

    def migrate_legacy(self):
        """Move only the exact previous account, verifying each value before deletion."""
        previous = legacy_namespace(self.nas, self.username)
        if previous == self.prefix:
            return 0
        transferred = 0
        with self.store.lock("state/" + self.prefix, timeout_ms=1000):
            with self.store.lock("state/" + previous, timeout_ms=1000):
                for kind in ("password", "device", "session"):
                    old = previous + "/" + kind
                    new = self.prefix + "/" + kind
                    value = self.store.read(old)
                    if value is None:
                        continue
                    existing = self.store.read(new)
                    if existing is None:
                        self._write(kind, value)
                        if self.store.read(new) != value:
                            raise CredentialError(lambda: CredentialTexts.tr("Could not confirm the new Windows credential."))
                    elif existing != value:
                        continue
                    self.store.delete(old)
                    transferred += 1
        return transferred

    def _write(self,kind,value):
        metadata=getattr(self.store,'write_with_metadata',None)
        if metadata is not None:metadata(self.prefix+'/'+kind,value,self.nas,self.username)
        else:self.store.write(self.prefix+'/'+kind,value)

    def session(self) -> Session | None:
        with self.store.lock("state/" + self.prefix, timeout_ms=1000):
            return self._session()

    def inspect_session(self) -> Session | None:
        """Read the current or legacy session without changing the credential store."""
        previous = legacy_namespace(self.nas, self.username)
        for prefix in dict.fromkeys((self.prefix, previous)):
            with self.store.lock("state/" + prefix, timeout_ms=1000):
                session = self._session(prefix=prefix, read_only=True)
            if session is not None:
                return session
        return None

    def _session(self, *, prefix=None, read_only=False) -> Session | None:
        value = self.store.read((prefix or self.prefix) + "/session")
        if value is None:
            return None
        try:
            data = json.loads(value)
            sid, expires = data["sid"], data["expires_at"]
            if (
                not isinstance(sid, str)
                or not sid
                or type(expires) not in (int, float)
                or not math.isfinite(expires)
                or not 0 < expires < 1e12
                or data.get("server_managed") is not True
                and expires > self.clock() + 3600
            ):
                raise ValueError
            return Session(sid, expires, True)
        except (ValueError, KeyError, TypeError):
            if not read_only:
                self.invalidate_session()
            return None

    def save_session(self, session: Session):
        with self.store.lock("state/" + self.prefix, timeout_ms=1000):
            self._write(
                "session",
                json.dumps(
                    {
                        "sid": session.sid,
                        "expires_at": session.expires_at,
                        "server_managed": True,
                    }
                ),
            )

    def device(self):
        raw = self.store.read(self.prefix + "/device")
        if raw is None:
            return None
        try:
            data = json.loads(raw)
            if (
                not isinstance(data, dict)
                or set(data) != {"name", "id"}
                or any(
                    not isinstance(v, str) or not 0 < len(v) <= 512
                    for v in data.values()
                )
            ):
                raise ValueError
            return data
        except (TypeError, ValueError):
            self.forget_device()
            return None

    def save_device(self, name, identifier):
        if any(
            not isinstance(v, str) or not 0 < len(v) <= 512 for v in (name, identifier)
        ):
            raise CredentialError(lambda: CredentialTexts.tr("Invalid device trust."))
        self._write(
            "device", json.dumps({"name": name, "id": identifier})
        )

    def forget_trust(self):
        self.store.delete(self.prefix + "/device")

    def forget_device(self):
        self.forget_trust()
        self.remember_password(None)

    def password(self):
        return self.store.read(self.prefix + "/password")

    def remember_password(self, value):
        if value is None:
            self.store.delete(self.prefix + "/password")
        else:
            self._write("password",value)

    def invalidate_session(self, expected: Session | None = None):
        with self.store.lock("state/" + self.prefix, timeout_ms=1000):
            self._invalidate_session(expected)

    def _invalidate_session(self, expected: Session | None = None):
        if expected is not None:
            current = self.store.read(self.prefix + "/session")
            try:
                if current is None or json.loads(current).get("sid") != expected.sid:
                    return
            except (ValueError, AttributeError):
                return
        self.store.delete(self.prefix + "/session")
