"""Linux process death guard for bounding engine process lifecycles.

On Linux, PR_SET_PDEATHSIG set before execve is automatically cleared by the
Linux kernel when executing binaries with file capabilities (such as sing-box
with cap_net_admin+eip). This module provides a pipe-backed companion watchdog
process that monitors the parent UI process and ensures child engine processes
are terminated if the parent crashes or exits unexpectedly.
"""
import logging
import os
import shutil
import signal
import subprocess
import sys
from typing import Any

log = logging.getLogger("engine.linux_death_guard")

_GUARD_SCRIPT = """
import os, select, signal, sys, time

try:
    target_pid = int(sys.argv[1])
except (ValueError, IndexError):
    sys.exit(0)

if target_pid <= 1:
    sys.exit(0)

def _kill_target():
    try:
        os.kill(target_pid, signal.SIGTERM)
        time.sleep(0.5)
        os.kill(target_pid, signal.SIGKILL)
    except OSError:
        pass

while True:
    try:
        os.kill(target_pid, 0)
    except OSError:
        break

    try:
        r, _, _ = select.select([0], [], [], 1.0)
        if 0 in r:
            data = os.read(0, 1)
            if not data:
                _kill_target()
                break
    except (OSError, ValueError):
        break

sys.exit(0)
"""


class LinuxDeathGuard:
    """Manages the lifetime of a Linux death guard subprocess and its pipe."""

    def __init__(self, proc: subprocess.Popen, write_fd: int, target_pid: int):
        self.proc = proc
        self.write_fd: int | None = write_fd
        self.target_pid = target_pid

    def stop(self) -> None:
        """Close the parent write end of the pipe and terminate the guard."""
        if self.write_fd is not None:
            try:
                os.close(self.write_fd)
            except OSError:
                pass
            self.write_fd = None

        if self.proc is not None:
            try:
                self.proc.terminate()
                self.proc.wait(timeout=0.5)
            except (OSError, subprocess.SubprocessError):
                pass
            self.proc = None


def _resolve_guard_cmd(pid: int) -> list[str]:
    """Resolve command line for the death guard process.

    In a Nuitka compiled binary, sys.executable is the compiled application,
    which does not accept Python's -c flag. Use a system Python interpreter,
    falling back to /bin/sh if Python is unavailable.
    """
    python_bin = None
    exe_name = os.path.basename(sys.executable).lower()
    if (exe_name.startswith("python") or exe_name.startswith("pytest")) and not hasattr(sys, "__compiled__"):
        python_bin = sys.executable
    else:
        python_bin = shutil.which("python3") or shutil.which("python")

    if python_bin:
        return [python_bin, "-u", "-c", _GUARD_SCRIPT, str(pid)]

    sh_bin = shutil.which("sh") or "/bin/sh"
    sh_script = (
        'TARGET="$1"\n'
        'if [ -z "$TARGET" ] || [ "$TARGET" -le 1 ] 2>/dev/null; then exit 0; fi\n'
        'cat >/dev/null\n'
        'kill -TERM "$TARGET" 2>/dev/null\n'
        'sleep 0.5 2>/dev/null || sleep 1 2>/dev/null\n'
        'kill -KILL "$TARGET" 2>/dev/null\n'
    )
    return [sh_bin, "-c", sh_script, "sh", str(pid)]


def start_linux_death_guard(proc: Any) -> LinuxDeathGuard | None:
    """Start a death guard for proc on Linux.

    Returns a LinuxDeathGuard instance or None if not on Linux or if launch failed.
    """
    if not sys.platform.startswith("linux"):
        return None

    pid = getattr(proc, "pid", proc)
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 1:
        return None

    r_fd: int | None = None
    w_fd: int | None = None
    try:
        r_fd, w_fd = os.pipe()
        os.set_inheritable(r_fd, True)
        os.set_inheritable(w_fd, False)

        cmd = _resolve_guard_cmd(pid)
        guard_proc = subprocess.Popen(
            cmd,
            stdin=r_fd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        os.close(r_fd)
        r_fd = None
        guard = LinuxDeathGuard(proc=guard_proc, write_fd=w_fd, target_pid=pid)
        w_fd = None
        return guard
    except Exception as e:
        for fd in (r_fd, w_fd):
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
        log.warning("Failed to start Linux death guard for pid %s: %s", pid, e)
        return None


def stop_linux_death_guard(guard: LinuxDeathGuard | None) -> None:
    """Clean up a running Linux death guard."""
    if guard is not None:
        guard.stop()
