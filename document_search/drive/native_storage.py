"""Bounded metadata-only Windows Cloud Files inspection, never content access."""
from collections import OrderedDict
from concurrent.futures import Future,TimeoutError
from dataclasses import dataclass,replace
from functools import lru_cache
import ctypes
import ntpath
import os
import queue
import threading
import time

from .metadata import ONLINE_ATTRIBUTES,FILE_ATTRIBUTE_PINNED,FILE_ATTRIBUTE_UNPINNED,CLOUD_TAG,LINK_TAGS


@dataclass(frozen=True)
class NativeStorage:
    attributes: int | None = None
    path_attributes: int | None = None
    reparse_tag: int | None = None
    logical_size: int | None = None
    cloud_state: int | None = None
    syncroot_ok: bool | None = None
    syncroot_hresult: int | None = None
    standard_hresult: int | None = None
    on_disk_bytes: int | None = None
    pin_state: int | None = None
    error: str = ''
    placeholder_mode: int | None = None
    placeholder_mode_previous: int | None = None
    placeholder_mode_restored: bool | None = None

    def classification(self):
        """Return semantic state and a technical reason, without any I/O."""
        flags=self.attributes;tag=self.reparse_tag
        if self.error:return 'unknown',self.error
        if type(flags) is not int or type(tag) is not int or not 0<=flags<=0xffffffff or not 0<=tag<=0xffffffff:return 'unknown','native_metadata_missing'
        if self.path_attributes is not None and flags!=self.path_attributes:return 'unknown','attributes_changed'
        if flags & FILE_ATTRIBUTE_PINNED and flags & FILE_ATTRIBUTE_UNPINNED:return 'unknown','pin_flags_conflict'
        if tag in LINK_TAGS or tag and tag & 0xFFFF0FFF!=CLOUD_TAG:return 'unknown','unsupported_reparse_tag'
        cloud=bool(tag and tag & 0xFFFF0FFF==CLOUD_TAG)
        directory=bool(flags & 0x10)
        if type(self.cloud_state) is not int or not 0<=self.cloud_state<0xffffffff:return 'unknown','cloud_state_unavailable'
        if not cloud:
            # A syncroot registers the containing directory, not every file
            # as a placeholder. Ordinary local files can live inside it.
            if flags & (0x400 | ONLINE_ATTRIBUTES) or self.cloud_state!=0:
                return 'unknown','cloud_context_inconsistent'
            if not directory and (type(self.logical_size) is not int or self.logical_size<0):return 'unknown','file_size_unavailable'
            return 'local','native_regular_directory' if directory else 'native_regular_local'
        if not self.cloud_state & 1 or self.syncroot_ok is not True:return 'unknown','syncroot_unverified'
        if not directory and (type(self.logical_size) is not int or self.logical_size<0):return 'unknown','file_size_unavailable'
        if self.standard_hresult!=0 or type(self.on_disk_bytes) is not int or self.on_disk_bytes<0:
            return 'unknown','cloud_data_unavailable'
        if flags & ONLINE_ATTRIBUTES or self.cloud_state & 0x30:
            return 'online','native_cloud_partial'
        if not directory and self.on_disk_bytes<self.logical_size:return 'unknown','local_data_incomplete'
        if type(self.pin_state) is not int or self.pin_state not in (0,1,2):return 'unknown','pin_state_unresolved'
        pinned=bool(flags & FILE_ATTRIBUTE_PINNED)
        if pinned!=(self.pin_state==1) or self.pin_state==1 and flags & FILE_ATTRIBUTE_UNPINNED:
            return 'unknown','pin_state_inconsistent'
        return ('pinned','native_cloud_pinned') if pinned else ('cloud_local','native_cloud_local')


