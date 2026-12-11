"""
Toolpath view: a 2D XY drawing with QPainter, in one of two coordinate frames.

/cnc/status has no work offset, so the program (work coordinates) and the machine (soft-limit
envelope, tool, trail: machine coordinates) cannot be laid over each other correctly. The view
shows one frame at a time and says which one, instead of drawing a misleading overlay.
"""

from collections import deque
import math

from PySide2.QtCore import QPointF, QRectF, Qt
from PySide2.QtGui import QBrush, QColor, QPainter, QPen, QPolygonF, QTransform
from PySide2.QtWidgets import QWidget

from .gcode_parser import bounds

COLOURS = {
    'background': '#0a0f15', 'grid': '#141c27', 'text': '#6b7685',
    'x_axis': '#7f1d1d', 'y_axis': '#14532d',
    'cut': '#38bdf8', 'done': '#22c55e', 'rapid': '#6b7685', 'probe': '#c084fc',
    'envelope': '#f0a020', 'trail': '#f0a020', 'tool': '#fbbf24',
}
FRAME_TEXT = {
    'machine': 'MACHINE · MPos (G53) · envelope = manager soft limits',
    'program': 'PROGRAM · work coordinates · work offset unknown, not placed on the machine',
}
GRID_MM = (0.1, 0.5, 1, 5, 10, 50, 100, 500)   # grid spacing: the first that is wide enough
GRID_MIN_PX = 28
TRAIL_POINTS = 20000
TRAIL_MIN_MM = 0.05     # a new trail point only after this much movement


def pen(name, width=1.5, style=Qt.SolidLine):
    """Return a cosmetic pen: its width is in pixels at any zoom."""
    result = QPen(QColor(COLOURS[name]), width, style)
    result.setCosmetic(True)
    return result


