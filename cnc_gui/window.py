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

from PySide2.QtCore import QLocale, QRectF, QSize, Qt, QTimer
from PySide2.QtGui import QColor, QDoubleValidator, QPainter
from PySide2.QtWidgets import (QAbstractButton, QButtonGroup, QComboBox, QFileDialog, QFrame,
                               QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMainWindow,
                               QMessageBox, QProgressBar, QPushButton, QSpinBox,
                               QStackedWidget, QVBoxLayout, QWidget)

from . import enable, gcode_parser
from .console import Console, MdiInput
from .editor import CodeEditor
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
        self.shown_wcs = None       # 'G54'..'G59' on screen, None = unknown
        self.stop_call = None       # call id of a big STOP: its answer triggers M5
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
            'send_gcode': [self.send_button, self.wcs, *self.spindle_buttons],
            'set_origin': [*self.origin.values(), *self.zero_buttons],     # also needs the WCS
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
        self.big_stop = button('■  STOP', self.stop_all, 'bigStop')
        self.big_stop.setToolTip('Software stop of motion and spindle. The emergency stop is the '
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
        # Machine shows the program at its place on the machine, Program the file alone.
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

        # Handwheel: connection and on/off. The switch shows what handwheel_node reports.
        hand = QFrame(objectName='handwheel')
        row = QHBoxLayout(hand)
        row.setContentsMargins(14, 8, 14, 8)
        row.addWidget(label('Handwheel', 'strong'))
        row.addSpacing(12)
        self.handwheel_state = label('', 'dot')
        row.addWidget(self.handwheel_state)
        row.addStretch()
        self.handwheel_switch = PillSwitch()
        # clicked, not toggled: toggled would also send when setChecked() shows a new state.
        self.handwheel_switch.clicked.connect(lambda on: self.send('handwheel', on))
        self.handwheel_switch.setToolTip('Dial and ring on or off; its stop button always works')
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

        # Steps and spindle share a grid, so that their buttons have the same width.
        grid = QGridLayout()
        grid.addWidget(label('Step mm', 'rowTitle'), 0, 0)
        self.step_group = QButtonGroup(self)
        for column, text in enumerate(STEPS_MM, start=1):
            step = button(text, name='segment', checkable=True)
            step.setChecked(text == '1')
            self.step_group.addButton(step)
            grid.addWidget(step, 0, column)
            grid.setColumnStretch(column, 1)

        grid.addWidget(label('Spindle', 'rowTitle'), 1, 0)
        spindle = QHBoxLayout()     # RPM field, − and + together in column 1
        self.rpm = QSpinBox(objectName='rpm', suffix=' RPM')
        self.rpm.setRange(0, RPM_MAX)
        self.rpm.setSingleStep(100)
        self.rpm.setValue(5000)
        self.rpm.setButtonSymbols(QSpinBox.NoButtons)
        self.rpm.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        spindle.addWidget(self.rpm)
        spindle.addWidget(button('−', lambda: self.rpm.setValue(self.rpm.value() - 1000),
                                 'square'))
        spindle.addWidget(button('+', lambda: self.rpm.setValue(self.rpm.value() + 1000),
                                 'square'))
        # M3 = on clockwise, M5 = off. The spindle state is not reported back.
        self.spindle_buttons = [button('Start', lambda: self.mdi(f'M3 S{self.rpm.value()}'),
                                       'start'),
                                button('Stop', lambda: self.mdi('M5'), 'spindleStop')]
        grid.addLayout(spindle, 1, 1)
        for column, widget in enumerate(self.spindle_buttons, start=2):
            grid.addWidget(widget, 1, column)
        body.addLayout(grid)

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
        # The selection follows the controller (show_wcs): MDI, a program or a stop change it too.
        self.wcs = QComboBox()
        self.wcs.addItems(WCS)
        self.wcs.setToolTip('Active work coordinate system; a stop goes back to G54')
        self.wcs.activated[str].connect(self.mdi)      # only on user input: sends e.g. G55
        self.wcs.wheelEvent = lambda event: event.ignore()     # no switch by scrolling over it
        header.addWidget(self.wcs)

        columns = QHBoxLayout()
        columns.setSpacing(0)
        machine, origin, work = QGridLayout(), QGridLayout(), QGridLayout()
        self.origin_title = label('Origin', 'columnTitle')
        machine.addWidget(label('MCS', 'columnTitle'), 0, 0, 1, 2)
        origin.addWidget(self.origin_title, 0, 0, 1, 3)
        work.addWidget(label('Work', 'columnTitle'), 0, 0, 1, 3)
        number = QDoubleValidator(-9999.0, 9999.0, 3, self)
        number.setNotation(QDoubleValidator.StandardNotation)
        number.setLocale(QLocale.c())       # decimal point, whatever the system language
        self.dro, self.work_dro, self.zero_buttons = {}, {}, []
        self.origin, self.origin_buttons = {}, {}
        for row, axis in enumerate('XYZ', start=1):
            for grid in (machine, origin, work):
                name = label(axis, 'axisName')
                name.setProperty('axis', axis)
                grid.addWidget(name, row, 0)
            for dro in (self.dro, self.work_dro):
                dro[axis] = label('—', 'dro')
                dro[axis].setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            machine.addWidget(self.dro[axis], row, 1)

            field = QLineEdit(objectName='origin')
            field.setValidator(number)
            field.setAlignment(Qt.AlignRight)
            field.setToolTip(f'{axis} of the work zero in machine coordinates (mm)')
            field.textEdited.connect(lambda _: self.refresh())
            field.returnPressed.connect(lambda a=axis: self.set_origin(a))
            self.origin[axis] = field
            origin.addWidget(field, row, 1)
            self.origin_buttons[axis] = button('Set', lambda a=axis: self.set_origin(a), 'small')
            self.origin_buttons[axis].setToolTip('Store the typed origin in the controller')
            origin.addWidget(self.origin_buttons[axis], row, 2)

            self.work_dro[axis].setToolTip('Machine position relative to the origin')
            work.addWidget(self.work_dro[axis], row, 1)
            zero = button('⊕', lambda a=axis: self.mdi(f'G10 L20 P{self.wcs_number()} {a}0'),
                          'zero')
            zero.setToolTip(f'Set the {axis} origin to the current position')
            self.zero_buttons.append(zero)
            work.addWidget(zero, row, 2)
        for grid in (machine, origin, work):
            grid.setColumnStretch(1, 1)
            grid.setHorizontalSpacing(8)
            grid.setContentsMargins(14, 0, 14, 0)
            if grid is not machine:
                columns.addWidget(QFrame(objectName='divider'))
            columns.addLayout(grid, 1)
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
            return None
        self.console.add('cmd', text)
        if command in enable.GROUP_A:
            self.pending[call_id] = command
            self.refresh()
        return call_id

    def stop_all(self):
        """
        Stop motion, then the spindle (M5 in on_reply).

        /cnc/stop alone leaves the spindle on in IDLE and JOG, where GRBL is not reset. The
        manager keeps it that way because the handwheel calls it at every release of the ring.
        """
        self.stop_call = self.send('stop')

    def mdi(self, line):
        self.send('send_gcode', line)

    def wcs_number(self):
        """Return P of G10 for the system on screen: 1 = G54 .. 6 = G59."""
        return WCS.index(self.shown_wcs) + 1

    def set_origin(self, axis):
        """Store the typed origin. G21 because a program may have left GRBL in inches."""
        field = self.origin[axis]
        if self.origin_buttons[axis].isEnabled():
            field.setModified(False)
            self.mdi(f'G21 G10 L2 P{self.wcs_number()} {axis}{float(field.text()):.3f}')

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
        mpos = [metres * 1000.0 for metres in status['mpos']]     # m -> mm
        wco = status['wco'] and [metres * 1000.0 for metres in status['wco']]
        for i, axis in enumerate('XYZ'):
            self.dro[axis].setText(f'{mpos[i]:.3f}')
            # + 0.0 turns a rounded -0.0 into 0.0
            self.work_dro[axis].setText(f'{round(mpos[i] - wco[i], 3) + 0.0:.3f}' if wco else '—')
        self.view.set_work_offset(wco)
        self.show_wcs(status['wcs'], wco)
        self.refresh()

    def show_wcs(self, wcs, wco):
        """Show the active system and its origin; a value being typed stays until Set."""
        if self.pending:
            return      # a selection may be on its way; the status still has the old system
        if wcs != self.shown_wcs:
            self.shown_wcs = wcs
            self.wcs.setCurrentIndex(self.wcs.findText(wcs or ''))
            self.origin_title.setText(f'{wcs or "—"} origin (MCS)')
            for field in self.origin.values():
                field.setModified(False)    # typed for the other system
        for i, axis in enumerate('XYZ'):
            if not self.origin[axis].isModified():
                self.origin[axis].setText(f'{round(wco[i], 3) + 0.0:.3f}' if wco else '')

    def on_position(self, x, y, z):
        self.view.add_position(x * 1000.0, y * 1000.0)            # m -> mm

    def on_reply(self, call_id, command, success, message):
        self.ros.gui_arrival(call_id)
        self.pending.pop(call_id, None)
        self.console.add('resp' if success else 'err', f'{command}: {message}')
        if call_id == self.stop_call:
            self.mdi('M5')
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
        self.handwheel_switch.setChecked(state['enabled'])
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
        flags['set_origin'] = flags['send_gcode'] and self.shown_wcs in WCS
        for command, widgets in self.controls.items():
            for widget in widgets:
                widget.setEnabled(flags[command])
        for axis, field in self.origin.items():
            edited = field.isModified()
            set_tone(field, 'warn' if edited else '')
            self.origin_buttons[axis].setEnabled(
                flags['set_origin'] and edited and field.hasAcceptableInput())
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
        # While another node leads the machine, the GUI offers only Hold and Stop.
        self.handwheel_switch.setEnabled(alive and self.status.get('state') != 'TRACKING')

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


class PillSwitch(QAbstractButton):
    """Checkable button drawn as a switch; the knob sits right when checked."""

    def __init__(self):
        super().__init__(checkable=True)
        self.setCursor(Qt.PointingHandCursor)
        self.TRACK_ON = QColor('#4aa8ff')
        self.TRACK_OFF = QColor('#3d444d')
        self.KNOB = QColor('#f0f6fc')

    def sizeHint(self):
        return QSize(52, 28)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.5)
        track = QRectF(1, 1, self.width() - 2, self.height() - 2)
        radius = track.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(self.TRACK_ON if self.isChecked() else self.TRACK_OFF)
        painter.drawRoundedRect(track, radius, radius)
        knob = track.height() - 6
        x = track.right() - knob - 3 if self.isChecked() else track.left() + 3
        painter.setBrush(self.KNOB)
        painter.drawEllipse(QRectF(x, track.top() + 3, knob, knob))