class WindowsStorageApi:
    """Same read-attributes/open-reparse-point method as the native field probe."""
    def __init__(self):
        from ctypes import wintypes as w
        self.kernel=ctypes.WinDLL('kernel32',use_last_error=True)
        self.kernel.GetFileAttributesW.argtypes=(w.LPCWSTR,)
        self.kernel.GetFileAttributesW.restype=ctypes.c_uint32
        self.kernel.CreateFileW.argtypes=(w.LPCWSTR,ctypes.c_uint32,ctypes.c_uint32,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_uint32,w.HANDLE)
        self.kernel.CreateFileW.restype=w.HANDLE
        self.kernel.GetFileInformationByHandleEx.argtypes=(w.HANDLE,ctypes.c_int,ctypes.c_void_p,ctypes.c_uint32)
        self.kernel.GetFileSizeEx.argtypes=(w.HANDLE,ctypes.POINTER(ctypes.c_int64))
        self.kernel.CloseHandle.argtypes=(w.HANDLE,)
        try:
            self.cloud=ctypes.WinDLL('cldapi',use_last_error=True)
            self.cloud.CfGetPlaceholderStateFromAttributeTag.argtypes=(ctypes.c_uint32,ctypes.c_uint32)
            self.cloud.CfGetPlaceholderStateFromAttributeTag.restype=ctypes.c_uint32
            self.cloud.CfGetSyncRootInfoByPath.argtypes=(w.LPCWSTR,ctypes.c_int,ctypes.c_void_p,ctypes.c_uint32,ctypes.POINTER(ctypes.c_uint32))
            self.cloud.CfGetSyncRootInfoByPath.restype=ctypes.c_int32
            self.cloud.CfGetPlaceholderInfo.argtypes=(w.HANDLE,ctypes.c_int,ctypes.c_void_p,ctypes.c_uint32,ctypes.POINTER(ctypes.c_uint32))
            self.cloud.CfGetPlaceholderInfo.restype=ctypes.c_int32
        except (OSError,AttributeError):self.cloud=None
        self.visibility_setter=None
        try:
            setter=ctypes.WinDLL('ntdll',use_last_error=True).RtlSetThreadPlaceholderCompatibilityMode
            # NTAPI CHAR, not BOOL/NTSTATUS: negative signed values are errors.
            setter.argtypes=(ctypes.c_byte,);setter.restype=ctypes.c_byte
            self.visibility_setter=setter
        except (OSError,AttributeError):pass

    def capture(self,path):
        if self.visibility_setter is None:return NativeStorage(error='placeholder_visibility_unavailable')
        try:previous=self.visibility_setter(2)  # PHCM_EXPOSE_PLACEHOLDERS
        except (OSError,ValueError,ctypes.ArgumentError):return NativeStorage(error='placeholder_visibility_failed')
        if previous not in (0,1,2,3):return NativeStorage(error='placeholder_visibility_failed')
        restored=False
        try:
            result=self._capture(path)
        finally:
            # Scope only this metadata operation on its existing worker. Never
            # change process-wide behavior or unrelated UI/content operations.
            try:restored=self.visibility_setter(previous) in (0,1,2,3)
            except (OSError,ValueError,ctypes.ArgumentError):pass
        return replace(result,placeholder_mode=2,placeholder_mode_previous=previous,
                       placeholder_mode_restored=restored,
                       error=result.error if restored else 'placeholder_visibility_restore_failed')

    def _capture(self,path):
        class AttributeTag(ctypes.Structure):
            _fields_=[('attributes',ctypes.c_uint32),('tag',ctypes.c_uint32)]
        path_flags=self.kernel.GetFileAttributesW(path)
        if path_flags==0xffffffff:return NativeStorage(error='path_unavailable')
        # READ_ATTRIBUTES only, share read/write/delete, OPEN_EXISTING,
        # OPEN_REPARSE_POINT; BACKUP_SEMANTICS only for parent-folder metadata.
        # Regular files use the exact flags of the existing native field probe.
        flags=0x00200000 | (0x02000000 if path_flags & 0x10 else 0)
        handle=self.kernel.CreateFileW(path,0x80,7,None,3,flags,None)
        if handle in (None,ctypes.c_void_p(-1).value):return NativeStorage(path_attributes=path_flags,error='handle_unavailable')
        try:
            tag=AttributeTag()
            if not self.kernel.GetFileInformationByHandleEx(handle,9,ctypes.byref(tag),ctypes.sizeof(tag)):
                return NativeStorage(path_attributes=path_flags,error='handle_metadata_unavailable')
            values=dict(attributes=tag.attributes,path_attributes=path_flags,reparse_tag=tag.tag)
            if tag.tag in LINK_TAGS or tag.tag and tag.tag & 0xFFFF0FFF!=CLOUD_TAG:
                return NativeStorage(**values,error='unsupported_reparse_tag')
            if not tag.attributes & 0x10:
                size=ctypes.c_int64()
                if self.kernel.GetFileSizeEx(handle,ctypes.byref(size)):
                    values['logical_size']=size.value
                else:
                    class StandardInfo(ctypes.Structure):
                        _fields_=[('allocation_size',ctypes.c_int64),('end_of_file',ctypes.c_int64),
                                  ('links',ctypes.c_uint32),('delete_pending',ctypes.c_ubyte),('directory',ctypes.c_ubyte)]
                    standard=StandardInfo()
                    if self.kernel.GetFileInformationByHandleEx(handle,1,ctypes.byref(standard),ctypes.sizeof(standard)):
                        if standard.directory:return NativeStorage(**values,error='attributes_changed')
                        values['logical_size']=standard.end_of_file
            if self.cloud is None:return NativeStorage(**values,error='cloud_api_unavailable')
            state=self.cloud.CfGetPlaceholderStateFromAttributeTag(tag.attributes,tag.tag)
            returned=ctypes.c_uint32();sync=ctypes.create_string_buffer(8)
            hr=self.cloud.CfGetSyncRootInfoByPath(path,0,sync,len(sync),ctypes.byref(returned))
            values.update(cloud_state=state,syncroot_ok=hr==0,syncroot_hresult=hr)
            if state!=0xffffffff and state & 1:
                standard=ctypes.create_string_buffer(65536);returned=ctypes.c_uint32()
                hr=self.cloud.CfGetPlaceholderInfo(handle,1,standard,len(standard),ctypes.byref(returned))
                values['standard_hresult']=hr
                if hr==0 and 40<=returned.value<=len(standard):
                    raw=standard.raw
                    values.update(on_disk_bytes=int.from_bytes(raw[0:8],'little',signed=True),
                                  pin_state=int.from_bytes(raw[32:36],'little',signed=True))
            return NativeStorage(**values)
        finally:self.kernel.CloseHandle(handle)


