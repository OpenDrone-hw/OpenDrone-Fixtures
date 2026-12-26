#!/usr/bin/env python3
"""Test fixture plates per station, from the released boards (KiCad's Python).

Reads the released board of each station's DUT and writes the plates as SVG and
DXF, the contact list and a manifest. Nothing about the board is typed here:

- the revision is the newest release folder in `production/boards/<SKU>/`, and
  its `SOURCE.json` names the commit; the run stops when the board repository
  has no release tag of that revision on that commit;
- outline, mount holes, contact pads, test pads (TP*), connectors and the parts
  a fixture must not touch come from the pcbnew API on the board at that commit
  (read with `git show` into a temporary file; the KiCad file in the board
  repository is never written).

The sizes that follow from a bought part (spring pins, receptacles, bushings,
toggle clamp) come from `parts.json`. The run fails when a pin tip does not land
on copper, when a pin, stop or pusher comes too close to a part, or when two
holes leave too little material.

Run with KiCad's bundled Python (KPY in the repository AGENTS.md):

    $KPY Station-Plates/generate.py                 # all stations
    $KPY Station-Plates/generate.py ESC-20          # one station
    $KPY Station-Plates/generate.py --set motor_bolt_circle=9 --set motor_screw_d=2.2 --set motor_centre_d=5

`package.py` then makes the STEP file, the drawing and the model for the picture
from these files.

Frame: every plate is drawn as seen from ABOVE the assembled fixture, origin at
the plate centre, Y up, the operator's side (front) at the bottom of the drawing.
A motor driver board lies with its contact face (KiCad F.Cu) down, so its
geometry is mirrored left-right. Heights (z) are in mm above the pin plate, or
above the base plate for a controller board station.
"""
import argparse
import csv
import json
import math
import os
import re
import subprocess
import sys
import tempfile

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
# Sibling checkouts in the workspace: OpenDrone/hardware/<board> and production/.
# From a worktree outside the workspace pass --workspace <workspace root>.
HW = os.path.normpath(os.path.join(REPO, ".."))
PRODUCTION = os.path.normpath(os.path.join(REPO, "..", "..", "..", "production"))
PARTS = json.load(open(os.path.join(HERE, "parts.json")))


def set_workspace(root):
    global HW, PRODUCTION
    HW = os.path.join(root, "OpenDrone", "hardware")
    PRODUCTION = os.path.join(root, "production")


# ---------------------------------------------------------------- parameters
# All lengths in mm. Contours are nominal: a workshop compensates its own kerf. For
# one that does not, set `kerf` to the laser's kerf: holes and pockets are drawn
# that much smaller. Receptacle holes are drilled, never cut.
P = {
    "kerf": 0.0,                 # subtracted from every cut hole and from the pocket of a nest
    "min_wall": 1.5,             # thinner material between or inside cut-outs is cut away
    "nest_wall": 6.0,            # the same for the pocket of a nest: straight walls, no fingers
    "min_web": 0.4,              # material left between two receptacle holes
    "tip_r": 0.35,               # copper kept around the point of a spear tip
    "part_clear": 0.2,           # pin, stop, pusher or blade to the nearest part
    # press frame, the same for every station with spring pins
    "plate": 110.0,              # pin, support, nest, press and bridge plate
    "base": 160.0,               # base plate, on rubber feet: the screw heads are below it
    "foot_d": 6.5,               # M6 stud of a foot
    "rod_d": 8.0,                # guide rod, M5 thread in both ends
    "rod_inset": 14.0,           # rod centre from the plate edge
    "rod_fit": 0.1,              # slide fit in the pin, support and nest plate
    "rod_free": 10.0,            # hole in the press plate, under the bushing
    "rod_screw_d": 5.3,
    "stack_x": 45.0,             # M4 screws that hold pin, support and nest plate on the standoffs
    "stack_y": 20.0,
    "yoke_x": 32.0,              # M4 standoffs between press plate and clamp plate
    "yoke_y": 14.0,
    "m4_d": 4.3,
    "clamp_screw_d": 8.4,
    # heights
    "base_gap": 45.0,            # standoff between base and pin plate: receptacle tail and wire
    "rod_len": 180.0,
    "yoke_gap": 30.0,            # standoff between press plate and clamp plate
    "press_gap": 8.0,            # press plate to the pressed board: pusher rod or blade
    # pins
    "power_pins_per_pad": 2,
    "power_hole": PARTS["P100"]["receptacle"]["hole"],
    "phase_hole": PARTS["P100"]["receptacle"]["hole"],
    "signal_hole": PARTS["PL75"]["receptacle"]["hole"],
    "swd_hole": PARTS["PL75"]["receptacle"]["hole"],
    "rx_pin_hole": PARTS["PL75"]["receptacle"]["hole"],
    "gnd_set": 1.0,              # GND receptacles stand this much higher, so ground makes first
    "swd_set": 3.0,              # press-plate receptacles stand this much below the plate
    # motor driver board (ESC)
    "pocket_clearance": 0.15,    # board outline to pocket wall
    "esc_support_t": 5.0,        # support plate: the board stops on four ledges beside its mount holes
    "nest_t": 5.0,               # higher than a board that lies on the open pins
    "dowel_under": 0.2,          # locating pin = mount hole - this
    "dowel_len": 20.0,
    "ledge": 6.0,                # width of the four ledges that carry the board
    "pusher_d": 3.0,             # POM rod, pressed in the press plate above each ledge
    # motor plate
    "motor_bolt_circle": 16.0,   # 4 screws, centre to opposite centre
    "motor_screw_d": 3.2,
    "motor_centre_d": 9.0,       # shaft end and its circlip
    "motor_pitch": 50.0,
    # radio receiver
    "rx_support_t": 5.0,
    "rx_nest_t": 3.0,            # pins from above; pins from below lift the board and need `nest_t`
    "rx_part_clear": 0.3,        # window under the parts on the lower side
    "rx_pocket_clearance": 0.1,
    "rx_edge_inset": 0.25,       # pin landing kept this far inside the board edge
    "rx_hole_clear": 0.1,        # and this far off a castellation's half hole
    "rx_pass_d": 1.3,            # plunger through the support
    "rx_blade_t": 2.0,           # blade that presses the castellated edge
    "rx_blade_side": 0.4,        # blade nose to the side of the board
    "rx_flange_t": 3.0,
    "rx_cable_w": 4.0,           # slot for the antenna plug and cable
    "rx_finger_w": 6.0,          # notch on both sides of the board
    "rx_finger_out": 8.0,
    "rx_window_w": 18.0,         # window in the press plate over LED and antenna plug
    # controller board (FC)
    "fc_slots": 2,
    "fc_support_t": 6.0,         # more than half of the thickest USB-C plug (6.5 mm) below a connector on the lower side
    "fc_nest_t": 3.0,
    "fc_ledge": 1.0,             # support under the board edge
    "fc_part_clear": 0.5,
    "fc_usb_w": 13.0,            # USB-C plug 12.35 mm at most
    "fc_plug_w": 13.0,           # 8-pin plug and fingers
    "fc_card_w": 13.0,           # microSD card 11 mm
    "fc_card_out": 13.0,         # card and finger beyond the board edge
    "fc_esc_gap": 18.0,          # board edge to the edge of the motor driver board that powers it
    "fc_esc_clear": 3.0,
    "fc_esc_z": 5.0,             # its lower side above the base: spacer and half a rubber mount
    "fc_mount": 6.6,             # rubber mount in the holes of that board, height
    "fc_group_gap": 18.0,
    "fc_wire_d": 10.0,           # supply wires of the motor driver board, down through the base
    "fc_front": 50.0,            # pocket to the front edge: plug and cable lie in the slot
    "fc_back": 24.0,
    "fc_margin": 18.0,
}

STATIONS = {
    "ESC-20": {"kind": "esc", "sku": "OpenESC-20x20", "contact_fp": "4in1ESC"},
    "ESC-30": {"kind": "esc", "sku": "OpenESC-30x30", "contact_fp": "4in1ESC30x30"},
    "FC-20": {"kind": "fc", "sku": "OpenFC-Lite-Mini", "helper": "OpenESC-20x20", "helper_screw": 2.2, "helper_thread": "M2"},
    "FC-30": {"kind": "fc", "sku": "OpenFC-Lite", "helper": "OpenESC-30x30", "helper_screw": 3.2, "helper_thread": "M3"},
    "RX-LITE-UFL": {"kind": "rx", "sku": "OpenRX-Lite-UFL"},
    "RX-MONO": {"kind": "rx", "sku": "OpenRX-Mono"},
}

RIGID = "FR4 (G10) or bakelite, drilled"
ACRYLIC = "clear acrylic, laser cut"


def mm(v):
    return pcbnew.ToMM(v)


# ------------------------------------------------------------------- sources
def load_pack(sku):
    """Newest released revision of a board and its source commit."""
    d = os.path.join(PRODUCTION, "boards", sku)
    revs = [r for r in os.listdir(d) if re.fullmatch(r"rev[0-9.]+", r)]
    rev = max(revs, key=lambda r: [int(n) for n in r[3:].split(".")])
    src = json.load(open(os.path.join(d, rev, "SOURCE.json")))["source"]
    tags = subprocess.check_output(["git", "-C", board_repo(src), "tag", "--points-at", src["commit"]], text=True).split()
    if rev not in [".".join(t.split(".")[:2]) for t in tags]:   # rev3.3.1 is a parts change on the rev3.3 layout
        sys.exit("%s %s: commit %s carries no such release tag; fetch the tags of the board repository" % (sku, rev, src["commit"][:8]))
    return rev, src


def board_repo(src):
    return os.path.join(HW, os.path.basename(src["repository"]))


def load_board(src):
    blob = subprocess.check_output(["git", "-C", board_repo(src), "show", "%s:%s" % (src["commit"], src["path"])])
    tmp = tempfile.NamedTemporaryFile(suffix=".kicad_pcb", delete=False)
    tmp.write(blob)
    tmp.close()
    try:
        return pcbnew.LoadBoard(tmp.name)
    finally:
        os.unlink(tmp.name)


def by_ref(board, ref):
    return next(fp for fp in board.GetFootprints() if fp.GetReference() == ref)


def outline_set(board):
    ps = pcbnew.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(ps, True) or ps.OutlineCount() != 1:
        sys.exit("board outline is not one closed contour")
    return ps


