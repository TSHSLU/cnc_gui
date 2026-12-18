"""Log and MDI input: own commands, the manager's replies and /rosout of the CNC nodes."""

from datetime import datetime
import html

from PySide2.QtCore import Qt
from PySide2.QtWidgets import QLineEdit, QPlainTextEdit

MAX_ENTRIES = 2000
HISTORY = 100
STYLE = {   # kind -> (marker, colour)
    'cmd': ('»', '#e3b341'),
    'resp': ('«', '#c9d1d9'),
    'err': ('!', '#ff6b6b'),
}


class Console(QPlainTextEdit):
    """Read-only log; it follows new entries unless the user scrolled up."""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setMaximumBlockCount(MAX_ENTRIES)
        self.setPlaceholderText('Type a command below and press Enter. ↑ repeats earlier ones.')

    def add(self, kind, text):
        """Append one entry ('cmd', 'resp' or 'err')."""
        stamp = datetime.now().strftime('%H:%M:%S')
        marker, colour = STYLE[kind]
        bar = self.verticalScrollBar()
        at_end = bar.value() == bar.maximum()
        self.appendHtml(f'<span style="color:#6e7681">{stamp}</span> '
                        f'<span style="color:{colour}">{marker} {html.escape(text)}</span>')
        if at_end:
            bar.setValue(bar.maximum())


class MdiInput(QLineEdit):
    """One-line G-code input; Up and Down walk through the lines sent before."""

    def __init__(self):
        super().__init__(placeholderText='Type a command, e.g. G0 X10 Y10')
        self.history = []
        self.index = 0      # position in history; len(history) = the new, empty line

    def remember(self, line):
        """Store a sent line (no direct repeats) and start a new, empty line."""
        if not self.history or self.history[-1] != line:
            self.history = (self.history + [line])[-HISTORY:]
        self.index = len(self.history)
        self.clear()

    def keyPressEvent(self, event):
        step = {Qt.Key_Up: -1, Qt.Key_Down: 1}.get(event.key())
        if step is None or not self.history:
            super().keyPressEvent(event)
            return
        self.index = min(max(self.index + step, 0), len(self.history))
        self.setText(self.history[self.index] if self.index < len(self.history) else '')
