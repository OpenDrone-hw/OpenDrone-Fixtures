# Station-Plates

Laser-cut acrylic plates for the factory test stations, one station per
product. Generated from the released board, so a new board revision is a
rerun, not a redraw. Not a KiCad project. Stations: one per design (ESC, FC
and RX).

The board revision a set of plates fits is engraved on every plate and stands
in the station's `manifest.json` with the source commit and the board size. Do
not cut plates for a board with another outline or other pads.

| Station | Board | Plates (thickness) | Contacts |
|---|---|---|---|
| `ESC-20/` | [OpenESC-20x20](https://github.com/OpenDrone-hw/OpenESC-20x20) | base 8, pogo 8, nest 3, press 8 | 23 bottom pogo pins on the contact face, 8 SWD pogo pins in the press plate, 4 locating dowels |
| `ESC-30/` | [OpenESC-30x30](https://github.com/OpenDrone-hw/OpenESC-30x30) | base 8, pogo 8, nest 3, press 8 | same layout, its own pad map |
| `FC-20/` | [OpenFC-Lite-Mini](https://github.com/OpenDrone-hw/OpenFC-Lite-Mini) | base 8, support 3, nest 3, cable bar 8 | none: the FC is tested through its USB-C and ESC plug; 2 board pockets |
| `FC-30/` | [OpenFC-Lite](https://github.com/OpenDrone-hw/OpenFC-Lite) | base 8, support 3, nest 3, cable bar 8 | same, 2 board pockets |
| `RX-LITE-UFL/`, `RX-MONO/` | [OpenRX-Lite-UFL](https://github.com/OpenDrone-hw/OpenRX-Lite-UFL), [OpenRX-Mono](https://github.com/OpenDrone-hw/OpenRX-Mono) | base 8, pogo 8, support 3, nest 3, press 8 | 5 bottom pogo pins (RX, TX, 5V, GND, BOOT), one receiver per jig |

Per station: `<station>_<plate>.svg` and `.dxf` (one per plate, cut and
engrave layers), `<station>_contacts.csv` (every pogo pin, dowel and notch
with net, pin variant, position, hole size and `copper_margin_mm`: the copper
between the pin's axis and the nearest edge of its pad, so the widest tip
radius that still lands on copper) and `manifest.json` (board revision, source
commit, board size, parameters, the narrowest acrylic web between two holes).

## ESC station stack

The ESC lies **face down**: its contact face (phase, power and signal pads) on
spring pins from below, its MCU face (SWD test pads TP1 to TP8) up under the
press plate. Every plate is drawn as seen from above, so the ESC geometry is
mirrored left-right against the KiCad top view.

```
        toggle clamp (engraved cross on the press plate, at the board centre)
              |
   ===o=======+=======o===  PRESS 8 mm, linear bushings on 4 rods, 8 SWD pogo pins down
      |    | | | | |  |     dowel tips pass through clearance holes
      |  [ ESC, face down ] board rests on 4 stop spacers on the dowels
   ---o--+-----------+--o---  NEST 3 mm, pocket = outline + 0.15 mm (loading guide)
   ===o==|=|=|=|=|=|=|==o===  POGO 8 mm, receptacles: 2+2 power, 12 phase, 7 signal; dowels in the 4 mount holes
   ===o==|___________|==o===  BASE 8 mm, rods press fit, window for the receptacle wire tails
      rod               rod
```

| Pin group | Pads (contact face) | Pins | Hole default | Variant |
|---|---|---|---|---|
| Power | BATT+ (shunt side) and GND solder pads | 2 per pad | 2.0 mm (P100 class) | GND long, so ground makes first |
| Phase | 12 motor pads | 1 per pad | 2.0 mm (P100 class) | standard |
| Signal | 8-pin row: BATT+, GND, CURR, M1 to M4 (TX unconnected, skipped) | 1 per pad, in two rows along the pad because the row pitch is 1.5 mm | 1.4 mm (P75 class) | GND long |
| SWD | TP1 to TP8 (MCU face, press plate) | 1 per pad | 1.4 mm (P75 class) | standard |
| Locating | the 4 mount holes | dowel = drill - 0.2 mm, with a stop spacer | | |

The contact pads on the board edge are drawn past the outline, so a pin never
takes the middle of the drawn pad: it takes the middle of the copper that is on
the board. Signal pins need a P75 class receptacle (hole 1.35 to 1.45 mm) and a
tip of at most 0.7 mm: a P100 one (hole 1.7 mm and up) does not fit the row.

Why bottom pogo pins: the 23 Oct ESC runs failed mostly on contact, not on
the boards; flat copper-to-copper contact also makes BATT+ and GND in random
order. Spring pins with a longer GND fix both.

## FC station stack

The FC lies **face up** in one of two pockets; nothing touches its pads. The
support plate has a 1 mm ledge under the board edge and a window around every
bottom-side part. A notch for the USB-C plug runs from each pocket to the
plate edge; the slots are placed across the notch direction so no notch
crosses the other slot.

```
   [ FC ]  [ FC ]    NEST 3 mm, two pockets = outline + 0.15 mm, USB notches open to the edge
   ==ledge===ledge=  SUPPORT 3 mm, ledge 1 mm, windows clear bottom parts and the USB plug
   ================  BASE 8 mm, rubber feet; all three screwed at the corners (M4)
   cable bar 8 mm screws across the USB and ESC cables
```

## RX jig stack

One receiver per jig, every test pad down on spring pins (founder 12 Nov:
a simple press jig per RX design instead of the 64-place RX-flasher). TP1 to
TP4 are castellations on both sides; the single-side BOOT pad TP5 decides
which side goes down.

| Jig | Side down | Mirrored | BOOT (TP5) | Note |
|---|---|---|---|---|
| RX-LITE-UFL | F (face down) | yes | F pad 1.2 x 1.0 | U.FL faces down into the support window |
| RX-MONO | B | no | B pad 1.0 x 1.3 | |

```
   ===o=======+=======o===  PRESS 8 mm on bushings, 3 mm foam pad (outline + 2 mm) under it
      |    [ receiver ]  |  NEST 3 mm, pocket = outline + 0.1 mm: its wall puts the castellated edge over the pin row
   ===o====|=|=|=|=|====o===  SUPPORT 3 mm, windows clear the down-facing parts, holes pass the pins
   ===o====|=|=|=|=|====o===  POGO 8 mm, 5 receptacles
   ===o====|_______|====o===  BASE 8 mm, rods press fit, window for the wire tails
```

| Landing | Rule |
|---|---|
| Castellation (TP1 to TP4) | middle of the pad's copper on the board, off the half hole by 0.1 mm and 0.25 mm inside the edge: about 1.25 mm in from the half-hole centre. The 8x8 RX-flasher's 0.7 to 0.8 mm was forced by its BOOT pad position; here every pin follows its own pad |
| BOOT (TP5) | the pad centre from the receiver board, never the 8x8 flasher's coordinates (0.54 mm off on Lite) |
| Moved pins | when two receptacles leave less than `min_web`, both move apart inside their pads, keeping `tip_r` (0.35 mm) of pad round the tip; a castellation pin moves only along the edge |

Parts cover both sides of these boards up to the edges, so nothing rigid can
press the board: the foam pad does, and the board rests on the pins and on
what the support windows leave. Check the first cut with a board before a
batch.

Wiring rule for the station (not part of the plates): power the receiver (5V)
before driving RX or BOOT, or put series resistors in RX and BOOT, so an
unpowered receiver is never fed through its I/O pins.

## Sources

| What | From |
|---|---|
| Board revision and commit | the newest release folder `production/boards/<SKU>/<rev>/` in the Incutec workspace and its `SOURCE.json`; the run stops when the board repository has no release tag of that revision on that commit |
| Outline and size, mount holes, contact pads, test pads TP*, bottom-side parts, USB position | the pcbnew API on the board at that commit, read with `git show` into a temporary file; the board repository is never written |

## Run

```sh
# KPY: KiCad's bundled Python (repository AGENTS.md). From the repository root
# inside the workspace; from a worktree elsewhere add --workspace <workspace root>.
$KPY Station-Plates/generate.py                       # all stations
$KPY Station-Plates/generate.py ESC-30 --set swd_hole=1.45 --set kerf=0.08
```

Every parameter (`kerf`, pocket clearance, rod and bushing size, pin hole
sizes per group, pins per power pad, FC ledge and notch width) is in the `P`
block at the top of `generate.py` and can be set with `--set`. The run exits
non-zero when two holes leave less than `min_web` (0.4 mm) of acrylic or a pin
has less than `tip_r` (0.35 mm) of copper round its axis. Acrylic thinner than
`min_wall` (0.5 mm) between or inside cut-outs is cut away.

## Not decided here

| Item | Who |
|---|---|
| Pogo pin and receptacle part numbers; set the hole sizes from their datasheet before cutting | buyer of the pins |
| Stop spacer height (board rests on it; sets the pin stroke) and nest thickness (spacer + 1 mm) | from the chosen pin's working stroke |
| Toggle clamp model and its screw pattern on the press plate | drill to the clamp bought |
