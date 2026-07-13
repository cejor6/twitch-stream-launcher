"""
Twitch Stream Monitor - Main Entry Point

Monitors Twitch channels and manages tabs in a dedicated Chrome instance
via the Chrome DevTools Protocol: opens a tab when a stream goes live,
closes it when the stream ends, and cleans up stray Twitch tabs.
All tab operations are silent - no focus stealing, no keyboard automation.
"""

import atexit
import os
import sys

try:
    import config  # noqa: F401 - validated before the heavier imports below
except ImportError:
    print('config.py not found. Copy config.example.py to config.py and edit CHANNELS.')
    sys.exit(1)

import cdp_browser
from config import CHANNELS, CHECK_INTERVAL
from logger_setup import setup_logging
from stream_monitor import monitor_loop, channel_state
from tab_manager import close_unmonitored_twitch_tabs

LOCK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.monitor.lock')


def _pid_alive(pid: int) -> bool:
    """
    True if a process with this PID is running.
    On Windows, os.kill(pid, 0) is NOT a liveness probe - signal 0 is
    CTRL_C_EVENT, which sends Ctrl+C to the console process group (and
    errors for processes on other consoles). Query the process instead.
    """
    if os.name == 'nt':
        import ctypes
        import ctypes.wintypes
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def acquire_single_instance_lock() -> bool:
    """
    Prevent two monitors racing on the same browser (e.g. a manual run
    alongside the Startup-folder launch). Uses a PID lock file; a lock left
    by a dead process is treated as stale and replaced.
    """
    if os.path.exists(LOCK_FILE):
        try:
            with open(LOCK_FILE) as f:
                pid = int(f.read().strip())
            if _pid_alive(pid):
                return False  # a live instance holds the lock
        except (ValueError, OSError):
            pass  # stale or unreadable lock - reclaim it
        try:
            os.remove(LOCK_FILE)
        except OSError:
            return False

    try:
        fd = os.open(LOCK_FILE, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
    except OSError:
        return False

    # Bind the path by value: an atexit closure reading the module global
    # would resolve it at interpreter exit, deleting whatever LOCK_FILE
    # points to THEN (e.g. a live instance's lock after a test reverts it).
    def _release(lock_file=LOCK_FILE):
        try:
            os.remove(lock_file)
        except OSError:
            pass
    atexit.register(_release)
    return True


if __name__ == '__main__':
    logger = setup_logging()

    if not CHANNELS:
        logger.error('CHANNELS in config.py is empty - add at least one channel to monitor')
        sys.exit(1)

    if not acquire_single_instance_lock():
        logger.error('Another instance appears to be running (see .monitor.lock) - exiting')
        sys.exit(1)

    logger.info('Starting Twitch Stream Monitor (CDP mode)...')
    logger.info('Press Ctrl+C to stop gracefully.\n')

    # If the dedicated browser is already running, clean up stray Twitch tabs
    # and adopt any monitored-channel tabs that are already open.
    if cdp_browser.is_browser_running():
        logger.info('Dedicated browser is running - performing initial cleanup...')
        try:
            closed_count, channels_already_open = close_unmonitored_twitch_tabs(CHANNELS)
            for channel in channels_already_open:
                for state_channel in channel_state:
                    if state_channel.lower() == channel.lower():
                        # Mark live too, so the first poll doesn't treat this as an
                        # offline->live transition and needlessly reload the tab
                        channel_state[state_channel]['tab_opened'] = True
                        channel_state[state_channel]['is_live'] = True
                        logger.debug(f'Adopted "{state_channel}" (tab already open and live)')
                        break
        except Exception as e:
            logger.error(f'Error during initial cleanup: {e}', exc_info=True)
    else:
        logger.info('Dedicated browser not running - it will be launched when a stream goes live')
    logger.info('')

    try:
        monitor_loop(CHECK_INTERVAL)
    except KeyboardInterrupt:
        logger.info('\nShutdown requested by user')
    except Exception as e:
        logger.error(f'Unexpected error in main: {e}', exc_info=True)
    finally:
        logger.info('Shutdown complete')
