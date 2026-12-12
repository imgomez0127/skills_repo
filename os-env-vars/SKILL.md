---
name: os-env-vars
description: >-
  Cross-platform reference for setting, scoping, and unsetting environment
  variables in shell commands across Linux/macOS (bash/zsh), Windows PowerShell,
  and Windows Command Prompt (cmd.exe). Use whenever another skill or command
  requires setting an environment variable (such as AGY_ACCOUNT) for a CLI tool.
---

# Cross-Platform Environment Variables

Use the syntax matching the active shell when a command requires an environment
variable (for example, `AGY_ACCOUNT` for multi-account plugin CLIs).

## Single-Command / Scoped Execution

| OS / Shell | Syntax | Example |
| --- | --- | --- |
| **Linux / macOS (`bash`, `zsh`)** | `VAR='value' <command>` | `AGY_ACCOUNT='user@example.com' gmail readonly search 'is:unread'` |
| **Windows PowerShell (5.1 / 7+)** | `$env:VAR = 'value'; <command>` | `$env:AGY_ACCOUNT = 'user@example.com'; gmail readonly search 'is:unread'` |
| **Windows Command Prompt (`cmd.exe`)** | `set "VAR=value" && <command>` | `set "AGY_ACCOUNT=user@example.com" && gmail readonly search "is:unread"` |

## Session-Wide & Unsetting

| Action | Linux / macOS (`bash`, `zsh`) | Windows PowerShell | Windows `cmd.exe` |
| --- | --- | --- | --- |
| **Set for session** | `export VAR='value'` | `$env:VAR = 'value'` | `set "VAR=value"` |
| **Read value** | `echo "$VAR"` | `echo $env:VAR` | `echo %VAR%` |
| **Unset** | `unset VAR` | `Remove-Item Env:VAR` | `set "VAR="` |

## Shell-Specific Notes

- **Windows PowerShell 5.1**:
  - Do not use `&&` to chain commands; use `;` instead.
  - Setting `$env:VAR = 'value'` persists for the rest of that shell session
    (though each agent tool call usually starts a fresh session).
  - Avoid `>` redirection when writing UTF-8 text files (PowerShell 5.1 defaults
    to UTF-16); use `Out-File -Encoding utf8` or write files directly via a
    script.
- **Python invocation**:
  - Linux / macOS: `python3`
  - Windows: `py` (or `python` if on `PATH`)
