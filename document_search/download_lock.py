"""Bounded cross-process locks for private local copies, never for NAS writes."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import threading
import time
from .errors import ConfigurationError, UserCancelled
from PySide6.QtCore import QObject


class DownloadLockTexts(QObject):
    pass



def unsafe(path):
    path=Path(path)
    try:
        attrs=getattr(path.lstat(),'st_file_attributes',0)
        return path.is_symlink() or bool(attrs & 0x400)  # Windows reparse point/junction
    except FileNotFoundError:
        return False
    except OSError:
        return True  # An unreadable location is never evidence of safe ownership.


@contextmanager
def entry_lock(root,key,cancelled=None,*,timeout=30):
    if unsafe(root):
        raise ConfigurationError(lambda: DownloadLockTexts.tr("The cache must not be a link."))
    directory=Path(root)/'.locks'
    directory.mkdir(exist_ok=True)
    if unsafe(directory):
        raise ConfigurationError(lambda: DownloadLockTexts.tr("Invalid cache lock."))
    path=directory/(key+'.lock')
    if unsafe(path):
        raise ConfigurationError(lambda: DownloadLockTexts.tr("Invalid cache lock."))
    fd=os.open(path,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    locked=False
    started=time.monotonic()
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ConfigurationError(lambda: DownloadLockTexts.tr("Invalid cache lock."))
        if os.fstat(fd).st_size==0:
            os.write(fd,b'0')
        while True:
            if cancelled is not None and cancelled.is_set(): raise UserCancelled()
            try:
                if os.name=='nt':
                    import msvcrt
                    os.lseek(fd,0,os.SEEK_SET)
                    msvcrt.locking(fd,msvcrt.LK_NBLCK,1)
                else:
                    import fcntl
                    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
                locked=True
                break
            except OSError:
                if time.monotonic()-started>=timeout:
                    raise ConfigurationError(lambda: DownloadLockTexts.tr("The cache is in use by another instance.")) from None
                if cancelled is not None:
                    if cancelled.wait(.02): raise UserCancelled()
                else: time.sleep(.02)
        yield
    finally:
        if locked:
            if os.name=='nt':
                import msvcrt
                os.lseek(fd,0,os.SEEK_SET)
                msvcrt.locking(fd,msvcrt.LK_UNLCK,1)
            else:
                import fcntl
                fcntl.flock(fd,fcntl.LOCK_UN)
        os.close(fd)
