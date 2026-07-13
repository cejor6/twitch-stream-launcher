"""
Browser tab management for Twitch stream monitoring, built on the Chrome
DevTools Protocol (see cdp_browser). All operations are silent: no window
focus changes, no keyboard automation, no clipboard use — so they are safe
to run at any time, regardless of what the user is doing.
"""

import logging
from typing import List, Optional, Tuple
from urllib.parse import quote

import requests

import cdp_browser

logger = logging.getLogger('twitch_monitor')

# twitch.tv/<segment> paths that are site pages, not channels. Without this,
# cleanup would treat e.g. twitch.tv/login as an unmonitored "channel" and
# close it - including the tab a user is actively logging in with.
RESERVED_TWITCH_PATHS = frozenset({
    'login', 'signup', 'logout', 'directory', 'settings', 'subscriptions',
    'videos', 'clips', 'search', 'downloads', 'jobs', 'turbo', 'store',
    'wallet', 'drops', 'inventory', 'friends', 'messages', 'popout', 'embed',
    'moderator', 'p', 'legal', 'user', 'broadcast',
})


def _normalize_url(url: str) -> str:
    """Normalize URL for comparison by removing query params, fragments, and trailing slashes."""
    return url.split('?')[0].split('#')[0].rstrip('/').lower()


def _extract_twitch_channel(url: str) -> Optional[str]:
    """Extract Twitch channel name from URL, or None if not a Twitch channel URL."""
    try:
        normalized = _normalize_url(url)
        if 'twitch.tv' not in normalized:
            return None
        parts = normalized.split('twitch.tv/')
        if len(parts) > 1:
            channel = parts[1].split('/')[0]
            if channel and channel not in RESERVED_TWITCH_PATHS:
                return channel
        return None
    except Exception:
        return None


def _urls_match(url1: str, url2: str) -> bool:
    """
    Check if two URLs refer to the same page.
    For Twitch URLs, requires exact channel match to avoid false positives.
    """
    url1_normalized = _normalize_url(url1)
    url2_normalized = _normalize_url(url2)

    if url1_normalized == url2_normalized:
        return True

    url1_channel = _extract_twitch_channel(url1)
    url2_channel = _extract_twitch_channel(url2)

    if url1_channel and url2_channel:
        return url1_channel == url2_channel
    if url1_channel or url2_channel:
        return False

    # Non-Twitch URLs: tolerate a www. prefix difference
    return url1_normalized.replace('://www.', '://') == url2_normalized.replace('://www.', '://')


def _matching_tabs(url: str) -> List[dict]:
    """All open tabs whose URL matches the given URL."""
    return [t for t in cdp_browser.list_tabs() if _urls_match(url, t.get('url', ''))]


def open_tab(url: str, channel_name: str = None) -> bool:
    """
    Open a new tab with the given URL, launching the dedicated browser first
    if it isn't running (in which case Chrome opens directly on the URL).
    """
    channel_prefix = f'[{channel_name}] ' if channel_name else ''

    if not cdp_browser.is_browser_running():
        if cdp_browser.ensure_browser(open_url=url):
            logger.info(f'{channel_prefix}Launched browser with new tab: {url}')
            return True
        logger.error(f'{channel_prefix}Could not launch browser to open {url}')
        return False

    if cdp_browser.open_tab(url):
        logger.info(f'{channel_prefix}Opened new tab: {url}')
        return True
    logger.error(f'{channel_prefix}Failed to open tab: {url}')
    return False


