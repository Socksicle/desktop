"""Shared binary discovery for proxy engine binaries.

xray and sing-box follow the same lookup: detect a release target for
this machine, locate an existing binary, and validate it by probing it
with ``--version``. Engines are never downloaded: the user places the
binary manually (see ``manual_install_instructions``).
"""
import platform
import shutil
import subprocess
import sys
import time
from pathlib import Path

from .base import CheckResult, CREATE_NO_WINDOW

MIN_PLAUSIBLE_SIZE = 1_000_000
VERSION_ARG_TIMEOUT_S = 20.0

# (platform class, architecture) -> release asset target
TargetMap = dict[tuple[str, str], str]


def _detect_target(target_map: TargetMap) -> str:
    """Map (sys.platform, platform.machine()) to a release target string."""
    arch = platform.machine().lower()
    sys_plat = sys.platform
    if sys_plat == "win32":
        key = ("windows", arch)
    elif sys_plat.startswith("linux"):
        key = ("linux", arch)
    elif sys_plat == "darwin":
        key = ("darwin", arch)
    else:
        raise ValueError(f"Unsupported platform: {sys_plat}")
    try:
        return target_map[key]
    except KeyError:
        raise ValueError(
            f"Unsupported platform/arch: {key[0]}/{arch}") from None


def _binary_name(engine_name: str) -> str:
    return f"{engine_name}.exe" if sys.platform == "win32" else engine_name


def _local_bin_subdir(engine_name: str) -> str:
    """Subdirectory under bin/ where a manually-placed binary is expected."""
    return engine_name.replace("-", "")


def _find_binary(engine_name: str,
                 min_size: int = MIN_PLAUSIBLE_SIZE) -> Path | None:
    """Locate an engine binary across app, config and PATH locations."""
    import os
    from utils.platform_utils import get_config_dir, get_app_dir, _files_match
    name = _binary_name(engine_name)
    subdir = _local_bin_subdir(engine_name)

    app_candidates = [
        get_app_dir() / "bin" / subdir / name,
        get_app_dir() / "bin" / name,
    ]
    appdir = os.environ.get("APPDIR")
    if appdir:
        app_candidates.extend([
            Path(appdir) / "bin" / subdir / name,
            Path(appdir) / "bin" / name,
            Path(appdir) / "usr" / "bin" / name,
        ])
    app_bin = next((c for c in app_candidates if c.is_file() and c.stat().st_size > min_size), None)

    cfg_candidates = (
        get_config_dir() / "bin" / subdir / name,
        get_config_dir() / "bin" / name,
    )
    cfg_bin = next((c for c in cfg_candidates if c.is_file() and c.stat().st_size > min_size), None)

    # In Linux AppImage (SquashFS read-only mount), sing-box is copied to config dir for setcap.
    # When the AppImage is updated, the config binary becomes stale and we must return the new
    # AppImage binary to trigger grant_tun_capabilities. Once synced, cfg_bin (with cap_net_admin)
    # is returned. On all other platforms (Windows, macOS, non-AppImage Linux), cfg_bin represents
    # a user-configured or custom binary and takes unconditional precedence over app_bin.
    is_linux_appimage = sys.platform.startswith("linux") and bool(
        appdir or (app_bin and "/tmp/.mount_" in str(app_bin))
    )

    if is_linux_appimage and app_bin and cfg_bin:
        return cfg_bin if _files_match(app_bin, cfg_bin) else app_bin

    if cfg_bin:
        return cfg_bin
    if app_bin:
        return app_bin

    found = shutil.which(name)
    if found:
        p = Path(found)
        if p.is_file() and p.stat().st_size > min_size:
            return p
    return None


def _check_usable(path, display_name, version_arg=("version",),
                  min_size: int = MIN_PLAUSIBLE_SIZE) -> CheckResult:
    """Validate that a binary exists, looks real, and answers --version."""
    if path is None:
        return CheckResult(False, f"No {display_name} path given.")
    p = Path(path)
    if not p.is_file():
        return CheckResult(False, f"Not a file: {p}")
    try:
        if p.stat().st_size <= min_size:
            return CheckResult(False, f"Rejected {p}: too small")
    except OSError as e:
        return CheckResult(False, f"Cannot stat {p}: {e}")
    flags = CREATE_NO_WINDOW if sys.platform == "win32" else 0
    for attempt in range(2):
        try:
            proc = subprocess.run(
                [str(p), *version_arg],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=VERSION_ARG_TIMEOUT_S,
                creationflags=flags,
            )
            if proc.returncode == 0:
                return CheckResult(True, "")
            return CheckResult(
                False,
                f"{display_name} version exited with code {proc.returncode}")
        except (subprocess.TimeoutExpired, PermissionError) as e:
            if attempt == 0:
                if isinstance(e, PermissionError):
                    time.sleep(0.5)
                continue
            return CheckResult(False, f"Could not run {p.name}: {e}")
        except (OSError, subprocess.SubprocessError) as e:
            return CheckResult(False, f"Could not run {p.name}: {e}")
    return CheckResult(False, f"Could not run {p.name}")


def needs_xray_bridge(server) -> bool:
    """Return True if the server requires an Xray bridge instead of native sing-box."""
    if server is None:
        return False

    def _val(attr, fallback=""):
        if isinstance(server, dict):
            return server.get(attr, fallback)
        return getattr(server, attr, fallback)

    transport = (_val("transport") or "").lower().strip()
    if transport in ("xhttp", "splithttp", "kcp", "mkcp"):
        return True

    header_type = (_val("header_type") or "").lower().strip()
    if transport == "tcp" and header_type and header_type != "none":
        return True

    proto = _val("protocol")
    if hasattr(proto, "value"):
        proto = proto.value
    proto_str = str(proto).lower().strip() if proto else ""
    if proto_str in ("vless", "vmess", "trojan"):
        pcs = _val("pinned_peer_cert_sha256") or _val("pcs")
        if pcs:
            return True
        pcn = (
            _val("verify_peer_cert_by_name")
            or _val("verifyPeerCertByName")
            or _val("pcn")
            or _val("vcn")
        )
        if pcn:
            return True

    return False