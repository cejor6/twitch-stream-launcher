"""
Logic tests for the stream-monitor state machine and tab policy.

A fake `config` module is injected and all network/CDP calls are mocked,
so these run anywhere - no Chrome, no config.py, no network access.
"""

import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Inject a fake config BEFORE importing the modules under test, so the
# tests never depend on a local config.py existing.
_cfg = types.ModuleType('config')
_cfg.CHANNELS = ['testchannel']
_cfg.CHECK_INTERVAL = 60
_cfg.MIN_OFFLINE_CHECKS_FOR_TAB_OPEN = 60
_cfg.OFFLINE_CHECKS_BEFORE_TAB_CLOSE = 3
_cfg.CDP_PORT = 9223
_cfg.PROFILE_DIR = str(Path(__file__).parent / 'test-profile')
sys.modules['config'] = _cfg

import pytest

import stream_monitor
from stream_monitor import check_channel_status, channel_state, is_valid_live_response
from tab_manager import _extract_twitch_channel, close_unmonitored_twitch_tabs

CH = 'testchannel'


# ---------------------------------------------------------------------------
# URL / response parsing
# ---------------------------------------------------------------------------

def test_reserved_twitch_paths_are_not_channels():
    assert _extract_twitch_channel('https://www.twitch.tv/login') is None
    assert _extract_twitch_channel('https://www.twitch.tv/directory/gaming') is None
    assert _extract_twitch_channel('https://www.twitch.tv/settings/profile') is None
    assert _extract_twitch_channel('https://www.twitch.tv/') is None
    assert _extract_twitch_channel('https://example.com/') is None
    assert _extract_twitch_channel('https://www.twitch.tv/somechannel') == 'somechannel'
    assert _extract_twitch_channel('https://twitch.tv/SomeChannel/videos') == 'somechannel'


def test_live_response_parsing():
    assert is_valid_live_response('2h 30m 15s')
    assert is_valid_live_response('45 seconds')
    assert not is_valid_live_response('testchannel is offline')
    assert not is_valid_live_response('No user with the name "testchannel" found')


def test_empty_channel_list_never_triggers_cleanup():
    assert close_unmonitored_twitch_tabs([]) == (0, [])


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------

class FakeWorld:
    """Mocks the network and tab layer around stream_monitor."""

    def __init__(self, monkeypatch):
        self.opens = 0
        self.closes = 0
        self.tab_exists = False  # does a tab for the channel currently exist?
        self.responses = []

        monkeypatch.setattr(stream_monitor, 'find_and_close_duplicate_tabs',
                            lambda url, refresh_after=False, channel_name=None:
                            (self.tab_exists, 1 if self.tab_exists else 0))
        monkeypatch.setattr(stream_monitor, 'open_tab', self._open)
        monkeypatch.setattr(stream_monitor, 'find_and_close_tab', self._close)
        monkeypatch.setattr(stream_monitor, 'close_unmonitored_twitch_tabs',
                            lambda channels: (0, []))
        # Replace stream_monitor's module reference, NOT requests.get itself -
        # the requests module object is shared with tab_manager, and patching
        # it globally would leak scripted responses into unrelated call sites.
        import requests as real_requests
        monkeypatch.setattr(stream_monitor, 'requests',
                            types.SimpleNamespace(get=self._get,
                                                  exceptions=real_requests.exceptions))

    def _open(self, url, channel_name=None):
        self.opens += 1
        self.tab_exists = True
        return True

    def _close(self, url, channel_name=None):
        self.closes += 1
        self.tab_exists = False
        return True

    def _get(self, url, timeout=None):
        body = self.responses.pop(0)

        class R:
            content = body if isinstance(body, bytes) else body.encode('utf-8')

            def raise_for_status(self):
                pass
        return R()

    def tick(self, response):
        self.responses.append(response)
        check_channel_status(CH)


@pytest.fixture
def world(monkeypatch):
    channel_state[CH].update({
        'is_live': False, 'not_live_count': 0, 'is_first_run': True,
        'tab_opened': False, 'closed_by_monitor': False,
    })
    return FakeWorld(monkeypatch)


def test_first_run_live_opens_tab(world):
    world.tick('2h 3m 1s')
    assert channel_state[CH]['tab_opened'] and world.opens == 1


def test_offline_debounce_then_close(world):
    world.tick('1h 0m 0s')
    world.tick(f'{CH} is offline')
    world.tick(f'{CH} is offline')
    assert channel_state[CH]['tab_opened'], 'tab must survive below the debounce threshold'
    world.tick(f'{CH} is offline')
    assert not channel_state[CH]['tab_opened'] and world.closes == 1
    assert channel_state[CH]['closed_by_monitor']


def test_dead_zone_reopen_after_monitor_close(world):
    """A tab closed by the offline debounce must reopen when the stream
    returns, even though not_live_count is far below the anti-spam gate."""
    world.tick('1h 0m 0s')
    for _ in range(3):
        world.tick(f'{CH} is offline')
    assert world.closes == 1
    world.tick('5m 2s')  # stream returns after only 3 offline checks
    assert channel_state[CH]['tab_opened'], 'monitor-closed tab must reopen'
    assert world.opens == 2
    assert not channel_state[CH]['closed_by_monitor']


def test_user_closed_tab_stays_closed(world):
    world.tick('1h 0m 0s')
    world.tick(f'{CH} is offline')  # 1-check flicker, below debounce
    world.tab_exists = False        # user closes the tab themselves
    world.tick('10m 0s')            # stream back
    assert not channel_state[CH]['tab_opened'], 'user-closed tab must stay closed'
    assert world.opens == 1, 'no reopen for a user-closed tab'


def test_flicker_keeps_tab(world):
    world.tick('1h 0m 0s')
    world.tick(f'{CH} is offline')
    world.tick('1h 5m 0s')  # back before the debounce closes it
    assert channel_state[CH]['tab_opened'] and world.closes == 0


def test_undecodable_response_does_not_raise(world):
    world.tick(b'\xff\xfe garbage')  # treated as offline, must not raise


# ---------------------------------------------------------------------------
# Single-instance lock
# ---------------------------------------------------------------------------

def test_single_instance_lock(tmp_path, monkeypatch):
    import main as main_module
    monkeypatch.setattr(main_module, 'LOCK_FILE', str(tmp_path / '.monitor.lock'))
    assert main_module.acquire_single_instance_lock() is True
    assert main_module.acquire_single_instance_lock() is False