def board_box(board):
    """Centre and size of the board: the outline itself, not its drawn line."""
    bb = outline_set(board).BBox()
    return mm(bb.GetCenter().x), mm(bb.GetCenter().y), mm(bb.GetWidth()), mm(bb.GetHeight())


# ------------------------------------------------------------------ geometry
def fewer(pts, tol=0.005):
    """The same closed line with the points left out that lie within `tol` mm of it."""
    far = max(range(len(pts)), key=lambda i: math.dist(pts[i], pts[0]))
    keep, todo = {0, far}, [(0, far), (far, len(pts))]
    while todo:
        i, j = todo.pop()
        (ax, ay), (bx, by) = pts[i], pts[j % len(pts)]
        n = math.hypot(bx - ax, by - ay) or 1e-9
        k = max(range(i + 1, j), key=lambda k: abs((pts[k][0] - ax) * (by - ay) - (pts[k][1] - ay) * (bx - ax)), default=None)
        if k is not None and abs((pts[k][0] - ax) * (by - ay) - (pts[k][1] - ay) * (bx - ax)) / n > tol:
            keep.add(k)
            todo += [(i, k), (k, j)]
    return [pts[i] for i in sorted(keep)]


def poly_points(ps):
    """Every outline and hole of a SHAPE_POLY_SET as point lists (KiCad mm)."""
    out = []
    for i in range(ps.OutlineCount()):
        for ch in [ps.Outline(i)] + [ps.Hole(i, j) for j in range(ps.HoleCount(i))]:
            out.append(fewer([(mm(ch.CPoint(k).x), mm(ch.CPoint(k).y)) for k in range(ch.PointCount())]))
    return out


def inflate(ps, d):
    q = pcbnew.SHAPE_POLY_SET(ps)
    q.Inflate(pcbnew.FromMM(d), pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS, pcbnew.FromMM(0.005))
    return q


def cut_thin(ps, wall=None):
    """Cut-outs without tongues of material thinner than `wall` and without loose
    pieces inside a cut-out. Only ever makes a cut-out larger, so every
    clearance stays."""
    wall = wall or P["min_wall"]
    q = inflate(inflate(ps, wall / 2), -wall / 2)
    q.Simplify()
    out = pcbnew.SHAPE_POLY_SET()
    for i in range(q.OutlineCount()):
        out.AddOutline(q.Outline(i))
    out.Simplify()
    return out


def chains_to_set(chains):
    ps = pcbnew.SHAPE_POLY_SET()
    for ch in chains:
        ps.NewOutline()
        for x, y in ch:
            ps.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    ps.Simplify()
    return ps


def rect(x0, y0, x1, y1):
    return [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]


def rect_set(x0, y0, x1, y1):
    return chains_to_set([rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))])


def circle(x, y, d, n=48):
    return [(x + d / 2 * math.cos(2 * math.pi * k / n), y + d / 2 * math.sin(2 * math.pi * k / n)) for k in range(n)]


def overlap(a, b):
    q = pcbnew.SHAPE_POLY_SET(a)
    q.BooleanIntersection(b)
    return q.Area() / 1e12   # mm2


def inside(ps, x, y):
    """Distance from a point to the nearest edge of an area in mm, negative
    outside it."""
    best = 1e9
    for ch in poly_points(ps):
        for (ax, ay), (bx, by) in zip(ch, ch[1:] + ch[:1]):
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            t = min(max(((x - ax) * dx + (y - ay) * dy) / l2, 0), 1) if l2 else 0
            best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best if ps.Contains(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))) else -best


def copper(board, pads, layer):
    """Exposed copper of a contact: its pads inside the board outline, minus the
    holes a pin tip can drop into. Edge pads are drawn past the outline, so the
    middle of the drawn pad is not the middle of the copper on the board."""
    ps = pcbnew.SHAPE_POLY_SET()
    for pd in pads:
        pd.TransformShapeToPolygon(ps, layer, 0, pcbnew.FromMM(0.005), pcbnew.ERROR_INSIDE)
    ps.Simplify()
    ps.BooleanIntersection(outline_set(board))
    holes = pcbnew.SHAPE_POLY_SET()
    for pd in pads:
        if mm(pd.GetDrillSizeX()) > 2 * P["tip_r"]:
            pd.TransformHoleToPolygon(holes, 0, pcbnew.FromMM(0.005), pcbnew.ERROR_OUTSIDE)
    ps.BooleanSubtract(holes)
    return ps


def part_box(fp):
    """Box round a part: its drawn body (fabrication layer, else silkscreen) and
    its pads. None for a footprint without a part."""
    items = [i for i in fp.GraphicalItems() if i.GetClass() == "PCB_SHAPE"]
    body = [i for i in items if i.GetLayer() in (pcbnew.F_Fab, pcbnew.B_Fab)] or \
           [i for i in items if i.GetLayer() in (pcbnew.F_SilkS, pcbnew.B_SilkS)]
    boxes = [i.GetBoundingBox() for i in body] + [pd.GetBoundingBox() for pd in fp.Pads()]
    if not fp.Pads() or not list(fp.Models()):
        return None
    return (min(mm(b.GetLeft()) for b in boxes), min(mm(b.GetTop()) for b in boxes),
            max(mm(b.GetRight()) for b in boxes), max(mm(b.GetBottom()) for b in boxes))


def part_boxes(board, layer, grow=0.0):
    """Every part on one side as an area a fixture must stay out of."""
    ps = pcbnew.SHAPE_POLY_SET()
    for fp in board.GetFootprints():
        b = part_box(fp) if fp.GetLayer() == layer else None
        if b:
            ps.BooleanAdd(rect_set(b[0] - grow, b[1] - grow, b[2] + grow, b[3] + grow))
    return ps


def landing(ps, x0, y0, x1, y1, r):
    """Point nearest the middle of the box with `r` of copper around it, or the
    point with the most copper when the pad is too small for that."""
    cx, cy, step = (x0 + x1) / 2, (y0 + y1) / 2, 0.1
    nx, ny = int((x1 - x0) / 2 / step), int((y1 - y0) / 2 / step)
    pts = [(cx + i * step, cy + j * step) for i in range(-nx, nx + 1) for j in range(-ny, ny + 1)]
    return min(pts, key=lambda p: (-round(min(inside(ps, *p), r), 2), math.hypot(p[0] - cx, p[1] - cy)))


class Frame:
    """KiCad mm -> plate mm: board centre to (dx, dy), Y up, mirrored when the
    board lies face down, then turned by `rot` degrees counter-clockwise."""

    def __init__(self, cx, cy, mirror=False, rot=0, dx=0.0, dy=0.0):
        self.cx, self.cy, self.m, self.dx, self.dy = cx, cy, mirror, dx, dy
        self.c, self.s = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[rot % 360]

    def __call__(self, x, y):
        u, v = (self.cx - x if self.m else x - self.cx), self.cy - y
        return (u * self.c - v * self.s + self.dx, u * self.s + v * self.c + self.dy)

    def inv(self, p):
        x, y = p[0] - self.dx, p[1] - self.dy
        u, v = x * self.c + y * self.s, y * self.c - x * self.s
        return (self.cx - u if self.m else self.cx + u, self.cy - v)

    def pts(self, chain):
        return [self(x, y) for x, y in chain]

    def chains(self, ps):
        return [self.pts(ch) for ch in poly_points(ps)]


class Plate:
    def __init__(self, name, t, w, h, z, material, note):
        self.name, self.t, self.w, self.h, self.z = name, t, w, h, z
        self.material, self.note = material, note
        self.beside = False        # stands beside the fixture, not in the stack
        self.polys = []            # cut contours (closed point lists, plate mm, Y up)
        self.holes = []            # (x, y, d, label, drill)
        self.text = []             # (x, y, size, string) engraved
        self.custom_outer = False  # True: polys already hold the outer contour

    def hole(self, x, y, d, label, drill=False):
        self.holes.append((x, y, d if drill else max(d - P["kerf"], 0.1), label, drill))

    def slot(self, x, y, w, h):
        self.polys.append(rect(x - w / 2, y - h / 2, x + w / 2, y + h / 2))

    def outer(self):
        return rect(-self.w / 2, -self.h / 2, self.w / 2, self.h / 2)

    def contours(self):
        return self.polys if self.custom_outer else [self.outer()] + self.polys

    def cut(self, chains):
        """Subtract windows; one that reaches the edge opens the outer contour."""
        ps = chains_to_set([self.outer()])
        ps.BooleanSubtract(cut_thin(chains_to_set(chains)))
        if ps.OutlineCount() != 1:
            sys.exit("%s plate falls apart into %d pieces" % (self.name, ps.OutlineCount()))
        self.custom_outer = True
        self.polys = poly_points(ps)


def label(plate, station, rev, src):
    """What the plate is, engraved on the first solid spot, back edge first. False: no room."""
    sku = STATIONS[station]["sku"]
    solid_ = chains_to_set(plate.contours()[:1])
    solid_.BooleanSubtract(union(chains_to_set(plate.contours()[1:]), discs([(x, y, d + 3) for x, y, d, _, _ in plate.holes]),
                                 *[rect_set(x, y - 1, x + 0.62 * s * len(t), y + s) for x, y, s, t in plate.text]))
    for lines in (["%s %s" % (station, plate.name), "%s %s, %s, %g mm, this side up" % (sku, rev, src["commit"][:8], plate.t)],
                  ["%s %s" % (station, plate.name), "%s %s" % (sku, rev), "%s, %g mm, this side up" % (src["commit"][:8], plate.t)]):
        w, h = 0.62 * max(3.0 * len(lines[0]), *(2.0 * len(t) for t in lines[1:])), 3.0 * len(lines) + 3
        for y in [plate.h / 2 - h - 3 - 2 * k for k in range(int((plate.h - h - 6) / 2) + 1)]:
            for x in range(int(-plate.w / 2 + 4), int(plate.w / 2 - w - 3), 2):
                if w * h - overlap(rect_set(x, y, x + w, y + h), solid_) < 0.5:
                    plate.text += [(x, y + h - 4, 3.0, lines[0])] + [(x, y + h - 4 - 3.5 * (k + 1), 2.0, t) for k, t in enumerate(lines[1:])]
                    return True
    return False


def min_web(holes):
    worst = None
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            a, b = holes[i], holes[j]
            web = math.hypot(a[0] - b[0], a[1] - b[1]) - (a[2] + b[2]) / 2
            if worst is None or web < worst[0]:
                worst = (web, a[3], b[3])
    return worst


