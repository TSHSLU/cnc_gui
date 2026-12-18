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

### A1. Start, connection, layout

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 1 | Start the GUI | Header `ROS2 CNC`, `● Connected · simulator`, STOP; tab **Auto** active; status bar `ALARM`, `Not homed` | ☐ | |
| 2 | Buttons in ALARM | Home, Unlock, Stop enabled; Run, Hold, Probe Z, jog, Send, ⊕ grey | ☐ | |
| 3 | Switch to **Jog / MDI** and back | Left side and top right change; Position, status bar and STOP stay; the log moves between Log and MDI and keeps its lines | ☐ | |
| 4 | Look at Position | MCS, origin and Work show numbers; WCS shows G54 | ☐ | |
| 5 | Look at Handwheel (Jog / MDI) | Switch on; a click turns dial and ring off, button 5 still stops; dot `connected` (device plugged in) or `not connected` | ☐ | |
| 6 | Stop the stack (Ctrl+C in terminal 1) | Within ~2 s `● No manager`, all grey except STOP; handwheel `node not running` within ~3 s | ☐ | |
| 7 | Start the stack again | GUI reconnects by itself, `● Connected · simulator` | ☐ | |

### A2. Homing and unlock

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 8 | Unlock | `IDLE`, still `Not homed`; Run and Probe Z stay grey | ☐ | |
| 9 | Home | `HOMING` then `IDLE`, `Homed`, MCS 0.000 / 0.000 / 0.000 | ☐ | |
| 10 | Log | `» home` and `« home: …` answer | ☐ | |

### A3. Jog (Jog / MDI tab)

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 11 | Step 1, X+ | MCS X +1.000 | ☐ | |
| 12 | Steps 0.01 / 0.1 / 10 on Y+ | Y changes by exactly that step | ☐ | |
| 13 | Z− then Z+ (step 1) | Z −1.000 then back to 0.000 | ☐ | |
| 14 | Jog past a soft limit (e.g. X− at 0, homed) | No move, red manager warning in the log | ☐ | |
| 15 | Auto → Visualisation, Machine | Tool dot and travelled path follow the jogs, envelope visible | ☐ | |
| 16 | Visualisation **Clear** | Travelled path gone, tool dot stays | ☐ | |

### A4. Work zero, MDI and spindle

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 17 | ⊕ next to X, Y, Z | Log shows `G10 L20 P1 X0` etc. (P1 = G54), answers ok; origin = MCS, Work 0, MCS unchanged | ☐ | |
| 18 | MDI `G0 X20 Y10`, Enter | State `MDI` then `IDLE`, input empties | ☐ | |
| 19 | ↑ in the MDI field, then ↑ again, then ↓ ↓ | Last line, the one before, back to an empty line | ☐ | |
| 20 | MDI `$H` | Refused, red `!` line with the reason | ☐ | |
| 21 | Spindle 5000, Start, then Stop | Log `M3 S5000`, `M5`, both answered ok | ☐ | |
| 22 | Log **Clear** (in Log or MDI) | Log empty on both tabs | ☐ | |

### A5. Program (Auto tab)

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 23 | Open a test file (e.g. `~/grbl_ros_ws/test_square.nc`) | File name in the Program header, text in the editor | ☐ | |
| 24 | Visualisation **Program** with a G54 program | The path is drawn (G53 moves are not) | ☐ | |
| 25 | Edit one character | Name gets `●`, Run grey | ☐ | |
| 26 | Open with unsaved changes | Asks before discarding; No keeps the text | ☐ | |
| 27 | Save as (same name) | `●` gone, Run enabled, log `saved …` | ☐ | |
| 28 | Run | `RUNNING`, line i / N, bar and % advance, elapsed time runs, running line marked, editor read-only | ☐ | |
| 29 | Hold during the run | `HOLD`, MCS stands still, button shows Resume | ☐ | |
| 30 | Resume | `RUNNING` again, continues | ☐ | |
| 31 | Let it finish | 100 %, `IDLE`, done lines green in Program view | ☐ | |
| 32 | Run again, then Stop | `IDLE`, still `Homed`, run ends | ☐ | |

### A6. Long move, probe, close

| # | Action | Expected | ✓ | Note |
|---|---|---|---|---|
| 33 | MDI `G1 X200 F100`, then STOP (header) after a few seconds | Window stays responsive; STOP ends it, answer `unterbrochen` | ☐ | |
| 34 | Probe Z | Confirmation with max travel and plate thickness; Yes → `PROBING`, then `IDLE` (simulator contacts at Z −5) | ☐ | |
| 35 | Probe Z, answer No | Nothing is sent | ☐ | |
| 36 | Compare with terminal 3 | State and mpos (×1000 = mm) match the GUI | ☐ | |
| 37 | Close with unsaved program changes | Asks first; Ctrl+C in the terminal closes without asking; manager and fake keep running | ☐ | |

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
| B1 | Start | `● Connected · machine`, state `ALARM` (or `IDLE` if GRBL was unlocked) | ☐ | |
| B2 | No `No realtime …` warning | Pause and stop are available | ☐ | |
| B3 | Layout on the machine screen | Everything readable, nothing cut off, both tabs | ☐ | |
| B4 | Home | Machine references, `IDLE`, `Homed` | ☐ | |
| B5 | Jog 1 mm and 0.1 mm on X, Y, Z | Moves by the step, MCS matches the machine | ☐ | |
| B6 | Handwheel dot | `connected` with the handwheel plugged in, `not connected` after unplugging | ☐ | |
| B7 | MDI small `G0` move, then ⊕ X | Moves; `G10` answered ok | ☐ | |
| B8 | Probe Z with plate and clip | Stops at contact, retracts, work Z0 set (check with a short MDI move) | ☐ | |
| B9 | Run `test_square.nc` (low feed, above the workpiece) | Runs, line marking and progress match the machine | ☐ | |
| B10 | Hold / Resume / Stop during the run | Machine pauses, continues, stops; still `Homed` after Stop | ☐ | |
| B11 | Long MDI move, then STOP | GUI responsive, machine stops | ☐ | |
| B12 | Spindle Start / Stop (only if safe) | Spindle starts at the set RPM and stops | ☐ | |
| B13 | Close the GUI | Manager keeps running, machine stays still | ☐ | |
| B14 | Latency CSV | One row per command; check after the session | ☐ | |

## Result

All passed ☐ Open points: ______________________________________________________________
