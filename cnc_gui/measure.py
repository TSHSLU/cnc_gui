"""
Measuring mode E3 (branch benchmark): timers call the functions behind the buttons.

L1 = MDI G90, L2 = jog +/-10 mm, L3 = jog 10 mm and Stop after 0.3 to 0.8 s. Everything runs in
the GUI thread, like clicks do. The window closes at the end, which writes the trace.
"""

import random

from PySide2.QtCore import QObject, QTimer
from PySide2.QtWidgets import QMessageBox

COUNTS = {'L1': 1000, 'L2': 1000, 'L3': 200}
LOST_MS = 2000          # no answer for this long = lost
MAX_LOST = 3            # this many in a row end the run
STEP_MM = 10.0          # the largest jog step of the GUI
MAX_TRAVEL_MM = 20.0    # never further away from the start position


class Measure(QObject):
    """Sends one command after the other; phase tells what it waits for."""

    def __init__(self, window, bridge, test, count, start_x):
        super().__init__(window)
        self.window, self.trace, self.test = window, window.ros.trace, test
        self.left, self.start_x = count or COUNTS[test], start_x
        self.phase, self.lost_in_a_row = 'start', 0
        self.timeout = QTimer(self, singleShot=True, timeout=self.on_timeout)
        bridge.reply.connect(self.on_reply)
        bridge.status.connect(self.on_status)
        QTimer.singleShot(4000, self.begin)     # discovery, status, parameters, driver

    def x(self):
        return self.window.status['mpos'][0] * 1000.0

    def expect(self, phase, timeout_ms=LOST_MS):
        self.phase = phase
        self.timeout.start(timeout_ms)

    def begin(self):
        """Refuse to start unless the machine is ready."""
        status, params = self.window.status, self.window.params
        if not self.trace:
            return self.end('needs trace:=true')
        if not params or self.window.driver not in ('SIMULATOR', 'MACHINE'):
            return self.end('no manager or no driver')
        if status['state'] != 'IDLE' or status['grbl_state'] != 'IDLE' or not status['homed']:
            return self.end('not IDLE and homed')
        if abs(self.x() - self.start_x) > 0.5:
            return self.end(f'X is {self.x():.3f} mm instead of {self.start_x:g} mm')
        low, high = params['x_limits_mm']
        if not low + MAX_TRAVEL_MM <= self.start_x <= high - MAX_TRAVEL_MM:
            return self.end('start position too close to the soft limits')
        if self.window.driver == 'MACHINE' and QMessageBox.question(
                self.window, 'Measurement', 'The REAL MACHINE is connected. Work area free and '
                'emergency stop in reach?') != QMessageBox.Yes:
            return self.end('not confirmed')
        for step in self.window.step_group.buttons():
            step.setChecked(step.text() == f'{STEP_MM:g}')
        self.trace.add('mark', text='start', note=self.test)
        return self.next()

    def next(self):
        """Send the next command, or go back to the start position."""
        if self.phase == 'end':
            return None
        if self.left == 0:
            self.trace.add('mark', text='return')   # what follows is not measured
            self.expect('return', 10000)
            return self.window.mdi(f'G21 G90 G53 G0 X{self.start_x:.3f}')
        self.left -= 1
        if self.test == 'L1':
            self.expect('reply')
            return self.window.mdi('G90')
        sign = -1 if self.x() > self.start_x + 0.01 else 1
        if self.window.status['grbl_state'] != 'IDLE' or \
                abs(self.x() + sign * STEP_MM - self.start_x) > MAX_TRAVEL_MM:
            return self.end(f'no jog possible at X={self.x():.3f} mm')
        if self.test == 'L3':
            QTimer.singleShot(random.randint(300, 800), self.stop)
        self.expect('jog')
        return self.window.jog('x', sign)

    def stop(self):
        if self.phase in ('jog', 'moving'):
            self.expect('idle')
            self.window.send('stop')

    def done(self):
        """End a command and start the next one after a random pause."""
        self.timeout.stop()
        self.lost_in_a_row = 0
        self.phase = 'pause'
        QTimer.singleShot(random.randint(400, 600), self.next)

    def on_reply(self, call_id, command, success, message):
        if self.phase in ('start', 'end'):
            return
        if not success:
            self.trace.add('error', text=message)
            self.end(message)
        elif self.phase == 'return' and command == 'send_gcode':
            self.end('')
        elif self.phase == 'reply':
            self.done()

    def on_status(self, status):
        if self.phase in ('start', 'end'):
            return
        if status['state'] in ('ALARM', 'DISCONNECTED'):
            self.end(status['state'])
        elif self.phase == 'jog' and status['grbl_state'] == 'JOG':
            self.expect('moving', 10000)
        elif self.phase in ('moving', 'idle') and status['grbl_state'] == 'IDLE':
            self.done()

    def on_timeout(self):
        self.trace.add('lost', text=self.test, note=self.phase)
        self.lost_in_a_row += 1
        if self.lost_in_a_row >= MAX_LOST or self.phase in ('moving', 'return'):
            return self.end(f'no answer while waiting for {self.phase}')
        self.phase = 'pause'
        return QTimer.singleShot(500, self.next)

    def end(self, problem):
        """Close the window; after a problem stop the machine first."""
        self.timeout.stop()
        if problem:
            print(f'STOPPED: {problem}', flush=True)
            if self.phase != 'start':
                self.trace.add('mark', text='aborted', note=problem)
                self.window.send('stop')
        else:
            print(f'{self.test} finished', flush=True)
        self.phase = 'end'
        QTimer.singleShot(1000, self.window.close_now)