# --------------------------------------------------------------- press frame
def four(x, y):
    return [(sx * x, sy * y) for sx in (-1, 1) for sy in (-1, 1)]


class Press:
    """The frame of every station with spring pins: base, guide rods, pin plate,
    a press plate on bushings and a push-pull toggle clamp on a bridge above it.
    Heights are above the pin plate, the press closed."""

    def __init__(self, stop, board_t):
        self.w = P["plate"]
        self.r = self.w / 2 - P["rod_inset"]
        self.stop, self.top = stop, stop + board_t
        self.press_z = self.top + P["press_gap"]
        self.base_z = -8.0 - P["base_gap"] - 8.0
        self.stack = []

    def fixed(self, name, t, z, material, note):
        """A plate that stays: slides over the rods, held by the four stack screws."""
        pl = Plate(name, t, self.w, self.w, z, material, note)
        for x, y in four(self.r, self.r):
            pl.hole(x, y, P["rod_d"] + P["rod_fit"], "guide rod")
        for x, y in four(P["stack_x"], P["stack_y"]):
            pl.hole(x, y, P["m4_d"], "M4 stack screw")
        self.stack.append(pl)
        return pl

    def press(self, material, note):
        pl = Plate("press", 8, self.w, self.w, self.press_z, material, note)
        k = PARTS["bushing"]["pcd"] / 2 / math.sqrt(2)
        for x, y in four(self.r, self.r):
            pl.hole(x, y, P["rod_free"], "guide rod, free")
            for a, b in four(k, k):
                pl.hole(x + a, y + b, PARTS["bushing"]["screw_d"], "M3 bushing flange")
        for x, y in four(P["yoke_x"], P["yoke_y"]):
            pl.hole(x, y, P["m4_d"], "M4 standoff")
        return pl

    def rest(self):
        """Base, clamp plate and bridge: the same for every press station."""
        b = P["base"]
        base = Plate("base", 8, b, b, self.base_z, ACRYLIC, "Base: guide rods and standoffs screw on from below; stands on four rubber feet")
        for x, y in four(self.r, self.r):
            base.hole(x, y, P["rod_screw_d"], "M5 guide rod")
        for x, y in four(P["stack_x"], P["stack_y"]):
            base.hole(x, y, P["m4_d"], "M4 standoff %g mm" % P["base_gap"])
        for x, y in four(b / 2 - 10, b / 2 - 10):
            base.hole(x, y, P["foot_d"], "M6 rubber foot")
        clamp = Plate("clamp-plate", 8, 2 * P["yoke_x"] + 16, 2 * P["yoke_y"] + 20, self.press_z + 8 + P["yoke_gap"], ACRYLIC,
                      "Clamp plate: on four standoffs above the press plate, so the pin tails stay free; the clamp's M8 bolt goes through the middle")
        for x, y in four(P["yoke_x"], P["yoke_y"]):
            clamp.hole(x, y, P["m4_d"], "M4 standoff")
        clamp.hole(0, 0, P["clamp_screw_d"], "M8 bolt")
        bridge = Plate("bridge", 8, self.w, self.w, self.base_z + 8 + P["rod_len"], ACRYLIC, "Bridge: on top of the guide rods, carries the toggle clamp")
        for x, y in four(self.r, self.r):
            bridge.hole(x, y, P["rod_screw_d"], "M5 guide rod")
        bridge.hole(0, 0, PARTS["clamp"]["collar_hole"], "toggle clamp collar")
        return base, clamp, bridge

    def frame_parts(self):
        n = lambda item, qty, spec, sets="": {"item": item, "qty": qty, "spec": spec, "sets": sets}
        return [
            n("Guide rod", 4, "steel, %g mm h6 x %g mm, M5 thread in both ends" % (P["rod_d"], P["rod_len"])),
            n(PARTS["bushing"]["name"], 4, PARTS["bushing"]["order"], "M3 holes in the press plate"),
            n(PARTS["clamp"]["name"], 1, PARTS["clamp"]["order"], "%g mm hole in the bridge" % PARTS["clamp"]["collar_hole"]),
            n("Hex standoff", 4, "M4 x %g, female-female (base to pin plate)" % P["base_gap"]),
            n("Hex standoff", 4, "M4 x %g, female-female (press to clamp plate)" % P["yoke_gap"]),
            n("Rubber foot with M6 stud and nut", 4, "20 x 15 mm, stud 18 mm", "under the base"),
            n("Screw", 8, "M5 x 16", "guide rods, through base and bridge"),
            n("Screw", 8, "M4 x 14", "standoffs, through base and clamp plate"),
            n("Screw, button head", 4, "M4 x 14, head 2.2 mm", "standoffs, through the press plate from below"),
            n("Screw, button head", 4, "M4 x 25, head 2.2 mm", "standoffs, through nest, support and pin plate"),
            n("Screw with nut", 16, "M3 x 16", "bushings, nut below the press plate"),
            n("Screw with 2 nuts", 1, "M8 x 40", "clamp plate to the plunger, one nut each"),
        ]


def tip_radius(kind):
    """Radius of the pin at the height of the parts beside it, 1 mm above the board."""
    p = PARTS[kind]
    return math.tan(math.radians(p["tip_angle"] / 2)) if p["point"] else max(p["tip_d"], p["plunger_d"]) / 2


def pin_row(plate, x, y, group, ref, net, kind, set_mm, margin, clear):
    r = PARTS[kind]["receptacle"]
    return {"plate": plate, "group": group, "ref": ref, "net": net, "pin": kind, "receptacle": r["order"].split(",")[0],
            "set_mm": set_mm, "x": x, "y": y, "hole": r["hole"], "copper": margin, "clear": clear}


def pin_parts(rows, pr):
    out = []
    for k in ("P100", "PL75"):
        n = sum(1 for r in rows if r.get("pin") == k)
        if n:
            p, r = PARTS[k], PARTS[k]["receptacle"]
            free = p["length"] - p["barrel"]              # plunger out of the receptacle
            used = {round(free + q["set_mm"] - (pr.stop if q["plate"] == "pin-plate" else P["press_gap"]), 1) for q in rows if q.get("pin") == k}
            out.append({"item": p["name"], "qty": n, "spec": "%s, for example %s" % (p["order"], p["example"]), "sets": "stroke %s of %.1f mm" % (" and ".join("%.1f" % v for v in sorted(used)), p["stroke"])})
            out.append({"item": r["name"], "qty": n, "spec": "%s, for example %s" % (r["order"], r["example"]),
                        "sets": "hole %.2f mm (%.2f to %.2f)" % (r["hole"], *r["hole_range"])})
    return out


def pin_checks(rows):
    """What fails the run: a tip off its copper, or too close to a part."""
    bad = []
    for r in rows:
        if r.get("copper") is None:
            continue
        tip = PARTS[r["pin"]]
        need = P["tip_r"] if tip["point"] else tip["tip_d"] / 2
        if r["copper"] < need - 1e-3:
            bad.append("%s %s: %.2f mm copper round the tip, %.2f needed" % (r["ref"], r["net"], r["copper"], need))
        if r["clear"] < P["part_clear"] - 1e-3:
            bad.append("%s %s: %.2f mm from the pin to the nearest part" % (r["ref"], r["net"], r["clear"]))
    return bad


# ------------------------------------------------------- model of the hardware
# Simple bodies of the bought parts, for the STEP file and the picture. A body is
# a list of extrusions along z: (kind, x, y, size, z0, z1).
def solid(name, material, *prims, cut=()):
    return {"name": name, "material": material, "prims": list(prims), "cut": list(cut)}


def cyl(name, x, y, d, z0, z1, material, bore=0):
    return solid(name, material, ("cyl", x, y, d, z0, z1), cut=[("cyl", x, y, bore, z0 - 1, z1 + 1)] if bore else ())


def hexagon(name, x, y, af, z0, z1, material):
    return solid(name, material, ("hex", x, y, af, z0, z1))


def block(x0, y0, x1, y1, z0, z1):
    return ("box", x0, y0, x1, y1, z0, z1)


def press_solids(pr):
    out = []
    zp, zc, zb = pr.press_z, pr.press_z + 8 + P["yoke_gap"], pr.base_z + 8 + P["rod_len"]   # press, clamp and bridge plate
    for x, y in four(pr.r, pr.r):
        out.append(cyl("Guide rod", x, y, P["rod_d"], pr.base_z + 8, zb, "steel"))
        for z, s in ((pr.base_z, -1), (zb + 8, 1)):
            out.append(cyl("Screw M5", x, y, 8.5, min(z, z + 5 * s), max(z, z + 5 * s), "screw"))
        b = PARTS["bushing"]
        fl = b["flange"] / 2
        out.append(solid("Linear bushing", "steel", block(x - fl, y - fl, x + fl, y + fl, zp + 8, zp + 8 + b["flange_t"]),
                         ("cyl", x, y, b["od"], zp + 8, zp + 8 + b["length"]), cut=[("cyl", x, y, b["bore"], zp, zp + 40)]))
        k = b["pcd"] / 2 / math.sqrt(2)
        for a, c in four(k, k):
            out.append(cyl("Screw M3", x + a, y + c, 5.5, zp + 8 + b["flange_t"], zp + 11 + b["flange_t"], "screw"))
    top = max(pl.z + pl.t for pl in pr.stack)
    for x, y in four(P["stack_x"], P["stack_y"]):
        out.append(hexagon("Standoff M4", x, y, 7, pr.base_z + 8, -8, "brass"))
        out.append(cyl("Stack screw M4", x, y, 7.6, top, top + 2.2, "screw"))
        out.append(cyl("Screw M4", x, y, 7, pr.base_z - 4, pr.base_z, "screw"))
    for x, y in four(P["base"] / 2 - 10, P["base"] / 2 - 10):
        out.append(cyl("Rubber foot", x, y, 20, pr.base_z - 15, pr.base_z, "rubber"))
        out.append(hexagon("Nut M6", x, y, 10, pr.base_z + 8, pr.base_z + 13, "screw"))
    for x, y in four(P["yoke_x"], P["yoke_y"]):
        out.append(hexagon("Standoff M4", x, y, 7, zp + 8, zc, "brass"))
        out.append(cyl("Screw M4", x, y, 7, zc + 8, zc + 12, "screw"))
        out.append(cyl("Screw M4", x, y, 7.6, zp - 2.2, zp, "screw"))
    c = PARTS["clamp"]
    tip = zb + 8 - c["collar_len"] - c["reach"]
    out += [
        cyl("Bolt M8", 0, 0, 8, zc - 5, tip + 12, "steel"), hexagon("Bolt M8", 0, 0, 13, zc - 5.3, zc, "steel"), hexagon("Nut M8", 0, 0, 13, zc + 8, zc + 14.5, "steel"), hexagon("Nut M8", 0, 0, 13, tip - 6.5, tip, "steel"),
        cyl("Clamp plunger", 0, 0, c["plunger_d"], tip, zb, "steel"),
        cyl("Toggle clamp", 0, 0, 20, zb + 8 - c["collar_len"], zb + 8, "steel"),
        hexagon("Toggle clamp", 0, 0, c["nut_af"], zb - c["nut_t"], zb, "steel"),
        solid("Toggle clamp", "cast", block(-12, -14.3, 12, 14.3, zb + 8, zb + 20), block(-10, -7, 10, 7, zb + 20, zb + 52), block(-7, -30, 7, 0, zb + 42, zb + 52)),
        {"name": "Toggle clamp handle", "material": "grip", "prims": [("ycyl", 0, -c["handle"] + 5, zb + 46, 16, 64)], "cut": []},
    ]
    return out


