"""
Latency CSV of the GUI, without Qt or rclpy (off by default; -p latency_log:=/path/file.csv).

One row per command:
- t_send_ns: just before call_async / publish
- t_response_ns: the service reply reaches the ROS thread (empty for the jog topic)
- t_state_change_ns: first /cnc/status whose state differs from the state before sending,
  looked for only until the next command goes out (at 5 Hz a later change could belong to it)
- t_gui_ns: the reply reaches the GUI thread
All times are time.monotonic_ns() (CLOCK_MONOTONIC): the same clock in every process on the
Jetson, so the rows can be joined with other logs later (S16).
"""

import csv
import threading

COLUMNS = ('command', 'interface', 't_send_ns', 't_response_ns', 't_state_change_ns',
           't_gui_ns', 'state_change', 'success', 'message')
WAIT_NS = 2_000_000_000     # a row without state change is written this long after its last event


class LatencyLog:
    """Collects the timestamps of each command (from both threads) and writes complete rows."""

    def __init__(self, path):
        self.file = open(path, 'w', newline='', encoding='utf-8')
        self.writer = csv.writer(self.file)
        self.writer.writerow(COLUMNS)
        self.lock = threading.Lock()
        self.rows = {}      # call id -> row (dict) still waiting for data
        self.state = ''     # state of the last /cnc/status

    def sent(self, call_id, command, interface, t, reply=True):
        """Record a command just before it goes out; reply=False for topics."""
        with self.lock:
            for row in self.rows.values():
                row['watch'] = False    # a state change from now on may be the new command's
            self.rows[call_id] = {
                'command': command, 'interface': interface, 't_send_ns': t,
                't_response_ns': '', 't_state_change_ns': '', 't_gui_ns': '',
                'state_change': '', 'success': '', 'message': '',
                'before': self.state, 'watch': bool(self.state), 'reply': reply, 'last': t}

    def reply(self, call_id, t, success, message):
        """Record the service reply; called in the ROS thread."""
        with self.lock:
            row = self.rows.get(call_id)
            if row:
                row.update(t_response_ns=t, success=success, message=message, last=t)

    def gui(self, call_id, t):
        """Record when the reply reached the GUI thread."""
        with self.lock:
            row = self.rows.get(call_id)
            if row:
                row['t_gui_ns'] = t

    def status(self, state, t):
        """Take every /cnc/status in the ROS thread: note state changes, write finished rows."""
        with self.lock:
            for row in self.rows.values():
                if row['watch'] and state != row['before']:
                    row['watch'] = False
                    row['t_state_change_ns'] = t
                    row['state_change'] = f"{row['before']}>{state}"
            self.state = state
            self.flush(t)

    def close(self):
        """Write all open rows, complete or not, and close the file."""
        with self.lock:
            self.flush(None)
            self.file.close()

    def flush(self, now):
        """Write rows that are complete or have waited long enough (lock held; now=None: all)."""
        for call_id in list(self.rows):
            row = self.rows[call_id]
            answered = not row['reply'] or (row['t_response_ns'] and row['t_gui_ns'])
            settled = not row['watch'] or (now and now - row['last'] > WAIT_NS)
            if now is None or (answered and settled):
                self.writer.writerow([row[column] for column in COLUMNS])
                del self.rows[call_id]
        self.file.flush()
