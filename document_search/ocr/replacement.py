"""Verified exchange retaining the original in trash or an adjacent .bak.

Failures preserve recovery evidence until the exchange is confirmed.
"""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import uuid

from PySide6.QtCore import QObject

from ..errors import ConfigurationError, UserCancelled


class OcrReplacementTexts(QObject):
    pass


def digest(path):
    value = hashlib.sha256()
    with open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(chunk)
    return value.hexdigest()


def copy_file(source, destination, cancelled, *, acl_source=None, on_created=None):
    with source.open("rb") as incoming, destination.open("xb") as outgoing:
        if on_created:
            on_created()
        if os.name != "nt":
            destination.chmod(0o600)
        if acl_source is not None:
            preserve_acl(acl_source, destination)
        while True:
            if cancelled.is_set():
                raise UserCancelled()
            chunk = incoming.read(1024 * 1024)
            if not chunk:
                break
            outgoing.write(chunk)
        outgoing.flush()
        os.fsync(outgoing.fileno())


def preserve_acl(source, target):
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes
    from .long_paths import native_path
    security = ctypes.WinDLL("advapi32", use_last_error=True)
    security.GetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)]
    security.SetFileSecurityW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    needed = wintypes.DWORD()
    security.GetFileSecurityW(native_path(source), 4, None, 0, ctypes.byref(needed))
    if not 0 < needed.value <= 1024 * 1024:
        raise ConfigurationError(OcrReplacementTexts.tr("Windows file permissions could not be saved."))
    descriptor = ctypes.create_string_buffer(needed.value)
    if (not security.GetFileSecurityW(native_path(source), 4, descriptor, needed.value, ctypes.byref(needed))
            or not security.SetFileSecurityW(native_path(target), 0x80000004, descriptor)):
        raise ConfigurationError(OcrReplacementTexts.tr("Windows file permissions could not be applied."))


@contextmanager
def source_lock(path):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        from .long_paths import native_path
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        # Deny writers, permit the final rename. Existing conflicting handles fail.
        handle = kernel.CreateFileW(native_path(path), 0x80000000, 1 | 4, None, 3, 0, None)
        if handle == wintypes.HANDLE(-1).value:
            raise ConfigurationError(OcrReplacementTexts.tr("Original locked or not readable; no replacement."))
        try:
            yield
        finally:
            kernel.CloseHandle(handle)
    else:
        import fcntl
        with open(path, "rb") as stream:
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                raise ConfigurationError(OcrReplacementTexts.tr("Original locked; no replacement.")) from None
            try:
                yield
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


def sync_directory(directory):
    if os.name != "nt":
        descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(descriptor)
        finally:
            os.close(descriptor)


class ReplacementUnconfirmed(ConfigurationError):
    def __init__(self, backup, journal):
        super().__init__(OcrReplacementTexts.tr("The replacement could not be confirmed. The backup and recovery record are kept; check the file."))
        self.backup, self.journal = backup, journal


