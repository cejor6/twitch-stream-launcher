"""
Configuration for the Twitch stream monitor.

Copy this file to config.py and edit it. config.py is gitignored, so your
channel list and local settings stay private.
"""

import os

# Twitch channels to monitor - lowercase names as they appear in the URL
# (twitch.tv/<name>)
CHANNELS = ['example_channel_1', 'example_channel_2']

# Time between stream status checks (seconds)
CHECK_INTERVAL = 60

# Minimum offline checks before opening tab when stream goes live
# (60 checks = 1 hour at 60 second intervals). Prevents tab spam when a
# stream you weren't following flickers on and off.
MIN_OFFLINE_CHECKS_FOR_TAB_OPEN = 60

# Consecutive offline checks before an open tab is closed.
# Debounces brief stream drops so a flicker doesn't lose the tab.
OFFLINE_CHECKS_BEFORE_TAB_CLOSE = 3

# Chrome DevTools Protocol port for the dedicated browser instance.
# Change this if another application on your machine already uses it
# (9222 is Chrome's conventional debugging port and is often taken by
# other tooling).
CDP_PORT = 9223

# Dedicated Chrome profile directory for the launcher browser.
# Log into Twitch once in this profile; the session persists.
PROFILE_DIR = os.path.join(
    os.environ.get('LOCALAPPDATA', os.path.expanduser('~')),
    'twitch-launcher-profile'
)
