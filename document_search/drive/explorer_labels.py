"""Refresh the Explorer name after reusing a Windows network-drive letter."""
import ctypes
import ntpath
import os
import time
from .. import diagnostics

SHCNE_RENAMEFOLDER=0x20000
SHCNE_UPDATEDIR=0x1000
SHCNF_PATHW=0x0005
SHCNE_DRIVEREMOVED=0x0080
SHCNE_DRIVEADD=0x0100
SHCNF_IDLIST=0x0000
CSIDL_DRIVES=0x0011


def notify_drive(local, *, added):
    """Invalidate Explorer's drive and This PC caches after a successful change."""
    if os.name!='nt' or not local:return
    started=time.perf_counter()
    try:
        shell=ctypes.WinDLL('shell32',use_last_error=True)
        shell.SHChangeNotify.argtypes=[ctypes.c_long,ctypes.c_uint,ctypes.c_void_p,ctypes.c_void_p]
        shell.SHChangeNotify.restype=None
        path=ctypes.c_wchar_p(local.rstrip('\\')+'\\')
        shell.SHChangeNotify(SHCNE_DRIVEADD if added else SHCNE_DRIVEREMOVED,SHCNF_PATHW,ctypes.cast(path,ctypes.c_void_p),None)
        shell.SHGetSpecialFolderLocation.argtypes=[ctypes.c_void_p,ctypes.c_int,ctypes.POINTER(ctypes.c_void_p)]
        shell.SHGetSpecialFolderLocation.restype=ctypes.c_long
        pidl=ctypes.c_void_p()
        if shell.SHGetSpecialFolderLocation(None,CSIDL_DRIVES,ctypes.byref(pidl))<0 or not pidl.value:
            raise OSError('This PC PIDL unavailable')
        ole=ctypes.WinDLL('ole32',use_last_error=True)
        ole.CoTaskMemFree.argtypes=[ctypes.c_void_p];ole.CoTaskMemFree.restype=None
        try:shell.SHChangeNotify(SHCNE_UPDATEDIR,SHCNF_IDLIST,pidl,None)
        finally:ole.CoTaskMemFree(pidl)
    except OSError as error:
        diagnostics.event('share_drive_refresh',code=getattr(error,'winerror',None) or error.errno or 'failed',
            outcome='failed',elapsed_ms=round((time.perf_counter()-started)*1000,2))
        return
    diagnostics.event('share_drive_refresh',code=0,outcome='ready',elapsed_ms=round((time.perf_counter()-started)*1000,2))


def update_explorer_label(remote, local):
    if os.name!='nt' or not local:return
    started=time.perf_counter()
    try:
        import winreg
        root=ntpath.splitdrive(remote)[0]
        key_name=r'Software\Microsoft\Windows\CurrentVersion\Explorer\MountPoints2'+'\\'+root.replace('\\','#')
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER,key_name,0,winreg.KEY_SET_VALUE) as key:
            winreg.SetValueEx(key,'_LabelFromReg',0,winreg.REG_SZ,root.rstrip('\\').rsplit('\\',1)[-1])
    except OSError as error:
        # The network connection already succeeded; this is an Explorer refresh.
        diagnostics.event('share_label_refresh',code=getattr(error,'winerror',None) or error.errno or 'failed',
            outcome='failed',elapsed_ms=round((time.perf_counter()-started)*1000,2))
        return
    diagnostics.event('share_label_refresh',code=0,outcome='ready',elapsed_ms=round((time.perf_counter()-started)*1000,2))
