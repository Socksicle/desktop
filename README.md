<div align="center"> <img src="icon.svg" width="88" height="88" alt="Socksicle Logo">
  <h1>Socksicle</h1>
<p>
    <a href="https://github.com/Socksicle/desktop/releases"><img src="https://img.shields.io/github/v/release/Socksicle/desktop?include_prereleases&style=flat-square&label=release&labelColor=1D1B20&color=6750A4" alt="Release"></a>
    <a href="https://github.com/Socksicle/desktop/releases"><img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-6750A4?style=flat-square&labelColor=1D1B20" alt="Platform"></a>
    <a href="https://github.com/Socksicle/desktop/actions/workflows/test.yml"><img src="https://img.shields.io/github/actions/workflow/status/Socksicle/desktop/test.yml?branch=main&style=flat-square&label=tests&labelColor=1D1B20" alt="Tests"></a>
  <a href="https://github.com/Socksicle/desktop/releases"><img src="https://img.shields.io/badge/status-beta-EAB308?style=flat-square&labelColor=1D1B20" alt="Status: Beta"></a>
    <a href="LICENSE"><img src="https://img.shields.io/github/license/Socksicle/desktop?style=flat-square&labelColor=1D1B20&color=6750A4" alt="License"></a>
    <a href="https://t.me/iwtsddev"><img src="https://img.shields.io/badge/Telegram-%40iwtsddev-26A5E4?style=flat-square&logo=telegram&logoColor=white&labelColor=1D1B20" alt="Telegram"></a>
</p>
 
[English](README.md) · [Русский](README_ru.md) · [简体中文](README_zh.md)

Socksicle is a desktop proxy client for Windows and Linux with a Material 3 interface.

<br>

| Main window | Settings | About |
|:---:|:---:|:---:|
| <img src="assets/readme/main.png" width="260" alt="Socksicle main window"> | <img src="assets/readme/settings.png" width="260" alt="Socksicle settings screen"> | <img src="assets/readme/about.png" width="260" alt="Socksicle about screen"> |

 </div>

## Features

- **Protocols:** Shadowsocks (with SIP003 plugins), VLESS, VMess, Hysteria 2, Trojan, TUIC, AnyTLS, SOCKS5, HTTP/HTTPS, and SSH.
- **Routing:** Rules by application, domain, and IP/CIDR, plus routing profiles.
- **Cores:** sing-box and Xray (fully automatic selection: sing-box + transparent Xray bridge).
- **Modes:** Local SOCKS5/HTTP proxy, system-wide TUN, and LAN Proxy Gateway (with optional auth & QR code).
- **Subscriptions:** HTTPS, Base64, and SIP008 import with automatic updates.
- **Security:** SSRF protection and safe redirects.
- **Extras:** latency checks, system tray, and light/dark themes.

> Subscriptions require HTTPS and are protected against unsafe destinations, redirects, oversized responses, and timeouts. See [Security](SECURITY.md) for vulnerability reporting and local-data details.

## Protocol support

| Protocol | Testing status |
|---|---|
| Shadowsocks | Tested |
| VLESS | Tested (including XHTTP) |
| VMess | Not tested |
| Hysteria 2 | Tested |
| Trojan | Not tested |
| TUIC | Not tested |
| AnyTLS | Not tested |
| SOCKS (4/4a/5) | Not tested |
| HTTP / HTTPS | Not tested |
| SSH | Not tested |

## Download and Install

Download the latest packages from [GitHub Releases](https://github.com/Socksicle/desktop/releases). Native packages currently target x86-64.

### Linux

Install using the official installer:

**AppImage**
```bash
curl -fsSL https://iwtsd.online/socksicle/get | bash
```

**Install from source (recommended)**
```bash
curl -fsSL https://iwtsd.online/socksicle/get | bash -s -- --source
```

The source installer uses system Python and Qt libraries, creates an isolated virtual environment, installs the required core, and configures desktop integration.

You can also manually download and run an AppImage or extract a `.tar.xz` archive from GitHub Releases.

See [`packaging/linux/install.sh`](packaging/linux/install.sh) before running the installer. Linux TUN mode may request Polkit authorization to grant network capabilities to the core.

### Windows

Download and run `Socksicle-Setup-<version>-x64.exe`, or use a portable ZIP archive.

TUN mode requires administrator authorization and the bundled Wintun driver.

### Release Editions

| Edition | Included cores | 
|---|---|
| Standard | `sing-box`, Xray |
| Without-Xray | `sing-box` |
| Coreless | None |

The Standard edition bundles both `sing-box` and Xray, providing out-of-the-box support for all transports (including VLESS XHTTP). The Without-Xray edition includes only `sing-box` for users who do not require Xray. Coreless packages require compatible cores in `bin/` or on `PATH`.

Linux releases include all three editions as AppImage and `.tar.xz`. Windows releases provide Standard and Without-Xray installers, plus all three portable editions.

## Quick Start

1. Launch Socksicle and add a server using a supported link or HTTPS subscription.
2. Select a server and connection mode:
   - **SOCKS5:** local proxy at `127.0.0.1:1080` (or configured port).
   - **TUN:** routes system traffic through the proxy. Requires platform-specific permissions and may conflict with other VPN or firewall software.
3. Connect.

## Run from Source

**Requirements:** Python 3.10+, Qt system libraries (Linux), and compatible proxy core binaries.

```bash
git clone https://github.com/Socksicle/desktop.git
cd desktop
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python main.py
```

On Windows PowerShell, activate the environment with:

```powershell
.venv\Scripts\Activate.ps1
```

### Proxy Cores

Place compatible binaries in `bin/`, your system `PATH`, or the per-user configuration directory.

| Core | Required version / files |
|---|---|
| sing-box | 1.14 or newer |
| Xray | 26 or newer |
| Wintun | `wintun.dll` (Windows TUN) |

User configuration directories:
- **Windows:** `%APPDATA%\socksicle\bin\`
- **Linux:** `~/.config/socksicle/bin/`

Expected directory structure:

```text
bin/
├── singbox/
│   ├── sing-box
│   ├── sing-box.exe
│   └── wintun.dll
└── xray/
    ├── xray
    └── xray.exe
```

### Command-line Options

- `--minimized`, `-m`: start minimized to the system tray.
- `--debug`: enable full sing-box debug logging.
## Configuration and logs

| Platform | Configuration | Logs |
|---|---|---|
| Windows | `%APPDATA%\socksicle\` | `%LOCALAPPDATA%\socksicle\logs\` |
| Linux | `$XDG_CONFIG_HOME/socksicle/` (default `~/.config/socksicle/`) | `logs/` inside the configuration directory |

Settings, server profiles, and subscription data are stored locally. Some credential fields are encrypted at rest with AES-GCM, but the encryption key is bundled with the application; this is not a secure vault and does not protect data from someone who can access the same account or application files. Exported profiles may contain credentials in plaintext. Protect your configuration directory and exports accordingly.

## Known Issues

- **TUN:** Behavior depends on OS firewall, routing, and other VPN software. After an interrupted session, verify your network state before assuming protection is active.
- **VLESS XHTTP:** Requires the Xray core.
- **macOS:** Not supported.

## Help and Contributing

- **Issues:** [Report bugs or request features](https://github.com/Socksicle/desktop/issues).
- **Contributing:** See [CONTRIBUTING.md](CONTRIBUTING.md) for setup and contribution guidelines.
- **Security:** Report vulnerabilities privately via [SECURITY.md](SECURITY.md).
- **Community:** [Telegram](https://t.me/iwtsddev).

## License

Socksicle is licensed under [MIT](LICENSE). Third-party components retain their respective licenses.
