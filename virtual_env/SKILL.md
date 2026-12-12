---
name: virtual_env
description: >-
  Core skill for managing Python 3.14 virtual environments (venv) across Linux,
  macOS, and Windows. Use ALWAYS whenever writing Python projects or scripts
  with dependencies, installing Python packages, or executing Python code so
  dependencies stay isolated in a project-local .venv instead of the global
  Python installation.
---

# Python Virtual Environments (`venv`) — Core Skill

Whenever you write, install dependencies for, or execute Python code, isolate
dependencies in a project-local virtual environment (`.venv`) instead of
installing packages into the global Python environment.

References:
- Official Python `venv` documentation: https://docs.python.org/3/library/venv.html
- W3Schools Python Virtual Environment guide: https://www.w3schools.com/python/python_virtualenv.asp
- Cross-platform shell & Python launcher notes: [os-env-vars](../os-env-vars/SKILL.md)

## Rules for Python Projects & Scripts

1. **Always create `.venv` with Python 3.14** so projects use a consistent
   interpreter version.
2. **Always declare dependencies** in a `requirements.txt` file at the project
   or skill root (and add `.venv/` to `.gitignore`).
3. **Never run global `pip install`** when setting up a project or skill —
   create and use a local `.venv` first.
4. **Prefer invoking the `.venv` Python binary directly** in automated or
   non-interactive shell commands (since each tool call may start a fresh shell
   session where activation does not persist).

## 1. Create a Virtual Environment

Run from the project or skill root directory using **Python 3.14**:

| OS / Shell | Command |
| --- | --- |
| **Linux / macOS** | `python3.14 -m venv .venv` |
| **Windows (PowerShell / `cmd.exe`)** | `py -3.14 -m venv .venv` *(or `python3.14 -m venv .venv`)* |

## 2. Activate the Virtual Environment (Interactive Shells)

| OS / Shell | Activation Command |
| --- | --- |
| **Linux / macOS (`bash`, `zsh`)** | `source .venv/bin/activate` |
| **Linux / macOS (`fish`)** | `source .venv/bin/activate.fish` |
| **Linux / macOS (`csh`, `tcsh`)** | `source .venv/bin/activate.csh` |
| **Windows (PowerShell)** | `.\.venv\Scripts\Activate.ps1` |
| **Windows (`cmd.exe`)** | `.venv\Scripts\activate.bat` |

> **Windows PowerShell Execution Policy**: If PowerShell blocks
> `Activate.ps1`, allow local scripts for the current user once:
> `Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser`

To exit an activated virtual environment:

```text
deactivate
```

## 3. Install & Freeze Dependencies

### Inside an activated virtual environment

```text
# Install all dependencies from requirements.txt
pip install -r requirements.txt

# Install a single package and record dependencies
pip install <package>
pip freeze > requirements.txt
```

### Non-interactive / single-command execution (no activation required)

Use the virtual environment's Python executable directly so commands work
reliably in fresh shell sessions:

| OS | Install `requirements.txt` | Run a Python script |
| --- | --- | --- |
| **Linux / macOS** | `./.venv/bin/python -m pip install -r requirements.txt` | `./.venv/bin/python ./scripts/<script>.py ...` |
| **Windows** | `.\.venv\Scripts\python.exe -m pip install -r requirements.txt` | `.\.venv\Scripts\python.exe .\scripts\<script>.py ...` |

## 4. Verification

Confirm the virtual environment uses Python 3.14 and has the expected packages
installed before running scripts:

- **Linux / macOS**: `./.venv/bin/python --version` and `./.venv/bin/python -m pip list`
- **Windows**: `.\.venv\Scripts\python.exe --version` and `.\.venv\Scripts\python.exe -m pip list`
