"""Atomic Windows Job Object process launcher (Python 3.12 stdlib ctypes only).

Uses STARTUPINFOEXW + PROC_THREAD_ATTRIBUTE_JOB_LIST (Windows 10+) so the workload
is assigned to a non-inheritable Job Object with JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
atomically at CreateProcessW time — zero window between spawn and Job assignment.
Only explicit pipe handles are inherited via PROC_THREAD_ATTRIBUTE_HANDLE_LIST.
"""
from __future__ import annotations

import ctypes
from ctypes import wintypes
import msvcrt
import os
import subprocess
import time
from typing import Mapping, Sequence

# Win32 constants
_HANDLE_FLAG_INHERIT = 0x00000001
_JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_JOB_OBJECT_EXTENDED_LIMIT_INFO_CLASS = 9
_JOB_OBJECT_BASIC_ACCOUNTING_INFO_CLASS = 1

_EXTENDED_STARTUPINFO_PRESENT = 0x00080000
_CREATE_NO_WINDOW = 0x08000000
_CREATE_UNICODE_ENVIRONMENT = 0x00000400
_CREATE_NEW_PROCESS_GROUP = 0x00000200
_STARTF_USESHOWWINDOW = 0x00000001
_STARTF_USESTDHANDLES = 0x00000100

_PROC_THREAD_ATTRIBUTE_HANDLE_LIST = 0x00020002
_PROC_THREAD_ATTRIBUTE_JOB_LIST = 0x0002000D

_STILL_ACTIVE = 259
_WAIT_OBJECT_0 = 0
_WAIT_TIMEOUT = 258
_GENERIC_READ = 0x80000000
_OPEN_EXISTING = 3
_FILE_SHARE_READ = 1
_FILE_SHARE_WRITE = 2


class _SECURITY_ATTRIBUTES(ctypes.Structure):
    _fields_ = [
        ("nLength", wintypes.DWORD),
        ("lpSecurityDescriptor", ctypes.c_void_p),
        ("bInheritHandle", wintypes.BOOL),
    ]


class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", wintypes.DWORD),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", wintypes.DWORD),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", wintypes.DWORD),
        ("SchedulingClass", wintypes.DWORD),
    ]


class _IO_COUNTERS(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_uint64),
        ("WriteOperationCount", ctypes.c_uint64),
        ("OtherOperationCount", ctypes.c_uint64),
        ("ReadTransferCount", ctypes.c_uint64),
        ("WriteTransferCount", ctypes.c_uint64),
        ("OtherTransferCount", ctypes.c_uint64),
    ]


class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
        ("IoInfo", _IO_COUNTERS),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("TotalUserTime", ctypes.c_int64),
        ("TotalKernelTime", ctypes.c_int64),
        ("ThisPeriodTotalUserTime", ctypes.c_int64),
        ("ThisPeriodTotalKernelTime", ctypes.c_int64),
        ("TotalPageFaultCount", wintypes.DWORD),
        ("TotalProcesses", wintypes.DWORD),
        ("ActiveProcesses", wintypes.DWORD),
        ("TotalTerminatedProcesses", wintypes.DWORD),
    ]


class _STARTUPINFOW(ctypes.Structure):
    _fields_ = [
        ("cb", wintypes.DWORD),
        ("lpReserved", wintypes.LPWSTR),
        ("lpDesktop", wintypes.LPWSTR),
        ("lpTitle", wintypes.LPWSTR),
        ("dwX", wintypes.DWORD),
        ("dwY", wintypes.DWORD),
        ("dwXSize", wintypes.DWORD),
        ("dwYSize", wintypes.DWORD),
        ("dwXCountChars", wintypes.DWORD),
        ("dwYCountChars", wintypes.DWORD),
        ("dwFillAttribute", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("wShowWindow", wintypes.WORD),
        ("cbReserved2", wintypes.WORD),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", wintypes.HANDLE),
        ("hStdOutput", wintypes.HANDLE),
        ("hStdError", wintypes.HANDLE),
    ]


class _STARTUPINFOEXW(ctypes.Structure):
    _fields_ = [
        ("StartupInfo", _STARTUPINFOW),
        ("lpAttributeList", ctypes.c_void_p),
    ]


class _PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("hProcess", wintypes.HANDLE),
        ("hThread", wintypes.HANDLE),
        ("dwProcessId", wintypes.DWORD),
        ("dwThreadId", wintypes.DWORD),
    ]


