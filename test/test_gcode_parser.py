"""Tests for gcode_parser.py: toolpath moves and the program line mapping."""

import math

from cnc_gui.gcode_parser import bounds, length, parse, sent_lines
from cnc_manager.core.gcode import program_lines
import pytest

PROGRAM = """%
(square, 10 mm)
G21 G90
G0 X0 Y0   ; start

G1 X10 F300
Y10
X0
Y0
%
"""


def close(a, b):
    return a == pytest.approx(b, abs=1e-9)


def test_sent_lines_match_the_manager():
    numbers = sent_lines(PROGRAM)
    assert numbers == [3, 4, 6, 7, 8, 9]
    # Same count and same text as what the manager sends, line by line.
    sent = program_lines(PROGRAM)
    raw = PROGRAM.split('\n')
    assert len(sent) == len(numbers)
    assert all(raw[n - 1].startswith(line.split()[0]) for n, line in zip(numbers, sent))


def test_rapid_and_modal_cut():
    moves = parse(PROGRAM)
    assert [m.kind for m in moves] == ['rapid', 'cut', 'cut', 'cut', 'cut']
    assert [m.line for m in moves] == [4, 6, 7, 8, 9]
    assert moves[2].points == [(10.0, 0.0), (10.0, 10.0)]
    assert close(length(moves), 40.0)
    assert bounds(moves) == (0.0, 0.0, 10.0, 10.0)


def test_relative_and_inch():
    moves = parse('G91 G1 X1 Y2 F100\nX1\nG90 G20 G0 X1')
    assert moves[0].points[-1] == (1.0, 2.0)
    assert moves[1].points[-1] == (2.0, 2.0)
    assert moves[2].points[-1] == (25.4, 2.0)


def test_comments_and_words_without_move_are_ignored():
    moves = parse('(G0 X100)\nM3 S1000\nG4 P2\nG10 L20 P1 X0\nN10 g1x5f100 ; X99')
    assert len(moves) == 1
    assert moves[0].line == 5 and moves[0].points[-1] == (5.0, 0.0)


def test_quarter_arcs():
    # From (10, 0) around (0, 0): clockwise ends at (0, -10), counter-clockwise at (0, 10).
    cw = parse('G0 X10 Y0\nG2 X0 Y-10 I-10 J0')[1]
    ccw = parse('G0 X10 Y0\nG3 X0 Y10 I-10 J0')[1]
    for move, sign in ((cw, -1), (ccw, 1)):
        assert move.kind == 'cut'
        assert all(close(math.hypot(x, y), 10.0) for x, y in move.points)
        mid = move.points[len(move.points) // 2]
        assert close(mid[0], 10 * math.cos(math.pi / 4))
        assert close(mid[1], sign * 10 * math.sin(math.pi / 4))
    assert length([cw]) == pytest.approx(10 * math.pi / 2, rel=1e-3)


def test_full_circle():
    move = parse('G0 X10 Y0\nG3 X10 Y0 I-10 J0')[1]
    assert move.points[0] == (10.0, 0.0) and move.points[-1] == (10.0, 0.0)
    assert length([move]) == pytest.approx(2 * math.pi * 10, rel=1e-3)
    assert bounds([move]) == pytest.approx((-10, -10, 10, 10), abs=1e-6)


def test_arc_without_ij_is_a_line_and_probe_is_marked():
    moves = parse('G2 X5 Y5 R5\nG38.2 Z-10 F50')
    assert moves[0].points == [(0.0, 0.0), (5.0, 5.0)]
    assert moves[1].kind == 'probe'


def test_empty_program():
    assert parse('') == [] and bounds([]) is None and length([]) == 0
