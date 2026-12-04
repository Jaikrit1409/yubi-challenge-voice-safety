"""Optional Windows process-tree CPU accounting and peak committed memory."""

import ctypes as c
from ctypes import wintypes as w

_Q = c.c_longlong
_U = c.c_ulonglong
_SIZE = c.c_size_t


class _Accounting(c.Structure):
    _fields_ = [(name, _Q) for name in ("user", "kernel", "period_user", "period_kernel")] + [
        (name, w.DWORD) for name in ("faults", "processes", "active", "terminated")
    ]


class _Limits(c.Structure):
    _fields_ = [
        ("process_time", _Q), ("job_time", _Q), ("flags", w.DWORD),
        ("min_working_set", _SIZE), ("max_working_set", _SIZE), ("active", w.DWORD),
        ("affinity", _SIZE), ("priority", w.DWORD), ("scheduling", w.DWORD),
    ]


class _IOCounters(c.Structure):
    _fields_ = [(name, _U) for name in ("reads", "writes", "other", "read_bytes", "write_bytes", "other_bytes")]


class _Extended(c.Structure):
    _fields_ = [
        ("limits", _Limits), ("io", _IOCounters), ("process_limit", _SIZE), ("job_limit", _SIZE),
        ("peak_process", _SIZE), ("peak_job", _SIZE),
    ]


class ProcessJob:
    """Track this isolated benchmark process and any children it spawns."""

    def __init__(self):
        self.api = c.WinDLL("kernel32", use_last_error=True)
        self.api.CreateJobObjectW.argtypes = (c.c_void_p, w.LPCWSTR)
        self.api.CreateJobObjectW.restype = w.HANDLE
        self.api.GetCurrentProcess.argtypes = ()
        self.api.GetCurrentProcess.restype = w.HANDLE
        self.api.AssignProcessToJobObject.argtypes = (w.HANDLE, w.HANDLE)
        self.api.AssignProcessToJobObject.restype = w.BOOL
        self.api.QueryInformationJobObject.argtypes = (
            w.HANDLE, c.c_int, c.c_void_p, w.DWORD, c.POINTER(w.DWORD),
        )
        self.api.QueryInformationJobObject.restype = w.BOOL
        self.api.CloseHandle.argtypes = (w.HANDLE,)
        self.api.CloseHandle.restype = w.BOOL
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise c.WinError(c.get_last_error())
        if not self.api.AssignProcessToJobObject(self.handle, self.api.GetCurrentProcess()):
            error = c.WinError(c.get_last_error())
            self.close()
            raise error

    def _read(self, information_class, record):
        if not self.api.QueryInformationJobObject(
            self.handle, information_class, c.byref(record), c.sizeof(record), None
        ):
            raise c.WinError(c.get_last_error())
        return record

    def cpu_seconds(self):
        accounting = self._read(1, _Accounting())
        return (accounting.user + accounting.kernel) / 10_000_000

    def peak_commit(self):
        return self._read(9, _Extended()).peak_job

    def close(self):
        self.api.CloseHandle(self.handle)