def _load_kernel32():
    if os.name != "nt":
        raise OSError("Windows Job Objects require Windows NT")
    k = ctypes.WinDLL("kernel32", use_last_error=True)

    k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    k.CreateJobObjectW.restype = wintypes.HANDLE

    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.SetInformationJobObject.restype = wintypes.BOOL

    k.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    k.QueryInformationJobObject.restype = wintypes.BOOL

    k.TerminateJobObject.argtypes = [wintypes.HANDLE, wintypes.UINT]
    k.TerminateJobObject.restype = wintypes.BOOL

    k.CreatePipe.argtypes = [
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.POINTER(wintypes.HANDLE),
        ctypes.POINTER(_SECURITY_ATTRIBUTES),
        wintypes.DWORD,
    ]
    k.CreatePipe.restype = wintypes.BOOL

    k.SetHandleInformation.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD]
    k.SetHandleInformation.restype = wintypes.BOOL

    k.InitializeProcThreadAttributeList.argtypes = [
        ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.c_size_t),
    ]
    k.InitializeProcThreadAttributeList.restype = wintypes.BOOL

    k.UpdateProcThreadAttribute.argtypes = [
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.c_size_t,
        ctypes.c_void_p,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    k.UpdateProcThreadAttribute.restype = wintypes.BOOL

    k.DeleteProcThreadAttributeList.argtypes = [ctypes.c_void_p]
    k.DeleteProcThreadAttributeList.restype = None

    k.CreateProcessW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.LPWSTR,
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.BOOL,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.LPCWSTR,
        ctypes.c_void_p,
        ctypes.POINTER(_PROCESS_INFORMATION),
    ]
    k.CreateProcessW.restype = wintypes.BOOL

    k.CreateFileW.argtypes = [
        wintypes.LPCWSTR,
        wintypes.DWORD,
        wintypes.DWORD,
        ctypes.POINTER(_SECURITY_ATTRIBUTES),
        wintypes.DWORD,
        wintypes.DWORD,
        wintypes.HANDLE,
    ]
    k.CreateFileW.restype = wintypes.HANDLE

    k.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    k.GetExitCodeProcess.restype = wintypes.BOOL

    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD

    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL

    k.ReadFile.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    k.ReadFile.restype = wintypes.BOOL

    k.WriteFile.argtypes = [
        wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
    ]
    k.WriteFile.restype = wintypes.BOOL

    return k


def _build_env_block(env: Mapping[str, str]) -> ctypes.Array:
    """Build a sorted double-NUL-terminated UTF-16 environment block."""
    items = sorted(((str(k), str(v)) for k, v in env.items()), key=lambda kv: kv[0].casefold())
    raw = "".join(f"{k}={v}\x00" for k, v in items) + "\x00"
    return ctypes.create_unicode_buffer(raw)


def _invalid_handle(h: int | None) -> bool:
    return h is None or int(h) in (0, -1, 0xFFFFFFFF, 0xFFFFFFFFFFFFFFFF)


