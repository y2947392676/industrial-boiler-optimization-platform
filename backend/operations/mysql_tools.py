"""Run installed MySQL clients using short-lived, owner-only option files."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import subprocess
import tempfile


def find_mysql_tool(name):
    if name not in {"mysql", "mysqldump"}:
        raise ValueError("unsupported_mysql_tool")
    directory = os.environ.get("BOILER_MYSQL_BIN")
    executable = name + (".exe" if os.name == "nt" else "")
    if directory:
        candidate = Path(directory) / executable
        if not candidate.is_file():
            raise ValueError("mysql_client_tool_not_found")
        return str(candidate.resolve())
    found = shutil.which(name)
    if found:
        return found
    if os.name == "nt":
        for version in ("8.4", "8.0", "9.7", "9.6", "9.5"):
            candidate = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "MySQL" / ("MySQL Server " + version) / "bin" / executable
            if candidate.is_file():
                return str(candidate)
    raise ValueError("mysql_client_tool_not_found")


def _protect_directory(path):
    if os.name != "nt":
        os.chmod(path, 0o700)
        return
    # A protected DACL prevents permissive inherited TEMP permissions. OWNER
    # RIGHTS and SYSTEM are the only grantees; child files inherit those grants.
    import ctypes
    from ctypes import wintypes
    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    convert = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
    convert.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p]
    convert.restype = wintypes.BOOL
    apply = advapi.SetFileSecurityW
    apply.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]
    apply.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    descriptor = ctypes.c_void_p()
    if not convert("D:P(A;OICI;FA;;;OW)(A;OICI;FA;;;SY)", 1, ctypes.byref(descriptor), None):
        raise ValueError("mysql_credentials_permissions_failed")
    try:
        if not apply(str(path), 0x00000004 | 0x80000000, descriptor):
            raise ValueError("mysql_credentials_permissions_failed")
    finally:
        kernel.LocalFree(descriptor)


def _option(value):
    # MySQL option-file quoting, not shell escaping. argv is always a list.
    return '"' + str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\r", "\\r").replace("\t", "\\t").replace("\b", "\\b") + '"'


@contextmanager
def client_option_file(configuration):
    with tempfile.TemporaryDirectory(prefix="boiler-mysql-client-") as directory:
        _protect_directory(directory)
        path = Path(directory) / "client.cnf"
        values = {"host": configuration.get("HOST") or "127.0.0.1", "port": configuration.get("PORT") or "3306",
                  "user": configuration.get("USER") or "", "password": configuration.get("PASSWORD") or "",
                  "protocol": "TCP", "default-character-set": "utf8mb4"}
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as stream:
            stream.write("[client]\n" + "".join(key + "=" + _option(value) + "\n" for key, value in values.items()))
        yield path


def run_mysql_tool(name, configuration, arguments, *, stdin=None, stdout=None, timeout=600):
    executable = find_mysql_tool(name)
    environment = os.environ.copy()
    environment.pop("MYSQL_PWD", None)
    # stderr can include SQL values or connection details. Return a controlled
    # code only, never the original exception/output to the API or logger.
    try:
        with client_option_file(configuration) as option_file:
            # --defaults-file must be first. Ignore unrelated default files and
            # login-path credentials belonging to other local applications.
            command = [executable, "--defaults-file=" + str(option_file), "--no-login-paths"] + list(arguments)
            result = subprocess.run(command, stdin=stdin if stdin is not None else subprocess.DEVNULL,
                                    stdout=stdout if stdout is not None else subprocess.DEVNULL, stderr=subprocess.PIPE,
                                    env=environment, timeout=timeout, check=False,
                                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
    except subprocess.TimeoutExpired:
        raise ValueError("mysql_client_timeout") from None
    except OSError:
        raise ValueError("mysql_client_execution_failed") from None
    if result.returncode:
        raise ValueError("mysql_client_failed_" + name + "_exit_" + str(result.returncode))
