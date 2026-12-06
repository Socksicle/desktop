#!/usr/bin/env bash
# Install or update the user-local Socksicle AppImage.
set -euo pipefail

REPO="Socksicle/desktop"
BIN_DIR="${HOME}/.local/bin"
DATA_HOME="${XDG_DATA_HOME:-${HOME}/.local/share}"
[[ "$DATA_HOME" == /* ]] || DATA_HOME="${HOME}/.local/share"
DATA_DIR="${DATA_HOME}/socksicle"
DESKTOP_DIR="${DATA_HOME}/applications"
ICON_DIR="${DATA_HOME}/icons/hicolor/scalable/apps"
VERSION_FILE="${DATA_DIR}/version"
VARIANT_FILE="${DATA_DIR}/variant"
TMP_DIR="$(mktemp -d)"
TMP_TARGET=""
BAR_ACTIVE=0
MODE="auto"
WANTED_VERSION=""
WANTED_VARIANT=""
NO_TUI=0
ALLOW_INSECURE=0
INTERACTIVE=0
CURL_OPTS=(--proto '=https' --proto-redir '=https')

if [[ -t 2 && -z "${NO_COLOR:-}" ]]; then
  C_ACCENT=$'\033[36m'
  C_OK=$'\033[32m'
  C_WARN=$'\033[33m'
  C_ERR=$'\033[31m'
  C_RESET=$'\033[0m'
else
  C_ACCENT="" C_OK="" C_WARN="" C_ERR="" C_RESET=""
fi

cleanup() {
  if (( BAR_ACTIVE == 1 )); then
    printf '\r\033[2K' >&2
  fi
  [[ -z "$TMP_TARGET" ]] || rm -f -- "$TMP_TARGET"
  rm -rf -- "$TMP_DIR"
}
trap cleanup EXIT

info() {
  printf '%s==>%s %s\n' "$C_ACCENT" "$C_RESET" "$*" >&2
}

warn() {
  printf '%sWarning:%s %s\n' "$C_WARN" "$C_RESET" "$*" >&2
}

die() {
  printf '%sError:%s %s\n' "$C_ERR" "$C_RESET" "$*" >&2
  exit 1
}

usage() {
  cat <<'EOF'
Usage: install.sh [options]

Options:
  --version=TAG       Install a release tag (for example v0.1.2)
  --variant=NAME      Package edition: standard, without-xray, or source
  --source            Install from source (distro-native Python/Qt, most stable on Linux)
  --bindir=PATH       Install directory (default: ~/.local/bin)
  --update            Update an existing installation to the latest release
  --reinstall         Reinstall the current version
  --uninstall         Remove the user-local installation
  --no-tui            Do not ask interactive questions
  --insecure          Disable TLS verification (not recommended)
  --help              Show this help
EOF
}

parse_args() {
  while (( $# > 0 )); do
    case "$1" in
      --version=*) WANTED_VERSION="${1#*=}" ;;
      --variant=*) WANTED_VARIANT="${1#*=}" ;;
      --source) WANTED_VARIANT="source" ;;
      --bindir=*) BIN_DIR="${1#*=}" ;;
      --update) MODE="update" ;;
      --reinstall) MODE="reinstall" ;;
      --uninstall) MODE="uninstall" ;;
      --no-tui) NO_TUI=1 ;;
      --insecure) ALLOW_INSECURE=1 ;;
      --help) usage; exit 0 ;;
      *)
        printf 'Unknown option: %s\n\n' "$1" >&2
        usage >&2
        exit 2
        ;;
    esac
    shift
  done

  [[ "$BIN_DIR" == /* ]] || die "--bindir must be an absolute path"
  [[ -n "$BIN_DIR" ]] || die "--bindir must not be empty"
  [[ "$BIN_DIR" != *$'\n'* && "$BIN_DIR" != *$'\r'* \
    && "$BIN_DIR" != *'"'* && "$BIN_DIR" != *'\\'* \
    && "$BIN_DIR" != *'%'* ]] \
    || die "--bindir contains characters unsupported by desktop entries"

  case "$WANTED_VARIANT" in
    default|xray|with-xray) WANTED_VARIANT="standard" ;;
    without-xray|noxray) WANTED_VARIANT="without-xray" ;;
    ""|standard|without-xray|source) ;;
    *) die "Unknown variant '${WANTED_VARIANT}' (expected standard, without-xray, or source)" ;;
  esac
}

installed_version() {
  if [[ -x "${BIN_DIR}/socksicle" && -s "$VERSION_FILE" ]]; then
    cat -- "$VERSION_FILE"
  fi
}

installed_variant() {
  case "$(cat -- "$VARIANT_FILE" 2>/dev/null || true)" in
    source) printf 'source\n' ;;
    without-xray|noxray) printf 'without-xray\n' ;;
    *) printf 'standard\n' ;;
  esac
}

normalize_tag() {
  local tag="$1"
  [[ "$tag" == v* ]] || tag="v${tag}"
  [[ "$tag" =~ ^v[0-9][0-9A-Za-z._-]*$ ]] || return 1
  printf '%s\n' "$tag"
}

latest_tag() {
  local url tag
  url="$(curl -fsSL "${CURL_OPTS[@]}" --connect-timeout 15 --max-time 30 \
    -o /dev/null -w '%{url_effective}' \
    "https://github.com/${REPO}/releases/latest")" || return 1
  url="${url%/}"
  [[ "$url" == */releases/tag/* ]] || return 1
  tag="${url##*/}"
  normalize_tag "$tag"
}

