"""Windows job lifetime management without PID-based descendant discovery."""

from __future__ import annotations

import ctypes
import time
from ctypes import wintypes as w
from typing import Any


class _BasicLimits(ctypes.Structure):
    _fields_ = [
        ("process_time", ctypes.c_int64),
        ("job_time", ctypes.c_int64),
        ("flags", w.DWORD),
        ("min_ws", ctypes.c_size_t),
        ("max_ws", ctypes.c_size_t),
        ("active_limit", w.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority", w.DWORD),
        ("scheduling", w.DWORD),
    ]


class _Io(ctypes.Structure):
    _fields_ = [
        (name, ctypes.c_uint64)
        for name in (
            "read_ops",
            "write_ops",
            "other_ops",
            "read_bytes",
            "write_bytes",
            "other_bytes",
        )
    ]


class _ExtendedLimits(ctypes.Structure):
    _fields_ = [
        ("basic", _BasicLimits),
        ("io", _Io),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process", ctypes.c_size_t),
        ("peak_job", ctypes.c_size_t),
    ]


class _Accounting(ctypes.Structure):
    _fields_ = [
        ("user", ctypes.c_int64),
        ("kernel", ctypes.c_int64),
        ("period_user", ctypes.c_int64),
        ("period_kernel", ctypes.c_int64),
        ("faults", w.DWORD),
        ("total", w.DWORD),
        ("active", w.DWORD),
        ("terminated", w.DWORD),
    ]


class _Thread(ctypes.Structure):
    _fields_ = [
        ("size", w.DWORD),
        ("usage", w.DWORD),
        ("tid", w.DWORD),
        ("pid", w.DWORD),
        ("priority", w.LONG),
        ("delta", w.LONG),
        ("flags", w.DWORD),
    ]


class WindowsJob:
    """Own all descendants of a child assigned before its first instruction."""

    def __init__(self) -> None:
        native_ctypes: Any = ctypes
        self.api: Any = native_ctypes.WinDLL("kernel32", use_last_error=True)
        declarations = {
            "CreateJobObjectW": ([ctypes.c_void_p, w.LPCWSTR], w.HANDLE),
            "SetInformationJobObject": (
                [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD],
                w.BOOL,
            ),
            "QueryInformationJobObject": (
                [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD, ctypes.c_void_p],
                w.BOOL,
            ),
            "AssignProcessToJobObject": ([w.HANDLE, w.HANDLE], w.BOOL),
            "TerminateJobObject": ([w.HANDLE, w.UINT], w.BOOL),
            "CloseHandle": ([w.HANDLE], w.BOOL),
            "CreateToolhelp32Snapshot": ([w.DWORD, w.DWORD], w.HANDLE),
            "Thread32First": ([w.HANDLE, ctypes.POINTER(_Thread)], w.BOOL),
            "Thread32Next": ([w.HANDLE, ctypes.POINTER(_Thread)], w.BOOL),
            "OpenThread": ([w.DWORD, w.BOOL, w.DWORD], w.HANDLE),
            "ResumeThread": ([w.HANDLE], w.DWORD),
        }
        for name, (arguments, result) in declarations.items():
            function = getattr(self.api, name)
            function.argtypes, function.restype = arguments, result
        self.handle = self.api.CreateJobObjectW(None, None)
        if not self.handle:
            raise self.error("Could not create a process job")
        limits = _ExtendedLimits()
        limits.basic.flags = 0x2000  # KILL_ON_JOB_CLOSE, without breakaway permission.
        if not self.api.SetInformationJobObject(
            self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)
        ):
            self.close()
            raise self.error("Could not configure a process job")

    def error(self, message: str) -> OSError:
        native_ctypes: Any = ctypes
        return OSError(native_ctypes.get_last_error(), message)

    def attach_and_resume(self, process: Any) -> None:
        if not self.api.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise self.error("Could not assign the suspended child to its job")
        snapshot = self.api.CreateToolhelp32Snapshot(4, 0)
        if snapshot == ctypes.c_void_p(-1).value:
            raise self.error("Could not inspect the suspended child thread")
        try:
            entry = _Thread()
            entry.size = ctypes.sizeof(entry)
            available = self.api.Thread32First(snapshot, ctypes.byref(entry))
            while available:
                if entry.pid == process.pid:
                    thread = self.api.OpenThread(2, False, entry.tid)
                    if not thread:
                        raise self.error("Could not open the suspended child thread")
                    try:
                        if self.api.ResumeThread(thread) == 0xFFFFFFFF:
                            raise self.error("Could not resume the owned child")
                        return
                    finally:
                        self.api.CloseHandle(thread)
                available = self.api.Thread32Next(snapshot, ctypes.byref(entry))
            raise OSError("The suspended child has no primary thread")
        finally:
            self.api.CloseHandle(snapshot)

    def stop(self, process: Any, grace: float) -> bool:
        if not self.handle:
            return process.poll() is not None
        if not self.api.TerminateJobObject(self.handle, 1):
            return False
        deadline = time.monotonic() + max(grace, 0.1)
        while True:
            account = _Accounting()
            if not self.api.QueryInformationJobObject(
                self.handle, 1, ctypes.byref(account), ctypes.sizeof(account), None
            ):
                return False
            if not account.active:
                process.wait(timeout=max(grace, 0.1))
                return True
            if time.monotonic() >= deadline:
                return False
            time.sleep(0.01)

    def close(self) -> None:
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None
