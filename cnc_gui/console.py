"""Console: the GUI's own commands and the replies to them, plus /rosout of the CNC nodes."""

from collections import deque
from datetime import datetime
import html

from PySide2.QtWidgets import QPlainTextEdit

MAX_ENTRIES = 2000
STYLE = {   # kind -> (marker, colour)
    'cmd': ('»', '#f0a020'),
    'resp': ('«', '#c9d1d9'),
    'err': ('!', '#ef4444'),
}


class Console(QPlainTextEdit):
    """Read-only log with a kind filter (all / cmd / resp / err) and optional auto-scroll."""

    def __init__(self):
        super().__init__()
        self.setReadOnly(True)
        self.setMaximumBlockCount(MAX_ENTRIES)
        self.entries = deque(maxlen=MAX_ENTRIES)    # kept for re-filtering and saving
        self.shown = 'all'
        self.follow = True

    def add(self, kind, text):
        """Append one entry ('cmd', 'resp' or 'err')."""
        entry = (datetime.now().strftime('%H:%M:%S.%f')[:-3], kind, text)
        self.entries.append(entry)
        if self.shown in ('all', kind):
            self.write(entry)

    def write(self, entry):
        stamp, kind, text = entry
        marker, colour = STYLE[kind]
        bar = self.verticalScrollBar()
        keep = bar.value()
        self.appendHtml(f'<span style="color:#56606e">{stamp}</span> '
                        f'<span style="color:{colour}">{marker} {html.escape(text)}</span>')
        bar.setValue(bar.maximum() if self.follow else keep)

    def show_only(self, kind):
        """Show only one kind of entry ('all' for everything)."""
        self.shown = kind
        super().clear()
        for entry in self.entries:
            if kind in ('all', entry[1]):
                self.write(entry)

    def clear(self):
        """Forget all entries."""
        self.entries.clear()
        super().clear()

    def save(self, path):
        """Write all entries (unfiltered) as plain text."""
        with open(path, 'w', encoding='utf-8') as file:
            for stamp, kind, text in self.entries:
                file.write(f'{stamp} {STYLE[kind][0]} {text}\n')
