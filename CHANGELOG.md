# Changes

## 0.4.5 Preview — 2026-12-08

- Remember the administrator's remote-use ON/OFF selection and enrollment pause across process restarts and Windows reboots.
- Use the same persisted selection for tray and web controls. Stopping the process does not overwrite it.
- Start fresh installations with remote use OFF. Discard all sessions and active control ownership on restart.
- Prepare a public source snapshot with generic network examples, current installation/connection instructions and the MIT license.

## 0.4.4 Preview

- Repair duplicated carriage-return bytes which made the 0.4.3 installer fail while parsing TOML.
- Validate raw release content before packaging and extraction.

## Earlier previews

Added web/tray management, browser approval with OAuth, exclusive control leases, live IP/CIDR updates, configurable idle release, a Windows stdio client bridge and an optional FHD RDP session keeper.
