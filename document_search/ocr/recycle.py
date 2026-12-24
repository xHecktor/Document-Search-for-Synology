"""Dispose a verified original after replacement, using the native/share trash."""
import os
from pathlib import Path,PureWindowsPath
from threading import Lock
import uuid

from PySide6.QtCore import QObject

from ..errors import ConfigurationError


class OcrRecycleTexts(QObject):
    pass


def windows_bin_state(source):
    import ctypes
    from ctypes import wintypes
    root=PureWindowsPath(str(source)).anchor
    class Information(ctypes.Structure):
        _fields_=[('cbSize',wintypes.DWORD),('size',ctypes.c_longlong),('items',ctypes.c_longlong)]
    info=Information();info.cbSize=ctypes.sizeof(info)
    shell=ctypes.WinDLL('shell32',use_last_error=True)
    shell.SHQueryRecycleBinW.argtypes=[wintypes.LPCWSTR,ctypes.POINTER(Information)]
    if shell.SHQueryRecycleBinW(root,ctypes.byref(info))!=0:
        raise ConfigurationError(OcrRecycleTexts.tr("The recycle bin cannot be checked."))
    return info.items,info.size


def windows_recycled_copy(candidate,size,expected,*,root=None):
    """Match the unique original name in $I metadata and hash its $R payload.

    Aggregate counters alone cannot identify our file when Explorer is also
    recycling files. Inaccessible or unfamiliar metadata leaves the .bak.
    """
    import struct
    from .replacement import digest
    candidate=Path(candidate);root=Path(root) if root is not None else Path(PureWindowsPath(str(candidate)).anchor)/'$Recycle.Bin'
    normalize=lambda value:str(value).replace('/','\\').casefold().rstrip('\\')
    wanted=normalize(candidate.resolve())
    try:folders=tuple(root.iterdir())
    except OSError:return None
    for folder in folders:
        if folder.is_symlink() or not folder.is_dir():continue
        try:entries=tuple(folder.glob('$I*'))
        except OSError:continue
        for metadata in entries:
            try:
                if metadata.is_symlink() or not 26<=metadata.stat().st_size<=32768:continue
                raw=metadata.read_bytes();version,original_size=struct.unpack_from('<QQ',raw)
                offset=24 if version==1 else 28 if version==2 else None
                if offset is None or original_size!=size:continue
                original=raw[offset:].decode('utf-16-le').split('\0',1)[0]
                payload=metadata.with_name('$R'+metadata.name[2:])
                if normalize(original)==wanted and payload.is_file() and not payload.is_symlink() and payload.stat().st_size==size and digest(payload)==expected:return payload
            except (OSError,ValueError,UnicodeError,struct.error):continue
    return None


def windows_volume_policy(source):
    """Return the volume's available capacity and the reason for the result."""
    import ctypes,winreg
    from ctypes import wintypes
    root=PureWindowsPath(str(source)).anchor
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.GetDriveTypeW.argtypes=[wintypes.LPCWSTR]
    if kernel.GetDriveTypeW(root)!=3:return 0,OcrRecycleTexts.tr("Not a fixed local drive.")
    volume=ctypes.create_unicode_buffer(1024)
    kernel.GetVolumeNameForVolumeMountPointW.argtypes=[wintypes.LPCWSTR,wintypes.LPWSTR,wintypes.DWORD]
    if not kernel.GetVolumeNameForVolumeMountPointW(root,volume,len(volume)):
        return 0,OcrRecycleTexts.tr("The drive could not be checked.")
    identifier=volume.value.rstrip('\\').split('Volume',1)[-1]
    key_path=r'Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume'+'\\'+identifier
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,key_path) as key:
            disabled=winreg.QueryValueEx(key,'NukeOnDelete')[0]
            capacity=int(winreg.QueryValueEx(key,'MaxCapacity')[0])*1024*1024
        if disabled or capacity<=0:
            return 0,OcrRecycleTexts.tr("Recycle bin disabled or the file exceeds the recycle bin limit.")
        windows_bin_state(source)
    except (OSError,ValueError,ConfigurationError):
        return 0,OcrRecycleTexts.tr("Recycle bin setting cannot be verified; the backup file is kept.")
    return capacity,OcrRecycleTexts.tr("Windows recycle bin")


