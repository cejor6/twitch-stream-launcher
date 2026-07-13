# Twitch Stream Launcher

[![CI](https://github.com/cejor6/twitch-stream-launcher/actions/workflows/ci.yml/badge.svg)](https://github.com/cejor6/twitch-stream-launcher/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://www.python.org/)

Monitors Twitch channels and manages stream tabs in a **dedicated Chrome instance** via the Chrome DevTools Protocol (CDP). When a monitored stream goes live, a tab opens for it; when it goes offline, the tab closes; stray Twitch tabs get cleaned up — all silently, without ever touching window focus, the keyboard, the clipboard, or your main browser.

![Demo: a monitored stream goes live and its tab appears, silently](docs/demo.gif)

*Real monitor output (left) and a live CDP capture of the dedicated browser's tab (right): the stream comes back online and its tab opens without stealing focus.*

## Why

The first version of this tool drove the browser the way a human would: focus the window, cycle tabs with ctrl+tab, read URLs through the clipboard. It worked — and it was infuriating, hijacking the keyboard at the worst possible moments no matter how carefully it tried to detect "user is busy". The rewrite replaces all of that with the Chrome DevTools Protocol: tab operations became exact, instant, and invisible, and the entire "am I interrupting the user?" problem disappeared, because there's nothing left to interrupt.

**Platform:** Windows, macOS, and Linux with Google Chrome or Chromium. Developed and primarily tested on Windows; the bundled autostart script is Windows-only (on macOS/Linux, use launchd/systemd or your desktop's autostart to run `python3 main.py`).

## Quickstart

```
git clone <this repo>
cd twitch-stream-launcher
copy config.example.py config.py     # macOS/Linux: cp config.example.py config.py
# ... then edit CHANNELS in config.py
pip install -r requirements.txt
python main.py
```

The first time a stream tab opens, the dedicated Chrome window appears — **log into Twitch in it once**; the session persists from then on. (Ads/quality follow that profile's account, and the login tab won't be touched by cleanup.)

To run at boot on Windows: create a shortcut to `startup_twitch_stream_launcher.bat` in your Startup folder (`Win+R` → `shell:startup`). It launches the monitor via `pythonw` with **no console window**, so closing stray terminal windows can never kill it.

Requires Python 3.9+ (the CI-verified floor).

## How It Works

1. **Dedicated browser**: Chrome runs with `--remote-debugging-port=<CDP_PORT>` and its own profile (`twitch-launcher-profile` under your platform's app-data directory). Chrome 136+ requires a non-default profile for CDP, which is also what keeps this tool away from your everyday browser. All monitored streams open as tabs in this one window.
2. **Polling**: Every `CHECK_INTERVAL` seconds, each channel in `CHANNELS` is checked via `decapi.me/twitch/uptime/<channel>`.
3. **Stream goes live**: If an existing tab for the channel is found, it's adopted/refreshed (duplicates closed); otherwise a tab opens. If the browser isn't running, it's launched. Nothing steals focus, so this happens immediately.
4. **Stream goes offline**: After `OFFLINE_CHECKS_BEFORE_TAB_CLOSE` consecutive offline checks (debounces flickers), the tab is closed and a general cleanup runs.
5. **Cleanup**: Closes Twitch *channel* tabs that aren't monitored or whose streams are offline. Non-Twitch tabs and Twitch site pages (login, directory, settings, ...) are never touched.

### Behavior notes

- **Flicker protection (open)**: A stream that goes offline and returns within `MIN_OFFLINE_CHECKS_FOR_TAB_OPEN` checks (default 60 ≈ 1 hour) doesn't get a brand-new tab — unless the monitor itself closed the tab during the dip, in which case it reopens.
- **Flicker protection (close)**: A tab isn't closed until the stream has been offline `OFFLINE_CHECKS_BEFORE_TAB_CLOSE` checks in a row (default 3). If the stream returns in that window, the tab is refreshed instead.
- **User-closed tabs stay closed**: if *you* close a stream tab, the monitor won't reopen it for that live session. Tabs the *monitor* closed (offline debounce) do reopen when the stream returns.
- **First run**: channels already live at startup get tabs immediately.
- **Single instance**: a PID lock file (`.monitor.lock`) prevents two monitors from racing on the same browser.

## Project Structure

```
.
├── main.py                              # Entry point: lock, initial cleanup, monitor loop
├── config.example.py                    # Copy to config.py (gitignored) and edit
├── cdp_browser.py                       # CDP client: launch/list/open/close/reload
├── tab_manager.py                       # Tab policy: dedupe, targeted close, cleanup
├── stream_monitor.py                    # Live/offline state machine per channel
├── logger_setup.py                      # Rotating log (5 MB x 5 backups, ~30 MB cap)
└── startup_twitch_stream_launcher.bat   # Boot launcher (point a shell:startup shortcut here)
```

## Configuration (`config.py`)

- `CHANNELS` — Twitch channel names to monitor
- `CHECK_INTERVAL` — seconds between status checks (default 60)
- `MIN_OFFLINE_CHECKS_FOR_TAB_OPEN` — offline checks required before a returning stream gets a brand-new tab (default 60)
- `OFFLINE_CHECKS_BEFORE_TAB_CLOSE` — consecutive offline checks before an open tab is closed (default 3)
- `CDP_PORT` — debugging port (default 9223; change it if something on your machine already uses it)
- `PROFILE_DIR` — dedicated Chrome profile location

## Security & Privacy

Read this section before running the tool.

- **The debugging port is unauthenticated.** Chrome's remote debugging protocol has no auth: *any* process or user on your machine can connect to `localhost:<CDP_PORT>` and fully control the dedicated browser — including reading the profile's cookies and hijacking its Twitch session. The port binds to loopback only (never expose it beyond localhost), but local access is total. **Only run this on a machine you trust, and don't sign the dedicated profile into anything beyond Twitch.**
- **Your channel list is sent to a third party.** Liveness checks go to [decapi.me](https://decapi.me), an unaffiliated community API — it sees which channels you follow and how often you poll. It can also rate-limit, change format, or disappear; the monitor treats unparseable responses as "offline".
- The tool only ever drives the dedicated browser it launched (it verifies a Chrome CDP endpoint before acting) and never touches your default Chrome profile.

## Troubleshooting

- **Tabs open logged out** → log into Twitch in the dedicated window once; check that `PROFILE_DIR` isn't being deleted.
- **"Port … is in use by something that is not Chrome"** → another app owns `CDP_PORT`; pick a different port in `config.py`.
- **"Another instance appears to be running"** → a second copy of the monitor is active (check Task Manager for `python main.py`); if it crashed without cleanup, delete `.monitor.lock`.
- **Nothing happens for a live channel** → check `logs/twitch_monitor.log` (DEBUG level); verify `decapi.me` is reachable.
- **`open_tab` opens about:blank** → the CDP endpoint format is `/json/new?<url>` with the URL raw after `?`, *not* `url=<encoded>`. Already handled in `cdp_browser.py`.

## License

[MIT](LICENSE)
