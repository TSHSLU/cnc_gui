"""Tests for enable.py: GUI controls follow the manager's command matrix (ARCHITECTURE.md §5)."""

from cnc_gui.enable import COMMANDS, enabled, GROUP_A


def on(state, homed=True, realtime=True, connected=True, busy=False, program_ready=True):
    """Return the set of enabled commands."""
    flags = enabled(state, homed, realtime, connected, busy, program_ready)
    return {command for command, ok in flags.items() if ok}


def test_every_command_has_a_flag():
    assert set(enabled('IDLE', True, True, True, False, True)) == set(COMMANDS)


def test_no_link_leaves_only_stop():
    assert on('IDLE', connected=False) == {'stop'}
    assert on('DISCONNECTED') == {'stop'}


def test_alarm():
    assert on('ALARM', homed=False) == {'home', 'unlock', 'stop'}


def test_idle_not_homed():
    assert on('IDLE', homed=False) == {'home', 'send_gcode', 'jog_step', 'stop'}


def test_idle_homed():
    assert on('IDLE') == {'home', 'probe', 'start_program', 'send_gcode', 'jog_step', 'stop'}


def test_run_needs_a_saved_program():
    assert 'start_program' not in on('IDLE', program_ready=False)


def test_busy_blocks_group_a_only():
    assert on('IDLE', busy=True) == {'jog_step', 'stop'}
    assert GROUP_A <= set(COMMANDS)


def test_running_and_hold():
    assert on('RUNNING') == {'pause', 'stop'}
    assert on('MOVING') == {'pause', 'stop'}
    assert on('HOLD') == {'resume', 'stop'}


def test_without_realtime_no_pause_or_resume_but_stop_stays():
    assert on('RUNNING', realtime=False) == {'stop'}
    assert on('HOLD', realtime=False) == {'stop'}


def test_busy_states():
    for state in ('MDI', 'HOMING', 'PROBING'):
        assert on(state) == {'stop'}, state
    assert on('JOG') == {'jog_step', 'stop'}
