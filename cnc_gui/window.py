"""
Main window of the operator GUI (layout after Timo's mockups of 17.12.2026).

Two tabs: AUTO (program, job control, log | visualisation) and JOG / MDI (jog, spindle, setup |
MDI). Position and the status bar stay visible on both; there is one log, shown on either tab.

Every command goes through GuiNode (ros_bridge.py) to /cnc/*. Widgets are only touched here, in
the GUI thread; ROS data arrives through the Bridge signals. Buttons follow the manager's
command matrix (enable.py), and the manager's answer to every call is shown in the log.
Lengths are mm on screen and m in ROS; the conversion here is for display and input only.
"""

from pathlib import Path
import time

from PySide2.QtCore import Qt, QTimer
from PySide2.QtWidgets import (QButtonGroup, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressBar,
                               QPushButton, QSpinBox, QStackedWidget, QVBoxLayout, QWidget)

from . import enable, gcode_parser
from .console import Console, MdiInput
from .editor import CodeEditor
from .pill_switch import PillSwitch
from .toolpath_view import ToolpathView

PROGRAM_DIR = Path.home() / 'cnc_programs'
FILE_FILTER = 'G-code (*.nc *.ngc *.gcode *.tap *.txt);;All files (*)'
DIALOG = QFileDialog.DontUseNativeDialog    # Qt's own dialog follows the dark style
LINK_TIMEOUT_S = 2          # no /cnc/status for this long = manager lost
HANDWHEEL_TIMEOUT_S = 3     # handwheel_node publishes at 1 Hz
STEPS_MM = ('0.01', '0.1', '1', '10')
RPM_MAX = 8000
WCS = ('G54', 'G55', 'G56', 'G57', 'G58', 'G59')
TONES = {'IDLE': 'ok', 'ALARM': 'err', 'HOLD': 'warn', 'DISCONNECTED': 'off'}   # others: busy


def panel(title):
    """Return (frame, header row, body) of a panel with a title bar; header widgets go right."""
    frame = QFrame(objectName='panel')
    outer = QVBoxLayout(frame)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)
    bar = QFrame(objectName='panelHeader')
    header = QHBoxLayout(bar)
    header.setContentsMargins(12, 6, 8, 6)
    header.addWidget(label(title, 'panelTitle'))
    header.addStretch()
    outer.addWidget(bar)
    body = QVBoxLayout()
    body.setContentsMargins(10, 10, 10, 10)
    body.setSpacing(8)
    outer.addLayout(body, 1)
    return frame, header, body


def label(text, name):
    return QLabel(text, objectName=name)


def button(text, slot=None, name='', checkable=False):
    """Return a push button; a click calls slot() without arguments."""
    widget = QPushButton(text, objectName=name, checkable=checkable)
    if slot:
        widget.clicked.connect(lambda: slot())
    return widget


def set_tone(widget, tone):
    """Restyle a widget through its 'tone' property (see style.qss)."""
    if widget.property('tone') != tone:
        widget.setProperty('tone', tone)
        widget.style().unpolish(widget)
        widget.style().polish(widget)