def pin_solids(rows, pr):
    """Receptacles and pins with the press closed: tips on the board."""
    out = []
    for r in rows:
        if r.get("pin") not in ("P100", "PL75"):
            continue
        p, c, x, y = PARTS[r["pin"]], PARTS[r["pin"]]["receptacle"], r["x"], r["y"]
        s, z, board = (1, 0.0, pr.stop) if r["plate"] == "pin-plate" else (-1, pr.press_z, pr.top)
        mouth = z + s * r["set_mm"]
        lo_hi = lambda a, b: (min(a, b), max(a, b))
        out.append(cyl("Receptacle %s" % r["receptacle"], x, y, c["od"], *lo_hi(mouth, mouth - s * c["length"]), "brass"))
        tip = ("cyl", x, y, p["tip_d"], *lo_hi(board, board - s * 0.8))
        out.append(solid("Spring pin %s" % r["pin"], "gold", ("cyl", x, y, p["plunger_d"], *lo_hi(mouth, board)), tip))
    return out


# ------------------------------------------------------------- station parts
def board_t(board):
    return mm(board.GetDesignSettings().GetBoardThickness())


def reach(ps, x, y):
    """Distance from a point outside an area to its nearest edge."""
    return -inside(ps, x, y) if ps.OutlineCount() else 1e9


def discs(points):
    """Circles (x, y, d) as one area."""
    return chains_to_set([circle(x, y, d) for x, y, d in points]) if points else pcbnew.SHAPE_POLY_SET()


def union(*sets):
    out = pcbnew.SHAPE_POLY_SET()
    for s in sets:
        out.BooleanAdd(s)
    return out


def wrong_ways(board, pocket):
    """How else the board drops into its pocket: turned, or turned over."""
    cx, cy, _, _ = board_box(board)
    ps, out = outline_set(board), []
    for flip in (False, True):
        for rot in (0, 90, 180, 270):
            if not flip and not rot:
                continue
            f = Frame(cx, cy, flip, rot)
            q = chains_to_set([[(cx + x, cy - y) for x, y in f.pts(ch)] for ch in poly_points(ps)])
            q.BooleanSubtract(pocket)
            if q.Area() / 1e12 < 0.01:
                out.append(("turned over" if flip else "") + (", " if flip and rot else "") + ("turned %d degrees" % rot if rot else ""))
    return out


# ------------------------------------------------------------------ ESC
def esc_contacts(board, contact_fp):
    """Spring pin targets on the contact face (KiCad F.Cu) from the contact
    footprint: (pad number, net, group, x, y, copper round the tip)."""
    fp = [f for f in board.GetFootprints() if str(f.GetFPID().GetLibItemName()) == contact_fp]
    if len(fp) != 1:
        sys.exit("contact footprint %s not found exactly once" % contact_fp)
    groups, mounts = {}, []
    for pd in fp[0].Pads():
        if pd.GetDrillSizeX() >= pcbnew.FromMM(2.0):
            mounts.append((mm(pd.GetPosition().x), mm(pd.GetPosition().y), mm(pd.GetDrillSizeX())))
        elif not pd.GetNetname().startswith("unconnected"):
            groups.setdefault(int(pd.GetNumber()), []).append(pd)
    pins, row = [], []
    for num, pads in sorted(groups.items()):
        net = pads[0].GetNetname()
        cu = copper(board, pads, pcbnew.F_Cu)
        bb = cu.BBox()
        x0, y0, x1, y1 = mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom())
        if "Motor" in net:
            group, boxes = "phase", [(x0, y0, x1, y1)]
        elif cu.Area() >= 1e13:   # 10 mm2: BATT+ / GND solder pads, several pins side by side
            n = int(P["power_pins_per_pad"])
            w = (x1 - x0) / n
            group, boxes = "power", [(x0 + i * w, y0, x0 + (i + 1) * w, y1) for i in range(n)]
        else:
            row.append((num, net, cu, (x0 + x1) / 2, y0, y1))
            continue
        for box in boxes:
            x, y = landing(cu, *box, P["power_hole"] / 2)
            pins.append((num, net, group, x, y, inside(cu, x, y)))
    return sorted(pins + signal_row(row)), mounts


def signal_row(row):
    """Signal pads sit at 1.5 mm pitch: closer than two receptacles. Offset
    every other pin along the pads by what `min_web` needs, with the same
    copper margin at both ends of the pad."""
    d = P["signal_hole"]
    pitch = min(b[3] - a[3] for a, b in zip(row, row[1:]))
    dy = math.sqrt(max((d + P["min_web"]) ** 2 - pitch ** 2, 0))
    y0, y1 = max(r[4] for r in row), min(r[5] for r in row)
    at = lambda k, y: y + (dy / 2 if k % 2 else -dy / 2)
    worst = lambda y: min(inside(r[2], r[3], at(k, y)) for k, r in enumerate(row))
    y = max((y0 + i * 0.01 for i in range(int((y1 - y0) / 0.01) + 1)), key=lambda v: round(worst(v), 3))
    return [(r[0], r[1], "signal", r[3], at(k, y), inside(r[2], r[3], at(k, y))) for k, r in enumerate(row)]


def swd_pads(board):
    """Programming pads TP*: which controller they reach, as (ref, net, x, y, copper)."""
    role, out = {}, []
    for fp in board.GetFootprints():
        ch = re.search(r"ESC(\d)", fp.GetSheetname())
        for pd in fp.Pads():
            m = re.match(r"PA1([34])", pd.GetPinFunction())
            if m and ch and fp.GetReference().startswith("U"):
                role[pd.GetNetname()] = "%s ch%s" % ({"3": "SWDIO", "4": "SWCLK"}[m[1]], ch[1])
    for fp in board.GetFootprints():
        if fp.GetReference().startswith("TP"):
            pd = fp.Pads()[0]
            if fp.GetLayer() != pcbnew.B_Cu or pd.GetNetname() not in role:
                sys.exit("%s: a programming pad on the MCU face (bottom) was expected" % fp.GetReference())
            x, y = mm(pd.GetPosition().x), mm(pd.GetPosition().y)
            out.append((fp.GetReference(), role[pd.GetNetname()], x, y, inside(copper(board, [pd], pcbnew.B_Cu), x, y)))
    return sorted(out, key=lambda t: int(t[0][2:]))


def esc_net(net):
    m = re.fullmatch(r"/ESC(\d)/Motor([ABC])", net) or re.fullmatch(r"/M(\d)()", net)
    if m:
        return "M%s phase %s" % (m[1], m[2]) if m[2] else "M%s signal" % m[1]
    # battery pad, shunt, then +BATT: the 8-pin row is behind the current sensor
    return {"/CSA+": "BATT+", "+BATT": "BATT+ (8-pin row)", "/CURR": "CURR"}.get(net, net.lstrip("/"))


def gap(box, x, y):
    return math.hypot(max(box[0] - x, x - box[2], 0), max(box[1] - y, y - box[3], 0))


def rests(board, mounts, contacts, swd):
    """Beside each mount hole the spot with the most room on both faces: a ledge
    of the support under it, a pusher of the press plate above it. (x, y, room
    for the pusher, ledge as an area)"""
    ps, out = outline_set(board), []
    cx, cy, bw, bh = board_box(board)
    boxes = {side: [part_box(fp) for fp in board.GetFootprints() if fp.GetLayer() == side and part_box(fp)] for side in (pcbnew.F_Cu, pcbnew.B_Cu)}
    pins = [(x, y, PARTS["P100"]["tip_d"] / 2) for _, _, _, x, y, _ in contacts]
    grow = P["part_clear"] + 0.1
    keep = union(part_boxes(board, pcbnew.F_Cu, grow), discs([(x, y, d + 2 * grow) for x, y, d in mounts] + [(x, y, 2 * (r + grow)) for x, y, r in pins]))
    for hx, hy, hd in mounts:
        near = {k: [b for b in v if gap(b, hx, hy) < 9] for k, v in boxes.items()}

        def room(x, y):
            return min([math.hypot(x - hx, y - hy) - hd / 2] + [gap(b, x, y) for v in near.values() for b in v] + [math.hypot(x - q, y - w) - r for q, w, r in pins]
                       + [math.hypot(x - t[2], y - t[3]) - P["swd_hole"] / 2 for t in swd])

        best, spot = 0, None
        for i in range(-60, 61):
            for j in range(-60, 61):
                x, y = hx + i * 0.1, hy + j * 0.1
                r = room(x, y)
                if r > best:
                    r = min(r, inside(ps, x, y))
                    if r > best:
                        best, spot = r, (x, y)
        x, y = spot
        pusher = min([inside(ps, x, y) + P["part_clear"], math.hypot(x - hx, y - hy) - hd / 2 + P["part_clear"]] + [gap(b, x, y) for b in near[pcbnew.B_Cu]])
        # the ledge reaches in from the nearest side that leaves enough of it
        s = P["ledge"] / 2
        x0, y0, x1, y1 = cx - bw / 2 - 1.5, cy - bh / 2 - 1.5, cx + bw / 2 + 1.5, cy + bh / 2 + 1.5
        window = rect_set(x0, y0, x1, y1)
        strips = sorted([(x1 - x, rect_set(x - s, y - s, x1, y + s)), (x - x0, rect_set(x0, y - s, x + s, y + s)),
                         (y1 - y, rect_set(x - s, y - s, x + s, y1)), (y - y0, rect_set(x - s, y0, x + s, y + s))], key=lambda q: q[0])
        ledge, area = None, 0
        for _, strip in strips:
            strip.BooleanSubtract(keep)
            strip = inflate(inflate(strip, -0.9), 0.9)
            strip.Simplify()
            for k in range(strip.OutlineCount()):
                one = pcbnew.SHAPE_POLY_SET()
                one.AddOutline(strip.Outline(k))
                on_edge = overlap(one, window) - overlap(one, inflate(window, -0.3)) > 0.5
                held = overlap(one, ps)
                if on_edge and inside(one, x, y) > 0.9 and held > area:
                    ledge, area = one, held
            if area >= 10:
                break
        out.append((x, y, pusher, ledge, area))
    return out


