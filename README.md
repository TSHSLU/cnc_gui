# cnc_gui

Desktop operator GUI (PySide2, Qt 5 Widgets) for the ROS 2 CNC transfer system. It is a separate
node and controls the machine **only through the `/cnc/*` interface of `cnc_manager`**. It never
talks to grbl_ros (`/cnc_001/*`) and never opens `/dev/cnc`.

**STOP is a software stop (`/cnc/stop`). The emergency stop is the hardware button on the machine.**

## Install (once)

```bash
sudo apt install python3-pyside2.qtcore python3-pyside2.qtgui python3-pyside2.qtwidgets
```

## Build

```bash
cd ~/grbl_ros_ws && source /opt/ros/humble/setup.bash
colcon build --symlink-install --packages-select cnc_gui
source install/setup.bash
```

## Run

The stack (`ros2 launch cnc_manager cnc.launch.py ...`) runs separately; the GUI can be started
and closed at any time without affecting it.

```bash
ros2 run cnc_gui gui                         # on the Jetson desktop
DISPLAY=:0 ros2 run cnc_gui gui              # over SSH, while logged in on the Jetson desktop
```

If `DISPLAY=:0` reports "Authorization required", also set
`XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority`.

Optional latency log (CSV, `time.monotonic_ns()`, one row per command):

```bash
ros2 run cnc_gui gui --ros-args -p latency_log:=/path/file.csv
```

Columns: `command, interface, t_send_ns, t_response_ns, t_state_change_ns, t_gui_ns,
state_change, success, message`. `/cnc/status` comes at 5 Hz, so a state change is seen up to
200 ms late, and a very short one (e.g. `G10`, a 0.01 mm jog) not at all: then the column stays
empty. A state change is only counted until the next command goes out.

## Test against the fake stack (no hardware)

Always in an isolated domain, so nothing reaches a real stack:

```bash
export ROS_DOMAIN_ID=77 ROS_LOCALHOST_ONLY=1
ros2 launch cnc_manager cnc.launch.py fake:=true     # terminal 1
ros2 run cnc_gui gui                                 # terminal 2, same two variables
```

The fake starts in ALARM: HOME (or UNLOCK), then jog, MDI, programs.

Unit tests (enable rules, G-code reader, latency log, flake8, pep257):

```bash
cd ~/grbl_ros_ws/src/cnc_gui && python3 -m pytest test -q
```

## What it shows and does

- Header: manager state, driver (SIMULATOR / MACHINE from the node graph), homed, a warning
  if realtime commands are unavailable, link (no `/cnc/status` for 1.5 s = NO MANAGER), STOP.
- Position: machine coordinates (MPos) from `/cnc/status`. The 0 buttons send
  `G10 L20 P1 X0` etc. The work offset is not reported by the manager, so no WPos is shown.
- Jog: steps 0.01 / 0.1 / 1 / 10 mm on `/cnc/jog_step`. CONT: hold a button to move (pieces
  every 50 ms, like the handwheel ring), release, focus loss or closing the window sends
  `/cnc/stop`. The jog feed is the manager parameter `jog_feed_mm_min` (read only).
- Spindle: CW / CCW / OFF as MDI `M3 S…` / `M4 S…` / `M5`. The spindle state is not reported.
- Toolpath: either MACHINE (soft-limit envelope, tool, trail) or PROGRAM (the file in work
  coordinates). Without the work offset the two cannot be laid over each other.
- Job control: RUN (`/cnc/start_program` with the saved file), HOLD / RESUME, STOP, HOME,
  UNLOCK, PROBE Z (asks first). Line i/N, progress and elapsed time.
- Program: files in `~/cnc_programs/` (created on start): new, open, edit, save. The running
  line is marked. RUN needs the file saved.
- Console: own commands and every manager reply (rejections included), plus `/rosout` of
  `cnc_manager`, `grbl_device` and `fake_grbl`. MDI line at the bottom.

Buttons follow the manager's command matrix (`cnc_manager/core/state_machine.py`); STOP is
never disabled. The manager stays the authority and its answer is always shown.

Not built: work coordinates, feed/rapid/spindle overrides, RESET, ETA, planner/RX buffer.
They need data or commands that `/cnc/*` does not offer.

## Files

| File | Content |
|---|---|
| `cnc_gui/main.py` | entry point, ROS thread, shutdown, Ctrl+C |
| `cnc_gui/ros_bridge.py` | ROS node and the Qt signals to the GUI thread |
| `cnc_gui/window.py` | main window |
| `cnc_gui/editor.py`, `console.py`, `toolpath_view.py` | widgets |
| `cnc_gui/enable.py`, `gcode_parser.py`, `latency_log.py` | plain Python, tested with pytest |
| `cnc_gui/style.qss` | dark theme |