class MainWindow(QMainWindow):
    """Header with STOP; tabs AUTO and JOG / MDI; position and status bar on the right."""

    def __init__(self, ros, bridge):
        super().__init__()
        self.ros = ros
        self.status = {}            # last /cnc/status
        self.last_status = None     # time.monotonic() when it arrived
        self.connected = False
        self.driver = 'NONE'        # MACHINE / SIMULATOR from the node graph
        self.pending = {}           # call id -> command, own group-A calls without reply
        self.params = None          # manager parameters, read once per connection
        self.params_asked = False
        self.handwheel = {}         # last /cnc/handwheel
        self.handwheel_seen = None  # time.monotonic() when it arrived
        self.path = None            # program file in the editor (absolute path)
        self.sent = []              # file line of each line the manager sends
        self.run_started = None     # time.monotonic() when the program started
        self.closing_now = False    # Ctrl+C: close without asking

        PROGRAM_DIR.mkdir(exist_ok=True)
        self.setWindowTitle('ROS2 CNC · operator')
        self.resize(1680, 980)
        self.build()

        bridge.status.connect(self.on_status)
        bridge.position.connect(self.on_position)
        bridge.reply.connect(self.on_reply)
        bridge.log.connect(self.console.add)
        bridge.driver.connect(self.on_driver)
        bridge.parameters.connect(self.on_parameters)
        bridge.handwheel.connect(self.on_handwheel)

        # 4 Hz: link timeouts and elapsed time. It also lets Python run the Ctrl+C handler,
        # which cannot run while Qt's C++ event loop waits.
        self.timer = QTimer(self, interval=250, timeout=self.on_tick)
        self.timer.start()
        self.program_changed()
        self.show_handwheel()

    # ================================================================ layout

    def build(self):
        central = QWidget(objectName='central')
        page = QVBoxLayout(central)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        page.addWidget(self.build_header())
        page.addWidget(self.build_tabs())

        # One log for both tabs; show_tab() moves it into the visible panel.
        self.console = Console()

        # The tabs switch the left side and the top right; position and status stay.
        self.left = QStackedWidget()
        self.left.addWidget(self.build_auto())
        self.left.addWidget(self.build_jog())
        self.right_top = QStackedWidget()
        self.right_top.addWidget(self.build_visualisation())
        self.right_top.addWidget(self.build_mdi())

        right = QVBoxLayout()
        right.setSpacing(10)
        right.addWidget(self.right_top, 1)
        right.addWidget(self.build_position())
        right.addWidget(self.build_status_bar())

        body = QHBoxLayout()
        body.setContentsMargins(10, 10, 10, 10)
        body.setSpacing(10)
        body.addWidget(self.left, 1)
        body.addLayout(right, 1)
        page.addLayout(body, 1)
        self.setCentralWidget(central)
        self.show_tab(0)

        # Buttons per manager command, switched in refresh(). pause/resume share hold_button.
        self.controls = {
            'home': [self.home_button, self.jog_home_button],
            'unlock': [self.unlock_button, self.jog_unlock_button],
            'probe': [self.probe_button],
            'start_program': [self.run_button],
            'send_gcode': [self.send_button, *self.zero_buttons, *self.spindle_buttons],
            'jog_step': self.jog_buttons,
            'stop': [self.stop_button, self.jog_stop_button, self.big_stop],
        }

    def build_header(self):
        bar = QFrame(objectName='header')
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 8, 16, 8)
        row.setSpacing(12)
        row.addWidget(label('ROS2 CNC', 'brand'))
        row.addStretch()
        self.realtime = label('No realtime: pause and stop unavailable, use the emergency stop',
                              'badge')
        set_tone(self.realtime, 'err')
        row.addWidget(self.realtime)
        self.link = label('', 'badge')
        row.addWidget(self.link)
        # A software stop (/cnc/stop); the emergency stop is the hardware button.
        self.big_stop = button('■  STOP', lambda: self.send('stop'), 'bigStop')
        self.big_stop.setToolTip('Software stop (/cnc/stop). The emergency stop is the '
                                 'hardware button on the machine.')
        row.addWidget(self.big_stop)
        return bar

    def build_tabs(self):
        bar = QFrame(objectName='tabBar')
        row = QHBoxLayout(bar)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(0)
        group = QButtonGroup(self)
        self.tab_buttons = []
        for index, text in enumerate(('Auto', 'Jog / MDI')):
            tab = button(text, lambda i=index: self.show_tab(i), 'tab', checkable=True)
            group.addButton(tab)
            row.addWidget(tab, 1)
            self.tab_buttons.append(tab)
        return bar

    # ---------------------------------------------------------------- AUTO tab

    def build_auto(self):
        page = QWidget()
        column = QVBoxLayout(page)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        column.addWidget(self.build_program(), 3)
        column.addWidget(self.build_job())
        column.addWidget(self.build_log(), 2)
        return page

    def build_program(self):
        frame, header, body = panel('Program')
        self.program_name = label('', 'fileName')
        header.insertWidget(1, self.program_name)
        header.addWidget(button('Open', self.open_program, 'small'))
        header.addWidget(button('Save as', self.save_program_as, 'small'))

        self.editor = CodeEditor()
        self.editor.document().modificationChanged.connect(self.show_name)
        # Re-parse 300 ms after the last keystroke, not on every one.
        self.parse_timer = QTimer(self, singleShot=True, interval=300,
                                  timeout=self.program_changed)
        self.editor.textChanged.connect(self.parse_timer.start)
        body.addWidget(self.editor, 1)
        return frame

    def build_job(self):
        frame, header, body = panel('Job control')
        self.job_program = label('', 'hint')
        header.addWidget(self.job_program)

        row = QHBoxLayout()
        self.run_button = button('Run', self.run_program, 'run')
        self.hold_button = button('Hold', self.hold_or_resume, 'hold')
        self.stop_button = button('Stop', lambda: self.send('stop'), 'stop')
        self.home_button = button('Home', lambda: self.send('home'), 'big')
        self.unlock_button = button('Unlock', lambda: self.send('unlock'), 'big')
        for widget in (self.run_button, self.hold_button, self.stop_button,
                       self.home_button, self.unlock_button):
            row.addWidget(widget, 1)
        body.addLayout(row)

        progress = QHBoxLayout()
        self.line_label = label('', 'info')
        self.progress = QProgressBar(textVisible=False)
        self.percent_label = label('', 'info')
        self.elapsed_label = label('0:00', 'info')
        progress.addWidget(self.line_label)
        progress.addWidget(self.progress, 1)
        progress.addWidget(self.percent_label)
        progress.addWidget(self.elapsed_label)
        body.addLayout(progress)
        return frame

    def build_log(self):
        frame, header, body = panel('Log')
        header.addWidget(button('Clear', self.console.clear, 'small'))
        self.log_slot = body
        return frame

    def build_visualisation(self):
        frame, header, body = panel('Visualisation')
        self.view = ToolpathView()
        # Machine and program are separate frames: without a work offset they cannot overlap.
        frames = QButtonGroup(self)
        for text in ('Machine', 'Program'):
            choice = button(text, lambda f=text.lower(): self.view.set_frame(f), 'segment', True)
            choice.setChecked(text == 'Machine')
            frames.addButton(choice)
            header.addWidget(choice)
        clear = button('Clear', self.view.clear_trail, 'small')
        clear.setToolTip('Clear the travelled path')
        header.addSpacing(8)
        header.addWidget(clear)
        body.setContentsMargins(0, 0, 0, 0)
        body.addWidget(self.view, 1)
        return frame

    # ---------------------------------------------------------------- JOG / MDI tab

    def build_jog(self):
        frame, header, body = panel('Jog')

        # Handwheel: display only for now. Switching it off needs cnc_manager (it can still
        # jog and stop during a program), so the switch shows "on" and cannot be changed.
        hand = QFrame(objectName='handwheel')
        row = QHBoxLayout(hand)
        row.setContentsMargins(14, 8, 14, 8)
        row.addWidget(label('Handwheel', 'strong'))
        row.addSpacing(12)
        self.handwheel_state = label('', 'dot')
        row.addWidget(self.handwheel_state)
        row.addStretch()
        self.handwheel_switch = PillSwitch()
        self.handwheel_switch.setChecked(True)
        self.handwheel_switch.setEnabled(False)
        self.handwheel_switch.setToolTip('Not switchable yet: the handwheel is always active')
        row.addWidget(self.handwheel_switch)
        body.addWidget(hand)
        body.addStretch()

        grid = QGridLayout()
        grid.setSpacing(10)
        grid.setColumnMinimumWidth(3, 40)   # gap between XY cross and Z column
        self.jog_buttons = []
        for text, axis, sign, row_, column in (
                ('Y+', 'y', 1, 0, 1), ('X−', 'x', -1, 1, 0), ('X+', 'x', 1, 1, 2),
                ('Y−', 'y', -1, 2, 1), ('Z+', 'z', 1, 0, 4), ('Z−', 'z', -1, 2, 4)):
            jog = button(text, lambda a=axis, s=sign: self.jog(a, s), 'jog')
            grid.addWidget(jog, row_, column)
            self.jog_buttons.append(jog)
        grid.addWidget(label('Z', 'hint'), 1, 4, alignment=Qt.AlignCenter)
        cross = QHBoxLayout()
        cross.addStretch()
        cross.addLayout(grid)
        cross.addStretch()
        body.addLayout(cross)
        body.addStretch()

        steps = QHBoxLayout()
        steps.addWidget(label('Step mm', 'rowTitle'))
        self.step_group = QButtonGroup(self)
        for text in STEPS_MM:
            step = button(text, name='segment', checkable=True)
            step.setChecked(text == '1')
            self.step_group.addButton(step)
            steps.addWidget(step, 1)
        body.addLayout(steps)

        spindle = QHBoxLayout()
        spindle.addWidget(label('Spindle', 'rowTitle'))
        self.rpm = QSpinBox(objectName='rpm', suffix=' RPM')
        self.rpm.setRange(0, RPM_MAX)
        self.rpm.setSingleStep(100)
        self.rpm.setValue(5000)
        self.rpm.setButtonSymbols(QSpinBox.NoButtons)
        self.rpm.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        spindle.addWidget(button('−', lambda: self.rpm.setValue(self.rpm.value() - 1000),
                                 'square'))
        spindle.addWidget(self.rpm, 1)
        spindle.addWidget(button('+', lambda: self.rpm.setValue(self.rpm.value() + 1000),
                                 'square'))
        # M3 = on clockwise, M5 = off. The spindle state is not reported back.
        self.spindle_buttons = [button('Start', lambda: self.mdi(f'M3 S{self.rpm.value()}'),
                                       'start'),
                                button('Stop', lambda: self.mdi('M5'), 'small')]
        for widget in self.spindle_buttons:
            spindle.addWidget(widget)
        body.addLayout(spindle)

        body.addWidget(QFrame(objectName='line'))
        setup = QHBoxLayout()
        self.jog_home_button = button('Home', lambda: self.send('home'), 'big')
        self.jog_unlock_button = button('Unlock', lambda: self.send('unlock'), 'big')
        self.probe_button = button('Probe Z', self.probe, 'big')
        self.jog_stop_button = button('Stop', lambda: self.send('stop'), 'stop')
        for widget in (self.jog_home_button, self.jog_unlock_button, self.probe_button,
                       self.jog_stop_button):
            setup.addWidget(widget, 1)
        body.addLayout(setup)
        return frame

    def build_mdi(self):
        frame, header, body = panel('MDI')
        header.addWidget(button('Clear', self.console.clear, 'small'))
        self.mdi_slot = QVBoxLayout()
        body.addLayout(self.mdi_slot, 1)

        row = QHBoxLayout()
        # The manager refuses '$' commands and realtime characters, so none are suggested here.
        self.mdi_input = MdiInput()
        self.mdi_input.returnPressed.connect(self.send_mdi)
        self.send_button = button('Send', self.send_mdi, 'send')
        row.addWidget(self.mdi_input, 1)
        row.addWidget(self.send_button)
        body.addLayout(row)
        return frame

    # ---------------------------------------------------------------- always visible

    def build_position(self):
        frame, header, body = panel('Position (mm)')
        header.addWidget(label('WCS', 'hint'))
        # Selecting the work coordinate system follows later; shown, but not active yet.
        self.wcs = QComboBox()
        self.wcs.addItems(WCS)
        self.wcs.setEnabled(False)
        self.wcs.setToolTip('Not active yet: the work offset is not reported by the manager')
        header.addWidget(self.wcs)

        columns = QHBoxLayout()
        columns.setSpacing(0)
        machine, work = QGridLayout(), QGridLayout()
        machine.addWidget(label('MCS', 'columnTitle'), 0, 0, 1, 2)
        work.addWidget(label('G54', 'columnTitle'), 0, 0, 1, 3)
        self.dro, self.zero_buttons = {}, []
        for row, axis in enumerate('XYZ', start=1):
            for grid in (machine, work):
                name = label(axis, 'axisName')
                name.setProperty('axis', axis)
                grid.addWidget(name, row, 0)
            self.dro[axis] = label('—', 'dro')
            self.dro[axis].setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            machine.addWidget(self.dro[axis], row, 1)
            # Work coordinates need the work offset, which /cnc/status does not carry yet.
            work_value = label('—', 'dro')
            work_value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            work_value.setToolTip('Not reported by the manager yet')
            work.addWidget(work_value, row, 1)
            zero = button('⊕', lambda a=axis: self.mdi(f'G10 L20 P1 {a}0'), 'zero')
            zero.setToolTip(f'G54 {axis} zero at the current position (G10 L20 P1 {axis}0)')
            self.zero_buttons.append(zero)
            work.addWidget(zero, row, 2)
        for grid in (machine, work):
            grid.setColumnStretch(1, 1)
        machine.setContentsMargins(6, 0, 28, 0)
        work.setContentsMargins(20, 0, 6, 0)
        columns.addLayout(machine, 1)
        columns.addWidget(QFrame(objectName='divider'))
        columns.addLayout(work, 1)
        body.addLayout(columns)
        return frame

    def build_status_bar(self):
        bar = QFrame(objectName='statusBar')
        row = QHBoxLayout(bar)
        row.setContentsMargins(10, 8, 10, 8)
        row.setSpacing(10)
        self.pill = label('', 'pill')
        self.homed = label('', 'badge')
        row.addWidget(self.pill)
        row.addWidget(self.homed)
        row.addStretch()
        return bar

    def show_tab(self, index):
        """Show AUTO (0) or JOG / MDI (1); the log moves into the visible tab."""
        self.tab_buttons[index].setChecked(True)
        self.left.setCurrentIndex(index)
        self.right_top.setCurrentIndex(index)
        (self.log_slot if index == 0 else self.mdi_slot).insertWidget(0, self.console, 1)

    # ================================================================ commands

    def send(self, command, data=None):
        """Call a /cnc service; the manager's answer arrives in on_reply()."""
        text = command if data is None else f'{command} {data}'
        call_id = self.ros.call(command, data)
        if call_id is None:
            self.console.add('err', f'{text}: service not available (cnc_manager running?)')
            return
        self.console.add('cmd', text)
        if command in enable.GROUP_A:
            self.pending[call_id] = command
            self.refresh()

    def mdi(self, line):
        self.send('send_gcode', line)

    def send_mdi(self):
        line = self.mdi_input.text().strip()
        if line and self.send_button.isEnabled():
            self.mdi(line)
            self.mdi_input.remember(line)

    def hold_or_resume(self):
        self.send('resume' if self.status.get('state') == 'HOLD' else 'pause')

    def run_program(self):
        self.send('start_program', self.path)

    def probe(self):
        """Ask before probing: the move goes down until contact and overwrites work Z0."""
        question = (f'Probe Z moves down up to {self.params["probe_max_mm"]:g} mm until the '
                    'probe plate touches, then sets work Z0 for a plate of '
                    f'{self.params["probe_plate_mm"]:g} mm.\n\n'
                    'Is the plate in place and the clip attached?')
        if QMessageBox.question(self, 'Probe Z', question) == QMessageBox.Yes:
            self.send('probe')

    def jog(self, axis, sign):
        """One jog step of the selected size along one axis."""
        step_mm = float(self.step_group.checkedButton().text())
        text = f'jog {axis.upper()}{sign * step_mm:+g} mm'
        self.console.add('cmd', text)
        step_m = [0.0, 0.0, 0.0]
        step_m['xyz'.index(axis)] = sign * step_mm / 1000.0     # mm -> m
        self.ros.jog(*step_m, text)

    # ================================================================ program file

    def open_program(self):
        if not self.discard_ok():
            return
        path, _ = QFileDialog.getOpenFileName(self, 'Open program', str(PROGRAM_DIR),
                                              FILE_FILTER, options=DIALOG)
        if path:
            self.load(path)

    def load(self, path):
        try:
            text = Path(path).read_text(encoding='utf-8')
        except (OSError, UnicodeDecodeError) as error:
            self.console.add('err', f'open {path}: {error}')
            return
        self.editor.setPlainText(text)
        self.editor.document().setModified(False)
        self.path = str(Path(path).resolve())
        self.program_changed()

    def save_program_as(self):
        start = self.path or str(PROGRAM_DIR / 'program.nc')
        path, _ = QFileDialog.getSaveFileName(self, 'Save program', start, FILE_FILTER,
                                              options=DIALOG)
        if not path:
            return
        text = self.editor.toPlainText()
        try:
            Path(path).write_text(text if text.endswith('\n') else text + '\n',
                                  encoding='utf-8')
        except OSError as error:
            self.console.add('err', f'save {path}: {error}')
            return
        self.path = str(Path(path).resolve())
        self.editor.document().setModified(False)
        self.console.add('resp', f'saved {self.path}')
        self.show_name()

    def discard_ok(self):
        """Return True if nothing is unsaved or the user lets the changes go."""
        if not self.editor.document().isModified():
            return True
        answer = QMessageBox.question(self, 'Unsaved changes',
                                      'Discard the unsaved changes of the program?')
        return answer == QMessageBox.Yes

    def program_changed(self):
        """Re-read the editor text: line mapping and toolpath."""
        text = self.editor.toPlainText()
        self.sent = gcode_parser.sent_lines(text)
        self.view.set_program(gcode_parser.parse(text))
        self.show_name()

    def show_name(self, *_):
        name = Path(self.path).name if self.path else 'untitled'
        modified = self.editor.document().isModified()
        self.program_name.setText(name + (' ●' if modified else ''))
        self.refresh()      # RUN needs a saved file

    # ================================================================ ROS data (GUI thread)

    def on_status(self, status):
        self.status = status
        self.last_status = time.monotonic()
        self.connected = True
        if status['state'] in ('RUNNING', 'HOLD'):
            if self.run_started is None:
                self.run_started = time.monotonic()
        elif self.run_started is not None:
            self.show_elapsed()
            self.run_started = None
        for axis, metres in zip('XYZ', status['mpos']):
            self.dro[axis].setText(f'{metres * 1000.0:.3f}')      # m -> mm
        self.refresh()

    def on_position(self, x, y, z):
        self.view.add_position(x * 1000.0, y * 1000.0)            # m -> mm

    def on_reply(self, call_id, command, success, message):
        self.ros.gui_arrival(call_id)
        self.pending.pop(call_id, None)
        self.console.add('resp' if success else 'err', f'{command}: {message}')
        self.refresh()

    def on_driver(self, driver):
        if driver != self.driver:
            self.driver = driver
            self.refresh()

    def on_parameters(self, params):
        self.params = params
        self.view.set_envelope(params['x_limits_mm'], params['y_limits_mm'])
        limits = ' '.join(f'{axis.upper()}{params[f"{axis}_limits_mm"]}' for axis in 'xyz')
        self.console.add('resp', f'manager parameters: soft limits {limits}')
        self.refresh()

    def on_handwheel(self, state):
        self.handwheel = state
        self.handwheel_seen = time.monotonic()
        self.show_handwheel()

    def on_tick(self):
        lost = self.last_status is None or time.monotonic() - self.last_status > LINK_TIMEOUT_S
        if self.connected and lost:
            self.connected = False
            self.params_asked = False   # read them again, the manager may have restarted
            if self.pending:
                self.console.add('err', f'no reply to {", ".join(self.pending.values())}: '
                                        'cnc_manager lost')
                self.pending.clear()
            self.refresh()
        if self.connected and not self.params_asked:
            self.params_asked = self.ros.fetch_parameters()
        if self.run_started is not None:
            self.show_elapsed()
        self.show_handwheel()

    # ================================================================ display

    def refresh(self):
        """Bring indicators and buttons in line with status, link, pending calls and editor."""
        status = self.status if self.connected else {}
        state = status.get('state', '')
        homed = status.get('homed', False)
        realtime = status.get('realtime_available', False)

        self.pill.setText(state or 'NO LINK')
        set_tone(self.pill, TONES.get(state, 'busy') if state else 'off')
        self.homed.setText('Homed' if homed else 'Not homed')
        set_tone(self.homed, 'ok' if homed else 'warn')
        self.realtime.setVisible(self.connected and not realtime)
        if not self.connected:
            link, tone = '● No manager', 'err'
        elif state == 'DISCONNECTED':
            link, tone = '● No GRBL', 'warn'
        else:
            link, tone = '● Connected', 'ok'
        source = {'MACHINE': ' · machine', 'SIMULATOR': ' · simulator'}.get(self.driver, '')
        self.link.setText(link + source)
        set_tone(self.link, tone)
        self.show_program(status)

        ready = self.path is not None and not self.editor.document().isModified()
        flags = enable.enabled(state, homed, realtime, self.connected, bool(self.pending), ready)
        flags['probe'] = flags['probe'] and self.params is not None   # its question needs them
        for command, widgets in self.controls.items():
            for widget in widgets:
                widget.setEnabled(flags[command])
        if state == 'IDLE' and not flags['start_program']:
            self.job_program.setText(self.run_blocked(homed))
        holding = state == 'HOLD'
        self.hold_button.setText('Resume' if holding else 'Hold')
        self.hold_button.setEnabled(flags['resume' if holding else 'pause'])
        self.editor.setReadOnly(state in ('RUNNING', 'HOLD'))

    def run_blocked(self, homed):
        """Return why Run is greyed out although the machine is idle."""
        if not homed:
            return 'Run: press Home first'
        if self.pending:
            return f'Run: waiting for {", ".join(self.pending.values())}'
        if self.editor.document().isModified():
            return 'Run: unsaved program, use Save as'
        return 'Run: open a program first'

    def show_program(self, status):
        """Line i/N, progress, the running line in the editor and the done moves in the view."""
        line, count = status.get('line', 0), status.get('line_count', 0)
        program = status.get('program', '')
        running = status.get('state') in ('RUNNING', 'HOLD')
        self.job_program.setText(Path(program).name)
        self.line_label.setText(f'Line {line} / {count}')
        percent = 100 * line // count if count else 0
        self.percent_label.setText(f'{percent} %')
        self.progress.setValue(percent)

        # Only when the manager runs exactly the file in the editor, unchanged.
        ours = (program == self.path and not self.editor.document().isModified()
                and len(self.sent) == count and 0 < line <= count)
        file_line = self.sent[line - 1] if ours else None
        self.editor.mark_running(file_line if running else None)
        # While running, the current line is in progress; afterwards it was the last one sent.
        self.view.set_done(file_line + (0 if running else 1) if file_line else 0)

    def show_elapsed(self):
        seconds = int(time.monotonic() - self.run_started)
        self.elapsed_label.setText(f'{seconds // 60}:{seconds % 60:02d}')

    def show_handwheel(self):
        """Show connected, not connected (no device) or node not running (no message)."""
        alive = (self.handwheel_seen is not None
                 and time.monotonic() - self.handwheel_seen < HANDWHEEL_TIMEOUT_S)
        if not alive:
            text, tone = '● node not running', 'off'
        elif self.handwheel.get('connected'):
            text, tone = '● connected', 'ok'
        else:
            text, tone = '● not connected', 'warn'
        self.handwheel_state.setText(text)
        set_tone(self.handwheel_state, tone)

    # ================================================================ window events

    def close_now(self):
        """Close without asking about unsaved changes (Ctrl+C in the terminal)."""
        self.closing_now = True
        self.close()

    def closeEvent(self, event):
        """Ask about unsaved changes; cnc_manager keeps running after the GUI closes."""
        if not self.closing_now and not self.discard_ok():
            event.ignore()
            return
        event.accept()
