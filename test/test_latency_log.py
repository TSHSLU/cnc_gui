"""Tests for latency_log.py: when rows are written and what they contain."""

import csv

from cnc_gui.latency_log import COLUMNS, LatencyLog, WAIT_NS


def rows(path):
    with open(path, encoding='utf-8') as file:
        return list(csv.DictReader(file))


def test_service_row_with_state_change(tmp_path):
    path = tmp_path / 'log.csv'
    log = LatencyLog(path)
    log.status('IDLE', 0)
    log.sent(1, 'send_gcode G0 X10', '/cnc/send_gcode', 100)
    log.status('MDI', 300)
    log.reply(1, 500, True, 'ok: G0 X10')
    assert rows(path) == []         # the GUI-thread time is still missing
    log.gui(1, 520)
    log.status('IDLE', 600)
    (row,) = rows(path)
    assert list(row) == list(COLUMNS)
    assert (row['t_send_ns'], row['t_state_change_ns'], row['t_response_ns'], row['t_gui_ns']) \
        == ('100', '300', '500', '520')
    assert row['state_change'] == 'IDLE>MDI' and row['success'] == 'True'


def test_rejected_command_is_written_after_the_wait(tmp_path):
    path = tmp_path / 'log.csv'
    log = LatencyLog(path)
    log.status('ALARM', 0)
    log.sent(1, 'send_gcode G0 X1', '/cnc/send_gcode', 10)
    log.reply(1, 20, False, 'send_gcode nicht erlaubt im Zustand ALARM')
    log.gui(1, 30)
    log.status('ALARM', 20 + WAIT_NS)
    assert rows(path) == []
    log.status('ALARM', 21 + WAIT_NS)
    (row,) = rows(path)
    assert row['t_state_change_ns'] == '' and row['success'] == 'False'


def test_topic_row_needs_no_reply(tmp_path):
    path = tmp_path / 'log.csv'
    log = LatencyLog(path)
    log.status('IDLE', 0)
    log.sent(1, 'jog X+1.000 mm', '/cnc/jog_step', 10, reply=False)
    log.status('JOG', 40)
    (row,) = rows(path)
    assert row['t_response_ns'] == '' and row['state_change'] == 'IDLE>JOG'


def test_close_writes_open_rows(tmp_path):
    path = tmp_path / 'log.csv'
    log = LatencyLog(path)
    log.sent(1, 'home', '/cnc/home', 10)
    log.close()
    (row,) = rows(path)
    assert row['command'] == 'home' and row['t_response_ns'] == ''


def test_a_later_command_ends_the_search_for_a_state_change(tmp_path):
    path = tmp_path / 'log.csv'
    log = LatencyLog(path)
    log.status('IDLE', 0)
    log.sent(1, 'send_gcode $H', '/cnc/send_gcode', 10)
    log.reply(1, 20, False, '$-Befehle sind gesperrt')
    log.gui(1, 25)
    log.sent(2, 'send_gcode G0 X1', '/cnc/send_gcode', 30)
    log.status('MDI', 200)      # belongs to command 2, not to the rejected command 1
    first, = rows(path)
    assert first['command'] == 'send_gcode $H' and first['t_state_change_ns'] == ''
    log.reply(2, 300, True, 'ok: G0 X1')
    log.gui(2, 310)
    log.status('IDLE', 400)
    second = rows(path)[1]
    assert second['t_state_change_ns'] == '200' and second['state_change'] == 'IDLE>MDI'
