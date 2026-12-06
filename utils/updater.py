"""OTA update check, GitHub Release asset verification, and Windows delta staging."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from utils.platform_utils import (
    get_app_dir,
    get_config_dir,
    get_socksicle_user_agent,
    is_frozen,
    is_windows,
)

log = logging.getLogger(__name__)

GITHUB_RELEASES_API = "https://api.github.com/repos/Socksicle/desktop/releases?per_page=1"
GITHUB_RELEASES_URL = "https://github.com/Socksicle/desktop/releases/"

_CHANNEL_REPOS: dict[str, str] = {
    "stable": "Socksicle/desktop",
    "dev": "Socksicle/desktop-dev",
}

_ALLOWED_GITHUB_HOSTS = frozenset({
    "api.github.com",
    "github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})

_MAX_API_BYTES = 512 * 1024
_MAX_MANIFEST_BYTES = 2 * 1024 * 1024
_MAX_SHA256SUMS_BYTES = 64 * 1024
_MAX_DELTA_ZIP_BYTES = 100 * 1024 * 1024
_CHUNK_SIZE = 64 * 1024

_DELTA_ROOT_FILE_RE = re.compile(r"^(?:socksicle_core|ui|utils)\.[^/\\]+\.pyd$", re.IGNORECASE)


@dataclass(frozen=True)
class ReleaseInfo:
    """Metadata and asset URLs for a GitHub Release."""

    tag_name: str
    html_url: str
    body: str = ""
    delta_zip_url: str | None = None
    delta_zip_name: str | None = None
    manifest_url: str | None = None
    sha256sums_url: str | None = None


def normalize_update_channel(channel: str | None) -> str:
    return "dev" if (channel or "").strip().lower() == "dev" else "stable"


def get_releases_api_url(channel: str = "stable") -> str:
    repo = _CHANNEL_REPOS[normalize_update_channel(channel)]
    return f"https://api.github.com/repos/{repo}/releases?per_page=1"


def get_releases_base_url(channel: str = "stable") -> str:
    repo = _CHANNEL_REPOS[normalize_update_channel(channel)]
    return f"https://github.com/{repo}/releases/"


def format_v(ver: str) -> str:
    clean = (ver or "").strip().lstrip("vV")
    return f"v{clean}" if clean else "v0.0.0"


def parse_semver_tag(tag: str) -> tuple[tuple[int, ...], int, tuple[tuple[int, str], ...]]:
    """Parse tags like 'v0.1.3' or 'v0.1.2-rc.1' for ordering comparisons."""
    s = (tag or "").strip().lstrip("vV")
    core, _, pre = s.partition("-")
    core_nums = tuple(int(x) for x in re.findall(r"\d+", core)) or (0,)
    is_stable = 1 if not pre else 0
    pre_parts: list[tuple[int, str]] = []
    if pre:
        for part in re.split(r"[.\-]", pre):
            if part.isdigit():
                pre_parts.append((0, f"{int(part):09d}"))
            elif part:
                pre_parts.append((1, part.lower()))
    return core_nums, is_stable, tuple(pre_parts)


def is_newer_version(current_ver: str, candidate_tag: str) -> bool:
    if not candidate_tag:
        return False
    return parse_semver_tag(candidate_tag) > parse_semver_tag(current_ver)


def validate_github_url(url: str) -> str:
    """Ensure URL uses HTTPS and points to an allowlisted GitHub host."""
    parsed = urllib.parse.urlsplit((url or "").strip())
    if parsed.scheme != "https":
        raise ValueError(f"Unsupported URL scheme: {parsed.scheme!r}")
    if parsed.username or parsed.password:
        raise ValueError("URL must not contain credentials")
    host = (parsed.hostname or "").lower()
    if host not in _ALLOWED_GITHUB_HOSTS:
        raise ValueError(f"Untrusted host for OTA update: {host!r}")
    return url.strip()


class _SafeRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Validate every redirect target against the GitHub host allowlist."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        abs_url = urllib.parse.urljoin(req.full_url, newurl)
        validate_github_url(abs_url)
        return super().redirect_request(req, fp, code, msg, headers, abs_url)


def _open_github_url(url: str, accept: str, timeout: float = 12.0):
    safe_url = validate_github_url(url)
    opener = urllib.request.build_opener(_SafeRedirectHandler())
    req = urllib.request.Request(
        safe_url,
        headers={
            "Accept": accept,
            "User-Agent": get_socksicle_user_agent(),
        },
    )
    return opener.open(req, timeout=timeout)


def _read_bounded_bytes(url: str, max_bytes: int, accept: str = "application/octet-stream", timeout: float = 12.0) -> bytes:
    with _open_github_url(url, accept=accept, timeout=timeout) as resp:
        chunks: list[bytes] = []
        total = 0
        while True:
            chunk = resp.read(_CHUNK_SIZE)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise ValueError(f"Response exceeded {max_bytes} bytes limit")
            chunks.append(chunk)
        return b"".join(chunks)


def fetch_latest_release(
    channel: str = "stable",
    api_url: str | None = None,
    timeout: float = 8.0,
) -> ReleaseInfo:
    """Fetch the latest GitHub release metadata and optional delta asset URLs."""
    norm_channel = normalize_update_channel(channel)
    resolved_api = api_url or get_releases_api_url(norm_channel)
    base_url = get_releases_base_url(norm_channel)
    raw = _read_bounded_bytes(
        resolved_api,
        max_bytes=_MAX_API_BYTES,
        accept="application/vnd.github+json",
        timeout=timeout,
    )
    data = json.loads(raw.decode("utf-8", errors="replace"))
    rel = data[0] if isinstance(data, list) and data else (data if isinstance(data, dict) else {})
    tag = str(rel.get("tag_name") or "").strip()
    html_url = str(rel.get("html_url") or "").strip()
    if not html_url.startswith(base_url):
        html_url = f"{base_url}latest"
    body = str(rel.get("body") or "").strip()

    delta_zip_url = None
    delta_zip_name = None
    manifest_url = None
    sha256sums_url = None

    for asset in rel.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name = str(asset.get("name") or "").strip()
        dl_url = str(asset.get("browser_download_url") or "").strip()
        if not name or not dl_url:
            continue
        try:
            validate_github_url(dl_url)
        except ValueError:
            continue
        lower = name.lower()
        if lower == "delta-manifest.json":
            manifest_url = dl_url
        elif lower == "sha256sums":
            sha256sums_url = dl_url
        elif lower.endswith(".zip") and "windows-delta" in lower:
            delta_zip_url = dl_url
            delta_zip_name = name

    return ReleaseInfo(
        tag_name=tag,
        html_url=html_url,
        body=body,
        delta_zip_url=delta_zip_url,
        delta_zip_name=delta_zip_name,
        manifest_url=manifest_url,
        sha256sums_url=sha256sums_url,
    )


def can_apply_windows_delta(release: ReleaseInfo, app_dir: Path | None = None) -> bool:
    """Return True when running as a Windows modular frozen build and release has delta assets."""
    if not (is_windows() and is_frozen()):
        return False
    if not (release.delta_zip_url and release.manifest_url):
        return False
    target_dir = app_dir or get_app_dir()
    return any(target_dir.glob("*.pyd"))


def validate_delta_relpath(rel_path: str) -> Path:
    """Validate a relative path from delta-manifest.json or the delta archive."""
    norm = (rel_path or "").strip().replace("\\", "/")
    if not norm or norm.startswith("/") or ":" in norm:
        raise ValueError(f"Unsafe delta path: {rel_path!r}")
    parts = norm.split("/")
    if any(p in ("", ".", "..") for p in parts):
        raise ValueError(f"Path traversal in delta path: {rel_path!r}")

    if len(parts) == 1:
        if parts[0] != "pyproject.toml" and not _DELTA_ROOT_FILE_RE.match(parts[0]):
            raise ValueError(f"Disallowed root file in delta update: {rel_path!r}")
    elif parts[0] not in ("assets", "data"):
        raise ValueError(f"Disallowed directory in delta update: {rel_path!r}")

    return Path(*parts)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(_CHUNK_SIZE)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _parse_sha256sums(raw_text: str) -> dict[str, str]:
    sums: dict[str, str] = {}
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        parts = line.split(None, 1)
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            fname = parts[1].lstrip("* ").strip()
            sums[fname] = parts[0].lower()
    return sums


def download_and_stage_delta(
    release: ReleaseInfo,
    app_dir: Path | None = None,
    stage_root: Path | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Download delta-manifest.json and delta zip, verify SHA-256, and stage changed files."""
    if not release.manifest_url or not release.delta_zip_url:
        raise ValueError("Release does not include Windows delta update assets")

    target_app_dir = (app_dir or get_app_dir()).resolve()
    ota_root = (stage_root or (get_config_dir() / "ota")).resolve()
    stage_dir = ota_root / "stage"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)
    zip_path = ota_root / "delta_update.zip"

    manifest_raw = _read_bounded_bytes(
        release.manifest_url,
        max_bytes=_MAX_MANIFEST_BYTES,
        accept="application/json",
    )
    manifest = json.loads(manifest_raw.decode("utf-8"))
    entries = manifest.get("files")
    if not isinstance(entries, list) or not entries:
        raise ValueError("Invalid or empty delta-manifest.json")

    expected_files: dict[Path, tuple[int, str]] = {}
    needed_files: set[Path] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            raise ValueError("Malformed manifest entry")
        rel = validate_delta_relpath(str(entry.get("path") or ""))
        size = int(entry.get("size", -1))
        sha256 = str(entry.get("sha256") or "").strip().lower()
        if size < 0 or not re.fullmatch(r"[0-9a-f]{64}", sha256):
            raise ValueError(f"Invalid size or sha256 for {rel}")
        expected_files[rel] = (size, sha256)

        local_file = target_app_dir / rel
        if not local_file.is_file() or _sha256_file(local_file) != sha256:
            needed_files.add(rel)

    if not needed_files:
        return stage_dir

    expected_zip_sha: str | None = None
    if release.sha256sums_url and release.delta_zip_name:
        sums_raw = _read_bounded_bytes(
            release.sha256sums_url,
            max_bytes=_MAX_SHA256SUMS_BYTES,
            accept="text/plain",
        ).decode("utf-8", errors="replace")
        sums_map = _parse_sha256sums(sums_raw)
        expected_zip_sha = sums_map.get(release.delta_zip_name)

    with _open_github_url(release.delta_zip_url, accept="application/octet-stream", timeout=30.0) as resp:
        total_header = resp.headers.get("Content-Length")
        total_bytes = int(total_header) if total_header and total_header.isdigit() else 0
        downloaded = 0
        h_zip = hashlib.sha256()
        with zip_path.open("wb") as out:
            while True:
                chunk = resp.read(_CHUNK_SIZE)
                if not chunk:
                    break
                downloaded += len(chunk)
                if downloaded > _MAX_DELTA_ZIP_BYTES:
                    raise ValueError("Delta archive exceeded maximum allowed size")
                out.write(chunk)
                h_zip.update(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total_bytes)

    if expected_zip_sha and h_zip.hexdigest().lower() != expected_zip_sha:
        zip_path.unlink(missing_ok=True)
        raise ValueError("Delta archive SHA-256 verification failed")

    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            archive_members: dict[Path, zipfile.ZipInfo] = {}
            for info in zf.infolist():
                if info.is_dir():
                    continue
                if info.filename.replace("\\", "/").lstrip("/") == "delta-manifest.json":
                    continue
                rel = validate_delta_relpath(info.filename)
                archive_members[rel] = info

            for rel in needed_files:
                member_info = archive_members.get(rel)
                if member_info is None:
                    raise ValueError(f"Missing expected file in delta archive: {rel}")
                exp_size, exp_sha = expected_files[rel]
                if member_info.file_size != exp_size:
                    raise ValueError(f"Size mismatch for {rel} in delta archive")

                dest = (stage_dir / rel).resolve()
                if not dest.is_relative_to(stage_dir):
                    raise ValueError(f"Unsafe staging destination: {dest}")
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member_info, "r") as src, dest.open("wb") as dst:
                    shutil.copyfileobj(src, dst, _CHUNK_SIZE)
                if _sha256_file(dest) != exp_sha:
                    raise ValueError(f"SHA-256 mismatch after extracting {rel}")
    finally:
        zip_path.unlink(missing_ok=True)

    return stage_dir