class WinJobProcess:
    """Handle to a Windows process atomically contained in a kill-on-close Job Object."""

    def __init__(
        self,
        *,
        kernel32,
        job_handle: int,
        process_handle: int,
        pid: int,
        output_read_handle: int,
        stdin_write_handle: int | None,
        create_time: float,
    ) -> None:
        self._k = kernel32
        self._job_handle: int | None = int(job_handle)
        self._process_handle: int | None = int(process_handle)
        self.pid = int(pid)
        self.create_time = float(create_time)
        self._output_read_handle: int | None = int(output_read_handle)
        self._stdin_write_handle: int | None = int(stdin_write_handle) if stdin_write_handle is not None else None
        self._exit_code: int | None = None
        self._closed = False

    def read_output_chunk(self, max_bytes: int = 8192) -> bytes:
        """Blocking read of one raw byte chunk from the combined stdout/stderr pipe. Returns b'' on EOF."""
        h = self._output_read_handle
        if h is None:
            return b""
        buf = ctypes.create_string_buffer(max_bytes)
        read_n = wintypes.DWORD(0)
        ok = self._k.ReadFile(wintypes.HANDLE(h), buf, wintypes.DWORD(max_bytes), ctypes.byref(read_n), None)
        if not ok:
            return b""
        return buf.raw[: read_n.value]

    def write_stdin(self, data: bytes) -> int:
        """Write raw bytes to the child's stdin pipe. Raises OSError if closed or write fails."""
        h = self._stdin_write_handle
        if h is None:
            raise OSError("stdin pipe is closed")
        total = 0
        view = memoryview(data)
        while total < len(data):
            chunk = bytes(view[total : total + 8192])
            written = wintypes.DWORD(0)
            ok = self._k.WriteFile(
                wintypes.HANDLE(h),
                chunk,
                wintypes.DWORD(len(chunk)),
                ctypes.byref(written),
                None,
            )
            if not ok or written.value == 0:
                err = ctypes.get_last_error()
                raise OSError(f"WriteFile to stdin failed (winerror={err})")
            total += written.value
        return total

    def close_stdin(self) -> None:
        h = self._stdin_write_handle
        if h is not None:
            self._stdin_write_handle = None
            try:
                self._k.CloseHandle(wintypes.HANDLE(h))
            except Exception:
                pass

    def poll_exit_code(self) -> int | None:
        """Return child exit code if exited, else None."""
        if self._exit_code is not None:
            return self._exit_code
        hp = self._process_handle
        if hp is None:
            return self._exit_code
        code = wintypes.DWORD(0)
        if self._k.GetExitCodeProcess(wintypes.HANDLE(hp), ctypes.byref(code)):
            if code.value != _STILL_ACTIVE:
                self._exit_code = int(code.value)
                return self._exit_code
        return None

    def active_process_count(self) -> int:
        """Return count of active processes currently alive inside the Job Object."""
        hj = self._job_handle
        if hj is None:
            return 0
        info = _JOBOBJECT_BASIC_ACCOUNTING_INFORMATION()
        ret_len = wintypes.DWORD(0)
        ok = self._k.QueryInformationJobObject(
            wintypes.HANDLE(hj),
            _JOB_OBJECT_BASIC_ACCOUNTING_INFO_CLASS,
            ctypes.byref(info),
            wintypes.DWORD(ctypes.sizeof(info)),
            ctypes.byref(ret_len),
        )
        if not ok:
            return 0
        return int(info.ActiveProcesses)

    def terminate_and_wait(self, *, grace_seconds: float = 0.0, timeout_seconds: float = 5.0) -> tuple[bool, int]:
        """Terminate all processes in the Job and verify active_process_count == 0.

        Returns (clean_verified, remaining_active_count).
        """
        self.close_stdin()
        if grace_seconds > 0.0 and self.active_process_count() > 0:
            deadline_g = time.monotonic() + min(grace_seconds, 1.0)
            while time.monotonic() < deadline_g and self.active_process_count() > 0:
                time.sleep(0.05)

        hj = self._job_handle
        if hj is not None and self.active_process_count() > 0:
            self._k.TerminateJobObject(wintypes.HANDLE(hj), wintypes.UINT(1))

        deadline = time.monotonic() + max(0.5, timeout_seconds)
        remaining = self.active_process_count()
        while remaining > 0 and time.monotonic() < deadline:
            time.sleep(0.05)
            remaining = self.active_process_count()

        if self._process_handle is not None:
            self._k.WaitForSingleObject(wintypes.HANDLE(self._process_handle), wintypes.DWORD(500))
            self.poll_exit_code()

        return (remaining == 0, remaining)

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.close_stdin()
        for attr in ("_output_read_handle", "_process_handle", "_job_handle"):
            h = getattr(self, attr)
            if h is not None:
                setattr(self, attr, None)
                try:
                    self._k.CloseHandle(wintypes.HANDLE(h))
                except Exception:
                    pass