human_size() {
  local b=$1
  if (( b >= 1073741824 )); then
    printf '%d.%d GiB' $(( b / 1073741824 )) $(( b % 1073741824 * 10 / 1073741824 ))
  elif (( b >= 1048576 )); then
    printf '%d.%d MiB' $(( b / 1048576 )) $(( b % 1048576 * 10 / 1048576 ))
  elif (( b >= 1024 )); then
    printf '%d.%d KiB' $(( b / 1024 )) $(( b % 1024 * 10 / 1024 ))
  else
    printf '%d B' "$b"
  fi
}

last_content_length() {
  awk 'tolower($1) == "content-length:" { sub(/\r$/, "", $2); len = $2 } END { print len + 0 }' "$1" 2>/dev/null || echo 0
}

download() {
  local url="$1" dest="$2" label="$3"
  info "Downloading ${label}"

  if [[ ! -t 2 || "${TERM:-}" == "dumb" ]]; then
    curl -fL --connect-timeout 15 --max-time 300 -sS \
      "${CURL_OPTS[@]}" -o "$dest" "$url" || die "Download failed: ${label}"
    [[ -s "$dest" ]] || die "Downloaded file is empty: ${label}"
    return
  fi

  local headers="${TMP_DIR}/download.headers" pid cur=0 total=0 start now elapsed speed frame=0
  local cols width pct filled empty bar_filled bar_empty sizes total_text speed_text
  local frames=(⠋ ⠙ ⠹ ⠸ ⠼ ⠴ ⠦ ⠧ ⠇ ⠏)
  : > "$headers"

  cols=$(tput cols 2>/dev/null || echo 80)
  [[ "$cols" =~ ^[0-9]+$ ]] || cols=80
  if (( cols < 40 )); then cols=40; fi

  curl -fL --connect-timeout 15 --max-time 300 -sS -D "$headers" \
    "${CURL_OPTS[@]}" -o "$dest" "$url" &
  pid=$!
  BAR_ACTIVE=1
  start=$(date +%s%N)

  while kill -0 "$pid" 2>/dev/null; do
    cur=$(stat -c%s "$dest" 2>/dev/null || echo 0)
    total=$(last_content_length "$headers")
    if (( total < cur )); then total=0; fi
    now=$(date +%s%N)
    elapsed=$(( (now - start) / 1000000 ))
    if (( elapsed <= 0 )); then elapsed=1; fi
    speed=$(( cur * 1000 / elapsed ))

    if (( total > 0 )); then
      pct=$(( cur * 100 / total ))
      if (( pct > 100 )); then pct=100; fi
      total_text="$(human_size "$total")"
      sizes="$(human_size "$cur")/${total_text}"
      speed_text="$(human_size "$speed")/s"
      width=$(( cols - 28 - ${#total_text} * 2 ))
      if (( width < 10 )); then width=10; elif (( width > 40 )); then width=40; fi
      filled=$(( width * pct / 100 ))
      empty=$(( width - filled ))
      printf -v bar_filled '%*s' "$filled" ''
      printf -v bar_empty '%*s' "$empty" ''
      printf '\r\033[2K  %s%s%s%s%s %3d%%  %s  %s' \
        "$C_ACCENT" "${bar_filled// /█}" "$C_RESET" "${bar_empty// /░}" "$C_RESET" \
        "$pct" "$sizes" "$speed_text" >&2
    elif (( cur > 0 )); then
      printf '\r\033[2K  %s%s%s %s  %s/s' \
        "$C_ACCENT" "${frames[$((frame % 10))]}" "$C_RESET" \
        "$(human_size "$cur")" "$(human_size "$speed")" >&2
    fi
    frame=$((frame + 1))
    sleep 0.1
  done

  BAR_ACTIVE=0
  if wait "$pid"; then
    cur=$(stat -c%s "$dest" 2>/dev/null || echo 0)
    total=$(last_content_length "$headers")
    if (( cur > 0 && total > 0 )); then
      total_text="$(human_size "$total")"
      width=$(( cols - 28 - ${#total_text} * 2 ))
      if (( width < 10 )); then width=10; elif (( width > 40 )); then width=40; fi
      printf -v bar_filled '%*s' "$width" ''
      printf '\r\033[2K  %s%s%s 100%%  %s\n' \
        "$C_OK" "${bar_filled// /█}" "$C_RESET" "$(human_size "$cur")" >&2
    else
      printf '\r\033[2K' >&2
    fi
  else
    printf '\r\033[2K' >&2
    die "Download failed: ${label}"
  fi
  [[ -s "$dest" ]] || die "Downloaded file is empty: ${label}"
}

verify_checksum() {
  local file="$1" sums="$2" name="$3" expected actual
  expected="$(awk -v name="$name" '$2 == name { print $1; exit }' "$sums")"
  [[ "$expected" =~ ^[[:xdigit:]]{64}$ ]] \
    || die "No valid SHA-256 entry for ${name}"
  actual="$(sha256sum -- "$file" | awk '{ print $1 }')"
  [[ "$actual" == "$expected" ]] || die "SHA-256 verification failed for ${name}"
  info "SHA-256 verified"
}

install_app() {
  local tag="$1" variant="$2" version="${1#v}"
  local asset base_url file sums icon target desktop_tmp

  case "$variant" in
    standard) asset="Socksicle-${version}-x86_64.AppImage" ;;
    without-xray) asset="Socksicle-${version}-Without-Xray-x86_64.AppImage" ;;
  esac
  base_url="https://github.com/${REPO}/releases/download/${tag}"
  file="${TMP_DIR}/${asset}"
  sums="${TMP_DIR}/SHA256SUMS"
  icon="${TMP_DIR}/squashfs-root/socksicle.svg"
  target="${BIN_DIR}/socksicle"

  info "Socksicle ${tag} (${variant})"
  download "${base_url}/${asset}" "$file" "$asset"
  download "${base_url}/SHA256SUMS" "$sums" "SHA256SUMS"
  verify_checksum "$file" "$sums" "$asset"

  info "Reading application icon"
  if ! (cd "$TMP_DIR" && "$file" --appimage-extract socksicle.svg >/dev/null 2>&1) \
    || [[ ! -s "$icon" ]]; then
    die "Could not extract the application icon from the AppImage"
  fi

  [[ ! -d "$target" ]] || die "${target} is a directory"
  mkdir -p "$BIN_DIR" "$DESKTOP_DIR" "$ICON_DIR" "$DATA_DIR"
  TMP_TARGET="$(mktemp "${BIN_DIR}/.socksicle.XXXXXX")"
  install -m 0755 "$file" "$TMP_TARGET"
  mv -f -- "$TMP_TARGET" "$target"
  TMP_TARGET=""
  install -m 0644 "$icon" "${ICON_DIR}/socksicle.svg"

  desktop_tmp="${TMP_DIR}/socksicle.desktop"
  cat > "$desktop_tmp" <<EOF
[Desktop Entry]
Name=Socksicle
Comment=Desktop proxy client
Exec="${target}"
Icon=socksicle
Type=Application
Categories=Network;Security;X-Proxy;
Terminal=false
EOF
  install -m 0644 "$desktop_tmp" "${DESKTOP_DIR}/socksicle.desktop"

  printf '%s\n' "$tag" > "$VERSION_FILE"
  printf '%s\n' "$variant" > "$VARIANT_FILE"
  info "Installed to ${target}"
}

install_source() {
  local tag="$1"
  local source_dir="${DATA_DIR}/source"
  local venv_dir="${DATA_DIR}/venv"
  local target="${BIN_DIR}/socksicle"
  local config_dir="${XDG_CONFIG_HOME:-${HOME}/.config}/socksicle"
  local desktop_tmp

  command -v git >/dev/null 2>&1 || die "git is required for source installation (install with your package manager)"
  command -v python3 >/dev/null 2>&1 || die "python3 is required for source installation"
  if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    die "Python 3.10 or newer is required for source installation (found: $(python3 --version 2>&1))"
  fi

  info "Installing Socksicle ${tag} from source (native Python/Qt environment)"

  mkdir -p "$BIN_DIR" "$DESKTOP_DIR" "$ICON_DIR" "$DATA_DIR" "${config_dir}/bin/singbox"

  if [[ -d "${source_dir}/.git" ]]; then
    info "Updating source repository in ${source_dir}"
    git -C "$source_dir" fetch --tags -q 2>/dev/null || true
  else
    info "Cloning repository into ${source_dir}"
    rm -rf -- "$source_dir"
    git clone "https://github.com/${REPO}.git" "$source_dir" \
      || die "Failed to clone repository from https://github.com/${REPO}.git"
  fi

  info "Checking out ${tag}"
  git -C "$source_dir" checkout -q "$tag" 2>/dev/null \
    || git -C "$source_dir" checkout -q "tags/${tag}" 2>/dev/null \
    || git -C "$source_dir" checkout -q main 2>/dev/null \
    || die "Failed to checkout ${tag}"

  if [[ ! -x "${venv_dir}/bin/python" ]]; then
    info "Creating Python virtual environment in ${venv_dir}"
    python3 -m venv "$venv_dir" \
      || die "Failed to create virtual environment. Ensure python3-venv is installed (e.g. sudo apt install python3-venv)."
  fi

  info "Installing Socksicle dependencies"
  "${venv_dir}/bin/python" -m pip install --quiet --upgrade pip 2>/dev/null || true
  "${venv_dir}/bin/pip" install --quiet -e "$source_dir" \
    || die "Failed to install Python dependencies from source"

  # Verify or provision sing-box core binary
  if command -v sing-box >/dev/null 2>&1; then
    info "Found system sing-box: $(command -v sing-box)"
  elif [[ -x "${config_dir}/bin/singbox/sing-box" ]]; then
    info "Found sing-box in ${config_dir}/bin/singbox/sing-box"
  elif [[ -x "${source_dir}/bin/singbox/sing-box" ]]; then
    info "Found sing-box in ${source_dir}/bin/singbox/sing-box"
  else
    info "Fetching sing-box core binary"
    local sb_tag sb_ver sb_tar sb_url sb_tmp
    sb_tag="$(curl -fsSL "${CURL_OPTS[@]}" --connect-timeout 15 --max-time 30 \
      -o /dev/null -w '%{url_effective}' \
      "https://github.com/SagerNet/sing-box/releases/latest" 2>/dev/null || true)"
    sb_tag="${sb_tag##*/}"
    if [[ -n "$sb_tag" && "$sb_tag" == v* ]]; then
      sb_ver="${sb_tag#v}"
      sb_tar="sing-box-${sb_ver}-linux-amd64.tar.gz"
      sb_url="https://github.com/SagerNet/sing-box/releases/download/${sb_tag}/${sb_tar}"
      sb_tmp="${TMP_DIR}/${sb_tar}"
      if download "$sb_url" "$sb_tmp" "sing-box ${sb_tag}"; then
        tar -xzf "$sb_tmp" --strip-components=1 -C "${config_dir}/bin/singbox" "sing-box-${sb_ver}-linux-amd64/sing-box" 2>/dev/null \
          || tar -xzf "$sb_tmp" -C "${config_dir}/bin/singbox" 2>/dev/null || true
        chmod 0755 "${config_dir}/bin/singbox/sing-box" 2>/dev/null || true
      fi
    fi
    if [[ -x "${config_dir}/bin/singbox/sing-box" ]]; then
      info "sing-box core installed to ${config_dir}/bin/singbox/sing-box"
    else
      warn "sing-box core not found. Place sing-box binary in ~/.config/socksicle/bin/singbox/ or your PATH"
    fi
  fi

  [[ ! -d "$target" ]] || die "${target} is a directory"
  TMP_TARGET="$(mktemp "${BIN_DIR}/.socksicle.XXXXXX")"
  cat > "$TMP_TARGET" <<EOF
#!/usr/bin/env bash
exec "${venv_dir}/bin/python" "${source_dir}/main.py" "\$@"
EOF
  chmod 0755 "$TMP_TARGET"
  mv -f -- "$TMP_TARGET" "$target"
  TMP_TARGET=""

  if [[ -f "${source_dir}/icon.svg" ]]; then
    install -m 0644 "${source_dir}/icon.svg" "${ICON_DIR}/socksicle.svg"
  fi

  desktop_tmp="${TMP_DIR}/socksicle.desktop"
  cat > "$desktop_tmp" <<EOF
[Desktop Entry]
Name=Socksicle
Comment=Desktop proxy client
Exec="${target}"
Icon=socksicle
Type=Application
Categories=Network;Security;X-Proxy;
Terminal=false
EOF
  install -m 0644 "$desktop_tmp" "${DESKTOP_DIR}/socksicle.desktop"

  printf '%s\n' "$tag" > "$VERSION_FILE"
  printf 'source\n' > "$VARIANT_FILE"
  info "Installed source build to ${target}"
}

uninstall() {
  local removed=0 path
  for path in \
    "${BIN_DIR}/socksicle" \
    "${DESKTOP_DIR}/socksicle.desktop" \
    "${ICON_DIR}/socksicle.svg" \
    "$VERSION_FILE" \
    "$VARIANT_FILE" \
    "${DATA_DIR}/source" \
    "${DATA_DIR}/venv"; do
    if [[ -e "$path" || -L "$path" ]]; then
      rm -rf -- "$path"
      removed=1
    fi
  done
  rmdir -- "$DATA_DIR" 2>/dev/null || true
  if (( removed )); then
    info "Socksicle removed"
  else
    info "Socksicle is not installed"
  fi
}

read_choice() {
  local prompt="$1" answer
  [[ -r /dev/tty && -t 2 ]] || return 1
  printf '%s' "$prompt" >&2
  IFS= read -r answer </dev/tty || return 1
  printf '%s\n' "$answer"
}

interactive_menu() {
  local current="$1" answer
  printf '\n◆ Socksicle\n\n'
  if [[ -n "$current" ]]; then
    printf 'Installed version: %s\n' "$current"
    answer="$(read_choice '[1] Update  [2] Reinstall  [3] Uninstall  [q] Quit: ')" || return 1
    case "$answer" in
      1) MODE="update" ;;
      2) MODE="reinstall" ;;
      3) MODE="uninstall" ;;
      *) return 1 ;;
    esac
  else
    answer="$(read_choice '[1] Install  [2] Choose version  [q] Quit: ')" || return 1
    case "$answer" in
      1) MODE="install" ;;
      2) MODE="version" ;;
      *) return 1 ;;
    esac
  fi
}

