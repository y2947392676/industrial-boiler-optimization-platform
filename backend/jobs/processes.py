"""OS ownership: a killed worker must not leave its calculation child alive."""
import os
import signal
import subprocess


def child_setup():
    """Linux child dies if its worker parent disappears (also check setup race)."""
    if os.name != "nt":
        import ctypes
        parent = os.getppid()
        libc = ctypes.CDLL(None)
        if hasattr(libc, "prctl"):
            if libc.prctl(1, signal.SIGKILL) != 0:
                raise OSError("cannot install parent-death signal")
            if os.getppid() != parent:
                os.kill(os.getpid(), signal.SIGKILL)


class ChildLifetime:
    """Windows Job Object KILL_ON_JOB_CLOSE binds child lifetime to worker."""
    def __init__(self, process):
        self.handle = None
        if os.name != "nt":
            return
        import ctypes
        from ctypes import wintypes

        class BASIC(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD), ("SchedulingClass", wintypes.DWORD)]

        class IO(ctypes.Structure):
            _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

        class EXTENDED(ctypes.Structure):
            _fields_ = [("BasicLimitInformation", BASIC), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.CreateJobObjectW.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        handle = kernel.CreateJobObjectW(None, None)
        if not handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = EXTENDED()
        # KILL_ON_JOB_CLOSE (0x2000) still kills every ordinary descendant.
        # BREAKAWAY_OK (0x800) only lets a child that explicitly asks with
        # CREATE_BREAKAWAY_FROM_JOB leave: the demo page uses it so the replay
        # player, like one started by 开始回放演示.cmd, survives a platform restart.
        info.BasicLimitInformation.LimitFlags = 0x2000 | 0x800
        if not kernel.SetInformationJobObject(handle, 9, ctypes.byref(info), ctypes.sizeof(info)) or not kernel.AssignProcessToJobObject(handle, wintypes.HANDLE(int(process._handle))):
            error = ctypes.get_last_error()
            kernel.CloseHandle(handle)
            raise ctypes.WinError(error)
        self.handle, self.kernel = handle, kernel

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def resume_owned_process(process):
    """Resume the initially suspended process using documented Win32 APIs.

    Popen closes CreateProcess's primary-thread handle. Open the thread by its
    recorded owner PID instead; the process cannot create a venv interpreter
    or any other descendant before this function runs after Job assignment.
    """
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes

    class ThreadEntry(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ThreadID", wintypes.DWORD),
                    ("th32OwnerProcessID", wintypes.DWORD), ("tpBasePri", wintypes.LONG), ("tpDeltaPri", wintypes.LONG), ("dwFlags", wintypes.DWORD)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    kernel.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    kernel.Thread32First.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
    kernel.Thread32Next.argtypes = [wintypes.HANDLE, ctypes.POINTER(ThreadEntry)]
    kernel.OpenThread.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel.OpenThread.restype = wintypes.HANDLE
    kernel.ResumeThread.argtypes = [wintypes.HANDLE]
    kernel.ResumeThread.restype = wintypes.DWORD
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    snapshot = kernel.CreateToolhelp32Snapshot(0x00000004, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    resumed = False
    try:
        entry = ThreadEntry()
        entry.dwSize = ctypes.sizeof(ThreadEntry)
        valid = kernel.Thread32First(snapshot, ctypes.byref(entry))
        while valid:
            if entry.th32OwnerProcessID == process.pid:
                thread = kernel.OpenThread(0x0002, False, entry.th32ThreadID)
                if not thread:
                    raise ctypes.WinError(ctypes.get_last_error())
                try:
                    if kernel.ResumeThread(thread) == 0xFFFFFFFF:
                        raise ctypes.WinError(ctypes.get_last_error())
                    resumed = True
                finally:
                    kernel.CloseHandle(thread)
            valid = kernel.Thread32Next(snapshot, ctypes.byref(entry))
    finally:
        kernel.CloseHandle(snapshot)
    if not resumed:
        raise RuntimeError("suspended child has no resumable owned thread")


def spawn_owned(command, **kwargs):
    """Create -> contain -> run; return (Popen, ChildLifetime).

    Windows children start suspended, are assigned to the kill-on-close Job
    Object, then resume. This closes the venv-launcher descendant race. Any
    assignment/resume error kills and waits for the child before re-raising.
    The caller MUST keep protection alive and close it during shutdown.
    """
    if kwargs.get("preexec_fn") is not None:
        raise ValueError("spawn_owned owns the child preexec lifecycle")
    if os.name == "nt":
        kwargs["creationflags"] = kwargs.get("creationflags", 0) | 0x00000004 | subprocess.CREATE_NO_WINDOW
    else:
        kwargs["preexec_fn"] = child_setup
    process = subprocess.Popen(command, **kwargs)
    protection = None
    try:
        protection = ChildLifetime(process)
        resume_owned_process(process)
        return process, protection
    except BaseException:
        if protection:
            protection.close()
        try:
            terminate(process)
        finally:
            for stream in (process.stdin, process.stdout, process.stderr):
                if stream is not None:
                    stream.close()
        raise


def terminate(process, protection=None):
    # Close the containment object first: killing only a venv wrapper would
    # leave its actual Python interpreter alive until later cleanup.
    if protection:
        protection.close()
    if process.poll() is None:
        process.kill()
    process.wait(timeout=10)