def build_esc(station, cfg, rev, board, src):
    cx, cy, bw, bh = board_box(board)
    bt = board_t(board)
    f = Frame(cx, cy, True)
    pr = Press(P["esc_support_t"], bt)
    contacts, mounts = esc_contacts(board, cfg["contact_fp"])
    down, up = part_boxes(board, pcbnew.F_Cu), part_boxes(board, pcbnew.B_Cu)
    rows, bad = [], []

    pin = pr.fixed("pin-plate", 8, -8, RIGID, "Pin plate: spring pins up into the contact face, two locating pins")
    for num, net, group, x, y, margin in contacts:
        kind = "PL75" if group == "signal" else "P100"
        px, py = f(x, y)
        pin.hole(px, py, PARTS[kind]["receptacle"]["hole"], "%s %s" % (kind, esc_net(net)), drill=True)
        rows.append(pin_row("pin-plate", px, py, group, "pad %d" % num, esc_net(net), kind, P["gnd_set"] if net == "GND" else 0.0,
                            margin, reach(down, x, y) - tip_radius(kind)))
    diagonal = [m for m in mounts if (m[0] - cx) * (m[1] - cy) > 0]   # the two holes on one diagonal
    dowel = mounts[0][2] - P["dowel_under"]
    for x, y, _ in diagonal:
        px, py = f(x, y)
        pin.hole(px, py, dowel, "locating pin %.1f, press fit" % dowel, drill=True)
        rows.append({"plate": "pin-plate", "group": "locating pin", "ref": "mount hole", "net": "", "pin": "steel %.1f x %g" % (dowel, P["dowel_len"]),
                     "x": px, "y": py, "hole": dowel})

    swd = swd_pads(board)
    spots = rests(board, mounts, contacts, swd)

    support = pr.fixed("support", P["esc_support_t"], 0, ACRYLIC, "Support: the board stops on four ledges beside its mount holes; everything else is open")
    window = rect_set(cx - bw / 2 - 1, cy - bh / 2 - 1, cx + bw / 2 + 1, cy + bh / 2 + 1)
    for x, y, room, ledge, area in spots:
        at = "ledge at %.1f, %.1f" % f(x, y)
        if ledge is None or area < 6:
            bad.append("%s: %.1f mm2 under the board" % (at, area))
            continue
        window.BooleanSubtract(ledge)
        if room < P["pusher_d"] / 2 + P["part_clear"] - 1e-3:
            bad.append("%s: %.2f mm of room for a pusher of %g mm" % (at, room, P["pusher_d"]))
    support.cut(f.chains(window))

    nest = pr.fixed("nest", P["nest_t"], P["esc_support_t"], ACRYLIC, "Nest: loading guide for the board, contact face down, battery pads to the front")
    pocket = cut_thin(inflate(outline_set(board), P["pocket_clearance"] - P["kerf"] / 2), P["nest_wall"])
    ways = wrong_ways(board, pocket)
    pocket = union(pocket, rect_set(cx - bw / 2 - 9, cy - 6, cx + bw / 2 + 9, cy + 6))   # finger notches
    nest.cut(f.chains(pocket))

    nest.text.append((-bw / 2, -bh / 2 - 7, 3.0, "MCU SIDE UP, BATTERY PADS TO THE FRONT"))

    press = pr.press(RIGID, "Press plate: on bushings; programming pins and four pushers")
    for ref, net, x, y, margin in swd:
        px, py = f(x, y)
        press.hole(px, py, P["swd_hole"], "PL75 %s" % net, drill=True)
        rows.append(pin_row("press", px, py, "programming", ref, net, "PL75", P["swd_set"], margin, reach(up, x, y) - tip_radius("PL75")))
    pushers = []
    for x, y, *_ in spots:
        px, py = f(x, y)
        pushers.append((px, py))
        press.hole(px, py, P["pusher_d"], "pusher %g, press fit" % P["pusher_d"], drill=True)
        rows.append({"plate": "press", "group": "pusher", "ref": "beside a mount hole", "net": "", "pin": "POM %g x %g" % (P["pusher_d"], 8 + P["press_gap"]),
                     "x": px, "y": py, "hole": P["pusher_d"]})
    base, clamp, bridge = pr.rest()

    m, thread = P["motor_pitch"], "M%.0f" % (P["motor_screw_d"] - 0.2)
    motor = Plate("motor-plate", 5, 2 * m + 10, 2 * m + 10, 0, ACRYLIC, "Motor plate: four brushless motors without propellers; %s screws from below" % thread)
    motor.beside = True
    for k, (mx, my) in enumerate(((-m / 2, m / 2), (m / 2, m / 2), (-m / 2, -m / 2), (m / 2, -m / 2))):
        motor.hole(mx, my, P["motor_centre_d"], "shaft, motor %d" % (k + 1))
        for a in range(4):
            q = math.radians(45 + 90 * a)
            motor.hole(mx + P["motor_bolt_circle"] / 2 * math.cos(q), my + P["motor_bolt_circle"] / 2 * math.sin(q), P["motor_screw_d"], "motor screw")
        motor.text.append((mx - 4, my + 17.5, 4.0, "M%d" % (k + 1)))
    for x, y in four(m - 2, m - 2):
        motor.hole(x, y, P["m4_d"], "M4 standoff 20 mm")

    plates = [base, pin, support, nest, press, clamp, bridge, motor]
    bad += pin_checks(rows)
    parts = pin_parts(rows, pr) + [
        {"item": "Locating pin", "qty": 2, "spec": "steel, %.1f mm x %g mm, chamfered tip" % (dowel, P["dowel_len"]), "sets": "mount hole %.1f mm" % mounts[0][2]},
        {"item": "Pusher", "qty": 4, "spec": "POM rod, %g mm x %g mm" % (P["pusher_d"], 8 + P["press_gap"]), "sets": "%g mm out of the press plate" % P["press_gap"]},
    ] + pr.frame_parts() + [
        {"item": "Hex standoff with screw", "qty": 4, "spec": "M4 x 20, male-female, screw M4 x 10", "sets": "motor plate"},
        {"item": "Screw", "qty": 16, "spec": "%s x 8" % thread, "sets": "motors, through the motor plate from below"}]
    webs = {"pin-plate": min_web([h for h in pin.holes if h[4]]), "press": min_web([h for h in press.holes if h[4]])}
    asm = press_solids(pr) + pin_solids(rows, pr) + [cyl("Locating pin", x, y, dowel, -8, P["dowel_len"] - 8, "steel") for x, y in ((r["x"], r["y"]) for r in rows if r["group"] == "locating pin")] \
        + [cyl("Pusher", x, y, P["pusher_d"], pr.top, pr.press_z + 8, "pom") for x, y in pushers]
    boards = [{"sku": cfg["sku"], "rev": rev, "x": 0, "y": 0, "z": pr.stop, "t": bt, "rot": 0, "flip": True, "outline": f.chains(outline_set(board))}]
    return {"plates": plates, "rows": rows, "parts": parts, "asm": asm, "boards": boards, "webs": webs, "bad": bad, "press": pr,
            "ways": ways, "size": (bw, bh), "t": bt, "rests": [(round(r, 2), round(a, 1)) for _, _, r, _, a in spots]}


