# Source validation — 2026-12-08

- Full test suite on the public source snapshot: **138 passed, 3 skipped**.
- After the final connection-guide wording update: **7 passed** (web UI and startup preference tests).
- Skips: Windows Credential Manager unavailable in this execution session (1312),
  an opt-in disposable elevated installation, and opt-in interactive desktop input.
- Three existing SDK deprecation warnings for streamable_http_client.
- Checked restart persistence of ON and OFF, enrollment pause, no restored owner,
  shutdown preserving the saved preference, network restrictions, and failed writes.
- Checked selected source files for environment-specific addresses/domains,
  credential patterns, excluded runtime files, Python/JSON/TOML syntax and raw newlines.
- Third-party package lock records match the previous release; only this application's version changed.

These checks do not confirm a Windows reboot on a deployed server or a complete
production installer upgrade. Version 0.4.5 is published as source; an older 0.4.4
executable does not contain its startup preference changes.

## Distribution and documentation checks

- A separately extracted source payload built successfully with pinned uv 0.13.0,
  CPython 3.12.14 and frozen lockfile synchronization: 39 runtime packages installed.
- The installed application entry point (`python -m windows_computer_mcp --help`) started successfully.
- The documentation update consulted eight upstream README files; source links and
  the adopted document structures are listed in reference-projects.md.
- Packaging tests after expanding the documentation allowlist: 16 passed.
- Local Markdown file links resolve; no independent runtime feature changes were
  made as part of the reference-documentation update.
