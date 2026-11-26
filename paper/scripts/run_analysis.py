"""Starts one analysis script of the data module under a guard. Called by 'paper data run' as

    <.venv python> -I -B run_analysis.py <07_data/analyses/<a_id>/analysis.py>

Second barrier after the code check in paper_lib/data.py (check_script). Before the script or any library is
imported, a Python audit hook (PEP 578, sys.addaudithook) is installed. Once installed, Python code cannot remove
it. While the script runs it refuses
  - network access (socket, urllib, http and the other internet modules),
  - starting programs (subprocess, os.system, exec/spawn/fork), looking up C functions through ctypes and
    loading native libraries from other folders,
  - writing anywhere except tables/, figures/, results.json and .used.json of the analysis folder and a
    temporary folder of the run (the matplotlib font list is built by the plugin before, the script only reads it),
  - reading outside the Python installation, the plugin's scripts, the analysis folder, 07_data/raw_data/,
    system fonts and a few system files.
Refused actions raise PermissionError and are listed in run.json ("blocked").

-I keeps PYTHON* variables, the user's site-packages and the script's own folder out of the import path, so a
file like pandas.py next to the script cannot replace a library. On Linux and macOS the size of written files is
also limited.

Limits: this is not an operating-system sandbox. Code inside compiled extensions (parts of numpy, pandas,
matplotlib) can reach files without passing an audit event. Together with the code check, which allows only a
few libraries and refuses file, network and system calls in the script itself, it closes the usual ways.
Standard library only; works with Python 3.9+ on macOS, Linux and Windows.
"""

import os
import runpy
import sys

MAX_FILE_BYTES = 512 * 1024 * 1024

NETWORK = ("socket.", "urllib.", "http.", "ftplib.", "smtplib.", "poplib.", "imaplib.", "nntplib.", "telnetlib.",
           "webbrowser.", "ssl.")
PROCESSES = ("subprocess.", "os.system", "os.exec", "os.spawn", "os.posix_spawn", "os.fork", "os.forkpty",
             "os.startfile", "os.kill", "os.killpg", "pty.", "_winapi.", "_posixsubprocess.")
# Calls of C functions through ctypes raise no audit event, but looking a function up by name does (dlsym).
NATIVE = ("ctypes.dlsym", "ctypes.call_function", "ctypes.string_at", "ctypes.wstring_at", "sqlite3.", "dbm.", "winreg.", "msvcrt.", "sys.remote_exec", "builtins.input",
          "builtins.breakpoint", "shutil.rmtree", "os.add_dll_directory")
BLOCKED = NETWORK + PROCESSES + NATIVE

# events that change files: the paths among their arguments must be writable
CHANGES = {"os.mkdir", "os.rmdir", "os.remove", "os.rename", "os.chmod", "os.lchmod", "os.chown", "os.chflags",
           "os.lchflags", "os.link", "os.symlink", "os.truncate", "os.utime", "os.setxattr", "os.removexattr",
           "shutil.copyfile", "shutil.copymode", "shutil.copystat", "shutil.copytree", "shutil.move",
           "shutil.chown", "shutil.make_archive", "shutil.unpack_archive", "tempfile.mkstemp", "tempfile.mkdtemp"}
LISTS = {"os.listdir", "os.scandir", "glob.glob", "glob.glob/2"}
# numpy imports ctypes, which opens the running program itself; libraries may only be loaded from readable folders
LOADS = {"ctypes.dlopen"}
WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_TRUNC

# system folders a library may read from (fonts, time zones, CPU information)
SYSTEM_READ = ["/dev/null", "/dev/urandom", "/dev/random", "/etc/localtime", "/etc/timezone", "/usr/share/zoneinfo",
               "/usr/share/fonts", "/usr/local/share/fonts", "/usr/lib", "/usr/lib64", "/lib", "/lib64",
               "/proc/self", "/proc/cpuinfo", "/proc/meminfo", "/sys/devices/system/cpu", "/sys/fs/cgroup",
               "/System/Library", "/Library/Fonts", "/private/var/db/timezone", "/var/db/timezone"]


def _real(path) -> str:
    if isinstance(path, bytes):
        path = os.fsdecode(path)
    return os.path.realpath(os.path.join(os.getcwd(), os.fspath(path)))


def _under(path: str, roots) -> bool:
    return any(path == r or path.startswith(r.rstrip(os.sep) + os.sep) for r in roots)