# ------------------------------------------------------------------ FC
def build_fc(station, cfg, rev, board, src):
    """Two boards at a time, connectors by hand: no spring pins. Beside each
    pocket lies the motor driver board that powers it, contact face down, its
    8-pin connector facing the pocket. USB-C to the front, memory card to the
    back. Heights are above the base plate."""
    cx, cy, bw, bh = board_box(board)
    bt = board_t(board)
    outline = outline_set(board)
    hrev, hsrc = load_pack(cfg["helper"])
    helper = load_board(hsrc)
    hx, hy, hw, hh = board_box(helper)
    usb, plug, card = by_ref(board, "USB1"), by_ref(board, "P1"), by_ref(board, "Card1")
    hplug = by_ref(helper, "J1")
    for fp in (usb, plug, card):
        if fp.GetLayer() != pcbnew.B_Cu:
            sys.exit("%s: %s is expected on the lower side of the board" % (station, fp.GetReference()))

    def side(fr, fp, w, h):
        """edge of the board a connector sits at, in the plate frame, and its middle"""
        b = part_box(fp)
        (x0, y0), (x1, y1) = fr(b[0], b[1]), fr(b[2], b[3])
        x, y = (x0 + x1) / 2 - fr.dx, (y0 + y1) / 2 - fr.dy
        d = {"left": x + w / 2, "right": w / 2 - x, "front": y + h / 2, "back": h / 2 - y}
        return min(d, key=d.get), x, y

    rot = {"front": 0, "left": 90, "back": 180, "right": 270}[side(Frame(cx, cy), usb, bw, bh)[0]]
    w, h = (bw, bh) if rot % 180 == 0 else (bh, bw)
    f0 = Frame(cx, cy, rot=rot)
    toward, _, py = side(f0, plug, w, h)
    if toward not in ("left", "right") or side(f0, card, w, h)[0] != "back":
        sys.exit("%s: the connectors are not where this layout needs them" % station)
    out = -1 if toward == "left" else 1                       # the motor driver board lies on this side of the pocket
    hrot = 270 if out < 0 else 90
    h0 = Frame(hx, hy, True, hrot)
    if side(h0, hplug, hh, hw)[0] != ("right" if out < 0 else "left"):
        sys.exit("%s: the plug of the motor driver board does not face the pocket" % station)
    y_of = lambda fr, fp, n: next(fr(mm(p.GetPosition().x), mm(p.GetPosition().y))[1] for p in fp.Pads() if p.GetNumber() == n)
    a1, a8, b1, b8 = y_of(f0, plug, "1"), y_of(f0, plug, "8"), y_of(h0, hplug, "1"), y_of(h0, hplug, "8")
    bad = [] if (a8 - a1) * (b8 - b1) > 0 else ["the wires of the 8-pin cable cross"]
    hdy = a1 - b1                                              # pin 1 opposite pin 1

    n, c = int(P["fc_slots"]), P["fc_part_clear"]
    group = w + P["fc_esc_gap"] + hh
    W = n * group + (n - 1) * P["fc_group_gap"] + 2 * P["fc_margin"]
    H = P["fc_front"] + h + P["fc_back"]
    y0 = -H / 2 + P["fc_front"] + h / 2
    window = union(inflate(outline, -P["fc_ledge"]), part_boxes(board, pcbnew.B_Cu, c))
    pocket = cut_thin(inflate(outline, P["pocket_clearance"] - P["kerf"] / 2), P["nest_wall"])
    base = Plate("base", 8, W, H, -8, ACRYLIC, "Base: on rubber feet; carries the motor driver boards, slots for the cable ties")
    support = Plate("support", P["fc_support_t"], W, H, 0, ACRYLIC, "Support: ledge under the board edge, open under the connectors")
    nest = Plate("nest", P["fc_nest_t"], W, H, P["fc_support_t"], ACRYLIC, "Nest: board pocket, slots for the USB-C plug, the 8-pin plug and the memory card")
    rows, asm, boards, low, high = [], [], [], [], []
    for x, y in four(W / 2 - 8, H / 2 - 8) + [(0, H / 2 - 8), (0, 8 - H / 2)]:
        for pl in (base, support, nest):
            pl.hole(x, y, P["m4_d"], "M4 screw")
        asm += [cyl("Screw M4", x, y, 7, nest.z + nest.t, nest.z + nest.t + 4, "screw"), hexagon("Nut M4", x, y, 7, -11.2, -8, "screw")]
    for i in range(n):
        gx = -W / 2 + P["fc_margin"] + i * (group + P["fc_group_gap"])   # left edge of this pair of boards
        fx = gx + w / 2 if out > 0 else gx + group - w / 2
        ex = fx + out * (w / 2 + P["fc_esc_gap"] + hh / 2)
        f, e = Frame(cx, cy, rot=rot, dx=fx, dy=y0), Frame(hx, hy, True, hrot, ex, y0 + hdy)
        _, ux, _ = side(f, usb, w, h)
        _, kx, _ = side(f, card, w, h)
        _, _, qy = side(f, plug, w, h)
        slots = [
            ("USB1", "USB-C plug", rect(fx + ux - P["fc_usb_w"] / 2, -H / 2 - 1, fx + ux + P["fc_usb_w"] / 2, y0 - h / 2 + 3)),
            ("Card1", "memory card", rect(fx + kx - P["fc_card_w"] / 2, y0 + h / 2 - 3, fx + kx + P["fc_card_w"] / 2, y0 + h / 2 + P["fc_card_out"])),
            ("P1", "8-pin plug", rect(min(fx + out * (w / 2 - 3), ex), y0 + qy - P["fc_plug_w"] / 2, max(fx + out * (w / 2 - 3), ex), y0 + qy + P["fc_plug_w"] / 2)),
        ]
        k = P["fc_esc_clear"]
        bay = rect(ex - hh / 2 - k, y0 + hdy - hw / 2 - k, ex + hh / 2 + k, y0 + hdy + hw / 2 + k)
        base.hole(ex + out * (hh / 2 - 1), y0 + hdy, P["fc_wire_d"], "supply wires")   # under the battery pads
        cuts = [s[2] for s in slots] + [bay]
        low += f.chains(window) + cuts
        high += f.chains(pocket) + cuts
        for fp in helper.GetFootprints():
            for p in fp.Pads():
                if mm(p.GetDrillSizeX()) >= 2.5 and not p.GetNumber().startswith("P"):
                    x, y = e(mm(p.GetPosition().x), mm(p.GetPosition().y))
                    if not any(math.dist((x, y), q[:2]) < 0.1 for q in base.holes):
                        base.hole(x, y, cfg["helper_screw"], "%s screw, motor driver board" % cfg["helper_thread"])
                        m, z, half = float(cfg["helper_thread"][1:]), P["fc_esc_z"], (P["fc_mount"] - board_t(helper)) / 2
                        asm += [cyl("Spacer", x, y, 2.2 * m, 0, z - half, "pom"), cyl("Rubber mount", x, y, 2.4 * m, z - half, z, "rubber"),
                                cyl("Rubber mount", x, y, 2.4 * m, z + P["fc_mount"] - 2 * half, z - half + P["fc_mount"], "rubber"),
                                hexagon("Nut", x, y, 2 * m, z - half + P["fc_mount"], z - half + P["fc_mount"] + 0.8 * m, "screw"), cyl("Screw", x, y, 1.9 * m, -8 - m, -8, "screw")]
        for s in (-1, 1):
            base.slot(fx + ux + s * 4.5, -H / 2 + 8, 2.5, 5)
        nest.text.append((fx - w / 2, y0 + h / 2 + 4, 4.0, "SLOT %s" % "AB"[i]))
        rows.append({"plate": "nest", "group": "pocket", "ref": "slot %s" % "AB"[i], "net": "", "pin": "outline + %.2f mm" % P["pocket_clearance"], "x": fx, "y": y0, "hole": ""})
        for ref, what, r in slots:
            rows.append({"plate": "support, nest", "group": "opening", "ref": ref, "net": what, "pin": "%g mm wide" % (P["fc_usb_w"] if ref == "USB1" else P["fc_card_w"] if ref == "Card1" else P["fc_plug_w"]),
                         "x": (r[0][0] + r[1][0]) / 2, "y": (r[0][1] + r[2][1]) / 2, "hole": ""})
        boards += [{"sku": cfg["sku"], "rev": rev, "x": fx, "y": y0, "z": support.t, "t": bt, "rot": rot, "flip": False, "outline": f.chains(outline)},
                   {"sku": cfg["helper"], "rev": hrev, "x": ex, "y": y0 + hdy, "z": P["fc_esc_z"], "t": board_t(helper), "rot": hrot, "flip": True, "outline": e.chains(outline_set(helper))}]
        asm.append({"name": "Cable, 8-pin", "material": "wire", "prims": [], "cut": [], "cable": [
            [e(mm(p.GetPosition().x), mm(p.GetPosition().y)), f(mm(q.GetPosition().x), mm(q.GetPosition().y))]
            for p in hplug.Pads() for q in plug.Pads() if p.GetNumber() == q.GetNumber() and len(p.GetNumber()) == 1]})
    support.cut(low)
    nest.cut(high)
    for x, y in [(x, y) for x in (-W / 2 + 11, 0, W / 2 - 11) for y in (-H / 2 + 24, H / 2 - 24)]:
        if any(math.dist((x, y), q[:2]) < 10 + q[2] / 2 for q in base.holes) or abs(y) < 10:
            bad.append("no room for the rubber foot at %.0f, %.0f" % (x, y))
        asm.append(cyl("Rubber foot", x, y, 18, -18, -8, "rubber"))
    held = outline_set(board)
    held.BooleanSubtract(cut_thin(chains_to_set([[f.inv(p) for p in ch] for ch in low])))
    rest = held.Area() / 1e12
    if rest < 15:
        bad.append("only %.0f mm2 of the board rests on the support" % rest)
    parts = [
        {"item": "Motor driver board", "qty": n, "spec": "%s, a tested board" % cfg["helper"], "sets": "contact face down, 8-pin plug to the pocket"},
        {"item": "Rubber mount", "qty": 4 * n, "spec": "%s x %g mm, comes with that board" % (cfg["helper_thread"], P["fc_mount"]), "sets": "in its four holes: metal must not touch the board there"},
        {"item": "Spacer, nylon", "qty": 4 * n, "spec": "for %s, %g mm high" % (cfg["helper_thread"], P["fc_esc_z"] - (P["fc_mount"] - board_t(helper)) / 2), "sets": "between base and rubber mount"},
        {"item": "Screw with nut", "qty": 4 * n, "spec": "%s x 20" % cfg["helper_thread"], "sets": "from below, nut on the rubber mount"},
        {"item": "Wires, red and black", "qty": n, "spec": "18 AWG, silicone", "sets": "battery pads, through the 10 mm hole, to the bench supply"},
        {"item": "Switch", "qty": n, "spec": "on-off, 16 V DC, 2 A or more", "sets": "in each red wire, marked A and B"},
        {"item": "Screw with nut", "qty": 6, "spec": "M4 x 25", "sets": "nest, support and base, nut below the base"},
        {"item": "Rubber foot, self-adhesive", "qty": 6, "spec": "18 mm x 10 mm", "sets": "under the base, beside the nuts"},
        {"item": "Cable tie", "qty": n, "spec": "2.5 mm x 100 mm", "sets": "USB-C cable to the base"},
    ]
    return {"plates": [base, support, nest], "rows": rows, "parts": parts, "asm": asm, "boards": boards, "webs": {}, "bad": bad, "press": None,
            "helper": {"sku": cfg["helper"], "revision": hrev, "source": hsrc}, "ways": [], "size": (bw, bh), "t": bt, "rest": rest}


