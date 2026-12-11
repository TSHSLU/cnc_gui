"""
Which operator controls are enabled, without Qt or rclpy (tested with pytest).

The rules come from the manager's own state machine (ARCHITECTURE.md §5), so the GUI offers
exactly what the manager would accept. The manager stays the authority: it answers every call,
and the GUI shows that answer, rejections included.
"""

from cnc_manager.core.state_machine import StateMachine

# Manager commands behind the GUI controls. send_gcode covers MDI, axis zero and spindle.
COMMANDS = ('home', 'unlock', 'probe', 'start_program', 'send_gcode', 'jog_step',
            'pause', 'resume', 'stop')

# Callback group A of the manager runs these one at a time. A second call would wait there and
# start later (e.g. HOME after a long MDI), so the GUI blocks them while one of its own is pending.
GROUP_A = {'home', 'unlock', 'probe', 'send_gcode', 'start_program'}


def enabled(state, homed, realtime, connected, busy, program_ready):
    """
    Return {command: bool} for the current status.

    state, homed, realtime: fields of /cnc/status. connected: a status arrived recently.
    busy: one of the GUI's own group-A calls is still pending. program_ready: a saved file is
    loaded in the editor.
    """
    machine = StateMachine()
    machine.state, machine.homed = state, homed
    result = {}
    for command in COMMANDS:
        ok = connected and not machine.check(command, realtime)
        result[command] = ok and not (busy and command in GROUP_A)
    result['start_program'] = result['start_program'] and program_ready
    # Stop is never disabled: when the GUI's view is stale, a dead stop button is the worse error.
    result['stop'] = True
    return result
