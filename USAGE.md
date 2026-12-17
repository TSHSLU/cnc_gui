# cnc_gui – Usage guide

How to operate the machine with the desktop GUI. Install, build and the file layout are in
[README.md](README.md); the test list is in [CHECKLIST.md](CHECKLIST.md).

**STOP in the GUI is a software stop (`/cnc/stop`). The emergency stop is the red hardware
button on the machine. Keep a hand near it when the real machine moves.**

## 1. Start

```bash
# Terminal 1: the stack (real machine; for the simulator use fake:=true)
cd ~/grbl_ros_ws && source install/setup.bash
ros2 launch cnc_manager cnc.launch.py fake:=false

# Terminal 2: the GUI (over SSH prefix DISPLAY=:0)
source ~/grbl_ros_ws/install/setup.bash
ros2 run cnc_gui gui
```

The GUI and the stack are independent: closing the GUI (window X or Ctrl+C in its terminal)
leaves `cnc_manager` running, and the GUI reconnects by itself when the manager restarts.

## 2. Header: read this first

| Element | Meaning |
|---|---|
| State pill | Manager state: `IDLE` green, `ALARM` red, `HOLD` amber, `DISCONNECTED` grey, `HOMING` `JOG` `MDI` `MOVING` `RUNNING` `PROBING` blue |
| `SRC MACHINE` / `SRC SIMULATOR` | Which driver is running (`grbl_device` = real machine, `fake_grbl` = simulator) |
| `HOMED` / `NOT HOMED` | Whether the machine has been referenced since the manager started |
| `● LINK` / `● NO GRBL` / `● NO MANAGER` | Status arrives / manager runs but has no GRBL / no `/cnc/status` for 1.5 s |
| `NO REALTIME …` | Shown only if pause/stop cannot be sent: use the hardware emergency stop |
| `■ STOP` | Software stop, never disabled |

Buttons are greyed out when the manager would refuse them in the current state (same rules as
the manager, `cnc_manager/core/state_machine.py`). While HOME, UNLOCK, PROBE, MDI or RUN waits
for its answer, the other buttons of that group stay grey. Every answer of the manager,
including refusals with their reason, appears in the console.

## 3. Typical session

1. **Start in ALARM.** GRBL starts locked. Press **⌂ HOME** (preferred) or **UNLOCK**
   (only if the position is known). After homing the header shows `IDLE` and `HOMED`.
2. **Move to the workpiece** with the jog panel (section 4).
3. **Set the work zero.**
   - X and Y: jog to the corner, press **0** next to X and Y (sends `G10 L20 P1 X0` etc.).
   - Z: either jog down and press **0** next to Z, or use **PROBE Z** (section 6).
4. **Load the program:** **OPEN** a file from `~/cnc_programs/`, check the toolpath
   (PROGRAM view), edit if needed and **SAVE**.
5. **Spindle** on if the program does not switch it itself (section 7).
6. **▶ RUN.** Watch line, progress and the marked line in the editor. **❚❚ HOLD** pauses,
   **▶ RESUME** continues, **■ STOP** ends the run.
7. After the run: spindle **OFF**, jog away, close the GUI or open the next program.

## 4. Jog (panel 02)

- **Step size** `0.01` / `0.1` / `1` / `10` mm: each press of `X± Y± Z±` moves one step.
- **CONT**: hold an axis button to move, release to stop. The GUI sends small pieces every
  50 ms; on release it sends `/cnc/stop`, which also drops pieces still queued. The jog also
  stops if the window loses focus or is closed while you hold the button.
- **JOG FEED** shows the manager parameter `jog_feed_mm_min`. It is set in the manager config,
  not in the GUI.
- Jogging is allowed in `IDLE` and `JOG` only. After homing, the manager refuses a jog step
  that would leave the soft limits (warning in the console).

## 5. Position (panel 01)

- The display shows **machine coordinates (MPos)** in mm.
- The **0** buttons set the **G54 work zero** of that axis at the current position. The work
  offset itself is not reported by the manager, so the GUI cannot show work coordinates.

