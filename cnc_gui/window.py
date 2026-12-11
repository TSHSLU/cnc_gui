"""
Main window of the operator GUI (layout after docs/gui_design.png).

Every command goes through GuiNode (ros_bridge.py) to /cnc/*. Widgets are only touched here, in
the GUI thread; ROS data arrives through the Bridge signals. Buttons follow the manager's
command matrix (enable.py), and the manager's answer to every call is shown in the console.
Lengths are mm on screen and m in ROS; the conversion here is for display and input only.
"""

from pathlib import Path
import time

from PySide2.QtCore import QEvent, Qt, QTimer
from PySide2.QtWidgets import (QButtonGroup, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QMainWindow, QMessageBox, QProgressBar,
                               QPushButton, QSpinBox, QSplitter, QVBoxLayout, QWidget)

from . import enable, gcode_parser
from .console import Console
from .editor import CodeEditor
from .toolpath_view import ToolpathView

PROGRAM_DIR = Path.home() / 'cnc_programs'
FILE_FILTER = 'G-code (*.nc *.ngc *.gcode *.tap *.txt);;All files (*)'
DIALOG = QFileDialog.DontUseNativeDialog    # Qt's own dialog follows the dark style
LINK_TIMEOUT_S = 1.5    # no /cnc/status for this long = manager lost
STEPS_MM = ('0.01', '0.1', '1', '10')
RPM_MAX = 10000         # grblHAL $30 (docs/grbl_settings.txt)
TONES = {'IDLE': 'ok', 'ALARM': 'err', 'HOLD': 'warn', 'DISCONNECTED': 'off'}   # others: busy
LEGEND = ('<span style="color:#38bdf8">━ CUT</span>&nbsp;&nbsp;'
          '<span style="color:#22c55e">━ DONE</span>&nbsp;&nbsp;'
          '<span style="color:#6b7685">╌ RAPID</span>&nbsp;&nbsp;'
          '<span style="color:#c084fc">┈ PROBE</span>&nbsp;&nbsp;'
          '<span style="color:#f0a020">╌ ENVELOPE ━ TRAIL</span>')


