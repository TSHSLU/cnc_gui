"""
G-code reader for the toolpath view and the program line mapping, without Qt or rclpy.

parse() turns a program into XY polylines in work coordinates (mm). It knows G0/G1/G2/G3 with
I/J, G90/G91, G20/G21, G17-G19, G38.x (probe) and comments; other words are ignored.
sent_lines() tells which file line is the n-th line the manager sends, because the manager's
'line' counter in /cnc/status skips comments and blank lines.
"""

from collections import namedtuple
import math
import re

from cnc_manager.core.gcode import clean_line

WORD = re.compile(r'([A-Z])\s*([-+]?(?:\d+\.?\d*|\.\d+))')
ARC_STEP_RAD = math.radians(5)      # arcs are drawn as polylines with this angle per piece
NO_MOVE = {4.0, 10.0, 28.0, 30.0, 53.0, 92.0}   # axis words here are no move in work coordinates

# kind: 'rapid', 'cut' or 'probe'; line: file line (1-based); points: [(x, y), ...] in mm
Move = namedtuple('Move', 'kind line points')


def sent_lines(text):
    """Return the file line number (1-based) of every line the manager sends, in order."""
    # Same filter as cnc_manager.core.gcode.program_lines: comments, blank lines and '%' go.
    return [number for number, raw in enumerate(text.split('\n'), 1)
            if clean_line(raw.rstrip('\r')) not in ('', '%')]


def parse(text):
    """Return the moves of a program as a list of Move (work coordinates, mm)."""
    moves = []
    pos = [0.0, 0.0, 0.0]
    motion, absolute, scale, plane = 0, True, 1.0, 17

    for number, raw in enumerate(text.split('\n'), 1):
        words = WORD.findall(clean_line(raw.rstrip('\r')).upper())
        codes = [float(value) for letter, value in words if letter == 'G']

        for code in codes:
            if code in (0.0, 1.0, 2.0, 3.0):
                motion = int(code)
            elif code in (17.0, 18.0, 19.0):
                plane = int(code)
            elif code in (20.0, 21.0):
                scale = 25.4 if code == 20.0 else 1.0
            elif code in (90.0, 91.0):
                absolute = code == 90.0

        values = {letter: float(value) * scale for letter, value in words if letter in 'XYZIJ'}
        if NO_MOVE.intersection(codes) or not any(axis in values for axis in 'XYZ'):
            continue

        end = [values.get(axis, pos[i]) if absolute else pos[i] + values.get(axis, 0.0)
               for i, axis in enumerate('XYZ')]
        probe = any(38.0 <= code < 39.0 for code in codes)

        if probe:
            moves.append(Move('probe', number, [tuple(pos[:2]), tuple(end[:2])]))
        elif motion in (2, 3) and plane == 17 and ('I' in values or 'J' in values):
            points = arc(pos, end, values.get('I', 0.0), values.get('J', 0.0), motion == 2)
            moves.append(Move('cut', number, points))
        else:
            # Arcs without I/J (R format) or outside XY are drawn as straight lines.
            kind = 'rapid' if motion == 0 else 'cut'
            moves.append(Move(kind, number, [tuple(pos[:2]), tuple(end[:2])]))
        pos = end

    return moves


def arc(start, end, i, j, clockwise):
    """Return the XY points of an arc from start to end around start + (i, j)."""
    cx, cy = start[0] + i, start[1] + j
    radius = math.hypot(start[0] - cx, start[1] - cy)
    begin = math.atan2(start[1] - cy, start[0] - cx)
    sweep = math.atan2(end[1] - cy, end[0] - cx) - begin

    # Turn the sweep into the arc's direction; start == end is a full circle.
    if clockwise and sweep >= -1e-9:
        sweep -= 2 * math.pi
    elif not clockwise and sweep <= 1e-9:
        sweep += 2 * math.pi

    steps = max(2, math.ceil(abs(sweep) / ARC_STEP_RAD))
    points = [(cx + radius * math.cos(begin + sweep * k / steps),
               cy + radius * math.sin(begin + sweep * k / steps)) for k in range(steps)]
    points.append((end[0], end[1]))     # end exactly where the program says
    return points


def bounds(moves):
    """Return (xmin, ymin, xmax, ymax) of all moves, or None without moves."""
    xs = [x for move in moves for x, _ in move.points]
    ys = [y for move in moves for _, y in move.points]
    return (min(xs), min(ys), max(xs), max(ys)) if xs else None


def length(moves):
    """Return the XY path length of all moves (mm)."""
    return sum(math.dist(a, b) for move in moves for a, b in zip(move.points, move.points[1:]))
