# Contributing

Thanks for helping improve Socksicle. For security issues, follow [SECURITY.md](SECURITY.md) instead of opening a public issue.

## Before You Start

- Check existing [issues](https://github.com/Socksicle/desktop/issues) and pull requests.
- Discuss substantial or behavior-changing proposals in an issue first.
- Keep changes focused. Avoid unrelated refactoring and new runtime dependencies without maintainer approval.

## Development Setup

**Requirements:** Python 3.10 or newer. Linux also requires the Qt runtime libraries used by PySide6.

On Ubuntu, install the required packages:

```bash
sudo apt-get update
sudo apt-get install -y \
  libegl1 libgl1 libxkbcommon0 libdbus-1-3 \
  libxcb-cursor0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 \
  libxcb-xfixes0 libxcb-xinerama0 libxcb-xkb1 libx11-xcb1
```

Clone the repository and install development dependencies:

```bash
git clone https://github.com/Socksicle/desktop.git
cd desktop
python -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[dev]"
```

On Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

## Tests

Run the test suite:

```bash
python -m pytest tests/ -q
```

Tests run with Qt in offscreen mode and must be deterministic. They must not make real network requests, modify host firewall or routing state, request administrator privileges, bind real ports, or launch proxy-core processes. Mock external boundaries and test observable behavior.

Run relevant test modules while developing and the full suite before submitting changes.

## Pull Requests

Before submitting:

1. Keep the branch and changes focused.
2. Add or update tests, including failure cases.
3. Update documentation when behavior or requirements change.
4. Review the diff for generated files, secrets, and unrelated changes.
5. Include a summary, motivation, test results, and platform-specific limitations.

Do not include real subscription URLs, credentials, private keys, tokens, or personal data in code, tests, logs, or screenshots.
