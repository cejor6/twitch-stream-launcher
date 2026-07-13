# Contributing

Thanks for your interest! This is a small tool, so the process is simple.

## Ground rules

- **Open an issue first** for anything beyond a small fix, so we can agree on the approach before you write code.
- **The core invariant is silence**: no tab operation may steal window focus, use keyboard automation, or touch the clipboard. PRs that break this will be declined regardless of what they add.
- Keep the dependency footprint tiny (currently just `requests` + `websocket-client`).

## Setting up

```
git clone https://github.com/cejor6/twitch-stream-launcher
cd twitch-stream-launcher
cp config.example.py config.py   # edit CHANNELS
pip install -r requirements.txt pytest
pytest tests/ -v
```

The tests mock the network and CDP layers, so they run without Chrome or a Twitch account.

## Especially wanted

- **macOS / Linux verification.** The code is written to be OS-agnostic (Chrome discovery, profile paths) but has only been tested on Windows. Reports and fixes from other platforms are the most valuable contribution right now.
- Bug reports with a `logs/twitch_monitor.log` excerpt — the file logs at DEBUG level and almost always contains the answer.

## Pull requests

- Branch from `main`, keep PRs focused on one change.
- Add or update a test in `tests/` when you change state-machine or tab-policy behavior.
- CI (compile check + tests on Windows and Linux) must be green.
