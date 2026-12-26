# cnc_gui – Usage guide

How to operate the machine with the desktop GUI. Install, build and the file layout are in
[README.md](README.md); the test list is in [CHECKLIST GUI.md](<CHECKLIST GUI.md>).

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

## 2. The screen

```
┌ ROS2 CNC ─────────────────────────────────── ● Connected · machine   [■ STOP] ┐
├──────────── Auto ────────────┬──────────────── Jog / MDI ───────────────────┤
│ Auto:      Program           │ Auto:      Visualisation                      │
│            Job control       │ Jog / MDI: MDI (log + input)                  │
│            Log               ├───────────────────────────────────────────────┤
│ Jog / MDI: Jog, spindle,     │ Position (mm): MCS │ Work ⊕                   │
│            Home/Unlock/Probe │ Status bar: state, homed                      │
└──────────────────────────────┴───────────────────────────────────────────────┘
```

The tabs switch the left side and the panel at the top right. Position, the status bar and
the header with **STOP** are always visible. There is one log; it appears in **Log** (Auto)
or in **MDI** (Jog / MDI).

| Element | Meaning |
|---|---|
| `● Connected · machine` / `· simulator` | Status arrives; which driver runs (`grbl_device` = real machine, `fake_grbl` = simulator) |
| `● No GRBL` | Manager runs, but GRBL does not answer (state `DISCONNECTED`) |
| `● No manager` | No `/cnc/status` for 2 s: the stack is not running |
| `No realtime …` (red, only if needed) | Pause and stop cannot be sent: use the hardware emergency stop |
| `■ STOP` | Software stop, never disabled |
| Status bar: state | `IDLE` green, `ALARM` red, `HOLD` amber, `DISCONNECTED` grey, `HOMING` `JOG` `MDI` `MOVING` `RUNNING` `PROBING` `TRACKING` blue |
| Status bar: `Homed` / `Not homed` | Whether the machine has been referenced since the manager started |

Buttons are greyed out when the manager would refuse them in the current state (same rules as
the manager, `cnc_manager/core/state_machine.py`). While Home, Unlock, Probe, MDI or Run waits
for its answer, the other buttons of that group stay grey. Every answer of the manager,
including refusals with their reason, appears in the log.

## 3. Typical session

1. **Start in ALARM.** GRBL starts locked. Press **Home** (preferred) or **Unlock** (only if the
   position is known). Afterwards the status bar shows `IDLE` and `Homed`.
2. **Jog / MDI tab:** jog to the workpiece (section 4).
3. **Set the work zero (G54)** with the **⊕** buttons in Position: at the corner ⊕ X and ⊕ Y,
   on the surface ⊕ Z, or **Probe Z** (section 5).
4. **Auto tab:** **Open** a program from `~/cnc_programs/`, check it in Visualisation →
   **Program**, edit if needed and **Save as**.
5. **Spindle** on (Jog / MDI) if the program does not switch it itself.
6. **Run.** Watch line, progress and the marked line in the editor. **Hold** pauses,
   **Resume** continues, **Stop** ends the run.
7. After the run: spindle **Stop**, jog away, close the GUI or open the next program.

## 4. Jog / MDI tab

- **Handwheel:** the dot shows whether the handwheel is `connected`, `not connected` (no USB
  device) or its `node not running`. The **switch** turns dial and ring on or off. **Switch it off
  before a program:** otherwise releasing the ring stops the program. Button 5 always stops.
  After every start of the launch the handwheel is on.
- **Jog:** choose the **Step mm** (`0.01` / `0.1` / `1` / `10`); each click on `X± Y± Z±` moves
  one step. Allowed in `IDLE` and `JOG`. After homing, the manager refuses a step that would
  leave the soft limits (warning in the log). The jog feed is the manager's `jog_feed_mm_min`.
- **Spindle:** set the RPM (field or `−`/`+` in steps of 1000, max 8000), **Start** (`M3 S…`),
  **Stop** (`M5`). These are MDI commands, so they work only in `IDLE`. The spindle state is
  not reported back: check the machine.
- The big red **STOP** at the top stops motion and then the spindle (`M5`). The smaller **Stop**
  buttons and the handwheel leave the spindle on in `IDLE` and `JOG`.
- **Home**, **Unlock**, **Probe Z** and **Stop**: see section 5.
- **MDI:** type a G-code line, Enter or **Send**. Only in `IDLE`. **↑ / ↓** bring back earlier
  lines. GRBL system commands (`$H`, `$X`, …) are refused by the manager; use the buttons.

