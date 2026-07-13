"""
Stream monitoring logic for Twitch channels.
Polls stream status via decapi.me and drives silent CDP tab management:
open a tab when a monitored stream goes live, close it when the stream
goes offline (debounced), and clean up stray Twitch tabs.
"""

import re
import logging
import time
from datetime import datetime
from typing import Dict, Any
from urllib.parse import quote

import requests

from config import (
    CHANNELS, MIN_OFFLINE_CHECKS_FOR_TAB_OPEN, OFFLINE_CHECKS_BEFORE_TAB_CLOSE
)
from tab_manager import (
    find_and_close_duplicate_tabs, find_and_close_tab,
    close_unmonitored_twitch_tabs, open_tab
)

logger = logging.getLogger('twitch_monitor')

# Per-channel state
channel_state: Dict[str, Dict[str, Any]] = {
    channel: {
        'is_live': False,
        'not_live_count': 0,
        'is_first_run': True,
        'tab_opened': False,
        # True when WE closed the tab during an offline dip. Distinguishes a
        # monitor-closed tab (reopen when the stream returns) from a
        # user-closed tab (stays closed).
        'closed_by_monitor': False,
    }
    for channel in CHANNELS
}

# Matches actual uptime patterns like "2h", "30m", "15s", "2h 30m 15s"
_UPTIME_PATTERN = re.compile(r'\d+\s*[hms]', re.IGNORECASE)


def is_valid_live_response(contents: str) -> bool:
    """
    Validate that the API response indicates a live stream.
    Valid live responses contain time patterns like '2h 30m 15s'.
    Rejects error messages that happen to contain 'h', 'm', or 's'.
    """
    contents_lower = contents.lower()
    return (
        'offline' not in contents_lower and
        bool(_UPTIME_PATTERN.search(contents))
    )


def _handle_live(channel_name: str, url_launch: str) -> None:
    """Channel transitioned offline -> live: adopt/refresh an existing tab or open one."""
    state = channel_state[channel_name]

    if state['tab_opened']:
        # Tab is still open from before (brief offline flicker) - refresh it so
        # playback resumes, and drop any duplicates while we're at it.
        found, count = find_and_close_duplicate_tabs(url_launch, refresh_after=True,
                                                     channel_name=channel_name)
        if found:
            logger.info(f'[{channel_name}] Stream back online - refreshed existing tab'
                        + (f' (closed {count - 1} duplicate(s))' if count > 1 else ''))
            return
        # Tab was closed out from under us by the user (or the browser exited)
        state['tab_opened'] = False

    should_open = (
        state['is_first_run']
        or state['closed_by_monitor']
        or state['not_live_count'] >= MIN_OFFLINE_CHECKS_FOR_TAB_OPEN
    )
    if should_open:
        found, count = find_and_close_duplicate_tabs(url_launch, refresh_after=True,
                                                     channel_name=channel_name)
        if found:
            logger.info(f'[{channel_name}] Adopted existing tab'
                        + (f' (closed {count - 1} duplicate(s))' if count > 1 else ''))
        else:
            open_tab(url_launch, channel_name=channel_name)
        state['tab_opened'] = True
        state['closed_by_monitor'] = False
    else:
        logger.info(f'[{channel_name}] Went live after only {state["not_live_count"]} offline '
                    f'check(s) (< {MIN_OFFLINE_CHECKS_FOR_TAB_OPEN}) and tab was not '
                    f'monitor-closed - not opening a tab')


def check_channel_status(channel_name: str) -> None:
    """Check if a channel is live and manage its tab accordingly."""
    state = channel_state[channel_name]
    channel_quoted = quote(channel_name, safe='')
    url = f'https://decapi.me/twitch/uptime/{channel_quoted}'
    url_launch = f'https://www.twitch.tv/{channel_quoted}'
    now = datetime.now().strftime('%H:%M:%S')

    try:
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        contents = response.content.decode('utf-8', errors='replace').strip()
    except requests.exceptions.RequestException as e:
        logger.error(f'ERROR checking {channel_name} at {now}: {e}')
        return

    try:
        if is_valid_live_response(contents):
            logger.info(f'{channel_name}: live for {contents} at {now}')
            if not state['is_live']:
                _handle_live(channel_name, url_launch)
            state['is_live'] = True
            state['not_live_count'] = 0
        else:
            state['not_live_count'] += 1
            logger.info(f'{channel_name}: {contents} at {now} (count = {state["not_live_count"]})')
            state['is_live'] = False

            if state['tab_opened'] and state['not_live_count'] >= OFFLINE_CHECKS_BEFORE_TAB_CLOSE:
                logger.info(f'[{channel_name}] Offline for {state["not_live_count"]} consecutive '
                            f'check(s) - closing tab')
                find_and_close_tab(url_launch, channel_name=channel_name)
                state['tab_opened'] = False
                state['closed_by_monitor'] = True
                # Piggyback a general cleanup on the offline event
                close_unmonitored_twitch_tabs(CHANNELS)
    except Exception as e:
        logger.error(f'UNEXPECTED ERROR handling {channel_name} at {now}: {e}', exc_info=True)
    finally:
        state['is_first_run'] = False


def monitor_loop(check_interval: int = 60) -> None:
    """Main monitoring loop that checks all channels periodically."""
    while True:
        for channel_name in CHANNELS:
            # One channel's failure must never take down monitoring for the rest
            try:
                check_channel_status(channel_name)
            except Exception as e:
                logger.error(f'Unexpected error checking {channel_name}: {e}', exc_info=True)

        try:
            time.sleep(check_interval)
        except KeyboardInterrupt:
            logger.info('\nShutting down gracefully...')
            break