choose_variant() {
  local current="$1" answer
  [[ -z "$WANTED_VARIANT" ]] || return 0
  if [[ -n "$current" ]]; then
    WANTED_VARIANT="$(installed_variant)"
    return 0
  fi
  WANTED_VARIANT="standard"
  (( INTERACTIVE )) || return 0

  printf '\nInstallation method:\n  [1] Standard AppImage (Prebuilt with sing-box & Xray)\n  [2] Without Xray AppImage (sing-box only)\n  [3] From source (Python venv, most stable on Linux)\n' >&2
  answer="$(read_choice "Select [1]: ")" || return 0
  case "$answer" in
    2) WANTED_VARIANT="without-xray" ;;
    3) WANTED_VARIANT="source" ;;
    ""|1) ;;
    *) die "Invalid choice: ${answer}" ;;
  esac
}

main() {
  local current="" tag
  parse_args "$@"

  if (( ALLOW_INSECURE )); then
    CURL_OPTS+=(-k)
    warn "TLS verification is disabled"
  fi

  if [[ "$MODE" == "uninstall" ]]; then
    uninstall
    return
  fi

  command -v curl >/dev/null 2>&1 || die "curl is required"
  command -v sha256sum >/dev/null 2>&1 || die "sha256sum is required"
  [[ "$(uname -m)" == "x86_64" ]] \
    || die "Only x86_64 builds are available (detected: $(uname -m))"

  current="$(installed_version)"
  if [[ "$NO_TUI" -eq 0 && -r /dev/tty && -t 2 ]]; then
    INTERACTIVE=1
  fi
  if [[ "$MODE" == "auto" && "$INTERACTIVE" -eq 1 \
    && -z "$WANTED_VERSION" && -z "$WANTED_VARIANT" ]]; then
    interactive_menu "$current" || return 0
  fi

  if [[ "$MODE" == "update" && -z "$current" ]]; then
    die "Socksicle is not installed in ${BIN_DIR}"
  fi
  if [[ "$MODE" == "reinstall" && -z "$current" && -z "$WANTED_VERSION" ]]; then
    die "Socksicle is not installed in ${BIN_DIR}"
  fi

  if [[ "$MODE" == "version" ]]; then
    WANTED_VERSION="$(read_choice 'Release tag (for example v0.1.2): ')" \
      || die "No terminal available; use --version=TAG"
  fi
  if [[ -n "$WANTED_VERSION" ]]; then
    tag="$(normalize_tag "$WANTED_VERSION")" || die "Invalid release tag"
  elif [[ "$MODE" == "reinstall" ]]; then
    tag="$current"
  else
    info "Checking latest release"
    tag="$(latest_tag)" || die "Could not determine the latest release"
  fi

  if [[ "$MODE" == "update" && "$current" == "$tag" ]]; then
    info "Socksicle ${tag} is already installed"
    return
  fi

  choose_variant "$current"
  if [[ "$WANTED_VARIANT" == "source" ]]; then
    install_source "$tag"
  else
    install_app "$tag" "$WANTED_VARIANT"
  fi
}

main "$@"
