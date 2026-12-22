"""Native Windows trust and the certificate of the actual Authenticode signer."""
import ctypes
import json
from ctypes import wintypes as w
import os
from .errors import ConfigurationError
from PySide6.QtCore import QObject


class AuthenticodeTexts(QObject):
    pass



def verify(path):
    if os.name != 'nt':
        raise ConfigurationError(lambda: AuthenticodeTexts.tr("Signature check not available (Windows trust check required)."))
    class GUID(ctypes.Structure):
        _fields_ = [('a', w.DWORD), ('b', w.WORD), ('c', w.WORD), ('d', ctypes.c_ubyte * 8)]
    class FileInfo(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('path', w.LPCWSTR), ('file', w.HANDLE), ('subject', ctypes.c_void_p)]
    class TrustData(ctypes.Structure):
        _fields_ = [('size', w.DWORD), ('policy', ctypes.c_void_p), ('sip', ctypes.c_void_p),
                    ('ui', w.DWORD), ('revocation', w.DWORD), ('choice', w.DWORD),
                    ('file', ctypes.POINTER(FileInfo)), ('action', w.DWORD), ('state', w.HANDLE),
                    ('url', w.LPCWSTR), ('flags', w.DWORD), ('context', w.DWORD)]
    trust = ctypes.WinDLL('wintrust', use_last_error=True)
    crypto = ctypes.WinDLL('crypt32', use_last_error=True)
    trust.WinVerifyTrust.argtypes = [w.HWND, ctypes.POINTER(GUID), ctypes.POINTER(TrustData)]
    trust.WinVerifyTrust.restype = w.LONG
    action = GUID(0x00aac56b, 0xcd44, 0x11d0, (ctypes.c_ubyte * 8)(0x8c, 0xc2, 0x00, 0xc0, 0x4f, 0xc2, 0x95, 0xee))
    file = FileInfo(ctypes.sizeof(FileInfo), str(path), None, None)
    data = TrustData();data.size = ctypes.sizeof(data);data.ui = 2;data.choice = 1;data.file = ctypes.pointer(file);data.action = 1
    try:
        code = trust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(data))
        if code != 0:
            raise ConfigurationError(lambda: AuthenticodeTexts.tr("Ghostscript signature invalid (Windows trust check). Installation blocked."))
        store = w.HANDLE();message = w.HANDLE();encoding = w.DWORD();content = w.DWORD();format = w.DWORD()
        crypto.CryptQueryObject.argtypes = [w.DWORD, ctypes.c_void_p, w.DWORD, w.DWORD, w.DWORD,
                                           ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD), ctypes.POINTER(w.DWORD),
                                           ctypes.POINTER(w.HANDLE), ctypes.POINTER(w.HANDLE), ctypes.c_void_p]
        crypto.CryptQueryObject.restype = w.BOOL
        crypto.CryptMsgGetParam.argtypes = [w.HANDLE, w.DWORD, w.DWORD, ctypes.c_void_p, ctypes.POINTER(w.DWORD)]
        crypto.CryptMsgGetParam.restype = w.BOOL
        crypto.CertFindCertificateInStore.argtypes = [w.HANDLE, w.DWORD, w.DWORD, w.DWORD, ctypes.c_void_p, ctypes.c_void_p]
        crypto.CertFindCertificateInStore.restype = ctypes.c_void_p
        crypto.CertGetNameStringW.argtypes = [ctypes.c_void_p, w.DWORD, w.DWORD, ctypes.c_void_p, w.LPWSTR, w.DWORD]
        crypto.CertGetNameStringW.restype = w.DWORD
        crypto.CertFreeCertificateContext.argtypes = [ctypes.c_void_p]
        crypto.CertCloseStore.argtypes = [w.HANDLE, w.DWORD]
        crypto.CryptMsgClose.argtypes = [w.HANDLE]
        cert = None
        try:
            filename = ctypes.create_unicode_buffer(str(path))
            if not crypto.CryptQueryObject(1, ctypes.cast(filename, ctypes.c_void_p), 1 << 10, 1 << 1, 0,
                                          ctypes.byref(encoding), ctypes.byref(content), ctypes.byref(format),
                                          ctypes.byref(store), ctypes.byref(message), None):
                raise ValueError()
            size = w.DWORD()
            if not crypto.CryptMsgGetParam(message, 7, 0, None, ctypes.byref(size)) or not 0 < size.value < 1024 * 1024:
                raise ValueError()
            info = ctypes.create_string_buffer(size.value)
            if not crypto.CryptMsgGetParam(message, 7, 0, info, ctypes.byref(size)):
                raise ValueError()
            cert = crypto.CertFindCertificateInStore(store, 0x10001, 0, 0x000b0000, info, None)
            if not cert:
                raise ValueError()
            names = []
            for label, oid in (('CN', b'2.5.4.3'), ('O', b'2.5.4.10')):
                attribute = ctypes.c_char_p(oid)
                count = crypto.CertGetNameStringW(cert, 3, 0, attribute, None, 0)
                if not 1 < count < 4096:
                    raise ValueError()
                buffer = ctypes.create_unicode_buffer(count)
                if crypto.CertGetNameStringW(cert, 3, 0, attribute, buffer, count) != count:
                    raise ValueError()
                names.append(label + '=' + json.dumps(buffer.value,ensure_ascii=False))
            return {'Status': 'Valid', 'Subject': ', '.join(names)}
        except (OSError, ValueError, ctypes.ArgumentError):
            raise ConfigurationError(lambda: AuthenticodeTexts.tr("The signature publisher could not be read (Windows certificate). Installation blocked.")) from None
        finally:
            if cert:crypto.CertFreeCertificateContext(cert)
            if message:crypto.CryptMsgClose(message)
            if store:crypto.CertCloseStore(store, 0)
    finally:
        data.action = 2
        trust.WinVerifyTrust(None, ctypes.byref(action), ctypes.byref(data))