def atomic_replace(staging, source):
    if os.name != "nt":
        os.replace(staging, source)
        return
    import ctypes
    from ctypes import wintypes
    from .long_paths import native_path
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.ReplaceFileW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR,
                                    wintypes.LPCWSTR, wintypes.DWORD,
                                    ctypes.c_void_p, ctypes.c_void_p]
    # ReplaceFile handles both the long name and DOS aliases while the source
    # guard stays open. A prior, byte-verified backup is already durable.
    # Never drop the guard or fall back to a non-atomic copy on failure.
    if not kernel.ReplaceFileW(native_path(source), native_path(staging), None, 0, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


def replace_original(source, output, snapshot, identity, cancelled, *, recycle=True, recycler=None, authorize_write=None, origin=None):
    from ..pdf_audit.cache import signature
    source, output, snapshot = map(Path, (source, output, snapshot))
    from .recycle import availability
    recycle = recycle and (recycler is not None or availability(source)[0])
    if source.is_symlink() or source.parent.resolve() != source.resolve().parent:
        raise ConfigurationError(OcrReplacementTexts.tr("Links must not be replaced."))
    info = source.stat(follow_symlinks=False)
    if not info.st_mode & 0o222 or getattr(info, "st_file_attributes", 0) & 1:
        raise ConfigurationError(OcrReplacementTexts.tr("Windows write protection or missing write permission; no replacement."))
    # Windows marks some writable folders read-only for shell customization.
    # ACL failures there are detected by creating the staging/backup files.
    if os.name != "nt" and not source.parent.stat().st_mode & 0o222:
        raise ConfigurationError(OcrReplacementTexts.tr("No write permission in the target folder; no replacement."))
    if authorize_write is not None:
        authorize_write(source.parent)
    original_hash = digest(snapshot)
    output_hash = digest(output)
    transaction = uuid.uuid4().hex
    staging = source.parent / (".sds-ocr-" + transaction + ".tmp")
    journal = source.parent / (".sds-ocr-" + transaction + ".json")
    backup = source.with_name(source.name+".pre-ocr-"+transaction+".bak")
    state = dict(source=str(source), backup=str(backup), original_sha256=original_hash,
                 output_sha256=output_hash, phase="prepared")
    exchange_attempted = False
    if origin:
        state['origin'] = origin
    backup_created = False
    backup_verified = False
    def created_backup():
        nonlocal backup_created
        backup_created = True
    try:
        with source_lock(source):
            def unchanged():
                if (source.is_symlink() or signature(source.stat(follow_symlinks=False)) != identity
                        or digest(source) != original_hash):
                    raise ConfigurationError(OcrReplacementTexts.tr("Original changed since the job started; no replacement."))
            unchanged()
            copy_file(output, staging, cancelled, acl_source=source)
            if digest(staging) != output_hash:
                raise ConfigurationError(OcrReplacementTexts.tr("The provided OCR output is not unchanged."))
            shutil.copystat(source, staging, follow_symlinks=False)
            preserve_acl(source, staging)
            with journal.open("x", encoding="utf-8") as stream:
                json.dump(state, stream)
                stream.flush()
                os.fsync(stream.fileno())
            if cancelled.is_set():
                raise UserCancelled()
            copy_file(snapshot, backup, cancelled, acl_source=source, on_created=created_backup)
            if digest(backup) != original_hash:
                raise ConfigurationError(OcrReplacementTexts.tr("The backup could not be confirmed; no replacement."))
            backup_verified = True
            shutil.copystat(source, backup, follow_symlinks=False)
            preserve_acl(source, backup)
            sync_directory(source.parent)
            unchanged()
            if cancelled.is_set():
                raise UserCancelled()
            exchange_attempted = True
            try:
                atomic_replace(staging, source)
                if digest(source) != output_hash:
                    raise OSError("Replacement content not confirmed")
            except OSError as error:
                raise ReplacementUnconfirmed(backup, journal) from error
            # A durable journal and the original backup survive an interrupted job.
            try:
                sync_directory(source.parent)
                state["phase"] = "committed"
                with journal.open("w", encoding="utf-8") as stream:
                    json.dump(state, stream)
                    stream.flush()
                    os.fsync(stream.fileno())
            except OSError:
                pass  # Commit already happened; never report an unchanged original.
            try:
                if recycle:
                    if recycler is None:
                        from .recycle import recycle_original
                        recycler=recycle_original
                    # Keep the durable .bak until the destination is proved. A
                    # shell API may report success while permanently deleting.
                    candidate=source.parent/('.sds-recycle-'+transaction+'.bak')
                    try:
                        copy_file(backup,candidate,cancelled,acl_source=backup)
                        if digest(candidate)!=original_hash:raise ConfigurationError(OcrReplacementTexts.tr("Recycle bin copy not confirmed."))
                        if authorize_write is not None:
                            from .recycle import recycle_root
                            if (root := recycle_root(source)) is not None:
                                authorize_write(root)
                        location=recycler(candidate,source)
                        target=Path(location)
                        if not target.is_file() or digest(target)!=original_hash:
                            raise ConfigurationError(OcrReplacementTexts.tr("Recycle bin entry not verified."))
                        backup.unlink()
                    except (OSError,ConfigurationError,UserCancelled):
                        location=str(backup)
                    finally:
                        candidate.unlink(missing_ok=True)
                else:location=str(backup)
                journal.unlink(missing_ok=True)
                sync_directory(source.parent)
                return location,''
            except (OSError,ConfigurationError) as error:
                raise ReplacementUnconfirmed(backup,journal) from error
    finally:
        staging.unlink(missing_ok=True)
        if backup_created and not backup_verified:
            backup.unlink(missing_ok=True)
        if not exchange_attempted:
            if backup_created:backup.unlink(missing_ok=True)
            # Keep the journal too if an OS exchange reported an uncertain state.
            journal.unlink(missing_ok=True)


def restore_backup(journal_path, cancelled, *, check_write=None):
    """Explicit recovery only; preserve a changed current original and all backups."""
    from ..pdf_audit.cache import signature
    journal = Path(journal_path)
    if journal.is_symlink() or journal.stat().st_size > 16384:
        raise ConfigurationError(OcrReplacementTexts.tr("Invalid recovery record."))
    data = json.loads(journal.read_text(encoding="utf-8"))
    source, backup = Path(data["source"]), Path(data["backup"])
    if source.parent.resolve() != journal.parent.resolve() or backup.parent.resolve() != source.parent.resolve():
        raise ConfigurationError(OcrReplacementTexts.tr("Restore only from the same folder."))
    if source.is_symlink() or backup.is_symlink() or digest(backup) != data["original_sha256"] or digest(source) != data["output_sha256"]:
        raise ConfigurationError(OcrReplacementTexts.tr("Files changed; restore blocked."))
    # The OCR version is itself backed up before restoring the original bytes.
    origin = data.get('origin')
    authorize = None
    if check_write is not None:
        def authorize(folder):
            check_write(str(source), folder, cancelled, origin)
    return replace_original(source, backup, source, signature(source.stat()), cancelled,
                            authorize_write=authorize, origin=origin)