# ------------------------------------------------------------------ RX
def rx_targets(board):
    """Every TP* pad with a pin landing point on copper: the pad's box clipped to
    the outline inset by `rx_edge_inset`, minus a castellation's half hole."""
    inner = inflate(outline_set(board), -P["rx_edge_inset"])
    out = []
    for fp in board.GetFootprints():
        ref = fp.GetReference()
        if not ref.startswith("TP"):
            continue
        pd = max(fp.Pads(), key=lambda q: q.GetBoundingBox().GetWidth() * q.GetBoundingBox().GetHeight())
        bb = pd.GetBoundingBox()
        land = rect_set(mm(bb.GetLeft()), mm(bb.GetTop()), mm(bb.GetRight()), mm(bb.GetBottom()))
        land.BooleanIntersection(inner)
        if pd.GetDrillSizeX() > 0:
            r = mm(pd.GetDrillSizeX()) / 2 + P["rx_hole_clear"]
            x, y = mm(pd.GetPosition().x), mm(pd.GetPosition().y)
            land.BooleanSubtract(rect_set(x - r, y - r, x + r, y + r))
        if land.OutlineCount() == 0:
            sys.exit("%s: no copper inside the outline to land a pin on" % ref)
        lb = land.BBox()
        side = "both" if pd.IsOnLayer(pcbnew.F_Cu) and pd.IsOnLayer(pcbnew.B_Cu) else ("F" if pd.IsOnLayer(pcbnew.F_Cu) else "B")
        out.append({"ref": ref, "net": pd.GetNetname(), "side": side, "x": mm(lb.GetCenter().x), "y": mm(lb.GetCenter().y),
                    "w": mm(lb.GetWidth()), "h": mm(lb.GetHeight()), "pads": list(fp.Pads())})
    return sorted(out, key=lambda t: int(t["ref"][2:]))


def spread(targets):
    """Two receptacles closer than hole + min_web: move both apart inside their
    landing boxes, keeping `tip_r` of pad around the tip. A castellation pin
    moves only along the edge."""
    need = P["rx_pin_hole"] + P["min_web"] + 0.05
    for t in targets:
        t["at"] = (t["x"], t["y"])
    for _ in range(50):
        moved = False
        for i, a in enumerate(targets):
            for b in targets[i + 1:]:
                dx, dy = b["x"] - a["x"], b["y"] - a["y"]
                d = math.hypot(dx, dy)
                if d >= need - 1e-6 or d == 0:
                    continue
                k = (need - d) / 2 / d
                for t, sgn in ((a, -1), (b, 1)):
                    mx = max(t["w"] / 2 - P["tip_r"], 0)
                    my = 0 if t["side"] == "both" else max(t["h"] / 2 - P["tip_r"], 0)
                    nx = min(max(t["x"] + sgn * dx * k, t["at"][0] - mx), t["at"][0] + mx)
                    ny = min(max(t["y"] + sgn * dy * k, t["at"][1] - my), t["at"][1] + my)
                    if abs(nx - t["x"]) > 1e-6 or abs(ny - t["y"]) > 1e-6:
                        t["x"], t["y"], moved = nx, ny, True
        if not moved:
            break
    return targets


def rx_net(net):
    for k, v in (("U0RXD", "RX"), ("U0TXD", "TX"), ("+5V", "+5V"), ("GND", "GND"), ("BOOT", "BOOT")):
        if k in net:
            return v
    sys.exit("receiver test pad on an unexpected net: %s" % net)


def build_rx(station, cfg, rev, board, src):
    """One receiver, antenna connector and LED up and to the front, the
    castellated edge to the back. TP1 to TP4 are castellations, reachable from
    both sides; the BOOT pad TP5 is on one side and decides where the pins are:
    in the press plate when it faces up, in the pin plate when it faces down.
    From below the pins lift the board, so a blade presses the castellated edge
    onto the support plate."""
    cx, cy, bw, bh = board_box(board)
    bt = board_t(board)
    plug, led = by_ref(board, "J1"), by_ref(board, "D1")
    if plug.GetLayer() != led.GetLayer():
        sys.exit("%s: antenna connector and LED are on different sides" % station)
    face_up = plug.GetLayer()
    up, down = (pcbnew.F_Cu, pcbnew.B_Cu) if face_up == pcbnew.F_Cu else (pcbnew.B_Cu, pcbnew.F_Cu)
    targets = spread(rx_targets(board))
    boot = next(t for t in targets if t["side"] != "both")
    above = boot["side"] == ("F" if up == pcbnew.F_Cu else "B")
    edge = next(t for t in targets if t["side"] == "both")
    f = Frame(cx, cy, up == pcbnew.B_Cu, rot=180 if cy - edge["y"] < 0 else 0)
    pr = Press(P["rx_support_t"], bt)
    rows, bad = [], []

    pin = pr.fixed("pin-plate", 8, -8, RIGID, "Pin plate: carries the support" if above else "Pin plate: spring pins up into the receiver")
    press = pr.press(RIGID, "Press plate: on bushings; spring pins down onto the receiver" if above else "Press plate: on bushings; blade onto the castellated edge")
    layer = up if above else down
    parts_near = part_boxes(board, layer)
    passes = []
    for t in targets:
        px, py = f(t["x"], t["y"])
        target = press if above else pin
        target.hole(px, py, P["rx_pin_hole"], "PL75 %s" % rx_net(t["net"]), drill=True)
        passes.append((t["x"], t["y"], P["rx_pass_d"], t["side"]))
        rows.append(pin_row(target.name, px, py, "contact", t["ref"], rx_net(t["net"]), "PL75", P["swd_set"] if above else 0.0,
                            inside(copper(board, t["pads"], layer), t["x"], t["y"]), reach(parts_near, t["x"], t["y"]) - tip_radius("PL75")))

    support = pr.fixed("support", P["rx_support_t"], 0, RIGID,
                       "Support: solid under the castellated edge, window under the parts on the lower side")
    window = cut_thin(part_boxes(board, down, P["rx_part_clear"]))
    for x, y, d, side in [] if above else passes:
        if side != "both" and reach(window, x, y) < d / 2 + P["min_wall"] / 2:   # the BOOT pin stands in the window
            window = cut_thin(union(window, rect_set(x - d / 2, y - d / 2, x + d / 2, y + d / 2)))
        else:
            support.hole(*f(x, y), d, "spring pin, free", drill=True)
    support.cut(f.chains(window))
    held = outline_set(board)
    held.BooleanSubtract(window)
    for t in targets:
        if t["side"] == "both" and inside(held, t["x"], t["y"]) < 0.5:
            bad.append("%s: the support does not carry the board under this contact" % t["ref"])

    nest = pr.fixed("nest", P["rx_nest_t"] if above else P["nest_t"], P["rx_support_t"], ACRYLIC, "Nest: board pocket, slot for the antenna cable to the front")
    pocket = inflate(outline_set(board), P["rx_pocket_clearance"] - P["kerf"] / 2)
    ways = wrong_ways(board, pocket)
    jb = part_box(plug)
    (ax, ay), (bx, by) = f(jb[0], jb[1]), f(jb[2], jb[3])
    jx, jy = (ax + bx) / 2, (ay + by) / 2
    chains = f.chains(pocket) + [rect(jx - P["rx_cable_w"] / 2, -pr.w / 2 - 1, jx + P["rx_cable_w"] / 2, jy),
                                 rect(-bw / 2 - P["rx_finger_out"], -P["rx_finger_w"] / 2, bw / 2 + P["rx_finger_out"], P["rx_finger_w"] / 2)]
    nest.cut(chains)
    nest.text.append((-30, bh / 2 + 4, 3.0, "ANTENNA PLUG UP, TO THE FRONT"))

    lb = part_box(led)
    (ax, ay), (bx, by) = f(lb[0], lb[1]), f(lb[2], lb[3])
    lx, ly = (ax + bx) / 2, (ay + by) / 2
    # window in the press plate over LED and antenna connector, in front of the pins or the blade
    asm = []
    if above:
        back = min(r["y"] for r in rows) - P["rx_pin_hole"] / 2 - 1.5
    else:
        y1 = bh / 2 - 0.2
        nose = (-(bw / 2 - P["rx_blade_side"]), y1 - P["rx_blade_t"], bw / 2 - P["rx_blade_side"], y1)
        flange = (-13.0, nose[1], 13.0, nose[1] + 11.0)
        fz = P["rx_flange_t"]
        for x in (-9.5, 9.5):
            press.hole(x, nose[1] + 7.0, 3.2, "M3 blade")
        asm.append(solid("Blade", "pom", block(*flange, pr.press_z - fz, pr.press_z), block(*nose, pr.top, pr.press_z - fz + 0.01),
                         cut=[("cyl", x, nose[1] + 7.0, 3.2, pr.press_z - fz - 1, pr.press_z + 1) for x in (-9.5, 9.5)]))
        for x in (-9.5, 9.5):
            asm.append(hexagon("Nut M3", x, nose[1] + 7.0, 5.5, pr.press_z + 8, pr.press_z + 10.4, "screw"))
        back = nose[1] - 1.5
        lay = part_boxes(board, up)
        bl = chains_to_set([[f.inv(p) for p in rect(*nose)]])
        gap = min(reach(lay, x, y) for ch in poly_points(bl) for x, y in ch)
        if overlap(bl, lay) > 1e-3 or gap < P["part_clear"]:
            bad.append("blade: %.2f mm to the nearest part" % gap)
        rows.append({"plate": "press", "group": "blade", "ref": "castellated edge", "net": "", "pin": "POM, nose %.1f x %.1f x %g" % (bw - 2 * P["rx_blade_side"], P["rx_blade_t"], pr.press_z - fz - pr.top),
                     "x": 0.0, "y": (nose[1] + nose[3]) / 2, "hole": 3.2, "clear": gap})
        if pr.press_z - fz < nest.z + nest.t + 0.5:
            bad.append("blade flange touches the nest")
    win = (-P["rx_window_w"] / 2, -bh / 2 - 10, P["rx_window_w"] / 2, back)
    press.cut([rect(*win)])
    if not (win[0] < lx < win[2] and win[1] < ly - 1 and ly + 0.5 < win[3]):
        bad.append("LED at %.2f, %.2f is not under the window of the press plate" % (lx, ly))
    rows.append({"plate": "nest", "group": "opening", "ref": "J1", "net": "antenna cable", "pin": "slot %g mm to the front" % P["rx_cable_w"], "x": jx, "y": jy, "hole": P["rx_cable_w"]})
    rows.append({"plate": "press", "group": "opening", "ref": "D1", "net": "LED", "pin": "window %g x %.1f mm" % (win[2] - win[0], win[3] - win[1]), "x": lx, "y": ly, "hole": win[2] - win[0]})
    base, clamp, bridge = pr.rest()
    plates = [base, pin, support, nest, press, clamp, bridge]
    bad += pin_checks(rows)
    parts = pin_parts(rows, pr)
    if not above:
        parts.append({"item": "Blade", "qty": 1, "spec": "POM, milled, see the drawing", "sets": "%g mm below the press plate" % P["press_gap"]})
        parts.append({"item": "Screw with nut, countersunk", "qty": 2, "spec": "M3 x 16", "sets": "blade, head flush in the blade, nut on the press plate"})
    parts += pr.frame_parts()
    webs = {("press" if above else "pin-plate"): min_web([h for h in (press if above else pin).holes if h[4]])}
    boards = [{"sku": cfg["sku"], "rev": rev, "x": 0, "y": 0, "z": pr.stop, "t": bt, "rot": 180 if f.c < 0 else 0, "flip": f.m, "outline": f.chains(outline_set(board))}]
    return {"plates": plates, "rows": rows, "parts": parts, "asm": press_solids(pr) + pin_solids(rows, pr) + asm, "boards": boards, "webs": webs,
            "bad": bad, "press": pr, "ways": ways, "size": (bw, bh), "t": bt}


