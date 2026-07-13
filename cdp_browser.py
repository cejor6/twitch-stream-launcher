"""
Chrome DevTools Protocol client for the Twitch stream launcher.

Manages a dedicated Chrome instance (own user-data directory + local
debugging port) and provides silent tab operations: list, open, close,
reload. Nothing here touches window focus, the keyboard, or the clipboard.
"""

import json
import logging
import os
import platform
import shutil
import subprocess
import time
from typing import Dict, List, Optional

if platform.system() == 'Windows':
    import winreg
else:
    winreg = None

import requests

from config import CDP_PORT, PROFILE_DIR

logger = logging.getLogger('twitch_monitor')

CDP_BASE = f'http://localhost:{CDP_PORT}'

# Optional: in-place tab reload needs a websocket; close+reopen is the fallback
try:
    import websocket
    WEBSOCKET_AVAILABLE = True
except ImportError:
    WEBSOCKET_AVAILABLE = False

_chrome_exe_path: Optional[str] = None


def _find_chrome_exe() -> Optional[str]:
    """Find Chrome's executable path via registry (Windows), known paths, or PATH."""
    if winreg is not None:
        for root_key in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
            try:
                key = winreg.OpenKey(root_key, r'SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe')
                path, _ = winreg.QueryValueEx(key, '')
                winreg.CloseKey(key)
                if path and os.path.isfile(path):
                    return path
            except OSError:
                pass

    system = platform.system()
    if system == 'Windows':
        for base in (os.environ.get('PROGRAMFILES', ''), os.environ.get('PROGRAMFILES(X86)', ''),
                     os.environ.get('LOCALAPPDATA', '')):
            if not base:
                continue
            candidate = os.path.join(base, 'Google', 'Chrome', 'Application', 'chrome.exe')
            if os.path.isfile(candidate):
                return candidate
    elif system == 'Darwin':
        for candidate in (
            '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
            os.path.expanduser('~/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'),
            '/Applications/Chromium.app/Contents/MacOS/Chromium',
        ):
            if os.path.isfile(candidate):
                return candidate
    else:
        for candidate in (
            '/usr/bin/google-chrome', '/usr/bin/google-chrome-stable',
            '/usr/bin/chromium', '/usr/bin/chromium-browser',
            '/opt/google/chrome/chrome', '/snap/bin/chromium',
        ):
            if os.path.isfile(candidate):
                return candidate

    for name in ('chrome', 'google-chrome', 'chromium', 'chromium-browser'):
        found = shutil.which(name)
        if found:
            return found
    return None


def _probe_port() -> str:
    """
    Classify what's listening on the CDP port:
    'chrome' - a Chrome/Chromium DevTools endpoint (ours to use)
    'other'  - something answered, but it isn't Chrome; refuse to drive it
    'free'   - nothing is listening
    """
    try:
        response = requests.get(f'{CDP_BASE}/json/version', timeout=2)
        try:
            browser = response.json().get('Browser', '')
        except ValueError:
            return 'other'
        return 'chrome' if ('Chrome' in browser or 'Chromium' in browser) else 'other'
    except requests.exceptions.RequestException:
        return 'free'


def is_browser_running() -> bool:
    """True if the dedicated browser is reachable on the debugging port."""
    return _probe_port() == 'chrome'


def ensure_browser(open_url: Optional[str] = None, timeout: float = 20.0) -> bool:
    """
    Start the dedicated Chrome instance if it isn't already running.
    If open_url is given and a launch is needed, Chrome opens directly on
    that URL (avoids a stray New Tab page).
    Returns True once the debugging port is reachable.
    """
    global _chrome_exe_path

    status = _probe_port()
    if status == 'chrome':
        return True
    if status == 'other':
        logger.error(f'Port {CDP_PORT} is in use by something that is not Chrome - '
                     f'change CDP_PORT in config.py')
        return False

    if _chrome_exe_path is None:
        _chrome_exe_path = _find_chrome_exe()
    if not _chrome_exe_path:
        logger.error('Chrome executable not found - cannot launch dedicated browser')
        return False

    cmd = [
        _chrome_exe_path,
        f'--remote-debugging-port={CDP_PORT}',
        f'--user-data-dir={PROFILE_DIR}',
        '--no-first-run',
        '--no-default-browser-check',
    ]
    if open_url:
        cmd.append(open_url)

    logger.info(f'Launching dedicated Chrome (port {CDP_PORT}, profile {PROFILE_DIR})')
    try:
        subprocess.Popen(cmd)
    except Exception as e:
        logger.error(f'Failed to launch Chrome: {e}')
        return False

    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_browser_running():
            return True
        time.sleep(0.5)

    logger.error(f'Chrome did not become reachable on port {CDP_PORT} within {timeout}s')
    return False


def list_tabs() -> List[Dict]:
    """
    Return all open page tabs as dicts (id, url, title, webSocketDebuggerUrl).
    Returns an empty list if the browser isn't running or the call fails.
    """
    try:
        response = requests.get(f'{CDP_BASE}/json/list', timeout=5)
        response.raise_for_status()
        return [t for t in response.json() if t.get('type') == 'page']
    except requests.exceptions.RequestException as e:
        logger.debug(f'CDP list_tabs failed: {e}')
        return []


def open_tab(url: str) -> Optional[Dict]:
    """Open url as a new background tab. Returns the new target dict, or None."""
    try:
        # Note: the endpoint format is /json/new?<url> - the URL goes raw
        # after the '?', not as a url= query parameter.
        response = requests.put(f'{CDP_BASE}/json/new?{url}', timeout=5)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as e:
        logger.error(f'CDP open_tab failed for {url}: {e}')
        return None


def close_tab(tab_id: str) -> bool:
    """Close a tab by target id."""
    try:
        response = requests.get(f'{CDP_BASE}/json/close/{tab_id}', timeout=5)
        return response.status_code == 200
    except requests.exceptions.RequestException as e:
        logger.error(f'CDP close_tab failed for {tab_id}: {e}')
        return False


def reload_tab(tab: Dict) -> bool:
    """
    Reload a tab in place via its DevTools websocket.
    Falls back to close+reopen (same effect, tab moves to the end).
    """
    ws_url = tab.get('webSocketDebuggerUrl')
    if ws_url and WEBSOCKET_AVAILABLE:
        try:
            # suppress_origin: Chrome 111+ rejects websocket clients that send
            # an Origin header unless --remote-allow-origins is set; sending
            # no Origin at all is accepted.
            ws = websocket.create_connection(ws_url, timeout=5, suppress_origin=True)
            try:
                ws.send(json.dumps({'id': 1, 'method': 'Page.reload', 'params': {}}))
                ws.recv()
                return True
            finally:
                ws.close()
        except Exception as e:
            logger.debug(f'Websocket reload failed, falling back to close+reopen: {e}')

    url = tab.get('url')
    tab_id = tab.get('id')
    if url and tab_id and close_tab(tab_id):
        return open_tab(url) is not None
    return False