class ToolpathView(QWidget):
    """Draws program moves, or envelope, tool and trail; drag pans, wheel zooms, dbl-click fits."""

    def __init__(self):
        super().__init__()
        self.setMinimumSize(300, 200)
        self.frame = 'machine'
        self.visible = {'grid': True, 'rapids': True, 'trail': True, 'envelope': True}

        self.moves = []             # gcode_parser.Move list (work coordinates, mm)
        self.polygons = []          # one QPolygonF per move, built once per program
        self.done_below = 0         # moves on file lines below this one are done
        self.envelope = None        # (xmin, ymin, xmax, ymax) machine mm
        self.tool = None            # (x, y) machine mm
        self.trail = deque(maxlen=TRAIL_POINTS)

        self.scale = 2.0            # pixels per mm
        self.center = QPointF(0.0, 0.0)     # mm at the widget centre
        self.drag = None
        self.fitted = False

    # ---------------------------------------------------------------- data

    def set_program(self, moves):
        self.moves = moves
        self.polygons = [QPolygonF([QPointF(x, y) for x, y in move.points]) for move in moves]
        self.done_below = 0
        if self.frame == 'program':
            self.fit()
        self.update()

    def set_done(self, line):
        """Draw moves on file lines below line as done."""
        if line != self.done_below:
            self.done_below = line
            self.update()

    def set_envelope(self, x_limits, y_limits):
        self.envelope = (x_limits[0], y_limits[0], x_limits[1], y_limits[1])
        if self.frame == 'machine':
            self.fit()

    def add_position(self, x, y):
        """Take the live tool position (machine mm) and extend the trail."""
        self.tool = (x, y)
        if not self.trail or math.dist(self.trail[-1], self.tool) >= TRAIL_MIN_MM:
            self.trail.append(self.tool)
        if self.frame == 'machine':
            self.update()

    def set_frame(self, frame):
        self.frame = frame
        self.fit()

    def set_visible(self, layer, on):
        self.visible[layer] = on
        self.update()

    # ---------------------------------------------------------------- view

    def transform(self):
        """Return the mm to pixel mapping; Y points up."""
        t = QTransform()
        t.translate(self.width() / 2, self.height() / 2)
        t.scale(self.scale, -self.scale)
        t.translate(-self.center.x(), -self.center.y())
        return t

    def content(self):
        """Return (xmin, ymin, xmax, ymax) of what the current frame shows, or None."""
        if self.frame == 'program':
            return bounds(self.moves)
        points = list(self.trail) + ([self.tool] if self.tool else [])
        if self.envelope:
            points += [self.envelope[:2], self.envelope[2:]]
        if not points:
            return None
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        return min(xs), min(ys), max(xs), max(ys)

    def fit(self):
        """Zoom and pan so that the content of the frame fills the view."""
        xmin, ymin, xmax, ymax = self.content() or (-10, -10, 10, 10)
        width, height = max(xmax - xmin, 1.0), max(ymax - ymin, 1.0)
        self.scale = min(self.width() / (width * 1.15), self.height() / (height * 1.15))
        self.center = QPointF((xmin + xmax) / 2, (ymin + ymax) / 2)
        self.fitted = True
        self.update()

    def zoom(self, factor, anchor=None):
        """Zoom by factor; the mm point under anchor (pixels) stays where it is."""
        anchor = anchor or QPointF(self.width() / 2, self.height() / 2)
        before = self.transform().inverted()[0].map(QPointF(anchor))
        self.scale = min(max(self.scale * factor, 0.05), 2000.0)
        after = self.transform().inverted()[0].map(QPointF(anchor))
        self.center += before - after
        self.update()

    def resizeEvent(self, event):
        if not self.fitted:
            self.fit()

    def wheelEvent(self, event):
        self.zoom(1.2 ** (event.angleDelta().y() / 120), event.pos())

    def mousePressEvent(self, event):
        self.drag = event.pos()

    def mouseMoveEvent(self, event):
        if self.drag is not None:
            delta = event.pos() - self.drag
            self.center -= QPointF(delta.x() / self.scale, -delta.y() / self.scale)
            self.drag = event.pos()
            self.update()

    def mouseReleaseEvent(self, event):
        self.drag = None

    def mouseDoubleClickEvent(self, event):
        self.fit()

    # ---------------------------------------------------------------- drawing

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillRect(self.rect(), QColor(COLOURS['background']))
        t = self.transform()
        painter.setTransform(t)

        grid = self.draw_grid(painter, t)
        if self.frame == 'program':
            self.draw_program(painter)
        else:
            self.draw_machine(painter, t)

        # Text without the transform, which would mirror it.
        painter.resetTransform()
        painter.setPen(QColor(COLOURS['text']))
        painter.drawText(10, 18, FRAME_TEXT[self.frame])
        painter.drawText(10, self.height() - 10, f'grid {grid:g} mm · {self.scale:.2f} px/mm')

    def draw_grid(self, painter, t):
        """Draw grid and axes; return the grid spacing (mm)."""
        view = t.inverted()[0].mapRect(QRectF(self.rect()))
        step = next((mm for mm in GRID_MM if mm * self.scale >= GRID_MIN_PX), GRID_MM[-1])
        if self.visible['grid']:
            painter.setPen(pen('grid', 1))
            x = math.floor(view.left() / step) * step
            while x <= view.right():
                painter.drawLine(QPointF(x, view.top()), QPointF(x, view.bottom()))
                x += step
            y = math.floor(view.top() / step) * step
            while y <= view.bottom():
                painter.drawLine(QPointF(view.left(), y), QPointF(view.right(), y))
                y += step
        painter.setPen(pen('x_axis', 1))
        painter.drawLine(QPointF(view.left(), 0), QPointF(view.right(), 0))
        painter.setPen(pen('y_axis', 1))
        painter.drawLine(QPointF(0, view.top()), QPointF(0, view.bottom()))
        return step

    def draw_program(self, painter):
        styles = {
            'rapid': pen('rapid', 1, Qt.DashLine),
            'probe': pen('probe', 1.5, Qt.DotLine),
            'cut': pen('cut'),
            'done': pen('done'),
        }
        for move, polygon in zip(self.moves, self.polygons):
            if move.kind == 'rapid' and not self.visible['rapids']:
                continue
            style = 'done' if move.kind == 'cut' and move.line < self.done_below else move.kind
            painter.setPen(styles[style])
            painter.drawPolyline(polygon)

    def draw_machine(self, painter, t):
        if self.envelope and self.visible['envelope']:
            painter.setPen(pen('envelope', 1.2, Qt.DashLine))
            painter.setBrush(Qt.NoBrush)
            xmin, ymin, xmax, ymax = self.envelope
            painter.drawRect(QRectF(xmin, ymin, xmax - xmin, ymax - ymin))
        if self.visible['trail'] and len(self.trail) > 1:
            painter.setPen(pen('trail', 1.2))
            painter.drawPolyline(QPolygonF([QPointF(x, y) for x, y in self.trail]))
        if self.tool:
            # The tool in pixels: a dot with a soft halo, the same size at any zoom.
            painter.resetTransform()
            centre = t.map(QPointF(*self.tool))
            halo = QColor(COLOURS['tool'])
            halo.setAlpha(60)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QBrush(halo))
            painter.drawEllipse(centre, 10, 10)
            painter.setBrush(QBrush(QColor(COLOURS['tool'])))
            painter.drawEllipse(centre, 4, 4)
