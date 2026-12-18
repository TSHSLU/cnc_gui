"""Program editor: plain text with line numbers, G-code colours and the running line marked."""

import re

from PySide2.QtCore import QRect, QSize, Qt
from PySide2.QtGui import QColor, QFont, QPainter, QSyntaxHighlighter, QTextCharFormat
from PySide2.QtGui import QTextCursor, QTextFormat
from PySide2.QtWidgets import QPlainTextEdit, QTextEdit, QWidget

RULES = [   # (pattern, colour, italic); later rules win, so comments come last
    (r'[Nn]\d+', '#6e7681', False),
    (r'[Gg]\d+(\.\d+)?', '#f0a020', False),
    (r'[Mm]\d+', '#e04cf0', False),
    (r'[XYZIJKRxyzijkr]\s*[-+]?[\d.]+', '#38bdf8', False),
    (r'[FSPfsp]\s*[-+]?[\d.]+', '#22c55e', False),
    (r'\([^)]*\)|;.*', '#6e7681', True),
]


class Highlighter(QSyntaxHighlighter):
    """Colours G and M codes, coordinates, feeds and comments."""

    def __init__(self, document):
        super().__init__(document)
        self.rules = []
        for pattern, colour, italic in RULES:
            style = QTextCharFormat()
            style.setForeground(QColor(colour))
            style.setFontItalic(italic)
            self.rules.append((re.compile(pattern), style))

    def highlightBlock(self, text):
        for pattern, style in self.rules:
            for match in pattern.finditer(text):
                self.setFormat(match.start(), match.end() - match.start(), style)


class LineNumbers(QWidget):
    """Left margin of the editor; the editor paints it."""

    def __init__(self, editor):
        super().__init__(editor)
        self.editor = editor

    def sizeHint(self):
        return QSize(self.editor.margin(), 0)

    def paintEvent(self, event):
        self.editor.paint_numbers(event)


class CodeEditor(QPlainTextEdit):
    """QPlainTextEdit with a line number margin and a marker for the line that runs."""

    def __init__(self):
        super().__init__()
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setFont(QFont('DejaVu Sans Mono', 10))
        self.running = None     # file line (1-based) that runs now, or None
        self.numbers = LineNumbers(self)
        self.highlighter = Highlighter(self.document())
        self.blockCountChanged.connect(self.update_margin)
        self.updateRequest.connect(self.scroll_numbers)
        self.update_margin()

    def margin(self):
        digits = max(3, len(str(self.blockCount())))
        return 14 + self.fontMetrics().horizontalAdvance('9') * digits

    def update_margin(self):
        self.setViewportMargins(self.margin(), 0, 0, 0)

    def scroll_numbers(self, rect, dy):
        if dy:
            self.numbers.scroll(0, dy)
        else:
            self.numbers.update(0, rect.y(), self.numbers.width(), rect.height())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        area = self.contentsRect()
        self.numbers.setGeometry(QRect(area.left(), area.top(), self.margin(), area.height()))

    def paint_numbers(self, event):
        """Paint the numbers of the visible lines; the running one in amber."""
        painter = QPainter(self.numbers)
        painter.fillRect(event.rect(), QColor('#0d1117'))
        block = self.firstVisibleBlock()
        top = self.blockBoundingGeometry(block).translated(self.contentOffset()).top()
        height = self.fontMetrics().height()
        while block.isValid() and top <= event.rect().bottom():
            number = block.blockNumber() + 1
            painter.setPen(QColor('#e3b341' if number == self.running else '#6e7681'))
            painter.drawText(0, int(top), self.numbers.width() - 6, height, Qt.AlignRight,
                             str(number))
            top += self.blockBoundingRect(block).height()
            block = block.next()

    def mark_running(self, number):
        """Mark file line number (1-based) as running and scroll to it; None clears it."""
        if number == self.running:
            return
        self.running = number
        selections = []
        if number:
            marker = QTextEdit.ExtraSelection()
            style = QTextCharFormat()
            style.setBackground(QColor('#3a3020'))
            style.setProperty(QTextFormat.FullWidthSelection, True)
            marker.format = style
            marker.cursor = QTextCursor(self.document().findBlockByNumber(number - 1))
            selections.append(marker)
            self.setTextCursor(marker.cursor)
            self.centerCursor()
        self.setExtraSelections(selections)
        self.numbers.update()