def spawn_in_job(
    argv: Sequence[str],
    *,
    cwd: str,
    env: Mapping[str, str],
    stdin_pipe: bool = False,
) -> WinJobProcess:
    """Atomically create a Windows process inside a kill-on-close Job Object.

    Raises PermissionError/OSError on any failure — NEVER falls back to running outside a Job.
    """
    if not argv:
        raise ValueError("argv must not be empty")
    k = _load_kernel32()
    created_handles: list[int] = []
    attr_buf = None
    attr_initialized = False

    def _safe_close(h: int | None) -> None:
        if not _invalid_handle(h):
            try:
                k.CloseHandle(wintypes.HANDLE(int(h)))
            except Exception:
                pass

    try:
        # 1. Create non-inheritable Job Object with KILL_ON_JOB_CLOSE (no breakaway flags!)
        sa_no_inh = _SECURITY_ATTRIBUTES(ctypes.sizeof(_SECURITY_ATTRIBUTES), None, False)
        job_h = k.CreateJobObjectW(ctypes.byref(sa_no_inh), None)
        if _invalid_handle(job_h):
            raise PermissionError(f"CreateJobObjectW failed (winerror={ctypes.get_last_error()})")
        created_handles.append(int(job_h))
        k.SetHandleInformation(wintypes.HANDLE(job_h), _HANDLE_FLAG_INHERIT, 0)

        limits = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        limits.BasicLimitInformation.LimitFlags = _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        ok = k.SetInformationJobObject(
            wintypes.HANDLE(job_h),
            _JOB_OBJECT_EXTENDED_LIMIT_INFO_CLASS,
            ctypes.byref(limits),
            wintypes.DWORD(ctypes.sizeof(limits)),
        )
        if not ok:
            raise PermissionError(f"SetInformationJobObject failed (winerror={ctypes.get_last_error()})")

        # 2. Create combined stdout/stderr pipe (write end inheritable, read end NOT inheritable)
        sa_inh = _SECURITY_ATTRIBUTES(ctypes.sizeof(_SECURITY_ATTRIBUTES), None, True)
        out_read = wintypes.HANDLE()
        out_write = wintypes.HANDLE()
        if not k.CreatePipe(ctypes.byref(out_read), ctypes.byref(out_write), ctypes.byref(sa_inh), 0):
            raise OSError(f"CreatePipe(stdout) failed (winerror={ctypes.get_last_error()})")
        created_handles.extend([int(out_read.value), int(out_write.value)])
        k.SetHandleInformation(out_read, _HANDLE_FLAG_INHERIT, 0)
        k.SetHandleInformation(out_write, _HANDLE_FLAG_INHERIT, _HANDLE_FLAG_INHERIT)

        # 3. Create stdin handle (either inheritable pipe or NUL device)
        in_write_h: int | None = None
        if stdin_pipe:
            in_read = wintypes.HANDLE()
            in_write = wintypes.HANDLE()
            if not k.CreatePipe(ctypes.byref(in_read), ctypes.byref(in_write), ctypes.byref(sa_inh), 0):
                raise OSError(f"CreatePipe(stdin) failed (winerror={ctypes.get_last_error()})")
            created_handles.extend([int(in_read.value), int(in_write.value)])
            k.SetHandleInformation(in_write, _HANDLE_FLAG_INHERIT, 0)
            k.SetHandleInformation(in_read, _HANDLE_FLAG_INHERIT, _HANDLE_FLAG_INHERIT)
            in_read_h = int(in_read.value)
            in_write_h = int(in_write.value)
        else:
            nul_h = k.CreateFileW(
                "NUL",
                _GENERIC_READ,
                _FILE_SHARE_READ | _FILE_SHARE_WRITE,
                ctypes.byref(sa_inh),
                _OPEN_EXISTING,
                0,
                None,
            )
            if _invalid_handle(nul_h):
                raise OSError(f"CreateFileW(NUL) failed (winerror={ctypes.get_last_error()})")
            created_handles.append(int(nul_h))
            k.SetHandleInformation(wintypes.HANDLE(nul_h), _HANDLE_FLAG_INHERIT, _HANDLE_FLAG_INHERIT)
            in_read_h = int(nul_h)

        # 4. Build PROC_THREAD_ATTRIBUTE_LIST with JOB_LIST + explicit HANDLE_LIST (excludes job_h!)
        size = ctypes.c_size_t(0)
        k.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
        if size.value == 0:
            raise PermissionError(f"InitializeProcThreadAttributeList size failed (winerror={ctypes.get_last_error()})")
        attr_buf = ctypes.create_string_buffer(size.value)
        if not k.InitializeProcThreadAttributeList(attr_buf, 2, 0, ctypes.byref(size)):
            raise PermissionError(f"InitializeProcThreadAttributeList failed (winerror={ctypes.get_last_error()})")
        attr_initialized = True

        # Keep ctypes arrays alive across CreateProcessW!
        inherit_handles = (wintypes.HANDLE * 2)(wintypes.HANDLE(out_write.value), wintypes.HANDLE(in_read_h))
        if not k.UpdateProcThreadAttribute(
            attr_buf,
            0,
            _PROC_THREAD_ATTRIBUTE_HANDLE_LIST,
            ctypes.byref(inherit_handles),
            ctypes.sizeof(inherit_handles),
            None,
            None,
        ):
            raise PermissionError(f"UpdateProcThreadAttribute(HANDLE_LIST) failed (winerror={ctypes.get_last_error()})")

        job_array = (wintypes.HANDLE * 1)(wintypes.HANDLE(job_h))
        if not k.UpdateProcThreadAttribute(
            attr_buf,
            0,
            _PROC_THREAD_ATTRIBUTE_JOB_LIST,
            ctypes.byref(job_array),
            ctypes.sizeof(job_array),
            None,
            None,
        ):
            raise PermissionError(f"UpdateProcThreadAttribute(JOB_LIST) failed (winerror={ctypes.get_last_error()})")

        # 5. Prepare STARTUPINFOEXW & command line
        si = _STARTUPINFOEXW()
        si.StartupInfo.cb = ctypes.sizeof(_STARTUPINFOEXW)
        si.StartupInfo.dwFlags = _STARTF_USESTDHANDLES | _STARTF_USESHOWWINDOW
        si.StartupInfo.wShowWindow = 0
        si.StartupInfo.hStdInput = wintypes.HANDLE(in_read_h)
        si.StartupInfo.hStdOutput = wintypes.HANDLE(out_write.value)
        si.StartupInfo.hStdError = wintypes.HANDLE(out_write.value)
        si.lpAttributeList = ctypes.cast(attr_buf, ctypes.c_void_p)

        cmdline_str = subprocess.list2cmdline([str(a) for a in argv])
        cmdline_buf = ctypes.create_unicode_buffer(cmdline_str)
        env_buf = _build_env_block(env)
        pi = _PROCESS_INFORMATION()

        creation_flags = (
            _EXTENDED_STARTUPINFO_PRESENT
            | _CREATE_NO_WINDOW
            | _CREATE_UNICODE_ENVIRONMENT
            | _CREATE_NEW_PROCESS_GROUP
        )
        ok = k.CreateProcessW(
            None,
            cmdline_buf,
            None,
            None,
            True,  # bInheritHandles=True, strictly restricted by PROC_THREAD_ATTRIBUTE_HANDLE_LIST
            wintypes.DWORD(creation_flags),
            ctypes.byref(env_buf),
            str(cwd),
            ctypes.byref(si),
            ctypes.byref(pi),
        )
        if not ok:
            raise OSError(f"CreateProcessW failed (winerror={ctypes.get_last_error()})")

        create_ts = time.time()
        # Close child ends in parent immediately so EOF propagates when child exits!
        _safe_close(int(pi.hThread))
        _safe_close(int(out_write.value))
        _safe_close(in_read_h)

        # Remove retained handles from cleanup list
        retained = {int(job_h), int(out_read.value)}
        if in_write_h is not None:
            retained.add(int(in_write_h))
        created_handles = [h for h in created_handles if h not in retained]

        return WinJobProcess(
            kernel32=k,
            job_handle=int(job_h),
            process_handle=int(pi.hProcess),
            pid=int(pi.dwProcessId),
            output_read_handle=int(out_read.value),
            stdin_write_handle=in_write_h,
            create_time=create_ts,
        )
    finally:
        if attr_initialized and attr_buf is not None:
            try:
                k.DeleteProcThreadAttributeList(attr_buf)
            except Exception:
                pass
        for h in created_handles:
            _safe_close(h)
