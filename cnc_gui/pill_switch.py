"""Sliding on/off switch (a pill with a knob), painted with QPainter."""

from PySide2.QtCore import QRectF, QSize, Qt
from PySide2.QtGui import QColor, QPainter
from PySide2.QtWidgets import QAbstractButton

TRACK_ON, TRACK_OFF, KNOB = QColor('#4aa8ff'), QColor('#3d444d'), QColor('#f0f6fc')


class PillSwitch(QAbstractButton):
    """Checkable button drawn as a switch; the knob sits right when checked."""

    def __init__(self):
        super().__init__(checkable=True)
        self.setCursor(Qt.PointingHandCursor)

    def sizeHint(self):
        return QSize(52, 28)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setOpacity(1.0 if self.isEnabled() else 0.5)
        track = QRectF(1, 1, self.width() - 2, self.height() - 2)
        radius = track.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(TRACK_ON if self.isChecked() else TRACK_OFF)
        painter.drawRoundedRect(track, radius, radius)
        knob = track.height() - 6
        x = track.right() - knob - 3 if self.isChecked() else track.left() + 3
        painter.setBrush(KNOB)
        painter.drawEllipse(QRectF(x, track.top() + 3, knob, knob))
