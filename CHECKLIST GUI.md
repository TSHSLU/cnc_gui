# cnc_gui – Function checklist

Tick each item and note anything odd in the last column. Part A runs against the simulator
and needs no machine. Part B is on the real machine: **hand at the emergency stop, no tool or
a safe tool, nothing clamped that can be hit.** How to operate: [USAGE.md](USAGE.md).

Date: ____________ Tester: ____________ Commit / build: ____________

## Part A: simulator (no hardware)

Start in an isolated domain, so nothing reaches a real stack:

```bash
export ROS_DOMAIN_ID=77 ROS_LOCALHOST_ONLY=1      # in both terminals
ros2 launch cnc_manager cnc.launch.py fake:=true  # terminal 1
ros2 run cnc_gui gui                              # terminal 2 (over SSH: DISPLAY=:0 ...)
ros2 topic echo /cnc/status                       # terminal 3, optional, to compare
```

### A1. Start and connection

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 1 | Start the GUI | Window opens, header `SRC SIMULATOR`, `● LINK`, state `ALARM`, `NOT HOMED` | ☐ | |
| 2 | Look at JOG FEED | Shows `600 mm/min` (manager parameter) | ☐ | |
| 3 | Buttons in ALARM | HOME, UNLOCK, STOP enabled; RUN, PROBE, jog, MDI SEND grey | ☐ | |
| 4 | Stop the stack (Ctrl+C in terminal 1) | Within ~1.5 s `● NO MANAGER`, all grey except STOP | ☐ | |
| 5 | Start the stack again | GUI reconnects by itself, `● LINK`, JOG FEED shown again | ☐ | |

### A2. Homing and unlock

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 6 | UNLOCK | `IDLE`, still `NOT HOMED`; RUN and PROBE stay grey | ☐ | |
| 7 | HOME | `HOMING` then `IDLE`, `HOMED`, MPos 0.000 / 0.000 / 0.000 | ☐ | |
| 8 | Console | `» home` and `« home: …` answer | ☐ | |

### A3. Jog

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 9 | Step 1 mm, X+ | MPos X +1.000 | ☐ | |
| 10 | Steps 0.01 / 0.1 / 10 mm on Y+ | Y changes by exactly that step | ☐ | |
| 11 | Z− then Z+ (1 mm) | Z −1.000 then back to 0.000 | ☐ | |
| 12 | Jog past a soft limit (e.g. X− at 0, homed) | No move, manager warning in the console | ☐ | |
| 13 | CONT, hold X+ for ~2 s, release | Moves while held, stops at release, state back to `IDLE` | ☐ | |
| 14 | CONT, hold Y+ and switch window (Alt+Tab) | Jog stops, console shows `stop (focus lost)` | ☐ | |
| 15 | Toolpath MACHINE view | Tool dot and trail follow the jogs, envelope visible | ☐ | |

### A4. Position zero, MDI and spindle

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 16 | Press 0 next to X, Y, Z | Console shows `G10 L20 P1 X0` etc., answers ok; MPos unchanged | ☐ | |
| 17 | MDI `G0 X20 Y10`, Enter | State `MDI` then `IDLE`, MPos X 20 Y 10 (if zero was at 0) | ☐ | |
| 18 | Press Enter again | Same line sent again | ☐ | |
| 19 | MDI `$H` | Refused, red `!` line with the reason | ☐ | |
| 20 | Spindle 5000, CW / CCW / OFF | Console `M3 S5000`, `M4 S5000`, `M5`, all answered ok | ☐ | |

### A5. Program

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 21 | OPEN a test file (e.g. `~/grbl_ros_ws/test_square.nc`) | Name, line count, PROGRAM view shows the path | ☐ | |
| 22 | Edit one character | Name gets `●`, RUN grey | ☐ | |
| 23 | NEW with unsaved changes | Asks before discarding; answer No keeps the text | ☐ | |
| 24 | SAVE | `●` gone, RUN enabled, console `saved …` | ☐ | |
| 25 | RUN | `RUNNING`, LINE i / N and % advance, running line marked in the editor, editor read-only | ☐ | |
| 26 | HOLD during the run | `HOLD`, MPos stands still, button shows RESUME | ☐ | |
| 27 | RESUME | `RUNNING` again, continues | ☐ | |
| 28 | Let it finish | 100 %, `IDLE`, done lines green in PROGRAM view | ☐ | |
| 29 | RUN again, then STOP | `IDLE`, still `HOMED`, run ends | ☐ | |

### A6. Long move, probe, close

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 30 | MDI `G1 X200 F100`, then STOP after a few seconds | Window stays responsive during the move; STOP ends it, answer `unterbrochen` | ☐ | |
| 31 | PROBE Z | Confirmation dialog with max travel and plate thickness; Yes → `PROBING`, then `IDLE` (simulator contacts at Z −5) | ☐ | |
| 32 | PROBE Z, answer No | Nothing is sent | ☐ | |
| 33 | Compare with terminal 3 | State and mpos (×1000 = mm) match the GUI | ☐ | |
| 34 | CONT, hold X+ and close the window with the mouse still pressed (or Ctrl+C in terminal 2) | GUI closes, machine stops, manager and fake keep running | ☐ | |
| 35 | Close with unsaved program changes | Asks first; Ctrl+C in the terminal closes without asking | ☐ | |

Stop the stack with Ctrl+C in terminal 1.

## Part B: real machine

Same terminals without the two variables (or with the domain the real stack uses), and
`fake:=false`. Hardware emergency stop within reach for every step.

```bash
ros2 launch cnc_manager cnc.launch.py fake:=false  # terminal 1
ros2 run cnc_gui gui --ros-args -p latency_log:=$HOME/gui_latency_$(date +%F_%H%M).csv
```

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| B1 | Start | `SRC MACHINE`, `● LINK`, state `ALARM` (or `IDLE` if GRBL was unlocked) | ☐ | |
| B2 | No `NO REALTIME …` warning | Pause/stop are available | ☐ | |
| B3 | HOME | Machine references, `IDLE`, `HOMED` | ☐ | |
| B4 | Jog 1 mm and 0.1 mm on X, Y, Z | Moves by the step, MPos matches the machine | ☐ | |
| B5 | CONT: hold X+ briefly, release | Stops right at release, no run-on | ☐ | |
| B6 | CONT: hold Y+ and switch window | Stops | ☐ | |
| B7 | MDI `G0` small move, then 0 on X | Moves; `G10` answered ok | ☐ | |
| B8 | PROBE Z with plate and clip | Stops at contact, retracts, work Z0 set (check with a short MDI move) | ☐ | |
| B9 | RUN `test_square.nc` (low feed, above the workpiece) | Runs, line marking and progress match the machine | ☐ | |
| B10 | HOLD / RESUME / STOP during the run | Machine pauses, continues, stops; still `HOMED` after STOP | ☐ | |
| B11 | Long MDI move, then STOP | GUI responsive, machine stops | ☐ | |
| B12 | Spindle CW / OFF (only if safe) | Spindle starts at the set RPM and stops | ☐ | |
| B13 | Close the GUI | Manager keeps running, machine stays still | ☐ | |
| B14 | Latency CSV | One row per command; check after the session | ☐ | |

## Result

All passed ☐ Open points: ______________________________________________________________
