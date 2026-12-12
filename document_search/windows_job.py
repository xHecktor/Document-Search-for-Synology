"""Windows Job Object ownership and limits."""
import ctypes
from ctypes import wintypes
from functools import lru_cache
from time import monotonic, sleep


class Basic(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong),
        ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]

class IO(ctypes.Structure):
    _fields_ = [
        (key, ctypes.c_ulonglong)
        for key in (
            "ReadOperationCount",
            "WriteOperationCount",
            "OtherOperationCount",
            "ReadTransferCount",
            "WriteTransferCount",
            "OtherTransferCount",
        )
    ]

class Extended(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", Basic),
        ("IoInfo", IO),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]



class Accounting(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_longlong),
        ("TotalKernelTime", ctypes.c_longlong),
        ("ThisPeriodTotalUserTime", ctypes.c_longlong),
        ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


@lru_cache(maxsize=1)
def kernel():
    api = ctypes.WinDLL("kernel32", use_last_error=True)
    for name, result, arguments in (
        ("CreateJobObjectW", wintypes.HANDLE, (ctypes.c_void_p, wintypes.LPCWSTR)),
        ("OpenJobObjectW", wintypes.HANDLE, (wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR)),
        ("SetInformationJobObject", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)),
        ("QueryInformationJobObject", wintypes.BOOL, (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                                     wintypes.DWORD, ctypes.POINTER(wintypes.DWORD))),
        ("AssignProcessToJobObject", wintypes.BOOL, (wintypes.HANDLE, wintypes.HANDLE)),
        ("TerminateJobObject", wintypes.BOOL, (wintypes.HANDLE, wintypes.UINT)),
        ("GetCurrentProcess", wintypes.HANDLE, ()),
        ("CloseHandle", wintypes.BOOL, (wintypes.HANDLE,)),
    ):
        function = getattr(api, name)
        function.restype, function.argtypes = result, arguments
    return api


def checked(result):
    if not result:
        raise ctypes.WinError(ctypes.get_last_error())
    return result


class WindowsJob:
    def __init__(self, handle):
        self.handle = handle

    @classmethod
    def create(cls, name=None, *, memory_bytes=None, kill_on_close=False):
        api = kernel()
        job = cls(checked(api.CreateJobObjectW(None, name)))
        limits = Extended()
        if memory_bytes is not None:
            limits.BasicLimitInformation.LimitFlags |= 0x100  # JOB_OBJECT_LIMIT_PROCESS_MEMORY
            limits.ProcessMemoryLimit = memory_bytes
        if kill_on_close:
            limits.BasicLimitInformation.LimitFlags |= 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        try:
            checked(api.SetInformationJobObject(job.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
        except OSError:
            job.close()
            raise
        return job

    @classmethod
    def join_current_process(cls, name):
        api = kernel()
        handle = checked(api.OpenJobObjectW(0x0001, False, name))  # JOB_OBJECT_ASSIGN_PROCESS
        try:
            checked(api.AssignProcessToJobObject(handle, api.GetCurrentProcess()))
        finally:
            api.CloseHandle(handle)

    def assign_current_process(self):
        api = kernel()
        checked(api.AssignProcessToJobObject(self.handle, api.GetCurrentProcess()))

    def accounting(self):
        counts = Accounting()
        checked(kernel().QueryInformationJobObject(
            self.handle, 1, ctypes.byref(counts), ctypes.sizeof(counts), None))
        return counts

    def terminate_and_wait(self, timeout):
        api = kernel()
        checked(api.TerminateJobObject(self.handle, 1))
        deadline = monotonic() + timeout
        while True:
            if not self.accounting().ActiveProcesses:
                return
            if monotonic() >= deadline:
                raise TimeoutError("Der Windows-Prozessbaum ist noch aktiv.")
            sleep(.02)

    def close(self):
        kernel().CloseHandle(self.handle)