## 6. Job control (panel 05)

| Button | Allowed in | Notes |
|---|---|---|
| ▶ RUN | `IDLE`, homed, file saved | Sends the saved file path to `/cnc/start_program` |
| ❚❚ HOLD / ▶ RESUME | `MOVING`, `RUNNING` / `HOLD` | Feed hold; the label changes with the state |
| ■ STOP | always enabled | Stopping during `HOMING` or `PROBING` ends in `ALARM` (position unknown) |
| ⌂ HOME | `ALARM`, `IDLE` | Referencing run |
| UNLOCK | `ALARM` | Clears the alarm without homing |
| PROBE Z | `IDLE`, homed | Asks first. Moves down up to `probe_max_mm` until the plate touches, then sets work Z0 with the plate thickness `probe_plate_mm` |

**Before PROBE Z:** probe plate under the tool, clip attached to the tool. Without contact
the probe fails and the machine goes to `ALARM`.

LINE i / N, % and ELAPSED refer to the running program.

## 7. Spindle (panel 03)

Set the target RPM (field or `−`/`+` in steps of 1000, max 10000), then **CW** (`M3 S…`),
**CCW** (`M4 S…`) or **OFF** (`M5`). These are MDI commands, so they work only in `IDLE`.
The spindle state is not reported back: check the machine.

## 8. Program (panel 06)

- **NEW / OPEN / SAVE / SAVE AS**; files live in `~/cnc_programs/` (`.nc`, `.ngc`, `.gcode`,
  `.tap`, `.txt`). Unsaved changes are marked with `●`; you are asked before they are lost.
- **RUN needs the file saved**, because the manager reads the file from disk.
- During `RUNNING` and `HOLD` the editor is read-only and the running line is marked amber.

## 9. Toolpath (panel 04)

- **MACHINE**: soft-limit envelope (dashed), tool position and its trail, in machine
  coordinates.
- **PROGRAM**: the loaded file in its own (work) coordinates; lines already done turn green.
- The two cannot be overlaid because the work offset is unknown to the GUI.
- Toggles: GRID, RAPIDS, TRAIL, ENVELOPE. Mouse: drag = pan, wheel = zoom, double-click = fit.

## 10. Console and MDI (panel 07)

- `»` own command (amber), `«` manager answer and log lines (grey), `!` errors and refusals
  (red). Log lines of `cnc_manager`, `grbl_device` and `fake_grbl` come from `/rosout`.
- Filters ALL / CMD / RESP / ERR, **AUTO** = follow new lines, **SAVE** to a text file,
  **CLEAR**.
- **MDI**: type a G-code line, Enter or **➤ SEND**. Only in `IDLE`. After sending, the line
  stays selected: typing replaces it, Enter sends it again. GRBL system commands (`$H`, `$X`,
  …) are refused by the manager; use the buttons.

## 11. When something goes wrong

| Situation | What to do |
|---|---|
| Anything unexpected moves | Hardware emergency stop |
| `ALARM` after a limit switch, failed probe or STOP during homing | **⌂ HOME** (or UNLOCK if the position is certain) |
| `● NO MANAGER` | Stack not running or crashed: check terminal 1. The GUI reconnects by itself |
| `● NO GRBL` / state `DISCONNECTED` | Manager runs, but no status from GRBL: USB cable, power, driver terminal |
| `NO REALTIME …` warning | Pause and stop cannot be sent: only the emergency stop stops the machine |
| A button stays grey | Check state, HOMED and that the file is saved; the manager's reason shows in the console if you send via MDI |
| Window does not open over SSH | `DISPLAY=:0`, if needed `XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority` |

## 12. Latency log (optional, for measurements)

```bash
ros2 run cnc_gui gui --ros-args -p latency_log:=$HOME/gui_latency_$(date +%F_%H%M).csv
```

One row per command with send, answer, state change and GUI times (`time.monotonic_ns()`).
Details in [README.md](README.md).
