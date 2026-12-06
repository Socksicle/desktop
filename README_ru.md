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

Socksicle — десктопный прокси-клиент для Windows и Linux с интерфейсом в стиле Material 3.

<br>

| Главное окно | Настройки | О программе |
|:---:|:---:|:---:|
| <img src="assets/readme/main.png" width="260" alt="Главное окно Socksicle"> | <img src="assets/readme/settings.png" width="260" alt="Экран настроек Socksicle"> | <img src="assets/readme/about.png" width="260" alt="О программе Socksicle"> |

 </div>

## Возможности

- **Протоколы:** Shadowsocks (с плагинами SIP003), VLESS, VMess, Hysteria 2, Trojan, TUIC, AnyTLS, SOCKS5, HTTP/HTTPS и SSH.
- **Маршрутизация:** Правила по приложениям, доменам и IP/CIDR, а также профили маршрутизации.
- **Ядра:** sing-box и Xray (полностью автоматический выбор: sing-box + прозрачный мост Xray).
- **Режимы:** Локальный SOCKS5/HTTP-прокси, системный TUN и LAN-прокси (с аутентификацией и QR-кодом).
- **Подписки:** Импорт по HTTPS, Base64 и SIP008 с автообновлением.
- **Безопасность:** Защита от SSRF и безопасные редиректы.
- **Дополнительно:** Проверка задержки, системный трей, тёмная и светлая темы.

> Для подписок требуется HTTPS; предусмотрена защита от небезопасных адресов, редиректов, слишком больших ответов и таймаутов. Подробнее о сообщении об уязвимостях и локальных данных см. в [Security](SECURITY.md).

## Поддержка протоколов

| Протокол | Статус тестирования |
|---|---|
| Shadowsocks | Протестирован |
| VLESS | Протестирован (включая XHTTP) |
| VMess | Не протестирован |
| Hysteria 2 | Протестирован |
| Trojan | Не протестирован |
| TUIC | Не протестирован |
| AnyTLS | Не протестирован |
| SOCKS (4/4a/5) | Не протестирован |
| HTTP / HTTPS | Не протестирован |
| SSH | Не протестирован |

## Скачивание и установка

Скачайте свежие сборки со страницы [GitHub Releases](https://github.com/Socksicle/desktop/releases). Готовые пакеты сейчас собраны под x86-64.

### Linux

Установка с помощью официального инсталлятора:

**AppImage**
```bash
curl -fsSL https://iwtsd.online/socksicle/get | bash
```

**Установка из исходников (рекомендуется)**
```bash
curl -fsSL https://iwtsd.online/socksicle/get | bash -s -- --source
```

Установка из исходников использует системные библиотеки Python и Qt, создаёт изолированное виртуальное окружение, настраивает необходимое ядро и добавляет интеграцию с системой (ярлык и запуск).

Вы также можете вручную скачать и запустить AppImage или распаковать архив `.tar.xz` со страницы релизов.

Перед запуском инсталлятора вы можете ознакомиться с файлом [`packaging/linux/install.sh`](packaging/linux/install.sh). Режим TUN на Linux может запросить авторизацию Polkit для выдачи сетевых привилегий ядру.

### Windows

Скачайте и запустите установщик `Socksicle-Setup-<version>-x64.exe` или используйте портативный ZIP-архив.

Для режима TUN требуются права администратора и встроенный драйвер Wintun.

### Варианты релизов

| Редакция | Встроенные ядра | 
|---|---|
| Standard (Стандарт) | `sing-box`, Xray |
| Without-Xray (Без Xray) | `sing-box` |
| Coreless (Без ядер) | Нет |

Редакция Standard включает оба ядра (`sing-box` и Xray), обеспечивая поддержку всех транспортов прямо «из коробки» (включая VLESS XHTTP). Редакция Without-Xray содержит только `sing-box` для тех, кому не требуется Xray. Пакеты Coreless требуют наличия совместимых ядер в папке `bin/` или системном `PATH`.

Релизы для Linux включают все три редакции в форматах AppImage и `.tar.xz`. Релизы для Windows включают инсталляторы Standard и Without-Xray, а также все три редакции в виде портативных ZIP-архивов.

## Быстрый старт

1. Запустите Socksicle и добавьте сервер по поддерживаемой ссылке или URL HTTPS-подписки.
2. Выберите сервер и режим подключения:
   - **SOCKS5:** локальный прокси на `127.0.0.1:1080` (или настроенном порту).
   - **TUN:** перенаправляет весь трафик системы через прокси. Требует системных разрешений и может конфликтовать с другим VPN- или firewall-софтом.
3. Подключитесь.

## Запуск из исходного кода

**Требования:** Python 3.10+, системные библиотеки Qt (Linux) и совместимые бинарники ядер.

```bash
git clone https://github.com/Socksicle/desktop.git
cd desktop
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
python main.py
```

В Windows PowerShell окружение активируется командой:

```powershell
.venv\Scripts\Activate.ps1
```

### Прокси-ядра

Поместите совместимые бинарники в папку `bin/`, системный `PATH` или пользовательский каталог конфигурации.

| Ядро | Требуемая версия / файлы |
|---|---|
| sing-box | 1.14 или новее |
| Xray | 26 или новее |
| Wintun | `wintun.dll` (для TUN на Windows) |

Пользовательские каталоги конфигурации:
- **Windows:** `%APPDATA%\socksicle\bin\`
- **Linux:** `~/.config/socksicle/bin/`

Ожидаемая структура каталогов:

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

### Опции командной строки

- `--minimized`, `-m`: запуск в свёрнутом виде в системный трей.
- `--debug`: включить подробный отладочный вывод sing-box.

## Конфигурация и логи

| Платформа | Конфигурация | Логи |
|---|---|---|
| Windows | `%APPDATA%\socksicle\` | `%LOCALAPPDATA%\socksicle\logs\` |
| Linux | `$XDG_CONFIG_HOME/socksicle/` (по умолчанию `~/.config/socksicle/`) | папка `logs/` внутри каталога конфигурации |

Настройки, профили серверов и данные подписок хранятся локально. Часть полей с учётными данными шифруется с помощью AES-GCM, однако ключ зашит в само приложение; это не является защищённым хранилищем и не защищает данные от тех, кто имеет доступ к вашей учётной записи или файлам приложения. Экспортированные профили могут содержать данные в открытом виде. Защищайте свой каталог конфигурации и экспортируемые файлы.

## Известные ограничения

- **TUN:** Поведение зависит от системного брандмауэра, маршрутов и другого VPN-софта. После прерванной сессии проверьте состояние сети, прежде чем считать, что защита активна.
- **VLESS XHTTP:** Требуется ядро Xray.
- **macOS:** Не поддерживается.

## Помощь и участие в разработке

- **Проблемы:** [Сообщить об ошибке или предложить функцию](https://github.com/Socksicle/desktop/issues).
- **Участие:** Руководство по настройке окружения и отправке PR см. в [CONTRIBUTING.md](CONTRIBUTING.md).
- **Безопасность:** Отправка отчётов об уязвимостях — [SECURITY.md](SECURITY.md).
- **Сообщество:** [Telegram](https://t.me/iwtsddev).

## Лицензия

Socksicle распространяется под лицензией [MIT](LICENSE). Сторонние компоненты сохраняют свои лицензии.