@lru_cache(maxsize=1)
def _windows_api():return WindowsStorageApi()


def capture_native(path):
    if os.name!='nt':return NativeStorage(error='native_platform_unavailable')
    try:return _windows_api().capture(path)
    except (OSError,AttributeError,ValueError):return NativeStorage(error='native_api_error')


class _MetadataWorkers:
    def __init__(self):
        self.lock=threading.Lock();self.slots=threading.BoundedSemaphore(4)
        self.queue=queue.Queue(maxsize=4);self.started=False

    def submit(self,owner,key,path,future,generation):
        if not self.slots.acquire(blocking=False):return False
        with self.lock:
            if not self.started:
                self.started=True
                for _ in range(2):threading.Thread(target=self.work,daemon=True,name='SDS-Metadaten').start()
        self.queue.put_nowait((owner,key,path,future,generation))
        return True

    def work(self):
        while True:
            owner,key,path,future,generation=self.queue.get()
            try:
                try:value=owner.capture(path)
                except Exception:value=NativeStorage(error='native_api_error')
                if not isinstance(value,NativeStorage):value=NativeStorage(error='native_response_invalid')
                with owner.lock:
                    owner.pending.pop((key,generation),None)
                    if generation==owner.generation:
                        owner.entries[key]=(time.monotonic(),value);owner.entries.move_to_end(key)
                        while len(owner.entries)>owner.limit:owner.entries.popitem(last=False)
                future.set_result(value)
            finally:
                self.slots.release();self.queue.task_done()


_WORKERS=_MetadataWorkers()


class NativeMetadataCache:
    """Two process-wide daemon workers, four pending jobs and 512 transient rows.

    A stalled provider cannot grow threads/queues, block process shutdown or
    keep a UI caller waiting. Paths stay private in memory, never in reports.
    """
    def __init__(self,capture=capture_native,*,ttl=1.0,timeout=.2,limit=512):
        self.capture=capture;self.ttl=ttl;self.timeout=timeout;self.limit=limit
        self.lock=threading.RLock();self.entries=OrderedDict();self.pending={}
        self.queue=_WORKERS.queue;self.generation=0

    def invalidate(self):
        with self.lock:self.generation+=1;self.entries.clear()

    def get(self,path,*,refresh=False):
        key=ntpath.normcase(ntpath.normpath(path))
        with self.lock:
            row=self.entries.get(key)
            if row and not refresh and time.monotonic()-row[0]<self.ttl:
                self.entries.move_to_end(key);return row[1]
            generation=self.generation
            future=self.pending.get((key,generation))
            if future is None:
                future=Future();self.pending[(key,generation)]=future
                if not _WORKERS.submit(self,key,path,future,generation):
                    del self.pending[(key,generation)]
                    return NativeStorage(error='native_workers_busy')
        try:return future.result(timeout=self.timeout)
        except TimeoutError:return NativeStorage(error='native_metadata_timeout')
