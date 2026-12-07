# MCP tool catalog

This catalog describes the registered server tools in `src/windows_computer_mcp/server.py`.
Managed mode adds the three control tools. A connected local bridge also exposes `connection_start` and `connection_status`; these are local connection helpers, separate from the server catalog.

Before desktop/browser observations or input: acquire control, verify ownership, work on the active task, then release. See [Agent guide](agent-control-guide.md).

## Control

| Tool | Behavior |
| --- | --- |
| `control_status` | Check availability and whether this session owns control. No desktop content is returned. Do not poll repeatedly. |
| `control_acquire` | Lock this computer for this MCP session before ANY desktop/browser observation or input. Proceed only when owned_by_you is true. If IN_USE/OFF, stop and report unavailability. Call control_release when done or waiting for user input. |
| `control_release` | Unlock this computer for the next Agent when finished, cancelled, or waiting for user input. Releases only your own control; does not undo actions or log off Windows. |

## Status

| Tool | Behavior |
| --- | --- |
| `server_status` | Report server version and interactive desktop availability without input. |

## Browser

| Tool | Behavior |
| --- | --- |
| `browser_tabs` | List tabs in the server's dedicated Chromium profile (starts it if needed). |
| `browser_new_tab` | Open an HTTP(S) URL in a new dedicated tab. |
| `browser_navigate` | Navigate an existing tab to an HTTP(S) URL. |
| `browser_close_tab` | Close one managed tab. |
| `browser_snapshot` | Observe visible text and element attributes; password values are redacted. |
| `browser_screenshot` | Capture viewport PNG with scale metadata. |
| `browser_console_errors` | Read up to 100 recent page errors and console warnings/errors. |
| `browser_click` | Click a unique CSS selector OR exact accessible role/name. |
| `browser_fill` | Replace the value of an input; use a selector OR exact role/name. |
| `browser_select` | Select a native select option by value. |
| `browser_press` | Press a Playwright key chord on a unique element, e.g. Control+Enter. |
| `browser_scroll` | Scroll by up to 10000 pixels per axis. |

## Windows desktop

| Tool | Behavior |
| --- | --- |
| `desktop_list_windows` | List visible windows with their current handles, PIDs and rectangles. |
| `desktop_inspect` | Inspect UIA tree; returned element IDs replace previous IDs and expire after 120s. |
| `desktop_focus` | Activate a window and verify foreground focus. |
| `desktop_click` | Click a fresh element ID OR physical virtual-desktop coordinates (not scaled screenshot coordinates). |
| `desktop_type_text` | Type Unicode text into a fresh inspected element, optionally replacing its value. |
| `desktop_press_keys` | Press CTRL/ALT/SHIFT plus one key, e.g. CTRL+S. WIN chords are unsupported. |
| `desktop_scroll` | Scroll a focused window by up to 100 wheel notches, optionally at a physical point. |
| `desktop_screenshot` | Capture virtual desktop or window. Return origin and scale to map image pixels to input coordinates. |
| `desktop_launch_app` | Launch only a named app configured by the server owner, with fixed executable/arguments. |

## Execution conditions

Desktop operations need an available interactive Windows desktop. Browser tools use a dedicated Playwright Chromium profile. Registered app launch uses the server's application allowlist. Session revocation and unknown outcomes require observing state before further actions; remote input is never blindly replayed.
