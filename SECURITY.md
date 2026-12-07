# Security reporting

This project exposes desktop and browser control to approved MCP clients. Preview builds should be evaluated with a Windows account and data appropriate to that level of access. Windows locks, UAC, login sessions and network access policies remain part of the execution environment.

## Report privately

If the repository's **Security → Report a vulnerability** option is available, use it for a private report. If private reporting is unavailable, open an issue asking the maintainer for a private reporting channel without including exploit details or secrets.

Include the affected version, a minimal reproduction on test data, the expected access boundary and the observed impact. Do not submit real tokens, credential databases, personal screenshots, production profiles or authorization codes.

## Boundaries

- Client approval and OAuth authentication identify a connection; exclusive control is a separate per-session lease.
- Remote-use OFF prevents desktop/browser control. Remembered ON means approved clients can request control after restart.
- Desktop control runs with the selected Windows account's privileges. It is not an isolation boundary for applications accessible to that account.
- Browser content and UI text can contain hostile instructions. MCP transport and this server do not replace the Agent's handling of untrusted content.

No response-time guarantee or independent security certification is claimed for this preview.
