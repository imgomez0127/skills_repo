---
name: imgomez-python-taste
description: >-
  Personal Python coding style, architecture, and refactoring preferences for
  imgomez. Use whenever writing new Python scripts or libraries, refactoring
  existing Python code, adding type hints or docstrings, or reviewing Python
  changes for imgomez.
---

# `imgomez` Python Taste & Style Guide

Follow these conventions whenever writing, refactoring, or reviewing Python code
for `imgomez`. Pair with [virtual_env](../virtual_env/SKILL.md) for Python 3.14
environment setup and execution.

Reference baseline:
[Google Python Style Guide](https://google.github.io/styleguide/pyguide.html).

---

## 1. Python Version & Type Annotations

- **Target Python 3.14+** (aligned with [virtual_env](../virtual_env/SKILL.md)).
- **No `from __future__ import annotations`**: Rely on native modern syntax.
- **Modern PEP 585 / 604 typing**: Use `list[...]`, `dict[...]`, `tuple[...]`,
  `X | None`, and `typing.Self` — never legacy `typing.List`, `typing.Dict`,
  `typing.Tuple`, or `typing.Optional`.
- **Prefer `collections.abc` interfaces** (`Sequence`, `Mapping`,
  `MutableMapping`, `MutableSequence`) in function parameters over concrete
  `list`/`dict` types when mutability or a concrete container is not required.
- **Prefer `str = ""` over `str | None = None`** for optional string arguments
  when truthiness is all that matters (e.g., optional CLI flags forwarded to a
  subprocess or helper). Reserve `T | None = None` for non-string types (`Path`,
  `float`, objects) or when `None` is semantically distinct from empty.

---

## 2. Imports & Naming

- **Import modules, not individual functions or classes** for project code and
  most stdlib modules (Google style):
  ```python
  import random_lib
  import random_lib1

  md = random_lib.generate_markdown(orders, ...)
  ```
- **Exception for typing, ABCs, and core value types**: Direct symbol imports
  are fine for `collections.abc`, `typing`, `dataclasses`, `pathlib.Path`, and
  `contextlib`.
- **Use full, descriptive names** over terse abbreviations (e.g.,
  `run_antigravity` rather than `run_agy`).
- **Prefix private helpers, constants, and internal methods with `_`** (e.g.,
  `_parse_date`, `_score_card`).
- **Keep imports clean**: Remove unused imports immediately during refactors.

---

## 3. Architecture & Separation of Concerns

- **Keep CLI entrypoints thin; split logic into `*_lib.py` modules**:
  - Main script: argument parsing, top-level orchestration, and concise stdout
    summaries.
  - Domain/parsing library (e.g., `parse_*_lib.py`): data models, parsers, and
    external clients.
  - Export/formatting library (e.g., `*_export_lib.py`): Markdown/CSV/report
    formatting and writers.
- **Separate I/O execution from parsing**: Do not combine running an external
  command/request and parsing its response into one function (e.g., keep
  `run_antigravity(...)` separate from `parse_agent_output(...)`).
- **Break parsing into small, single-purpose private helpers** (e.g.,
  `_parse_date`, `_parse_subject`, `_parse_total`, `_extract_table_rows`).
- **Design for extensibility**: Favor modular structures where vendor- or
  source-specific logic can be routed/plugged in cleanly rather than hardcoded
  into a monolith.
- **Inject dependencies for testability**: Accept collaborators/config as
  arguments (e.g., `file_opener`, `set_overrides`, optional `session`) instead
  of hardcoding hidden global dependencies.

---

## 4. Classes, Data Models & Functions

- **Encapsulate stateful clients in classes (no module-level globals)**:
  Replace global sessions/state with a class that manages its own lifecycle
  (`__enter__`, `__exit__`, `close()`), such as `XYZClient`.
- **Classes should own their domain abstraction, not just wrap transport**:
  High-level lookup/resolution workflows belong as methods on the client class
  (e.g., `client.resolve_set_numbers(...)`), not as free-floating functions that
  merely call `client.request(...)`.
- **No nested inner functions**: Instead of creating inner helpers 
  (like a scoring closure), create private methods (`_get_number`)
  on the class or module-level `_` helpers
  for readability.
- **Data structures**:
  - Use `@dataclass` for structured records.
  - When writing a standard class with encapsulated backing fields, expose
    read-only `@property` getters matching the documented attributes, and the
    respective setter decorator `@<attribute>.setter`.
- **Explicit control flow over clever shorthand**:
  - Prefer explicit `if` statements over `a = b or a` fallback tricks when
    clarity improves.
  - Use `check=True` on `subprocess.run(...)` so subprocess failures fail loudly.
  - Build output payloads in memory (e.g., list comprehension + `"\n".join(...)`)
    and write once rather than calling `f.write(...)` repeatedly inside a loop.
- **Simple `main()` entrypoint**:
  ```python
  def main() -> None:
      ...

  if __name__ == "__main__":
      main()
  ```
  Avoid `def main() -> int: ... return 0` + `raise SystemExit(main())` unless
  explicit non-zero exit codes are part of the script's contract.

---

## 5. Paths, Config & CLI Ergonomics

- **Always use `pathlib.Path`** and validate paths explicitly (`.is_file()`,
  `.is_dir()`, `.parent.mkdir(parents=True, exist_ok=True)`).
- **Make default resource paths CWD- and OS-agnostic** using
  `Path(__file__).resolve().parent / "<filename>"`.
- **Externalize static lookup tables into JSON files** (e.g.,
  `set_mapping.json`) rather than embedding large hardcoded dicts in Python.
- **Typed `argparse` definitions**: Use `type=Path`, `type=float`, `choices=...`,
  and clear `help=` text that explicitly documents flag precedence or defaults.

---

## 6. Formatting, Docstrings & Comments

- **80-column line limit**: Wrap code, docstrings, and string literals to fit
  within 80 characters per line (Google Python Style Guide Section 3.2).
- **Google-style docstrings on every module, class, method, and function**
  (including `parse_args`, `@property` getters, and private helpers):
  - Imperative or concise summary line ending in a period.
  - Blank line followed by optional detail paragraph and `Args:`, `Returns:`,
    `Raises:`, or `Attributes:` sections with **2-space indentation**.
  - Omit types inside docstrings — let type annotations be the single source of
    truth.
- **Inline comments**: Add brief, high-value comments for non-obvious behavior
  (e.g., `# Checks if stdin is an interactive terminal.`) or deliberate
  trade-offs.

---

## 7. Collaboration & Refactoring Guardrails

1. **Stay strictly within requested scope**: Never silently add unrequested
   class attributes, fields, or opportunistic refactors. If you spot bugs or
   extra improvements while refactoring, list them and ask before changing them.
2. **Confirm new library/module names**: When extracting code into a new
   library file whose name was not specified, ask the user to confirm the name
   first.
3. **Verify before finishing**: Syntax-check modified files using the project's
   Python 3.14 `.venv` (`./.venv/bin/python -m py_compile <files>`).
