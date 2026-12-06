"""Cross-platform helpers for Socksicle.

Centralizes config paths, binary discovery, logging, and Windows-specific
utilities so the UI layer stays clean and Windows-safe.
"""
import functools
import hashlib
import logging
import os
import platform
import re
import shlex
import socket
import subprocess
import sys
from pathlib import Path
from logging.handlers import RotatingFileHandler

from .i18n import tr

log = logging.getLogger(__name__)


def is_frozen() -> bool:
    """Return True if running in a compiled/frozen binary (Nuitka, PyInstaller, etc.)."""
    if getattr(sys, "frozen", False):
        return True
    if "__compiled__" in globals() or hasattr(sys.modules.get(__name__), "__compiled__"):
        return True
    exe_name = Path(sys.executable).name.lower()
    if exe_name.startswith("python") or exe_name.startswith("pytest"):
        return False
    return True


def get_app_dir() -> Path:
    """Application directory (where engine binaries are bundled when frozen)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def is_windows() -> bool:
    return sys.platform == "win32"


def is_linux() -> bool:
    return sys.platform.startswith("linux")


@functools.lru_cache(maxsize=1)
def get_real_app_version() -> str:
    """Retrieve actual application version from pyproject.toml or package metadata."""
    base_ver = "0.1.3"
    for candidate in (get_app_dir() / "pyproject.toml",
                      Path(__file__).resolve().parent.parent / "pyproject.toml"):
        try:
            if candidate.is_file():
                content = candidate.read_text(encoding="utf-8")
                m = re.search(r'version\s*=\s*["\']([^"\']+)["\']', content)
                if m:
                    return m.group(1)
        except (OSError, ValueError, UnicodeDecodeError) as e:
            log.debug("App version from %s unavailable: %s", candidate, e)

    try:
        from importlib.metadata import version
        return version('socksicle')
    except (ImportError, AttributeError, ValueError, Exception) as e:
        log.debug("App version from package metadata unavailable: %s", e)

    return base_ver


def get_socksicle_user_agent() -> str:
    """Return canonical Socksicle user agent: socksicle/{version}/{os}."""
    ver = get_real_app_version()
    os_name = "windows" if is_windows() else ("linux" if is_linux() else sys.platform.lower())
    return f"socksicle/{ver}/{os_name}"


def get_real_device_name() -> str:
    """Return the local device name without reading BIOS or DMI identifiers.

    DMI product names often expose the motherboard model, so the hostname is
    the only source used here.
    """
    try:
        name = os.environ.get("COMPUTERNAME") if is_windows() else ""
        name = (name or socket.gethostname() or platform.node()).strip()
    except OSError as e:
        log.debug("Device name probe failed: %s", e)
        return "PC"
    return name or "PC"


def get_config_dir() -> Path:
    """OS-correct user config directory that needs no admin rights."""
    if is_windows():
        base = Path(os.environ.get("APPDATA", str(Path.home() / "AppData" / "Roaming")))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", str(Path.home() / ".config")))
    d = base / "socksicle"
    d.mkdir(parents=True, exist_ok=True)
    return d


def get_log_dir() -> Path:
    """OS-correct writable log directory."""
    if is_windows():
        base = Path(os.environ.get("LOCALAPPDATA", str(Path.home() / "AppData" / "Local")))
        d = base / "socksicle" / "logs"
    else:
        d = get_config_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d


def is_admin() -> bool:
    """Best-effort elevated-privilege check.

    Windows: checks the UAC admin token. Linux: checks EUID 0 (root).
    Returns False when the check is unavailable or the process is not elevated.
    """
    if is_windows():
        try:
            import ctypes
            return ctypes.windll.shell32.IsUserAnAdmin() != 0
        except (AttributeError, OSError) as e:
            log.debug("Admin check failed: %s", e)
            return False
    if is_linux():
        geteuid = getattr(os, "geteuid", None)
        if geteuid is None:
            return False
        return geteuid() == 0
    return False


def _cleanup_for_restart() -> None:
    """Release single-instance lock and IPC server before elevating."""
    try:
        from PySide6.QtCore import QCoreApplication
        app = QCoreApplication.instance()
        if app is not None:
            if getattr(app, "_instance_lock", None) is not None:
                try:
                    app._instance_lock.unlock()
                except (AttributeError, RuntimeError) as e:
                    log.debug("Failed to unlock instance lock before restart: %s", e)
                app._instance_lock = None
            app.quit()
        from utils.single_instance import get_single_instance_name
        from PySide6.QtNetwork import QLocalServer
        QLocalServer.removeServer(get_single_instance_name())
    except (ImportError, AttributeError, RuntimeError) as e:
        log.debug("Pre-restart cleanup skipped: %s", e)


def elevate_restart() -> bool:
    """Restart the current application with elevated privileges.

    Windows: relaunches via UAC (ShellExecuteW "runas").
    Linux: relaunches as root via pkexec, falling back to sudo.
    Returns False when elevation is not available or fails.
    """
    args_list = [a for a in sys.argv[1:] if a != "--restarted"]
    args_list.append("--restarted")

    if is_windows():
        try:
            import ctypes
            params = " ".join(f'"{a}"' for a in args_list)
            exe = str(sys.executable)
            app_dir = str(get_app_dir())

            if is_frozen():
                cmd_params = params
            else:
                cmd_params = f'"{sys.argv[0]}" {params}'.strip()

            ret = ctypes.windll.shell32.ShellExecuteW(
                None, "runas", exe, cmd_params, app_dir, 1
            )
            if int(ret) > 32:
                _cleanup_for_restart()
                sys.exit(0)
            return False
        except Exception as e:
            log.warning("Elevation restart failed: %s", e)
            return False

    if is_linux():
        import shutil
        appimage = os.environ.get("APPIMAGE")
        app_dir = get_app_dir()
        if appimage and Path(appimage).is_file():
            launcher_args = [appimage, *args_list]
            restart_cwd = str(Path(appimage).parent)
        elif is_frozen():
            launcher_args = [sys.executable, *args_list]
            restart_cwd = str(Path.home()) if "/tmp/.mount_" in str(app_dir) else str(app_dir)
        else:
            launcher_args = [sys.executable, sys.argv[0], *args_list]
            restart_cwd = str(app_dir)

        for launcher in ("pkexec", "sudo"):
            if shutil.which(launcher) is None:
                continue
            try:
                subprocess.Popen([launcher, *launcher_args], cwd=restart_cwd)
                log.info("Restarting with elevated privileges via %s", launcher)
                _cleanup_for_restart()
                sys.exit(0)
            except (OSError, subprocess.SubprocessError) as e:
                log.warning("Elevation restart failed with %s: %s", launcher, e)
        return False

    return False


def _find_getcap() -> str | None:
    """Locate getcap utility across PATH and standard system directories."""
    import shutil
    found = shutil.which("getcap")
    if found:
        return found
    for candidate in ("/sbin/getcap", "/usr/sbin/getcap", "/usr/bin/getcap"):
        if Path(candidate).is_file():
            return candidate
    return None


def check_tun_capabilities(binary_path: str | Path | None) -> bool:
    """Check if binary has Linux capabilities (cap_net_admin) for TUN mode.

    Returns True if cap_net_admin is present on the binary file.
    Returns False on non-Linux, missing binary, missing getcap, or missing capabilities.
    """
    if not is_linux() or binary_path is None:
        return False
    path = Path(binary_path)
    if not path.is_file():
        return False

    getcap_bin = _find_getcap()
    if not getcap_bin:
        log.debug("check_tun_capabilities: getcap utility not found")
        return False

    try:
        proc = subprocess.run(
            [getcap_bin, str(path)],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if proc.returncode != 0:
            return False
        output = (proc.stdout or "").lower()
        return "cap_net_admin" in output
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("check_tun_capabilities failed: %s", e)
        return False


_TUN_CAPS_MASK = "cap_net_admin,cap_net_bind_service+eip"
# The inheritable (+i) bit is required: sing-box forks helper processes (e.g.
# the resolvectl calls that configure TUN link DNS) and caps granted without
# `+i` are dropped at exec, so children run unprivileged.
_TUN_RULE_DEST = "/etc/polkit-1/rules.d/20-socksicle-tun.rules"
_TUN_RULE_REL = Path("data") / "polkit" / "20-socksicle-tun.rules"


def _tun_rule_source() -> Path | None:
    candidate = get_app_dir() / _TUN_RULE_REL
    return candidate if candidate.is_file() else None


def _tun_rule_in_sync() -> bool:
    """Whether the installed polkit rule matches the bundled one.

    A bundled source that is missing counts as synced: nothing to install
    (packaged setups may ship the rule via the distribution instead).
    Hardened distros keep /etc/polkit-1/rules.d root-only readable
    (drwxr-x--- root polkitd), so an unreadable destination falls back to
    the marker written right after pkexec confirmed the install.
    """
    src = _tun_rule_source()
    if src is None:
        return True
    try:
        src_bytes = src.read_bytes()
    except OSError as e:
        log.debug("TUN rule source unreadable: %s", e)
        return False
    try:
        return Path(_TUN_RULE_DEST).read_bytes() == src_bytes
    except OSError:
        try:
            marker = _rule_marker_path().read_text(encoding="utf-8").strip()
        except OSError:
            return False
        return marker == hashlib.sha256(src_bytes).hexdigest()


def _rule_marker_path() -> Path:
    return get_config_dir() / "tun_polkit_rule.marker"


def _write_rule_marker(src: Path) -> None:
    try:
        marker = _rule_marker_path()
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(hashlib.sha256(src.read_bytes()).hexdigest(),
                          encoding="utf-8")
    except OSError as e:
        log.debug("TUN rule marker write skipped: %s", e)


def _systemd_resolved_active() -> bool:
    """Whether systemd-resolved is running (its link DNS setup is polkit-gated)."""
    import shutil
    systemctl = shutil.which("systemctl")
    if not systemctl:
        return False
    try:
        proc = subprocess.run(
            [systemctl, "is-active", "--quiet", "systemd-resolved"],
            capture_output=True,
            timeout=5,
        )
        return proc.returncode == 0
    except (OSError, subprocess.SubprocessError) as e:
        log.debug("systemd-resolved check failed: %s", e)
        return False


def _files_match(path1: Path, path2: Path) -> bool:
    """Return True if both files exist, have identical size and SHA-256."""
    try:
        p1, p2 = Path(path1), Path(path2)
        if not p1.is_file() or not p2.is_file() or p1.stat().st_size != p2.stat().st_size:
            return False
        h1, h2 = hashlib.sha256(), hashlib.sha256()
        with open(p1, "rb") as f1, open(p2, "rb") as f2:
            while c1 := f1.read(65536):
                h1.update(c1)
            while c2 := f2.read(65536):
                h2.update(c2)
        return h1.digest() == h2.digest()
    except OSError:
        return False


def grant_tun_capabilities(binary_path: str | Path | None, parent_window=None) -> bool:
    """Grant TUN privileges to the sing-box binary via a single Polkit prompt.

    Sets file capabilities ``cap_net_admin,cap_net_bind_service+eip`` (the
    inheritable bit keeps the privileges alive in processes sing-box forks)
    and, when systemd-resolved is running, installs a Polkit rule that lets
    its resolvectl configure the TUN link without a password on every connect.
    Silent no-op (no prompt) when both are already in place.
    Returns True when the binary is ready for TUN mode, False otherwise.
    """
    if not is_linux() or binary_path is None:
        return False
    path = Path(binary_path)
    if not path.is_file():
        log.warning("grant_tun_capabilities: binary not found: %s", path)
        return False

    import shutil

    # If the binary is on a read-only filesystem (e.g. SquashFS inside an AppImage)
    # setcap will fail with EROFS. Copy it to the user config dir where it can be modified.
    appdir = os.environ.get("APPDIR")
    is_ro_fs = False
    statvfs_fn, st_rdonly = getattr(os, "statvfs", None), getattr(os, "ST_RDONLY", None)
    if statvfs_fn and st_rdonly:
        try:
            is_ro_fs = bool(statvfs_fn(path).f_flag & st_rdonly)
        except OSError:
            pass
    is_ro_mount = (
        bool(appdir and str(path).startswith(appdir)) or "/tmp/.mount_" in str(path)
        or is_ro_fs or (not os.access(path, os.W_OK) and ("mount" in str(path) or bool(appdir)))
    )

    # Check if a newer or different AppImage binary exists to sync to config dir
    app_src = None
    if appdir:
        for cand in (Path(appdir) / "bin" / "singbox" / path.name,
                     Path(appdir) / "bin" / path.name,
                     Path(appdir) / "usr" / "bin" / path.name,
                     get_app_dir() / "bin" / "singbox" / path.name,
                     get_app_dir() / "bin" / path.name):
            if cand.is_file() and cand.stat().st_size > 0:
                app_src = cand
                break

    source_bin = path if is_ro_mount else (app_src if (app_src and not _files_match(path, app_src)) else None)
    if source_bin is not None:
        try:
            user_bin_dir = get_config_dir() / "bin" / "singbox"
            user_bin_dir.mkdir(parents=True, exist_ok=True)
            writable_binary = user_bin_dir / source_bin.name
            if not writable_binary.is_file() or not _files_match(writable_binary, source_bin):
                shutil.copy2(source_bin, writable_binary)
                writable_binary.chmod(0o755)
                log.info("Copied engine binary to %s for TUN capabilities", writable_binary)
            path = writable_binary
        except OSError as e:
            log.warning("Failed to copy binary to writable location: %s", e)
            if is_ro_mount:
                return False

    pkexec_bin = shutil.which("pkexec")
    if not pkexec_bin:
        for candidate in ("/usr/bin/pkexec", "/bin/pkexec"):
            if Path(candidate).is_file():
                pkexec_bin = candidate
                break
    if not pkexec_bin:
        log.warning("grant_tun_capabilities: pkexec not found")
        return False

    caps_ok = check_tun_capabilities(path)
    rule_needed = _systemd_resolved_active() and not _tun_rule_in_sync()
    if caps_ok and not rule_needed:
        return True

    setcap_bin = shutil.which("setcap")
    if not setcap_bin:
        for candidate in ("/sbin/setcap", "/usr/sbin/setcap", "/usr/bin/setcap"):
            if Path(candidate).is_file():
                setcap_bin = candidate
                break
    if not setcap_bin:
        setcap_bin = "setcap"

    script = f"{shlex.quote(str(setcap_bin))} {shlex.quote(_TUN_CAPS_MASK)} {shlex.quote(str(path))}"
    rule_src = _tun_rule_source() if rule_needed else None
    if rule_needed:
        if rule_src is None:
            # Very unlikely race: the bundled rule existed when the check ran
            # but is gone now. Still set the caps; the password prompts for
            # DNS setup remain until the rule is installed.
            log.warning("TUN polkit rule source vanished; installing caps only")
        else:
            script += (f" && install -m 0644 {shlex.quote(str(rule_src))}"
                       f" {shlex.quote(_TUN_RULE_DEST)}")

    cmd = [pkexec_bin, "/bin/sh", "-c", script]
    log.info("Requesting TUN privileges via Polkit: %s", " ".join(cmd))
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=60,
        )
        if proc.returncode != 0:
            log.warning("pkexec grant failed with code %d: %s",
                        proc.returncode, (proc.stderr or "").strip())
            return False
        log.info("Successfully granted TUN privileges for %s", path)
        if rule_src is not None:
            _write_rule_marker(rule_src)
            if not _tun_rule_in_sync():
                return False
        if not caps_ok and check_tun_capabilities(path):
            return True
        return rule_needed or not _find_getcap()
    except subprocess.TimeoutExpired:
        log.warning("pkexec grant timed out")
        return False
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("grant_tun_capabilities failed: %s", e)
        return False


def setup_logging(level: int = logging.INFO) -> Path:
    """Rotating file + stderr logging. Returns the active log path."""
    log_path = get_log_dir() / "socksicle.log"
    handler = RotatingFileHandler(
        log_path, maxBytes=1_000_000, backupCount=3, encoding="utf-8"
    )
    handlers = [handler]
    if sys.stderr:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        handlers=handlers,
    )
    logging.getLogger().info(f"Socksicle starting (pid={os.getpid()}, platform={platform.platform()})")
    return log_path


# MSVC / loader error codes commonly seen when the engine fails on Windows.
_WIN_ERROR_TR_KEYS = {
    0xC0000135: "humanize.vc_missing",
    0xC0000139: "humanize.vc_outdated",
    5: "humanize.access",
    0x80070005: "humanize.access_win32",
    0x80070002: "humanize.not_found",
}


def humanize_error(e: BaseException, engine_name: str = "sing-box") -> str:
    """Map common Windows exceptions to friendly user messages."""
    if isinstance(e, FileNotFoundError):
        return tr("humanize.component_missing").format(engine=engine_name)
    if isinstance(e, PermissionError):
        return tr("humanize.access_std")
    if isinstance(e, subprocess.SubprocessError):
        return tr("humanize.process_failed").format(e=e)

    winerror = getattr(e, "winerror", None)
    if winerror is None and isinstance(e, OSError):
        winerror = e.errno
    if winerror and (winerror in _WIN_ERROR_TR_KEYS or winerror & 0xFFFFFFFF in _WIN_ERROR_TR_KEYS):
        key = winerror if winerror in _WIN_ERROR_TR_KEYS else winerror & 0xFFFFFFFF
        return tr(_WIN_ERROR_TR_KEYS[key])

    return str(e)