def launch_windows_delta_apply_and_restart(
    stage_dir: Path,
    app_dir: Path,
    exe_path: Path,
    pid: int | None = None,
) -> None:
    """Spawn a detached PowerShell helper to replace locked .pyd files after exit and relaunch."""
    target_pid = int(pid if pid is not None else os.getpid())
    script_path = stage_dir.parent / "apply_ota.ps1"
    ps_script = (
        f"$pidToWait = {target_pid}\n"
        "$deadline = (Get-Date).AddSeconds(20)\n"
        "while ((Get-Date) -lt $deadline) {\n"
        "  if (-not (Get-Process -Id $pidToWait -ErrorAction SilentlyContinue)) { break }\n"
        "  Start-Sleep -Milliseconds 200\n"
        "}\n"
        f"$src = '{str(stage_dir.resolve()).replace(chr(39), chr(39)*2)}'\n"
        f"$dst = '{str(app_dir.resolve()).replace(chr(39), chr(39)*2)}'\n"
        f"$exe = '{str(exe_path.resolve()).replace(chr(39), chr(39)*2)}'\n"
        "if (Test-Path $src) {\n"
        "  Copy-Item -Path (Join-Path $src '*') -Destination $dst -Recurse -Force\n"
        "  Remove-Item -Path $src -Recurse -Force -ErrorAction SilentlyContinue\n"
        "}\n"
        "Start-Process -FilePath $exe\n"
    )
    script_path.write_text(ps_script, encoding="utf-8")

    creationflags = (
        getattr(subprocess, "CREATE_NO_WINDOW", 0)
        | getattr(subprocess, "DETACHED_PROCESS", 0)
    )
    subprocess.Popen(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-WindowStyle",
            "Hidden",
            "-File",
            str(script_path),
        ],
        close_fds=True,
        creationflags=creationflags,
    )


