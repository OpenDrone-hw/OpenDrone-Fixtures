# Station-Plates

Test fixtures for the functional test (FCT) of six boards, one fixture per board.
Every plate is generated from the released board file: a new board revision is a
rerun, not a redraw. Not a KiCad project.

| ESC-30 | FC-30 | RX-MONO |
|---|---|---|
| ![Press fixture for a motor driver board, press open, with the motor plate beside it](ESC-30/ESC-30.jpg) | ![Two controller boards in one fixture, each beside the motor driver board that powers it](FC-30/FC-30.jpg) | ![Press fixture for a receiver, press open](RX-MONO/RX-MONO.jpg) |

| Station | Board | Contacts |
|---|---|---|
| `ESC-20/` | [OpenESC-20x20](https://github.com/OpenDrone-hw/OpenESC-20x20) | 23 spring pins from below, 8 programming pins from above |
| `ESC-30/` | [OpenESC-30x30](https://github.com/OpenDrone-hw/OpenESC-30x30) | the same, its own positions |
| `FC-20/` | [OpenFC-Lite-Mini](https://github.com/OpenDrone-hw/OpenFC-Lite-Mini) | none: USB-C, 8-pin plug and memory card by hand, 2 boards |
| `FC-30/` | [OpenFC-Lite](https://github.com/OpenDrone-hw/OpenFC-Lite) | the same, 2 boards |
| `RX-LITE-UFL/` | [OpenRX-Lite-UFL](https://github.com/OpenDrone-hw/OpenRX-Lite-UFL) | 5 spring pins from above |
| `RX-MONO/` | [OpenRX-Mono](https://github.com/OpenDrone-hw/OpenRX-Mono) | 5 spring pins from below |

The board revision is engraved on every plate and stands in `manifest.json` with
the source commit. Do not use plates for a board with another outline or other pads.

## Files of a station

| File | What |
|---|---|
| `<station>_drawing.pdf` | assembly with heights, parts list, every pin with position and hole, the plates with sizes |
| `<station>_<plate>.dxf`, `.svg` | one per plate, 1:1 in mm; layers CUT, DRILL and ENGRAVE |
| `<station>_contacts.csv` | every pin, locating pin, pusher and opening: net, position, hole, receptacle height, copper round the tip, distance to the nearest part |
| `<station>.step` | the whole fixture, press closed |
| `<station>.jpg`, `<station>_nest.jpg` | the fixture with the press open; the board in its nest |
| `manifest.json` | board revision, source commit, plates, parts, parameters |

Every plate is drawn as seen from above the assembled fixture, the operator's side
at the bottom.

## Press fixture (ESC and RX)

One frame for all four: 4 guide rods, a press plate on linear bushings, a
push-pull toggle clamp on the bridge, a base on rubber feet. The two M8 nuts at the
clamp set the height of the press plate. Heights in mm above the pin plate, press closed:

| Plate | ESC | RX-LITE-UFL | RX-MONO |
|---|---|---|---|
| bridge, 8 mm | 127 | 127 | 127 |
| clamp plate, 8 mm | 52.6 | 52 | 52 |
| press, 8 mm | 14.6 | 14 | 14 |
| nest | 5 to 10 | 5 to 8 | 5 to 10 |
| **lower side of the board** | **5** | **5** | **5** |
| support, 5 mm | 0 | 0 | 0 |
| pin plate, 8 mm | -8 | -8 | -8 |
| base, 8 mm | -61 | -61 | -61 |

| | ESC | RX-LITE-UFL | RX-MONO |
|---|---|---|---|
| How the board lies | contact face down, MCU side up, battery pads to the front | antenna plug and LED up, to the front | antenna plug and LED up, to the front |
| Found by | 2 locating pins in its mount holes | pocket of the nest, outline + 0.1 mm | pocket of the nest, outline + 0.1 mm |
| Rests on | 4 ledges beside the mount holes | the castellated edge and the free rim | the castellated edge and the free rim |
| Pressed by | 4 POM pushers above the ledges | its spring pins | a POM blade on the castellated edge, held by 2 countersunk screws from below |
| Antenna cable | | 4 mm slot in the nest | 4 mm slot in the nest |
| LED | | window in the press plate | window in the press plate |

The BOOT pad (TP5) decides where the pins of a receiver are: it is on the upper
side of the OpenRX-Lite-UFL and on the lower side of the OpenRX-Mono.

The pockets also take a board that lies the wrong way round. How it has to lie is
engraved on the nest.

The ESC stations have a motor plate for four motors without propellers. Its
default is a 16 mm bolt circle with M3 screws. For a motor with M2 screws on a
9 mm circle: `--set motor_bolt_circle=9 --set motor_screw_d=2.2 --set motor_centre_d=5`.

Electrical rule for the receivers: power the board before driving RX or BOOT, or
put series resistors in both, so an unpowered receiver is not fed through its
I/O pins.

## Controller board fixture (FC)

Two pockets, component side with the LEDs up. Beside each pocket lies the motor
driver board that powers it, contact face down, so the 8-pin cable runs straight
from board to board. It hangs in its own rubber mounts: its pads and parts are
closer to the holes than a spacer or a nut is wide. USB-C goes in from the front,
the memory card from the back. The support is 6 mm thick because a USB-C plug
reaches about 5 mm below the board.

## Pins and hole sizes

Bought parts and their sizes are in [`parts.json`](parts.json), with the
catalogues they come from. Drill the receptacle holes, do not laser cut them.

| Pin | Used for | Receptacle | Hole |
|---|---|---|---|
| P100, crown tip 1.5 mm, 33.3 mm long | battery and phase pads | R100, no collar | 1.75 mm (1.70 to 1.75) |
| PL75 (the long P75), spear tip, 33.3 mm long | signals, programming, receivers | RL75, no collar | 1.40 mm (1.35 to 1.40) |

Both pins stand 8.3 mm out of their receptacle and work at 3.3 of their 6.3 mm
stroke. GND receptacles of the ESC stand 1 mm higher and work at 4.3 mm, so ground
makes first. Receptacles in a press plate stand 3 mm out of its lower side. With
other pins the hole follows the receptacle; the support thickness, the 1 mm of
the GND pins and the length of pushers and blade follow the pin.

The 8-pin row has a pitch of 1.5 mm, closer than two receptacles. Every other pin
is shifted along its pad; the receptacles then stand 1.80 mm apart.

## Run

```sh
# KPY: KiCad's bundled Python (repository AGENTS.md). From the repository root
# inside the workspace; from a worktree elsewhere add --workspace <workspace root>.
$KPY Station-Plates/generate.py                       # plates, contact list, manifest
$KPY Station-Plates/check.py                          # the written files against the released boards
python3 Station-Plates/package.py --boards <folder>   # all of the above files, with STEP, drawing and pictures
```

The contours are nominal: the workshop compensates its own kerf, or run
`generate.py` with `--set kerf=0.08`. Every size is in the `P` block at the top of
`generate.py`. The board comes from
the newest release folder `production/boards/<SKU>/<rev>/` of the workspace and its
`SOURCE.json`, read with `git show` into a temporary file.

`generate.py` writes nothing when a pin tip is not on copper or comes within 0.2 mm
of a part, or when two holes leave less than 0.4 mm. `check.py` uses none of its
code: it reads the DXF files and the contact list, finds the one way to lay the
board that puts every pin on the net in the list, and tests hole sizes, support,
pushers, blade, pocket, openings and the ways for plugs and cables against the
released boards.
