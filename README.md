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

Usage in detail: [USAGE.md](USAGE.md), test list: [CHECKLIST GUI.md](<CHECKLIST GUI.md>).

- Header: `ROS2 CNC`, connection (manager, GRBL, machine or simulator from the node graph),
  a warning if realtime commands are unavailable, STOP. Two tabs below: **Auto** and
  **Jog / MDI**. Position and the status bar (state, homed) stay visible on both.
- Auto: program (open, edit, save as; the running line is marked), job control (Run,
  Hold / Resume, Stop, Home, Unlock, line i/N, progress, elapsed time), log, visualisation.
- Jog / MDI: handwheel status, jog steps 0.01 / 0.1 / 1 / 10 mm on `/cnc/jog_step`, spindle
  Start / Stop (`M3 S…` / `M5`), Home, Unlock, Probe Z (asks first), Stop; MDI with history (↑ ↓).
- One log on both tabs: own commands and every manager reply (rejections included), plus
  `/rosout` of `cnc_manager`, `grbl_device` and `fake_grbl`.
- Position: machine coordinates (MCS) and work coordinates (`mpos - wco`) from `/cnc/status`;
  Work shows `—` while the offset is unknown. The dropdown
  selects G54-G59. Its origin (machine coordinates) is editable with Set (`G10 L2`); ⊕ sets it
  to the current position (`G10 L20`).
- Visualisation: either Machine (soft-limit envelope, tool, travelled path that Clear empties,
  and the program shifted by the work offset)
  or Program (the file in work coordinates). Mouse: drag, wheel, double-click fits.

**Design only, not wired yet:** the handwheel switch shows "on" and cannot be changed: switching the
handwheel off needs a change in `cnc_manager` (today it can jog and stop during a program).
The handwheel's connection status (`/cnc/handwheel`) is live.

Buttons follow the manager's command matrix (`cnc_manager/core/state_machine.py`); STOP is
never disabled. The manager stays the authority and its answer is always shown.

Not built: continuous jog, feed/rapid/spindle overrides, jog feed selection, spindle reverse,
RESET, ETA. They need data or commands that `/cnc/*` does not offer, or were not wanted.

## Files

| File | Content |
|---|---|
| `cnc_gui/main.py` | entry point, ROS thread, shutdown, Ctrl+C |
| `cnc_gui/ros_bridge.py` | ROS node and the Qt signals to the GUI thread |
| `cnc_gui/window.py` | main window |
| `cnc_gui/editor.py`, `console.py`, `toolpath_view.py`, | widgets |
| `cnc_gui/enable.py`, `gcode_parser.py`, `latency_log.py` | plain Python, tested with pytest |
| `cnc_gui/style.qss` | dark theme |