def can_apply_git_update(app_dir: Path | None = None) -> bool:
    """Return True when running from source inside a git checkout with git available."""
    if is_frozen():
        return False
    target_dir = app_dir or get_app_dir()
    return (target_dir / ".git").exists() and shutil.which("git") is not None


def apply_git_update(channel: str = "stable", app_dir: Path | None = None) -> None:
    """Fast-forward local git checkout from the selected channel repository."""
    target_dir = (app_dir or get_app_dir()).resolve()
    repo = _CHANNEL_REPOS[normalize_update_channel(channel)]
    repo_url = f"https://github.com/{repo}.git"
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if is_windows() else 0

    proc = subprocess.run(
        ["git", "pull", "--ff-only", repo_url, "main"],
        cwd=str(target_dir),
        capture_output=True,
        text=True,
        timeout=60,
        creationflags=creationflags,
    )
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"git exited with {proc.returncode}").strip()
        raise RuntimeError(detail)


def restart_source_app(app_dir: Path | None = None) -> None:
    """Relaunch main.py in the current Python interpreter after a source update."""
    import sys

    target_dir = (app_dir or get_app_dir()).resolve()
    main_py = target_dir / "main.py"
    creationflags = getattr(subprocess, "DETACHED_PROCESS", 0) if is_windows() else 0
    subprocess.Popen(
        [sys.executable, str(main_py), *sys.argv[1:]],
        cwd=str(target_dir),
        close_fds=True,
        creationflags=creationflags,
    )