class Guard:
    def __init__(self, read_roots, write_roots, write_files):
        self.read = sorted({_real(p) for p in read_roots if p})
        self.write = sorted({_real(p) for p in write_roots if p})
        self.files = {_real(p) for p in write_files}
        self.blocked = []

    def writable(self, path: str) -> bool:
        return path in self.files or _under(path, self.write)

    def readable(self, path: str) -> bool:
        return self.writable(path) or _under(path, self.read)

    def refuse(self, event: str, detail: str = "") -> None:
        entry = f"{event} {detail}".strip()
        if entry not in self.blocked and len(self.blocked) < 50:
            self.blocked.append(entry)
        raise PermissionError(f"blocked by the plugin 'paper' while an analysis runs: {entry}")

    def __call__(self, event: str, args) -> None:
        # No state between calls (threads), and nothing in here raises audit events itself.
        if event.startswith(BLOCKED):
            self.refuse(event)
        if event != "open" and event not in CHANGES and event not in LISTS and event not in LOADS:
            return
        problem = self._check(event, args)
        if problem:
            self.refuse(event, problem)

    def _check(self, event: str, args):
        if event == "open":
            path, mode, flags = args
            if path is None or isinstance(path, int):
                return None                                     # an already opened file
            real = _real(path)
            writing = bool(mode and any(c in mode for c in "wax+")) or bool((flags or 0) & WRITE_FLAGS)
            ok = self.writable(real) if writing else self.readable(real)
            return None if ok else real
        if event in LOADS:
            name = args[0] if args else None
            if name is None or not os.path.isabs(os.fsdecode(name)):
                return None                       # the program itself or a system library found by name
            real = _real(name)
            return None if self.readable(real) else real
        if event in LISTS:
            path = args[0] if args and args[0] is not None else "."
            if isinstance(path, int):
                return None
            real = _real(path)
            return None if self.readable(real) else real
        for value in args:                                      # CHANGES
            if isinstance(value, (str, bytes)) or hasattr(value, "__fspath__"):
                real = _real(value)
                if event == "os.mkdir" and os.path.isdir(real) and self.readable(real):
                    continue                                    # makedirs(exist_ok=True) changes nothing
                if not self.writable(real):
                    return real
        return None


def _limit_file_size() -> None:
    try:
        import resource
    except ImportError:                                         # Windows
        return
    for name, value in (("RLIMIT_FSIZE", MAX_FILE_BYTES), ("RLIMIT_CORE", 0)):
        limit = getattr(resource, name, None)
        if limit is None:
            continue
        try:
            soft, hard = resource.getrlimit(limit)
            value = value if hard == resource.RLIM_INFINITY else min(value, hard)
            resource.setrlimit(limit, (value, hard))
        except (ValueError, OSError):
            pass


def guard_for(script: str, scripts_dir: str) -> Guard:
    folder = os.path.dirname(_real(script))
    data_dir = os.environ.get("PAPER_DATA_DIR", "")
    mpl = os.environ.get("MPLCONFIGDIR", "")
    tmp = os.environ.get("TMPDIR", "")
    python = [sys.prefix, sys.exec_prefix, sys.base_prefix, sys.base_exec_prefix]
    python += [p for p in sys.path if p and os.path.isdir(p)]
    fonts = [os.path.join(os.environ.get("WINDIR", "C:\\Windows"), "Fonts")] if os.name == "nt" else []
    if os.environ.get("LOCALAPPDATA"):
        fonts.append(os.path.join(os.environ["LOCALAPPDATA"], "Microsoft", "Windows", "Fonts"))
    if sys.platform == "darwin":
        fonts.append(os.path.expanduser("~/Library/Fonts"))
    elif os.name != "nt":
        fonts += [os.path.expanduser("~/.fonts"), os.path.expanduser("~/.local/share/fonts")]
    reads = python + [scripts_dir, folder, data_dir, mpl] + fonts + [p for p in SYSTEM_READ if os.path.exists(p)]
    writes = [os.path.join(folder, "tables"), os.path.join(folder, "figures"), tmp, os.devnull]
    files = [os.path.join(folder, "results.json"), os.path.join(folder, ".used.json")]
    return Guard(reads, writes, files)


def main() -> int:
    if len(sys.argv) != 2:
        sys.stderr.write("usage: run_analysis.py <analysis.py>\n")
        return 2
    script = os.path.realpath(sys.argv[1])
    scripts_dir = os.path.dirname(os.path.realpath(__file__))
    _limit_file_size()
    guard = guard_for(script, scripts_dir)
    sys.addaudithook(guard)
    sys.path.insert(0, scripts_dir)
    sys.argv = [script]
    os.chdir(os.path.dirname(script))
    import paper_stats
    try:
        runpy.run_path(script, run_name="__main__")
    finally:
        paper_stats._finish(blocked=guard.blocked)
    return 0


if __name__ == "__main__":
    sys.exit(main())