# ------------------------------------------------------------------ writers
def fmt(v):
    return ("%.3f" % v).rstrip("0").rstrip(".") if isinstance(v, (int, float)) else str(v)


def write_svg(path, plate):
    pad = 2
    W, H = plate.w + 2 * pad, plate.h + 2 * pad

    def t(x, y):
        return fmt(x + W / 2), fmt(H / 2 - y)

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm" viewBox="0 0 %s %s">' % (fmt(W), fmt(H), fmt(W), fmt(H)),
           '<!-- %s. Red: cut. Green: drill. Blue: engrave. Units mm. -->' % plate.note.replace("--", "-"),
           '<g fill="none" stroke="#ff0000" stroke-width="0.1">']
    for ch in plate.contours():
        out.append('<polygon points="%s"/>' % " ".join(",".join(t(x, y)) for x, y in ch))
    for drill, colour in ((False, None), (True, "#008000")):
        if colour:
            out.append('</g><g fill="none" stroke="%s" stroke-width="0.1">' % colour)
        for x, y, d, _, dr in plate.holes:
            if dr == drill:
                out.append('<circle cx="%s" cy="%s" r="%s"/>' % (*t(x, y), fmt(d / 2)))
    out.append('</g><g fill="#0000ff" font-family="sans-serif">')
    for x, y, s, txt in plate.text:
        out.append('<text x="%s" y="%s" font-size="%s">%s</text>' % (*t(x, y), fmt(s), txt.replace("&", "&amp;").replace("<", "&lt;")))
    out.append('</g></svg>')
    open(path, "w").write("\n".join(out) + "\n")


def write_dxf(path, plate):
    """DXF R12, layers CUT and DRILL (closed lines, circles) and ENGRAVE (text)."""
    e = []
    for ch in plate.contours():
        for (x0, y0), (x1, y1) in zip(ch, ch[1:] + ch[:1]):
            e += ["0", "LINE", "8", "CUT", "10", fmt(x0), "20", fmt(y0), "11", fmt(x1), "21", fmt(y1)]
    for x, y, d, _, drill in plate.holes:
        e += ["0", "CIRCLE", "8", "DRILL" if drill else "CUT", "10", fmt(x), "20", fmt(y), "40", fmt(d / 2)]
    for x, y, s, txt in plate.text:
        e += ["0", "TEXT", "8", "ENGRAVE", "10", fmt(x), "20", fmt(y), "40", fmt(s), "1", txt]
    head = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]
    open(path, "w").write("\n".join(head + e + ["0", "ENDSEC", "0", "EOF"]) + "\n")


def number(rows):
    """Contact numbers: 1, 2, ... for spring pins, a letter for the rest."""
    count = {}
    for r in rows:
        key = "" if r.get("pin") in ("P100", "PL75") and r["group"] != "programming" else \
            {"programming": "S", "locating pin": "L", "pusher": "D", "blade": "B", "opening": "W", "pocket": "N"}[r["group"]]
        count[key] = count.get(key, 0) + 1
        r["id"] = "%s%d" % (key, count[key])


def write_station(station, cfg, rev, src, st):
    d = os.path.join(HERE, station)
    os.makedirs(d, exist_ok=True)
    for old in os.listdir(d):
        if old.endswith((".svg", ".dxf")):
            os.unlink(os.path.join(d, old))
    for pl in st["plates"]:
        stem = os.path.join(d, "%s_%s" % (station, pl.name))
        write_svg(stem + ".svg", pl)
        write_dxf(stem + ".dxf", pl)
    with open(os.path.join(d, "%s_contacts.csv" % station), "w", newline="") as fh:
        wr = csv.writer(fh, lineterminator="\n")
        wr.writerow(["id", "plate", "group", "ref", "net", "pin", "receptacle", "receptacle_proud_mm", "hole_mm", "x_mm", "y_mm", "copper_mm", "part_clearance_mm"])
        for r in st["rows"]:
            two = lambda k: "" if r.get(k) is None or r.get(k) > 1e6 else "%.2f" % r[k]
            wr.writerow([r["id"], r["plate"], r["group"], r["ref"], r["net"], r["pin"], r.get("receptacle", ""), fmt(r["set_mm"]) if "set_mm" in r else "",
                         fmt(r["hole"]), fmt(r["x"]), fmt(r["y"]), two("copper"), two("clear")])
    manifest = {
        "generated_by": "Station-Plates/generate.py",
        "station": station, "sku": cfg["sku"], "revision": rev,
        "source": src, **({"helper": st["helper"]} if "helper" in st else {}),
        "board_mm": [round(st["size"][0], 3), round(st["size"][1], 3), st["t"]],
        "plates": [{"name": pl.name, "thickness_mm": pl.t, "size_mm": [round(pl.w, 2), round(pl.h, 2)], "z_mm": round(pl.z, 2), "material": pl.material, "note": pl.note} for pl in st["plates"]],
        "parts": st["parts"],
        "min_web_mm": {k: (None if v is None else {"web": round(v[0], 3), "between": [v[1], v[2]]}) for k, v in st["webs"].items()},
        "fits_the_wrong_way": st["ways"],
        "params": P,
    }
    json.dump(manifest, open(os.path.join(d, "manifest.json"), "w"), indent=1, sort_keys=True)
    open(os.path.join(d, "manifest.json"), "a").write("\n")
    return manifest


def moves(item, pr):
    """Does this body travel with the press plate?"""
    z = [v for p in item["prims"] for v in p[-2:]] if item["prims"] and item["prims"][0][0] != "ycyl" else []
    lift = item["name"] in ("Bolt M8", "Nut M8", "Clamp plunger", "Linear bushing", "Screw M3", "Nut M3", "Pusher", "Blade")
    return pr is not None and (lift or bool(z) and min(z) >= pr.top - 0.01 and max(z) <= pr.press_z + 8 + P["yoke_gap"] + 12.01 and item["name"] not in ("Guide rod", "Stack screw M4"))


def write_model(path, station, cfg, rev, src, st):
    """Everything `package.py` needs, with the plates as outlines and holes."""
    pr = st["press"]
    heights = {} if pr is None else {"base": pr.base_z, "pin_plate": -8.0, "stop": pr.stop, "board_top": pr.top, "press": pr.press_z, "clamp": pr.press_z + 8 + P["yoke_gap"],
                                     "bridge": pr.base_z + 8 + P["rod_len"]}
    json.dump({"station": station, "sku": cfg["sku"], "helper": cfg.get("helper"), "revision": rev, "source": src, "board": [*st["size"], st["t"]], "heights": heights,
               "plates": [{"name": p.name, "t": p.t, "w": p.w, "h": p.h, "z": p.z, "beside": p.beside, "material": p.material, "note": p.note, "contours": p.contours(),
                           "holes": p.holes, "text": p.text} for p in st["plates"]],
               "rows": st["rows"], "parts": st["parts"], "asm": [{**i, "moves": moves(i, pr)} for i in st["asm"]], "stroke": PARTS["clamp"]["stroke"], "boards": st["boards"], "ways": st["ways"], "params": P}, open(path, "w"))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("stations", nargs="*", default=list(STATIONS))
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override a parameter")
    ap.add_argument("--workspace", help="workspace root holding OpenDrone/hardware/<board> and production/")
    ap.add_argument("--model", metavar="DIR", help="also write <DIR>/<STATION>.json for package.py")
    a = ap.parse_args()
    if a.workspace:
        set_workspace(os.path.abspath(a.workspace))
    for kv in a.set:
        k, v = kv.split("=", 1)
        if k not in P:
            sys.exit("unknown parameter %s" % k)
        P[k] = float(v)
    failed = 0
    for name in a.stations:
        cfg = STATIONS[name]
        rev, src = load_pack(cfg["sku"])
        board = load_board(src)
        st = {"esc": build_esc, "fc": build_fc, "rx": build_rx}[cfg["kind"]](name, cfg, rev, board, src)
        number(st["rows"])
        st["bad"] += ["%s: no room for the engraving" % pl.name for pl in st["plates"] if not label(pl, name, rev, src)]
        st["bad"] += ["%s: only %.2f mm between two holes" % (k, v[0]) for k, v in st["webs"].items() if v and v[0] < P["min_web"] - 1e-3]
        pins = [r for r in st["rows"] if r.get("copper") is not None]
        print("%-11s %s %s  %.2f x %.2f x %.1f mm  %d plates" % (name, cfg["sku"], rev, *st["size"], st["t"], len(st["plates"])))
        if pins:
            print("  %d pins: copper round the tip at least %.2f mm, nearest part %.2f mm" % (len(pins), min(r["copper"] for r in pins), min(r["clear"] for r in pins)))
        for k, v in st["webs"].items():
            if v:
                print("  %s: %.2f mm between the holes of %s and %s" % (k, *v))
        if "rests" in st:
            print("  ledges: %s mm2 under the board; room for a pusher: %s mm" % (", ".join("%.0f" % a for _, a in st["rests"]), ", ".join("%.2f" % r for r, _ in st["rests"])))
        if "rest" in st:
            print("  %.0f mm2 of each board rests on the support" % st["rest"])
        if st["ways"]:
            print("  the pocket also takes the board %s: the operator checks the side" % ", ".join(st["ways"]))
        for b in st["bad"]:
            print("  FAIL " + b)
        if st["bad"]:
            print("  nothing written")
            failed = 1
            continue
        write_station(name, cfg, rev, src, st)
        if a.model:
            write_model(os.path.join(a.model, name + ".json"), name, cfg, rev, src, st)
    sys.exit(failed)


if __name__ == "__main__":
    main()