def find_and_close_duplicate_tabs(url: str, refresh_after: bool = False,
                                  channel_name: str = None) -> Tuple[bool, int]:
    """
    Find all tabs matching the URL, keep the first, close the rest.
    Optionally reload the kept tab (so a stale offline page starts playing).
    Returns (found, count) where count is the number of matching tabs found.
    Does NOT open a new tab.
    """
    channel_prefix = f'[{channel_name}] ' if channel_name else ''

    matches = _matching_tabs(url)
    if not matches:
        logger.debug(f'{channel_prefix}No matching tabs found for {url}')
        return False, 0

    kept = matches[0]
    for duplicate in matches[1:]:
        if cdp_browser.close_tab(duplicate['id']):
            logger.info(f'{channel_prefix}Closed duplicate tab: {duplicate.get("url", "")[:70]}')

    if refresh_after:
        if cdp_browser.reload_tab(kept):
            logger.debug(f'{channel_prefix}Reloaded kept tab')
        else:
            logger.warning(f'{channel_prefix}Could not reload kept tab')

    return True, len(matches)


def find_and_refresh_tab(url: str, channel_name: str = None) -> bool:
    """Find a tab matching the URL and reload it. Returns True if found and reloaded."""
    channel_prefix = f'[{channel_name}] ' if channel_name else ''
    matches = _matching_tabs(url)
    if not matches:
        return False
    return cdp_browser.reload_tab(matches[0])


def find_and_close_tab(url: str, channel_name: str = None) -> bool:
    """Close all tabs matching the URL. Returns True if at least one was closed."""
    channel_prefix = f'[{channel_name}] ' if channel_name else ''
    matches = _matching_tabs(url)
    if not matches:
        logger.debug(f'{channel_prefix}No tab found to close for {url}')
        return False

    closed_any = False
    for tab in matches:
        if cdp_browser.close_tab(tab['id']):
            logger.info(f'{channel_prefix}Closed tab: {tab.get("url", "")[:70]}')
            closed_any = True
    return closed_any


def close_unmonitored_twitch_tabs(monitored_channels: List[str]) -> Tuple[int, List[str]]:
    """
    Close Twitch tabs in the dedicated browser that aren't monitored channels,
    plus tabs for monitored channels whose streams are offline.
    Non-Twitch tabs are never touched.

    Returns (tabs_closed_count, channels_already_open) where the latter lists
    monitored channels that already have a live tab open.
    """
    if not monitored_channels:
        # An empty channel list would classify EVERY Twitch tab as unmonitored
        logger.warning('Monitored channel list is empty - skipping cleanup')
        return 0, []

    if not cdp_browser.is_browser_running():
        logger.debug('Dedicated browser not running - nothing to clean up')
        return 0, []

    monitored_lower = [ch.lower() for ch in monitored_channels]
    closed_count = 0
    channels_already_open: List[str] = []
    live_cache = {}

    def check_if_stream_is_live(channel: str) -> bool:
        """Check liveness once per channel; on error assume live (don't close)."""
        if channel in live_cache:
            return live_cache[channel]
        try:
            from stream_monitor import is_valid_live_response
            response = requests.get(f'https://decapi.me/twitch/uptime/{quote(channel, safe="")}', timeout=10)
            response.raise_for_status()
            live = is_valid_live_response(response.content.decode('utf-8').strip())
        except Exception as e:
            logger.debug(f'Error checking if {channel} is live: {e} - assuming live')
            live = True
        live_cache[channel] = live
        return live

    for tab in cdp_browser.list_tabs():
        tab_url = tab.get('url', '')
        channel = _extract_twitch_channel(tab_url)
        if not channel:
            continue  # Not a Twitch channel tab - leave it alone

        if channel not in monitored_lower:
            if cdp_browser.close_tab(tab['id']):
                logger.info(f'Closed unmonitored Twitch tab: {tab_url[:70]}')
                closed_count += 1
        elif not check_if_stream_is_live(channel):
            if cdp_browser.close_tab(tab['id']):
                logger.info(f'Closed offline monitored stream tab: {tab_url[:70]}')
                closed_count += 1
        else:
            if channel not in [c.lower() for c in channels_already_open]:
                channels_already_open.append(channel)
                logger.info(f'Channel "{channel}" already has a live tab open')

    logger.info(f'Cleanup complete: closed {closed_count} tab(s), '
                f'{len(channels_already_open)} monitored channel(s) already open')
    return closed_count, channels_already_open