## 5. Machine commands

| Button | Allowed in | Notes |
|---|---|---|
| Run (Auto) | `IDLE`, homed, file saved | Sends the saved file path to `/cnc/start_program` |
| Hold / Resume (Auto) | `MOVING`, `RUNNING`, `TRACKING` / `HOLD` | Feed hold; the label changes with the state |
| Stop (everywhere) | always enabled | Stopping during `HOMING` or `PROBING` ends in `ALARM` (position unknown) |
| Home | `ALARM`, `IDLE` | Referencing run |
| Unlock | `ALARM` | Clears the alarm without homing |
| Probe Z (Jog / MDI) | `IDLE`, homed | Asks first. Moves down up to `probe_max_mm` until the plate touches, then sets work Z0 with the plate thickness `probe_plate_mm` |

**`TRACKING`** means that another ROS node leads the machine with target positions
(`/cnc/tracking`). Only Hold and Stop work then; everything else is greyed out until the mode ends.
Hold stops the motion, and Resume goes on **to the newest target**, which may have moved meanwhile.
Stop ends the mode. Releasing the handwheel ring also counts as a stop.

**Before Probe Z:** probe plate under the tool, clip attached to the tool. Without contact
the probe fails and the machine goes to `ALARM`.

## 6. Position

- **MCS:** machine coordinates in mm, from `/cnc/status`.
- **WCS:** selects the work coordinate system G54–G59. It always shows what the controller
  reports. **A stop goes back to G54**, so check it before the next program.
- **Origin:** where the zero of the selected system is, in machine coordinates. Type a value and
  press **Set** (or Enter); it is amber until then. Choosing another system drops it.
- **Work:** position of the machine relative to that origin, `—` while it is unknown.
- **⊕** sets the origin of that axis to the current position.
- Origins are stored in the controller for good and overwrite the old value, without undo.
- The origin includes `G92` and tool length offsets, if a program uses them.
- **Probe Z** sets Z of the selected system.

## 7. Auto tab

- **Program:** **Open** and **Save as** (files in `~/cnc_programs/`; `.nc`, `.ngc`, `.gcode`,
  `.tap`, `.txt`). Unsaved changes are marked with `●`; you are asked before they are lost.
  **Run needs the file saved**, because the manager reads it from disk. During `RUNNING` and
  `HOLD` the editor is read-only and the running line is marked.
- **`M0` / `M1` in a program** pause it: the state goes to `HOLD` and **Resume** continues. The
  spindle may keep running, so put `M5` before and `M3 S…` after it for a tool change.
- **Job control:** Run, Hold / Resume, Stop, Home, Unlock; below: line i / N, progress bar,
  percent and elapsed time. The file name on the right is the program the manager runs.
- **Log:** `»` own command (amber), `«` manager answer and log lines (grey), `!` errors and
  refusals (red). It follows new lines unless you scrolled up. **Clear** empties it.
- **Visualisation:** **Machine** shows the soft-limit envelope, the tool and the path it
  travelled (**Clear** empties the path). **Program** shows the loaded file in its own work
  coordinates; lines already done turn green. Moves in `G53` (machine coordinates) are not
  drawn there. Mouse: drag = pan, wheel = zoom, double-click = fit.

## 8. When something goes wrong

| Situation | What to do |
|---|---|
| Anything unexpected moves | Hardware emergency stop |
| `ALARM` after a limit switch, failed probe or Stop during homing | **Home** (or Unlock if the position is certain) |
| `● No manager` | Stack not running or crashed: check terminal 1. The GUI reconnects by itself |
| `● No GRBL` / state `DISCONNECTED` | Manager runs, but no status from GRBL: USB cable, power, driver terminal |
| `No realtime …` warning | Pause and stop cannot be sent: only the emergency stop stops the machine |
| Run stays grey in `IDLE` | The reason is shown at the top right of Job control: not homed, no program opened, or unsaved changes (`●` → **Save as**) |
| Another button stays grey | Check state and Homed; the reason shows in the log if you send it via MDI |
| Window does not open over SSH | `DISPLAY=:0`, if needed `XAUTHORITY=/run/user/$(id -u)/gdm/Xauthority` |

## 9. Latency log (optional, for measurements)

```bash
ros2 run cnc_gui gui --ros-args -p latency_log:=$HOME/gui_latency_$(date +%F_%H%M).csv
```

One row per command with send, answer, state change and GUI times (`time.monotonic_ns()`).
Details in [README.md](README.md).
