"""Windows Shell thumbnails; placeholders are strictly cache-only."""
import ctypes
import os
from ..drive.metadata import ONLINE_ATTRIBUTES

THUMBNAIL_ONLY = 0x8
IN_CACHE_ONLY = 0x10


def thumbnail_flags(attributes):
    return THUMBNAIL_ONLY | (IN_CACHE_ONLY if attributes & ONLINE_ATTRIBUTES else 0)


def shell_thumbnail(path,pixels=384,*,lstat=None,factory=None,cache_only=False):
    # lstat never reads the original, unlike opening a placeholder for its image.
    try:
        info = (lstat or os.lstat)(path)
        if os.name == 'nt' and not hasattr(info,'st_file_attributes'):
            return None  # Unknown state must never authorize hydration.
        flags = thumbnail_flags(getattr(info,'st_file_attributes',0)) | (IN_CACHE_ONLY if cache_only else 0)
        if factory is None and os.name != 'nt':
            return None
        return (factory or _get_image)(str(path),pixels,flags)
    except (OSError,ValueError):
        return None


def _get_image(path,pixels,flags):
    from ctypes import wintypes as w
    import uuid
    from PySide6.QtGui import QImage
    class Size(ctypes.Structure):
        _fields_ = [('cx',w.LONG),('cy',w.LONG)]
    class Bitmap(ctypes.Structure):
        _fields_ = [('type',w.LONG),('width',w.LONG),('height',w.LONG),('stride',w.LONG),('planes',w.WORD),('bits',w.WORD),('data',ctypes.c_void_p)]
    class Header(ctypes.Structure):
        _fields_ = [('size',w.DWORD),('width',w.LONG),('height',w.LONG),('planes',w.WORD),('bits',w.WORD),('compression',w.DWORD),('image_size',w.DWORD),('x',w.LONG),('y',w.LONG),('used',w.DWORD),('important',w.DWORD)]
    class Info(ctypes.Structure):
        _fields_ = [('header',Header),('colors',w.DWORD*3)]
    ole = ctypes.WinDLL('ole32')
    shell = ctypes.WinDLL('shell32')
    gdi = ctypes.WinDLL('gdi32')
    ole.CoInitializeEx.argtypes = (ctypes.c_void_p,w.DWORD)
    ole.CoInitializeEx.restype = ctypes.c_long
    if ole.CoInitializeEx(None,2) < 0:
        return None
    pointer = ctypes.c_void_p()
    bitmap = w.HBITMAP()
    dc = None
    try:
        guid = (ctypes.c_ubyte*16).from_buffer_copy(uuid.UUID('bcc18b79-ba16-442f-80c4-8a59c30c463b').bytes_le)
        shell.SHCreateItemFromParsingName.argtypes = (w.LPCWSTR,ctypes.c_void_p,ctypes.c_void_p,ctypes.POINTER(ctypes.c_void_p))
        shell.SHCreateItemFromParsingName.restype = ctypes.c_long
        if shell.SHCreateItemFromParsingName(path,None,ctypes.byref(guid),ctypes.byref(pointer)) < 0:
            return None
        vtable = ctypes.cast(pointer,ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        get = ctypes.WINFUNCTYPE(ctypes.c_long,ctypes.c_void_p,Size,w.DWORD,ctypes.POINTER(w.HBITMAP))(vtable[3])
        if get(pointer,Size(pixels,pixels),flags,ctypes.byref(bitmap)) < 0 or not bitmap:
            return None
        gdi.GetObjectW.argtypes = (w.HANDLE,ctypes.c_int,ctypes.c_void_p)
        description = Bitmap()
        if not gdi.GetObjectW(bitmap,ctypes.sizeof(description),ctypes.byref(description)):
            return None
        width,height = description.width,abs(description.height)
        if not 0 < width <= 2048 or not 0 < height <= 2048:
            return None
        info = Info()
        info.header = Header(ctypes.sizeof(Header),width,-height,1,32,0,0,0,0,0,0)
        gdi.CreateCompatibleDC.argtypes = (w.HDC,)
        gdi.CreateCompatibleDC.restype = w.HDC
        gdi.GetDIBits.argtypes = (w.HDC,w.HBITMAP,w.UINT,w.UINT,ctypes.c_void_p,ctypes.c_void_p,w.UINT)
        dc = gdi.CreateCompatibleDC(None)
        data = ctypes.create_string_buffer(width*height*4)
        if gdi.GetDIBits(dc,bitmap,0,height,data,ctypes.byref(info),0) != height:
            return None
        return QImage(bytes(data),width,height,width*4,QImage.Format.Format_RGB32).copy()
    finally:
        if dc:
            gdi.DeleteDC.argtypes = (w.HDC,)
            gdi.DeleteDC(dc)
        if bitmap:
            gdi.DeleteObject.argtypes = (w.HANDLE,)
            gdi.DeleteObject(bitmap)
        if pointer:
            vtable = ctypes.cast(pointer,ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
            ctypes.WINFUNCTYPE(w.ULONG,ctypes.c_void_p)(vtable[2])(pointer)
        ole.CoUninitialize()
