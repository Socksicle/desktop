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

Socksicle 是一款适用于 Windows 和 Linux 的 Material 3 设计风格桌面代理客户端。

<br>

| 主界面 | 设置 | 关于 |
|:---:|:---:|:---:|
| <img src="assets/readme/main.png" width="260" alt="Socksicle 主界面"> | <img src="assets/readme/settings.png" width="260" alt="Socksicle 设置界面"> | <img src="assets/readme/about.png" width="260" alt="Socksicle 关于界面"> |

 </div>

## 功能特性

- **协议支持：** Shadowsocks（支持 SIP003 插件）、VLESS、VMess、Hysteria 2、Trojan、TUIC、AnyTLS、SOCKS5、HTTP/HTTPS 和 SSH。
- **分流路由：** 支持按应用、域名及 IP/CIDR 规则分流，提供路由配置方案（Profiles）。
- **内核支持：** sing-box 与 Xray（全自动选择：sing-box + Xray 透明桥接）。
- **运行模式：** 本地 SOCKS5/HTTP 代理、系统级 TUN 模式以及局域网代理（支持认证与二维码分享）。
- **订阅管理：** 支持 HTTPS、Base64 和 SIP008 格式导入及自动更新。
- **安全保障：** 防 SSRF 攻击与安全重定向防护。
- **其他功能：** 延迟测试、系统托盘、深色/浅色主题。

> 订阅链接必须使用 HTTPS，并具备针对不安全目标地址、重定向、超大响应与超时的防护机制。有关漏洞报告与本地数据处理的详细信息，请参阅 [Security](SECURITY.md)。

## 协议支持

| 协议 | 测试状态 |
|---|---|
| Shadowsocks | 已测试 |
| VLESS | 已测试（含 XHTTP） |
| VMess | 未测试 |
| Hysteria 2 | 已测试 |
| Trojan | 未测试 |
| TUIC | 未测试 |
| AnyTLS | 未测试 |
| SOCKS (4/4a/5) | 未测试 |
| HTTP / HTTPS | 未测试 |
| SSH | 未测试 |

## 下载与安装

请前往 [GitHub Releases](https://github.com/Socksicle/desktop/releases) 下载最新版本。预编译原生包目前支持 x86-64 架构。

### Linux

使用官方安装脚本进行安装：

**AppImage**
```bash
curl -fsSL https://iwtsd.online/socksicle/get | bash
```

**源码安装（推荐）**
```bash
curl -fsSL https://iwtsd.online/socksicle/get | bash -s -- --source
```

源码安装使用系统的 Python 与 Qt 库，创建独立的虚拟环境，配置所需内核并添加桌面集成项。

你也可以从 Releases 页面手动下载并运行 AppImage，或解压 `.tar.xz` 压缩包。

在运行安装脚本前可查阅 [`packaging/linux/install.sh`](packaging/linux/install.sh)。Linux 下的 TUN 模式可能会请求 Polkit 授权以赋予内核网络权限。

### Windows

下载并运行 `Socksicle-Setup-<version>-x64.exe` 安装程序，或使用免安装 Portable ZIP 压缩包。

TUN 模式需要管理员权限及随附的 Wintun 驱动程序。

### 发行版本

| 版本 | 包含内核 | 
|---|---|
| Standard | `sing-box`, Xray |
| Without-Xray | `sing-box` |
| Coreless | 无 |

Standard 版本同时内置 `sing-box` 与 Xray 内核，开箱即用支持所有传输协议（包括 VLESS XHTTP）。Without-Xray 版本仅内置 `sing-box`，适用于不需要 Xray 的用户。Coreless 版本需要在 `bin/` 目录或系统 `PATH` 中提供兼容的内核。

Linux 发布包含以上三种版本的 AppImage 和 `.tar.xz` 文件。Windows 提供 Standard 和 Without-Xray 的安装包，以及全部三种版本的便携版 ZIP。

## 快速开始

1. 启动 Socksicle 并通过支持的节点链接或 HTTPS 订阅添加服务器。
2. 选择服务器与连接模式：
   - **SOCKS5：** 本地代理 `127.0.0.1:1080`（或自定义端口）。
   - **TUN：** 将整个系统流量通过代理路由。需要对应平台的管理员权限，可能与其他 VPN 或防火墙软件产生冲突。
3. 点击连接。

## 源码运行

**环境要求：** Python 3.10+、Qt 系统库（Linux）及兼容的代理内核文件。

```bash
git clone https://github.com/Socksicle/desktop.git
cd desktop
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python main.py
```

在 Windows PowerShell 中激活虚拟环境：

```powershell
.venv\Scripts\Activate.ps1
```

### 代理内核

将兼容的内核文件放置在 `bin/` 目录、系统 `PATH` 或用户配置目录中。

| 内核 | 所需版本 / 文件 |
|---|---|
| sing-box | 1.14 或更高版本 |
| Xray | 26 或更高版本 |
| Wintun | `wintun.dll`（Windows TUN 所需） |

用户配置目录路径：
- **Windows：** `%APPDATA%\socksicle\bin\`
- **Linux：** `~/.config/socksicle/bin/`

预期目录结构：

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

### 命令行参数

- `--minimized`, `-m`：启动时最小化到系统托盘。
- `--debug`：启用 sing-box 完整调试日志。

## 配置与日志

| 平台 | 配置文件路径 | 日志路径 |
|---|---|---|
| Windows | `%APPDATA%\socksicle\` | `%LOCALAPPDATA%\socksicle\logs\` |
| Linux | `$XDG_CONFIG_HOME/socksicle/`（默认 `~/.config/socksicle/`） | 配置目录下的 `logs/` |

应用设置、节点配置与订阅数据均保存在本地。部分凭据字段使用 AES-GCM 进行了静态加密，但由于密钥随应用一起打包，因此它不能作为绝对安全密钥库，无法防范能直接访问同一系统账户或应用文件的用户。导出的配置文件可能包含明文凭据，请妥善保管配置目录与导出的文件。

## 已知问题

- **TUN 模式：** 运行情况取决于操作系统防火墙、路由规则及其他 VPN 软件。在连接异常中断后，请务必在确认网络受保护前检查系统网络状态。
- **VLESS XHTTP：** 需要 Xray 内核支持。
- **macOS：** 暂不支持。

## 帮助与贡献

- **问题反馈：** [提交 Bug 或建议新功能](https://github.com/Socksicle/desktop/issues)。
- **参与开发：** 环境搭建与贡献指南详见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- **安全报告：** 发现安全漏洞请通过 [SECURITY.md](SECURITY.md)。
- **社区交流：** [Telegram](https://t.me/iwtsddev)。

## 开源许可

Socksicle 基于 [MIT](LICENSE) 协议开源。内置与随附的第三方组件受各自开源协议保护。