def panel(number, title):
    """Return (frame, header row, body) of a numbered panel like '01  POSITION'."""
    frame = QFrame(objectName='panel')
    body = QVBoxLayout(frame)
    body.setContentsMargins(12, 10, 12, 12)
    body.setSpacing(8)
    header = QHBoxLayout()
    header.addWidget(label(f'<span style="color:#f0a020">{number}</span>&nbsp;&nbsp;{title}',
                           'panelTitle'))
    body.addLayout(header)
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
    """Header; position, jog, spindle; toolpath and job control; program and console."""

    def __init__(self, ros, bridge):
        super().__init__()
        self.ros = ros
        self.status = {}            # last /cnc/status
        self.last_status = None     # time.monotonic() when it arrived
        self.connected = False
        self.pending = {}           # call id -> command, own group-A calls without reply
        self.params = None          # manager parameters, read once per connection
        self.params_asked = False
        self.path = None            # program file in the editor (absolute path)
        self.sent = []              # file line of each line the manager sends
        self.run_started = None     # time.monotonic() when the program started
        self.closing_now = False    # Ctrl+C: close without asking

        PROGRAM_DIR.mkdir(exist_ok=True)
        self.setWindowTitle('ORIN·MILL · CNC operator')
        self.resize(1680, 980)
        self.build()

        bridge.status.connect(self.on_status)
        bridge.position.connect(self.on_position)
        bridge.reply.connect(self.on_reply)
        bridge.log.connect(self.console.add)
        bridge.driver.connect(self.on_driver)
        bridge.parameters.connect(self.on_parameters)

        # 4 Hz: link timeout and elapsed time. It also lets Python run the Ctrl+C handler,
        # which cannot run while Qt's C++ event loop waits.
        self.timer = QTimer(self, interval=250, timeout=self.on_tick)
        self.timer.start()
        self.program_changed()

    # ================================================================ layout

    def build(self):
        central = QWidget(objectName='central')
        page = QVBoxLayout(central)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(0)
        page.addWidget(self.build_header())

        left = QWidget()
        left.setFixedWidth(330)
        column = QVBoxLayout(left)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(10)
        column.addWidget(self.build_position())
        column.addWidget(self.build_jog())
        column.addWidget(self.build_spindle())
        column.addStretch()

        middle = QVBoxLayout()
        middle.setSpacing(10)
        middle.addWidget(self.build_toolpath(), 1)
        middle.addWidget(self.build_job())

        right = QSplitter(Qt.Vertical)
        right.addWidget(self.build_program())
        right.addWidget(self.build_console())

        body = QHBoxLayout()
        body.setContentsMargins(10, 10, 10, 10)
        body.setSpacing(10)
        body.addWidget(left)
        body.addLayout(middle, 3)
        body.addWidget(right, 2)
        page.addLayout(body, 1)
        self.setCentralWidget(central)

        # Buttons per manager command, switched in refresh(). pause/resume share hold_button.
        self.controls = {
            'home': [self.home_button],
            'unlock': [self.unlock_button],
            'probe': [self.probe_button],
            'start_program': [self.run_button],
            'send_gcode': [self.send_button, *self.zero_buttons, *self.spindle_buttons],
            'jog_step': self.jog_buttons,
            'stop': [self.stop_button, self.big_stop],
        }

    def build_header(self):
        bar = QFrame(objectName='header')
        row = QHBoxLayout(bar)
        row.setContentsMargins(16, 8, 16, 8)
        row.setSpacing(10)
        row.addWidget(label('ORIN·MILL<br><span style="font-size:7pt; color:#6b7685">'
                            'GRBLHAL · ROS 2 · JETSON ORIN</span>', 'brand'))
        row.addSpacing(24)

        self.pill = label('', 'pill')
        self.source = label('SRC —', 'badge')
        self.homed = label('', 'badge')
        self.realtime = label('NO REALTIME: PAUSE/STOP UNAVAILABLE, USE THE E-STOP', 'badge')
        set_tone(self.realtime, 'err')
        for widget in (self.pill, self.source, self.homed, self.realtime):
            row.addWidget(widget)
        row.addStretch()

        self.link = label('', 'badge')
        row.addWidget(self.link)
        # A software stop (/cnc/stop); the emergency stop is the hardware button.
        self.big_stop = button('■  STOP', lambda: self.send('stop'), 'bigStop')
        self.big_stop.setToolTip('Software stop (/cnc/stop). The emergency stop is the '
                                 'hardware button on the machine.')
        row.addWidget(self.big_stop)
        return bar

    def build_position(self):
        frame, header, body = panel('01', 'POSITION')
        header.addStretch()
        header.addWidget(label('MPOS', 'tag'))

        self.dro, self.zero_buttons = {}, []
        for axis in 'XYZ':
            row_frame = QFrame(objectName='axis')
            row_frame.setProperty('axis', axis)
            row = QHBoxLayout(row_frame)
            row.setContentsMargins(10, 2, 6, 2)
            name = label(axis, 'axisName')
            name.setProperty('axis', axis)
            self.dro[axis] = label('+0.000', 'dro')
            self.dro[axis].setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            zero = button('0', lambda a=axis: self.mdi(f'G10 L20 P1 {a}0'), 'zero')
            zero.setToolTip(f'Work {axis} zero at the current position (G10 L20 P1 {axis}0)')
            self.zero_buttons.append(zero)
            row.addWidget(name)
            row.addWidget(self.dro[axis], 1)
            row.addWidget(label('mm', 'unit'))
            row.addWidget(zero)
            body.addWidget(row_frame)

        body.addWidget(label('machine coordinates · 0 sets the G54 work zero', 'hint'))
        return frame

    def build_jog(self):
        frame, header, body = panel('02', 'JOG')
        body.addWidget(label('STEP · MM', 'caption'))

        steps = QHBoxLayout()
        steps.setSpacing(4)
        self.step_group = QButtonGroup(self)
        for text in STEPS_MM + ('CONT',):
            step = button(text, name='segment', checkable=True)
            step.setChecked(text == '1')
            self.step_group.addButton(step)
            steps.addWidget(step)
        self.cont_button = step
        self.cont_button.setToolTip('Hold a jog button to move, release to stop')
        self.step_group.buttonClicked.connect(self.show_step)
        body.addLayout(steps)

        feed = QHBoxLayout()
        feed.addWidget(label('JOG FEED', 'caption'))
        feed.addStretch()
        self.feed_label = label('— mm/min', 'accent')
        feed.addWidget(self.feed_label)
        body.addLayout(feed)
        body.addWidget(label('manager parameter jog_feed_mm_min (read only)', 'hint'))

        grid = QGridLayout()
        grid.setSpacing(6)
        grid.setColumnMinimumWidth(3, 10)   # gap between XY cross and Z column
        self.jog_buttons = []
        for text, axis, sign, row, column in (
                ('Y+', 'y', 1, 0, 1), ('X−', 'x', -1, 1, 0), ('X+', 'x', 1, 1, 2),
                ('Y−', 'y', -1, 2, 1), ('Z+', 'z', 1, 0, 4), ('Z−', 'z', -1, 2, 4)):
            jog = button(text, name='jog')
            # pressed/released instead of clicked, so that CONT can move while held.
            jog.pressed.connect(lambda a=axis, s=sign: self.jog_pressed(a, s))
            jog.released.connect(lambda: self.stop_cont('released'))
            grid.addWidget(jog, row, column)
            self.jog_buttons.append(jog)
        self.step_label = label('1 mm', 'stepLabel')
        self.step_label.setAlignment(Qt.AlignCenter)
        grid.addWidget(self.step_label, 1, 1)
        body.addLayout(grid)
        return frame

    def build_spindle(self):
        frame, header, body = panel('03', 'SPINDLE')
        header.addStretch()
        header.addWidget(label('M3 · M4 · M5 via MDI', 'hint'))

        row = QHBoxLayout()
        self.rpm = QSpinBox(objectName='rpm')
        self.rpm.setRange(0, RPM_MAX)
        self.rpm.setSingleStep(100)
        self.rpm.setValue(5000)
        self.rpm.setButtonSymbols(QSpinBox.NoButtons)
        self.rpm.setAlignment(Qt.AlignCenter)
        row.addWidget(button('−', lambda: self.rpm.setValue(self.rpm.value() - 1000), 'round'))
        row.addWidget(self.rpm, 1)
        row.addWidget(button('+', lambda: self.rpm.setValue(self.rpm.value() + 1000), 'round'))
        body.addLayout(row)
        body.addWidget(label('TARGET RPM', 'caption'), alignment=Qt.AlignCenter)

        buttons = QHBoxLayout()
        self.spindle_buttons = [
            button('CW', lambda: self.mdi(f'M3 S{self.rpm.value()}')),
            button('CCW', lambda: self.mdi(f'M4 S{self.rpm.value()}')),
            button('OFF', lambda: self.mdi('M5'), 'spindleOff'),
        ]
        for widget in self.spindle_buttons:
            buttons.addWidget(widget)
        body.addLayout(buttons)
        body.addWidget(label('the spindle state is not reported back', 'hint'))
        return frame

    def build_toolpath(self):
        frame, header, body = panel('04', 'TOOLPATH')
        self.view = ToolpathView()

        # Machine and program are separate frames: without a work offset they cannot overlap.
        frames = QButtonGroup(self)
        for text in ('MACHINE', 'PROGRAM'):
            choice = button(text, lambda f=text.lower(): self.view.set_frame(f), 'segment', True)
            choice.setChecked(text == 'MACHINE')
            frames.addButton(choice)
            header.addWidget(choice)
        header.addStretch()

        for layer in ('grid', 'rapids', 'trail', 'envelope'):
            toggle = button(layer.upper(), name='toggle', checkable=True)
            toggle.setChecked(True)
            toggle.toggled.connect(lambda on, name=layer: self.view.set_visible(name, on))
            header.addWidget(toggle)
        header.addSpacing(8)
        header.addWidget(button('−', lambda: self.view.zoom(1 / 1.25), 'icon'))
        header.addWidget(button('+', lambda: self.view.zoom(1.25), 'icon'))
        header.addWidget(button('FIT', self.view.fit, 'icon'))
        body.addWidget(self.view, 1)

        footer = QHBoxLayout()
        self.program_info = label('', 'hint')
        footer.addWidget(self.program_info)
        footer.addStretch()
        footer.addWidget(label(LEGEND, 'hint'))
        footer.addSpacing(12)
        footer.addWidget(label('drag pan · wheel zoom · dbl-click fit', 'hint'))
        body.addLayout(footer)
        return frame

    def build_job(self):
        frame, header, body = panel('05', 'JOB CONTROL')
        header.addStretch()
        self.job_program = label('', 'hint')
        header.addWidget(self.job_program)

        row = QHBoxLayout()
        self.run_button = button('▶  RUN', self.run_program, 'run')
        self.hold_button = button('❚❚  HOLD', self.hold_or_resume, 'hold')
        self.stop_button = button('■  STOP', lambda: self.send('stop'), 'stop')
        self.home_button = button('⌂  HOME', lambda: self.send('home'))
        self.unlock_button = button('UNLOCK', lambda: self.send('unlock'))
        self.probe_button = button('PROBE Z', self.probe)
        for widget in (self.run_button, self.hold_button, self.stop_button,
                       self.home_button, self.unlock_button, self.probe_button):
            row.addWidget(widget)
        row.addStretch()
        body.addLayout(row)

        info = QHBoxLayout()
        self.line_label = label('', 'info')
        self.percent_label = label('', 'accent')
        self.elapsed_label = label('ELAPSED 0:00', 'info')
        info.addWidget(self.line_label)
        info.addStretch()
        info.addWidget(self.percent_label)
        info.addStretch()
        info.addWidget(self.elapsed_label)
        body.addLayout(info)
        self.progress = QProgressBar(textVisible=False)
        body.addWidget(self.progress)
        return frame

    def build_program(self):
        frame, header, body = panel('06', 'PROGRAM')
        self.program_name = label('', 'accent')
        self.program_lines = label('', 'hint')
        header.addWidget(self.program_name)
        header.addWidget(self.program_lines)
        header.addStretch()

        row = QHBoxLayout()
        for text, slot in (('NEW', self.new_program), ('OPEN', self.open_program),
                           ('SAVE', self.save_program), ('SAVE AS', self.save_program_as)):
            row.addWidget(button(text, slot, 'small'))
        row.addStretch()
        body.addLayout(row)

        self.editor = CodeEditor()
        self.editor.document().modificationChanged.connect(self.show_name)
        # Re-parse 300 ms after the last keystroke, not on every one.
        self.parse_timer = QTimer(self, singleShot=True, interval=300,
                                  timeout=self.program_changed)
        self.editor.textChanged.connect(self.parse_timer.start)
        body.addWidget(self.editor, 1)
        return frame

    def build_console(self):
        frame, header, body = panel('07', 'CONSOLE')
        self.console = Console()

        kinds = QButtonGroup(self)
        for kind in ('all', 'cmd', 'resp', 'err'):
            choice = button(kind.upper(), lambda k=kind: self.console.show_only(k), 'segment',
                            True)
            choice.setChecked(kind == 'all')
            kinds.addButton(choice)
            header.addWidget(choice)
        header.addStretch()
        follow = button('AUTO', name='toggle', checkable=True)
        follow.setChecked(True)
        follow.setToolTip('Scroll to the newest entry')
        follow.toggled.connect(lambda on: setattr(self.console, 'follow', on))
        header.addWidget(follow)
        header.addWidget(button('SAVE', self.save_console, 'small'))
        header.addWidget(button('CLEAR', self.console.clear, 'small'))
        body.addWidget(self.console, 1)

        mdi = QHBoxLayout()
        # The manager refuses '$' commands and realtime characters, so none are suggested here.
        self.mdi_input = QLineEdit(placeholderText='MDI · e.g. G0 X10 Y10  ·  G1 Z-1 F100')
        self.mdi_input.returnPressed.connect(self.send_mdi)
        self.send_button = button('➤  SEND', self.send_mdi, 'send')
        mdi.addWidget(self.mdi_input, 1)
        mdi.addWidget(self.send_button)
        body.addLayout(mdi)
        return frame

    # ================================================================ commands

    def send(self, command, data=None, note=''):
        """Call a /cnc service; the manager's answer arrives in on_reply()."""
        text = command if data is None else f'{command} {data}'
        call_id = self.ros.call(command, data)
        if call_id is None:
            self.console.add('err', f'{text}: service not available (cnc_manager running?)')
            return
        self.console.add('cmd', f'{text} ({note})' if note else text)
        if command in enable.GROUP_A:
            self.pending[call_id] = command
            self.refresh()

    def mdi(self, line):
        self.send('send_gcode', line)

    def send_mdi(self):
        line = self.mdi_input.text().strip()
        if line and self.send_button.isEnabled():
            self.mdi(line)
            self.mdi_input.selectAll()  # typing replaces it, Enter sends it again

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

    def jog_pressed(self, axis, sign):
        """Step mode: one step now. CONT: pieces until the button is released."""
        name = f'{axis.upper()}{"+" if sign > 0 else "−"}'
        direction = tuple(float(sign) if a == axis else 0.0 for a in 'xyz')
        if self.cont_button.isChecked():
            self.console.add('cmd', f'jog {name} continuous')
            self.ros.start_cont(direction, f'jog {name} continuous')
        else:
            step_mm = float(self.step_group.checkedButton().text())
            text = f'jog {axis.upper()}{sign * step_mm:+g} mm'
            self.console.add('cmd', text)
            self.ros.jog(*(d * step_mm / 1000.0 for d in direction), text)    # mm -> m

    def stop_cont(self, why):
        """End a continuous jog: no more pieces, then /cnc/stop (it drops the queued ones)."""
        if self.ros.stop_cont():
            self.send('stop', note=why)

    def show_step(self, step):
        self.step_label.setText('hold' if step is self.cont_button else f'{step.text()} mm')

    # ================================================================ program file

    def new_program(self):
        if self.discard_ok():
            self.editor.clear()
            self.path = None
            self.editor.document().setModified(False)
            self.program_changed()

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

    def save_program(self):
        if self.path is None:
            self.save_program_as()
            return
        text = self.editor.toPlainText()
        try:
            Path(self.path).write_text(text if text.endswith('\n') else text + '\n',
                                       encoding='utf-8')
        except OSError as error:
            self.console.add('err', f'save {self.path}: {error}')
            return
        self.editor.document().setModified(False)
        self.console.add('resp', f'saved {self.path}')

    def save_program_as(self):
        start = self.path or str(PROGRAM_DIR / 'program.nc')
        path, _ = QFileDialog.getSaveFileName(self, 'Save program', start, FILE_FILTER,
                                              options=DIALOG)
        if path:
            self.path = str(Path(path).resolve())
            self.save_program()

    def discard_ok(self):
        """Return True if nothing is unsaved or the user lets the changes go."""
        if not self.editor.document().isModified():
            return True
        answer = QMessageBox.question(self, 'Unsaved changes',
                                      'Discard the unsaved changes of the program?')
        return answer == QMessageBox.Yes

    def program_changed(self):
        """Re-read the editor text: line mapping, toolpath, size."""
        text = self.editor.toPlainText()
        self.sent = gcode_parser.sent_lines(text)
        moves = gcode_parser.parse(text)
        self.view.set_program(moves)
        box = gcode_parser.bounds(moves)
        size = f'BOUNDS {box[2] - box[0]:.1f} × {box[3] - box[1]:.1f} mm · ' if box else ''
        self.program_info.setText(f'{size}PATH {gcode_parser.length(moves) / 1000:.2f} m · '
                                  f'{len(self.sent)} lines to send')
        self.show_name()

    def show_name(self, *_):
        name = Path(self.path).name if self.path else 'untitled'
        modified = self.editor.document().isModified()
        self.program_name.setText(name + (' ●' if modified else ''))
        self.program_lines.setText(f'{self.editor.blockCount()} ln')
        self.refresh()      # RUN needs a saved file

    def save_console(self):
        path, _ = QFileDialog.getSaveFileName(self, 'Save console',
                                              str(Path.home() / 'cnc_console.log'),
                                              options=DIALOG)
        if path:
            try:
                self.console.save(path)
            except OSError as error:
                self.console.add('err', f'save {path}: {error}')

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
            self.dro[axis].setText(f'{metres * 1000.0:+.3f}')     # m -> mm
        self.refresh()

    def on_position(self, x, y, z):
        self.view.add_position(x * 1000.0, y * 1000.0)            # m -> mm

    def on_reply(self, call_id, command, success, message):
        self.ros.gui_arrival(call_id)
        self.pending.pop(call_id, None)
        self.console.add('resp' if success else 'err', f'{command}: {message}')
        self.refresh()

    def on_driver(self, driver):
        self.source.setText(f'SRC {driver}')
        set_tone(self.source, {'SIMULATOR': 'ok', 'MACHINE': 'warn'}.get(driver, 'err'))

    def on_parameters(self, params):
        self.params = params
        self.feed_label.setText(f'{params["jog_feed_mm_min"]:g} mm/min')
        self.view.set_envelope(params['x_limits_mm'], params['y_limits_mm'])
        limits = ' '.join(f'{axis.upper()}{params[f"{axis}_limits_mm"]}' for axis in 'xyz')
        self.console.add('resp', f'manager parameters: jog feed '
                                 f'{params["jog_feed_mm_min"]:g} mm/min, soft limits {limits}')
        self.refresh()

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

    # ================================================================ display

    def refresh(self):
        """Bring indicators and buttons in line with status, link, pending calls and editor."""
        status = self.status if self.connected else {}
        state = status.get('state', '')
        homed = status.get('homed', False)
        realtime = status.get('realtime_available', False)

        self.pill.setText(state or 'NO LINK')
        set_tone(self.pill, TONES.get(state, 'busy') if state else 'off')
        self.homed.setText('HOMED' if homed else 'NOT HOMED')
        set_tone(self.homed, 'ok' if homed else 'warn')
        self.realtime.setVisible(self.connected and not realtime)
        if not self.connected:
            link, tone = '● NO MANAGER', 'err'
        elif state == 'DISCONNECTED':
            link, tone = '● NO GRBL', 'warn'
        else:
            link, tone = '● LINK', 'ok'
        self.link.setText(link)
        set_tone(self.link, tone)
        self.show_program(status)

        ready = self.path is not None and not self.editor.document().isModified()
        flags = enable.enabled(state, homed, realtime, self.connected, bool(self.pending), ready)
        flags['probe'] = flags['probe'] and self.params is not None   # its question needs them
        for command, widgets in self.controls.items():
            for widget in widgets:
                widget.setEnabled(flags[command])
        holding = state == 'HOLD'
        self.hold_button.setText('▶  RESUME' if holding else '❚❚  HOLD')
        self.hold_button.setEnabled(flags['resume' if holding else 'pause'])
        self.cont_button.setEnabled(self.params is not None)     # piece size from jog feed
        self.editor.setReadOnly(state in ('RUNNING', 'HOLD'))
        if not flags['jog_step']:
            self.stop_cont('jog not allowed')

    def show_program(self, status):
        """Line i/N, progress, the running line in the editor and the done moves in the view."""
        line, count = status.get('line', 0), status.get('line_count', 0)
        program = status.get('program', '')
        running = status.get('state') in ('RUNNING', 'HOLD')
        self.job_program.setText(Path(program).name)
        self.line_label.setText(f'LINE {line} / {count}')
        percent = 100 * line // count if count else 0
        self.percent_label.setText(f'{percent}%')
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
        self.elapsed_label.setText(f'ELAPSED {seconds // 60}:{seconds % 60:02d}')

    # ================================================================ window events

    def close_now(self):
        """Close without asking about unsaved changes (Ctrl+C in the terminal)."""
        self.closing_now = True
        self.close()

    def closeEvent(self, event):
        """Stop a continuous jog before ROS goes down; cnc_manager keeps running."""
        if not self.closing_now and not self.discard_ok():
            event.ignore()
            return
        if self.ros.stop_cont():
            self.ros.stop_now()
        event.accept()

    def changeEvent(self, event):
        """Focus lost: stop a continuous jog, the button release might never arrive."""
        if event.type() == QEvent.ActivationChange and not self.isActiveWindow():
            self.stop_cont('focus lost')
        super().changeEvent(event)