def windows_file_availability(source, capacity, reason):
    if not capacity:
        return False, reason
    try:
        if Path(source).stat().st_size >= capacity:
            return False, OcrRecycleTexts.tr("The file exceeds the recycle bin limit.")
    except OSError:
        return False, OcrRecycleTexts.tr("The file size could not be checked.")
    return True, reason


def windows_availability(source):
    """Conservative drive, per-volume policy and capacity checks; never delete."""
    return windows_file_availability(source, *windows_volume_policy(source))


def recycle_root(source):
    from ..pdf_audit.engine import network_path
    source=Path(source)
    if not network_path(source):return None
    root=Path(PureWindowsPath(str(source)).anchor)/'#recycle'
    return root if root.is_dir() and not root.is_symlink() else None


def availability(source):
    from ..pdf_audit.engine import network_path
    if network_path(Path(source)):
        return (True,OcrRecycleTexts.tr("Recycle bin of the share")) if recycle_root(source) else (False,OcrRecycleTexts.tr("This share has no #recycle folder. The backup stays as .bak next to the original."))
    return windows_availability(source) if os.name=='nt' else (False,OcrRecycleTexts.tr("The Windows recycle bin is not available on this system."))


class AvailabilityCache:
    """Session estimates for the UI, queried exclusively in background jobs."""

    def __init__(self):
        self.volumes = {}
        self.lock = Lock()

    def availability(self, source):
        from ..pdf_audit.engine import network_path

        root = PureWindowsPath(str(source)).anchor.casefold()
        if not root or os.name != 'nt' and not root.startswith('\\\\'):
            return availability(source)
        with self.lock:
            if root not in self.volumes:
                if network_path(source):
                    self.volumes[root] = (True, availability(source))
                else:
                    self.volumes[root] = (False, windows_volume_policy(source))
            network, policy = self.volumes[root]
        return policy if network else windows_file_availability(source, *policy)


def recycle_original(temporary,source):
    from ..pdf_audit.engine import network_path
    temporary,source=Path(temporary),Path(source)
    if network_path(source):
        root=recycle_root(source)
        if root is None:raise ConfigurationError(OcrRecycleTexts.tr("The recycle bin of the share is missing. The original stays temporarily backed up."))
        destination=root/('SDS-'+uuid.uuid4().hex)/source.name
        from .replacement import digest
        expected=digest(temporary)
        destination.parent.mkdir();os.replace(temporary,destination)
        if not destination.is_file() or digest(destination)!=expected:
            raise ConfigurationError(OcrRecycleTexts.tr("Entry in the recycle bin of the share not confirmed."))
        return str(destination)
    if os.name!='nt':raise ConfigurationError(OcrRecycleTexts.tr("Windows recycle bin not available. The original stays temporarily backed up."))
    import ctypes
    from ctypes import wintypes
    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_=[('hwnd',wintypes.HWND),('wFunc',wintypes.UINT),('pFrom',wintypes.LPCWSTR),('pTo',wintypes.LPCWSTR),('fFlags',wintypes.WORD),('fAnyOperationsAborted',wintypes.BOOL),('hNameMappings',ctypes.c_void_p),('lpszProgressTitle',wintypes.LPCWSTR)]
    from .replacement import digest
    before=windows_bin_state(source);size=temporary.stat().st_size;expected=digest(temporary)
    operation=SHFILEOPSTRUCTW();operation.wFunc=3
    paths=ctypes.create_unicode_buffer(str(temporary.resolve())+'\0\0');operation.pFrom=ctypes.cast(paths,wintypes.LPCWSTR)
    operation.fFlags=0x40|0x10|0x4|0x400
    shell=ctypes.WinDLL('shell32',use_last_error=True);shell.SHFileOperationW.argtypes=[ctypes.POINTER(SHFILEOPSTRUCTW)]
    if shell.SHFileOperationW(ctypes.byref(operation)) or operation.fAnyOperationsAborted or temporary.exists():
        raise ConfigurationError(OcrRecycleTexts.tr("The original could not be moved to the recycle bin. The temporary backup is kept."))
    after=windows_bin_state(source)
    if after[0]<=before[0] or after[1]<before[1]+size:
        raise ConfigurationError(OcrRecycleTexts.tr("No new entry in the Windows recycle bin verified; the backup file is kept."))
    payload=windows_recycled_copy(temporary,size,expected)
    if payload is None:raise ConfigurationError(OcrRecycleTexts.tr("The original bytes in the Windows recycle bin are not verified; the backup file is kept."))
    return str(payload)
