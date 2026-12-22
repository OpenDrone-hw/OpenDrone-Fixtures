#!/usr/bin/env python3
"""Factory test-station plates: laser-cut acrylic generator (KiCad's Python).

Reads the released board of each station's DUT and writes laser-cut SVG and DXF
plates plus a contacts table. Nothing about the board is typed here:

- the revision is the newest release folder in `production/boards/<SKU>/`, and
  its `SOURCE.json` names the commit; the run stops when the board repository
  has no release tag of that revision on that commit;
- the outline, mount holes, contact pads, test pads (TP*) and bottom-side parts
  come from the pcbnew API on the board at that commit (read with `git show`
  into a temporary file; the KiCad file in the board repository is never
  written).

Every pin lands on exposed copper: pad copper inside the board outline, minus
its holes. The run fails when a pin has less than `tip_r` of copper around it.

Run with KiCad's bundled Python (KPY in the repository AGENTS.md):

    $KPY Station-Plates/generate.py                 # all stations
    $KPY Station-Plates/generate.py ESC-20          # one station
    $KPY Station-Plates/generate.py --set swd_hole=1.45 --set kerf=0.08

Frame: every plate is drawn as seen from ABOVE the assembled station, origin
at the board centre, Y up. An ESC lies face down (its contact face, KiCad
F.Cu, on the bottom pogo plate; its MCU face with the SWD pads, KiCad B.Cu,
up under the press plate), so ESC geometry is mirrored left-right. An FC
lies face up.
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


def set_workspace(root):
    global HW, PRODUCTION
    HW = os.path.join(root, "OpenDrone", "hardware")
    PRODUCTION = os.path.join(root, "production")

# ---------------------------------------------------------------- parameters
# All lengths in mm. Hole sizes are nominal; set `kerf` to the laser's kerf so
# a hole cut at d - kerf comes out at d. Pogo receptacle press-fit holes MUST be
# checked against the datasheet of the pin actually bought. P75 class (75 mil)
# receptacles want 1.35 to 1.45 mm (QA Technology 075-25: 1.4 drill, Smiths
# R-075: 1.45); P100 class (100 mil) ones 1.7 to 2.05 mm by vendor.
P = {
    "kerf": 0.0,                 # subtracted from every hole diameter, added to every pocket
    "pocket_clearance": 0.15,    # board outline to nest pocket wall
    "margin": 30.0,              # board bbox to plate edge
    "plate_min": 110.0,          # smallest plate side, room for the rods and the clamp
    "rod_d": 8.0,                # guide rod; base and fixed plates hold it
    "rod_inset": 10.0,           # rod centre from plate edge
    "bushing_d": 15.0,           # linear bushing OD (LM8UU) in the press plate
    "stack_screw_d": 4.3,        # M4 clearance, bolts base + fixed plates together
    "stack_screw_inset": 10.0,   # from plate edge, on the edge midpoints
    # ESC bottom pogo plate (replaces PCB-to-PCB contact, founder 12 Nov)
    "power_pins_per_pad": 2,     # BATT+ and GND solder pads: pins per pad
    "power_hole": 2.0,           # P100-class receptacle hole (verify)
    "phase_hole": 2.0,           # P100-class receptacle hole (verify)
    "signal_hole": 1.4,          # P75-class receptacle hole (verify), signal row
    "swd_hole": 1.4,             # P75-class receptacle hole (verify), press plate
    "min_web": 0.4,              # acrylic left between two pogo holes
    "min_wall": 0.5,             # thinner acrylic between or inside cut-outs is cut away
    "tip_r": 0.35,               # copper kept around a pin's landing point
    "dowel_under": 0.2,          # locating dowel = mount drill - this
    "dowel_clear": 1.0,          # press-plate hole over a dowel tip = dowel + this
    "wire_window": 6.0,          # base-plate window around the board bbox, for pogo tails
    # FC nest
    "fc_slots": 2,
    "fc_slot_gap": 20.0,         # between the two board pockets
    "fc_ledge": 1.0,             # support-plate ledge under the board edge
    "fc_part_clear": 0.5,        # around bottom-side parts in the support window
    "fc_usb_notch_w": 13.0,      # USB-C plug overmould width
    # RX jig (one receiver, face down; founder 12 Nov: simple jig per design)
    "rx_pin_hole": 1.4,          # P75-class receptacle hole (verify)
    "rx_edge_inset": 0.25,       # pin landing kept this far inside the board edge
    "rx_hole_clear": 0.1,        # landing kept this far off a castellation's half hole
    "rx_part_clear": 0.3,        # around parts in the support and press windows
    "rx_support_t": 3.0,         # support plate: at least the tallest down-facing part (U.FL on Lite-UFL)
    "rx_pocket_clearance": 0.1,  # the pocket wall locates the castellated edge over the pin row
}

STATIONS = {
    "ESC-20": {"kind": "esc", "sku": "OpenESC-20x20", "contact_fp": "4in1ESC"},
    "ESC-30": {"kind": "esc", "sku": "OpenESC-30x30", "contact_fp": "4in1ESC30x30"},
    "FC-20": {"kind": "fc", "sku": "OpenFC-Lite-Mini"},
    "FC-30": {"kind": "fc", "sku": "OpenFC-Lite"},
    "RX-LITE-UFL": {"kind": "rx", "sku": "OpenRX-Lite-UFL"},
    "RX-MONO": {"kind": "rx", "sku": "OpenRX-Mono"},
}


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


def read_tps(board):
    """Test pads TP*: {ref: (x, y, layer, pads)} in KiCad mm."""
    return {fp.GetReference(): (mm(fp.GetPosition().x), mm(fp.GetPosition().y),
                                "bottom" if fp.GetLayer() == pcbnew.B_Cu else "top", list(fp.Pads()))
            for fp in board.GetFootprints() if fp.GetReference().startswith("TP")}


def outline_set(board):
    ps = pcbnew.SHAPE_POLY_SET()
    if not board.GetBoardPolygonOutlines(ps, True) or ps.OutlineCount() != 1:
        sys.exit("board outline is not one closed contour")
    return ps


def board_box(board):
    """Centre and size of the board: the outline itself, not its drawn line."""
    bb = outline_set(board).BBox()
    return mm(bb.GetCenter().x), mm(bb.GetCenter().y), mm(bb.GetWidth()), mm(bb.GetHeight())


def poly_points(ps):
    """Every outline and hole of a SHAPE_POLY_SET as point lists (KiCad mm), points
    closer than 0.01 mm to the one before left out."""
    out = []
    for i in range(ps.OutlineCount()):
        chains = [ps.Outline(i)] + [ps.Hole(i, j) for j in range(ps.HoleCount(i))]
        for ch in chains:
            pts = []
            for k in range(ch.PointCount()):
                pt = (mm(ch.CPoint(k).x), mm(ch.CPoint(k).y))
                if not pts or math.dist(pt, pts[-1]) >= 0.01:
                    pts.append(pt)
            out.append(pts)
    return out


def inflate(ps, d):
    q = pcbnew.SHAPE_POLY_SET(ps)
    q.Inflate(pcbnew.FromMM(d), pcbnew.CORNER_STRATEGY_ROUND_ALL_CORNERS, pcbnew.FromMM(0.005))
    return q


def cut_thin(ps):
    """Cut-outs without the slivers of acrylic a laser cannot leave standing and
    without loose pieces inside a cut-out. Only ever makes a cut-out larger, so
    every clearance stays."""
    q = inflate(inflate(ps, P["min_wall"] / 2), -P["min_wall"] / 2)
    q.Simplify()
    out = pcbnew.SHAPE_POLY_SET()
    for i in range(q.OutlineCount()):
        out.AddOutline(q.Outline(i))
    out.Simplify()
    return out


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


def pad_margin(ps, x, y):
    """Copper around a point, in mm: distance to the nearest copper edge,
    negative off the copper."""
    best = 1e9
    for ch in poly_points(ps):
        for (ax, ay), (bx, by) in zip(ch, ch[1:] + ch[:1]):
            dx, dy = bx - ax, by - ay
            l2 = dx * dx + dy * dy
            t = min(max(((x - ax) * dx + (y - ay) * dy) / l2, 0), 1) if l2 else 0
            best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
    return best if ps.Contains(pcbnew.VECTOR2I(pcbnew.FromMM(x), pcbnew.FromMM(y))) else -best


def landing(ps, x0, y0, x1, y1, r):
    """Point nearest the middle of the box with `r` of copper around it, or the
    point with the most copper when the pad is too small for that."""
    cx, cy, step = (x0 + x1) / 2, (y0 + y1) / 2, 0.1
    nx, ny = int((x1 - x0) / 2 / step), int((y1 - y0) / 2 / step)
    pts = [(cx + i * step, cy + j * step) for i in range(-nx, nx + 1) for j in range(-ny, ny + 1)]
    return min(pts, key=lambda p: (-round(min(pad_margin(ps, *p), r), 2), math.hypot(p[0] - cx, p[1] - cy)))


def rect_set(x0, y0, x1, y1):
    ps = pcbnew.SHAPE_POLY_SET()
    ps.NewOutline()
    for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        ps.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    return ps


# ------------------------------------------------------------------ geometry
class Plate:
    def __init__(self, name, thickness, w, h, note):
        self.name, self.t, self.w, self.h, self.note = name, thickness, w, h, note
        self.polys = []    # cut contours (closed point lists, plate mm, Y up)
        self.holes = []    # (x, y, d, label)
        self.text = []     # (x, y, size, string) engraved
        self.marks = []    # (x, y, half length) engraved cross
        self.custom_outer = False  # True: polys already hold the outer contour

    def hole(self, x, y, d, label):
        self.holes.append((x, y, max(d - P["kerf"], 0.1), label))

    def outer(self):
        w, h = self.w / 2, self.h / 2
        return [(-w, -h), (w, -h), (w, h), (-w, h)]

    def contours(self):
        return self.polys if self.custom_outer else [self.outer()] + self.polys


class Frame:
    """KiCad mm -> plate frame (centre at board centre, Y up, ESC mirrored)."""

    def __init__(self, cx, cy, mirror):
        self.cx, self.cy, self.m = cx, cy, mirror

    def __call__(self, x, y):
        dx = x - self.cx
        return (-dx if self.m else dx, -(y - self.cy))

    def pts(self, chain):
        return [self(x, y) for x, y in chain]


def plate_size(bw, bh):
    s = max(max(bw, bh) + 2 * P["margin"], P["plate_min"])
    return s, s


def rods(plate, d, label):
    r = P["rod_inset"]
    for sx in (-1, 1):
        for sy in (-1, 1):
            plate.hole(sx * (plate.w / 2 - r), sy * (plate.h / 2 - r), d, label)


def stack_screws(plate):
    r = P["stack_screw_inset"]
    for x, y in ((0, plate.h / 2 - r), (0, -plate.h / 2 + r), (plate.w / 2 - r, 0), (-plate.w / 2 + r, 0)):
        plate.hole(x, y, P["stack_screw_d"], "M4 stack screw")


def label(plate, station, rev, src):
    plate.text.append((-plate.w / 2 + 26, plate.h / 2 - 8, 3.0, "%s %s" % (station, plate.name)))
    plate.text.append((-plate.w / 2 + 26, -plate.h / 2 + 4, 2.2,
                       "%s %s src %s t=%g mm, view from above" % (STATIONS[station]["sku"], rev, src["commit"][:8], plate.t)))


# ------------------------------------------------------------------ ESC
def esc_contacts(board, contact_fp):
    """Pogo targets on the contact face (KiCad F.Cu) from the contact footprint:
    (pad number, net, kind, x, y, hole, copper margin)."""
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
            kind, hole, boxes = "phase", P["phase_hole"], [(x0, y0, x1, y1)]
        elif cu.Area() >= 1e13:   # 10 mm2: BATT+ / GND solder pads, several pins side by side
            n = int(P["power_pins_per_pad"])
            w = (x1 - x0) / n
            kind, hole, boxes = "power", P["power_hole"], [(x0 + i * w, y0, x0 + (i + 1) * w, y1) for i in range(n)]
        else:
            row.append((num, net, cu, (x0 + x1) / 2, y0, y1))
            continue
        for box in boxes:
            x, y = landing(cu, *box, hole / 2)
            pins.append((num, net, kind, x, y, hole, pad_margin(cu, x, y)))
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
    worst = lambda y: min(pad_margin(r[2], r[3], at(k, y)) for k, r in enumerate(row))
    y = max((y0 + i * 0.01 for i in range(int((y1 - y0) / 0.01) + 1)), key=lambda v: round(worst(v), 3))
    return [(r[0], r[1], "signal", r[3], at(k, y), d, pad_margin(r[2], r[3], at(k, y))) for k, r in enumerate(row)]


def min_web(holes):
    worst = None
    for i in range(len(holes)):
        for j in range(i + 1, len(holes)):
            a, b = holes[i], holes[j]
            web = math.hypot(a[0] - b[0], a[1] - b[1]) - (a[2] + b[2]) / 2
            if worst is None or web < worst[0]:
                worst = (web, a[3], b[3])
    return worst


def build_esc(station, cfg, rev, board, tps, src):
    cx, cy, bw, bh = board_box(board)
    f = Frame(cx, cy, True)
    w, h = plate_size(bw, bh)
    pins, mounts = esc_contacts(board, cfg["contact_fp"])
    rows = []

    base = Plate("base", 8, w, h, "Base: holds the guide rods (press fit), window for the pogo wire tails")
    rods(base, P["rod_d"], "guide rod, press fit")
    stack_screws(base)
    ww = bw / 2 + P["wire_window"]
    wh = bh / 2 + P["wire_window"]
    base.polys.append([(-ww, -wh), (ww, -wh), (ww, wh), (-ww, wh)])

    pogo = Plate("pogo", 8, w, h, "Bottom pogo plate: spring pins up into the ESC's contact face; dowels locate the board")
    rods(pogo, P["rod_d"] + 0.1, "guide rod, slide fit")
    stack_screws(pogo)
    for num, net, kind, x, y, d, margin in pins:
        px, py = f(x, y)
        variant = "long (GND first)" if net == "GND" and kind in ("power", "signal") else "standard"
        pogo.hole(px, py, d, "%s %s" % (kind, net))
        rows.append(("pogo", kind, "U pad %s" % num, net, variant, px, py, d, margin))
    dowel = None
    for x, y, drill in mounts:
        dowel = drill - P["dowel_under"]
        px, py = f(x, y)
        pogo.hole(px, py, dowel, "locating dowel")
        rows.append(("pogo", "dowel", "mount hole", "GND", "dowel %.1f + stop spacer" % dowel, px, py, dowel, None))

    nest = Plate("nest", 3, w, h, "Nest: board pocket, loading guide; thickness = stop spacer + 1 mm (see README)")
    rods(nest, P["rod_d"] + 0.1, "guide rod, slide fit")
    stack_screws(nest)
    pocket = cut_thin(inflate(outline_set(board), P["pocket_clearance"] + P["kerf"] / 2))
    for ch in poly_points(pocket):
        nest.polys.append(f.pts(ch))

    press = Plate("press", 8, w, h, "Press plate: rides on bushings, carries the SWD pogo pins onto the MCU face")
    rods(press, P["bushing_d"], "linear bushing")
    for ref in sorted(tps, key=lambda r: int(r[2:])):
        x, y, layer, pads = tps[ref]
        if layer != "bottom":
            sys.exit("%s is on %s: an ESC TP is expected on the MCU face (bottom)" % (ref, layer))
        px, py = f(x, y)
        press.hole(px, py, P["swd_hole"], "SWD %s" % ref)
        rows.append(("press", "swd", ref, "SWD", "standard", px, py, P["swd_hole"],
                     pad_margin(copper(board, pads, pcbnew.B_Cu), x, y)))
    for x, y, drill in mounts:
        px, py = f(x, y)
        press.hole(px, py, dowel + P["dowel_clear"], "dowel tip clearance")
    press.marks.append((0, 0, 1.5))
    press.text.append((-3, min(y for _, y, _, _ in press.holes if abs(y) < bh / 2) - 6, 2.0, "clamp"))

    plates = [base, pogo, nest, press]
    for pl in plates:
        label(pl, station, rev, src)
    checks = {"pogo": min_web([h_ for h_ in pogo.holes if "stack" not in h_[3] and "rod" not in h_[3]]),
              "press": min_web([h_ for h_ in press.holes if "SWD" in h_[3]])}
    return plates, rows, checks, (bw, bh)


# ------------------------------------------------------------------ FC
def chains_to_set(chains):
    ps = pcbnew.SHAPE_POLY_SET()
    for ch in chains:
        ps.NewOutline()
        for x, y in ch:
            ps.Append(pcbnew.FromMM(x), pcbnew.FromMM(y))
    ps.Simplify()
    return ps


def cut_plate(plate, chains):
    """Subtract windows from the plate rectangle; a window that reaches the
    edge becomes an open notch in the outer contour."""
    w, h = plate.w / 2, plate.h / 2
    ps = rect_set(-w, -h, w, h)
    ps.BooleanSubtract(cut_thin(chains_to_set(chains)))
    plate.custom_outer = True
    plate.polys.extend(poly_points(ps))


def build_fc(station, cfg, rev, board, tps, src):
    cx, cy, bw, bh = board_box(board)
    outline = outline_set(board)

    # Bottom-side parts the support ledge must clear, and the USB plug notch.
    window = inflate(outline, -P["fc_ledge"])
    usb = None
    for fp in board.GetFootprints():
        if fp.GetLayer() != pcbnew.B_Cu:
            continue
        fb = fp.GetBoundingBox(False)
        c = P["fc_part_clear"]
        window.BooleanAdd(rect_set(mm(fb.GetLeft()) - c, mm(fb.GetTop()) - c, mm(fb.GetRight()) + c, mm(fb.GetBottom()) + c))
        if "USB" in fp.GetReference().upper() or "TYPE-C" in str(fp.GetFPID().GetLibItemName()).upper():
            usb = fp
    pocket = inflate(outline, P["pocket_clearance"] + P["kerf"] / 2)
    rows = []
    side = "left"
    notch = None
    if usb:
        p = usb.GetPosition()
        ux, uy = mm(p.x), mm(p.y)
        bx0, by0, bx1, by1 = cx - bw / 2, cy - bh / 2, cx + bw / 2, cy + bh / 2
        d = {"left": ux - bx0, "right": bx1 - ux, "top": uy - by0, "bottom": by1 - uy}
        side = min(d, key=d.get)
        nw = P["fc_usb_notch_w"] / 2
        far = 500.0
        notch = {"left": (bx0 - far, uy - nw, ux, uy + nw), "right": (ux, uy - nw, bx1 + far, uy + nw),
                 "top": (ux - nw, by0 - far, ux + nw, uy), "bottom": (ux - nw, uy, ux + nw, by1 + far)}[side]
        window.BooleanAdd(rect_set(*notch))
        pocket.BooleanAdd(rect_set(*notch))
        f0 = Frame(cx, cy, False)
        ux_, uy_ = f0(ux, uy)
        rows.append(("support+nest", "usb notch", usb.GetReference(), "", "opens %s" % side, ux_, uy_, P["fc_usb_notch_w"], None))

    # Slots side by side across the notch direction, so no notch crosses another slot.
    n = int(P["fc_slots"])
    across_x = side in ("top", "bottom")
    pitch = (bw if across_x else bh) + P["fc_slot_gap"]
    offs = [((i - (n - 1) / 2) * pitch, 0.0) if across_x else (0.0, -(i - (n - 1) / 2) * pitch) for i in range(n)]
    span = n * (bw if across_x else bh) + (n - 1) * P["fc_slot_gap"]
    w = max((span if across_x else bw) + 2 * P["margin"], P["plate_min"])
    h = max((bh if across_x else span) + 2 * P["margin"], P["plate_min"])

    base = Plate("base", 8, w, h, "Base: flat, rubber feet; support and nest plates screw on at the corners")
    support = Plate("support", 3, w, h, "Support: ledge under the board edge, window clears bottom-side parts and the USB plug")
    nest = Plate("nest", 3, w, h, "Nest: board pocket, keeps both boards still for the gyro checks")
    for pl in (base, support, nest):
        r = P["stack_screw_inset"]
        for sx in (-1, 1):
            for sy in (-1, 1):
                pl.hole(sx * (w / 2 - r), sy * (h / 2 - r), P["stack_screw_d"], "M4 stack screw")
    sup_chains, nest_chains = [], []
    for i, (ox, oy) in enumerate(offs):
        fr = Frame(cx, cy, False)
        shift = lambda ch: [(x + ox, y + oy) for x, y in fr.pts(ch)]
        sup_chains += [shift(ch) for ch in poly_points(window)]
        nest_chains += [shift(ch) for ch in poly_points(pocket)]
        tx = ox - 4 if across_x else ox + bw / 2 + 3
        ty = oy + bh / 2 + 4 if across_x else oy + bh / 2 - 3   # clear of the USB notch
        for pl in (support, nest):
            pl.text.append((tx, ty, 3.0, "SLOT %d" % (i + 1)))
        rows.append(("nest", "pocket", "slot %d" % (i + 1), "", "outline + %.2f" % P["pocket_clearance"], ox, oy, 0.0, None))
    cut_plate(support, sup_chains)
    cut_plate(nest, nest_chains)

    clampbar = Plate("cable-bar", 8, max(w, h), 16.0, "Cable clamp bar: screws over the USB and ESC cables")
    for x in (-clampbar.w / 2 + 8, clampbar.w / 2 - 8):
        clampbar.hole(x, 0, P["stack_screw_d"], "M4")
    plates = [base, support, nest, clampbar]
    for pl in plates:
        label(pl, station, rev, src)
    return plates, rows, {}, (bw, bh)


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
        pads = sorted(fp.Pads(), key=lambda pd: -pd.GetBoundingBox().GetWidth() * pd.GetBoundingBox().GetHeight())
        pd = pads[0]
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
        side = "both" if pd.IsOnLayer(pcbnew.F_Cu) and pd.IsOnLayer(pcbnew.B_Cu) else \
            ("top" if pd.IsOnLayer(pcbnew.F_Cu) else "bottom")
        out.append((ref, pd.GetNetname(), side, mm(lb.GetCenter().x), mm(lb.GetCenter().y), mm(lb.GetWidth()), mm(lb.GetHeight())))
    return sorted(out, key=lambda t: int(t[0][2:]))


def spread(targets):
    """Two receptacles closer than hole + min_web (TP4 and TP5 on Lite and Mono):
    move both apart inside their landing boxes, keeping `tip_r` of pad
    around the tip. A castellation pin moves only along the edge."""
    need = P["rx_pin_hole"] + P["min_web"] + 0.05
    t = [list(x) for x in targets]
    for _ in range(50):
        moved = False
        for i in range(len(t)):
            for j in range(i + 1, len(t)):
                a, b = t[i], t[j]
                dx, dy = b[3] - a[3], b[4] - a[4]
                d = math.hypot(dx, dy)
                if d >= need - 1e-6 or d == 0:
                    continue
                k = (need - d) / 2 / d
                for p_, sgn in ((a, -1), (b, 1)):
                    ox, oy = p_[7] if len(p_) > 7 else (p_[3], p_[4])
                    if len(p_) == 7:
                        p_.append((ox, oy))
                    mx = max(p_[5] / 2 - P["tip_r"], 0)
                    my = 0 if p_[2] == "both" else max(p_[6] / 2 - P["tip_r"], 0)
                    nx = min(max(p_[3] + sgn * dx * k, ox - mx), ox + mx)
                    ny = min(max(p_[4] + sgn * dy * k, oy - my), oy + my)
                    if abs(nx - p_[3]) > 1e-6 or abs(ny - p_[4]) > 1e-6:
                        p_[3], p_[4], moved = nx, ny, True
        if not moved:
            break
    return [tuple(x[:7]) for x in t]


def part_boxes(board, layer, grow):
    ps = pcbnew.SHAPE_POLY_SET()
    for fp in board.GetFootprints():
        if fp.GetLayer() != layer or fp.GetReference().startswith("TP"):
            continue
        fb = fp.GetBoundingBox(False)
        ps.BooleanAdd(rect_set(mm(fb.GetLeft()) - grow, mm(fb.GetTop()) - grow, mm(fb.GetRight()) + grow, mm(fb.GetBottom()) + grow))
    return ps


def build_rx(station, cfg, rev, board, tps, src):
    """One receiver, every test pad down on spring pins from below. TP1-TP4 are
    castellations (both sides); the single-side BOOT pad TP5 decides which side
    goes down: F (Lite, Lite-UFL, Gemini: face down, mirrored) or B (Mono, F up,
    not mirrored). Down-facing parts sit in relief windows of the support plate.
    Parts cover both sides up to the edges, so the press plate carries a foam pad
    that presses the up-facing parts instead of a rim."""
    cx, cy, bw, bh = board_box(board)
    targets = rx_targets(board)
    down_b = any(t[2] == "bottom" for t in targets)
    if down_b and any(t[2] == "top" for t in targets):
        sys.exit("%s: test pads on both single sides; one press-down jig cannot reach both" % station)
    down_layer, up_layer = (pcbnew.B_Cu, pcbnew.F_Cu) if down_b else (pcbnew.F_Cu, pcbnew.B_Cu)
    f = Frame(cx, cy, not down_b)
    w, h = plate_size(bw, bh)
    rows = []
    roles = {"U0RXD": "RX", "U0TXD": "TX", "+5V": "5V", "GND": "GND", "BOOT": "BOOT"}

    def role(net):
        for k, v in roles.items():
            if k in net.upper() or k in net:
                return v
        return net or "?"

    base = Plate("base", 8, w, h, "Base: holds the guide rods (press fit), window for the pogo wire tails")
    rods(base, P["rod_d"], "guide rod, press fit")
    stack_screws(base)
    ww, wh = bw / 2 + P["wire_window"], bh / 2 + P["wire_window"]
    base.polys.append([(-ww, -wh), (ww, -wh), (ww, wh), (-ww, wh)])

    pogo = Plate("pogo", 8, w, h, "Bottom pogo plate: spring pins up into the receiver's top side (face down)")
    rods(pogo, P["rod_d"] + 0.1, "guide rod, slide fit")
    stack_screws(pogo)
    support = Plate("support", P["rx_support_t"], w, h,
                    "Support: the board rests on it; windows clear the down-facing parts, holes pass the pins")
    rods(support, P["rod_d"] + 0.1, "guide rod, slide fit")
    stack_screws(support)
    nest = Plate("nest", 3, w, h, "Nest: board pocket = outline + clearance")
    rods(nest, P["rod_d"] + 0.1, "guide rod, slide fit")
    stack_screws(nest)
    press = Plate("press", 8, w, h, "Press plate: on bushings; a 3 mm foam pad (outline + 2 mm) under it presses the up-facing parts")
    rods(press, P["bushing_d"], "linear bushing")

    targets = spread(targets)
    sup_win = [f.pts(ch) for ch in poly_points(part_boxes(board, down_layer, P["rx_part_clear"]))]
    for ref, net, side, x, y, lw, lh in targets:
        px, py = f(x, y)
        r = role(net)
        pogo.hole(px, py, P["rx_pin_hole"], "%s %s" % (ref, r))
        c = P["rx_pin_hole"] / 2 + 0.3
        sup_win.append([(px - c, py - c), (px + c, py - c), (px + c, py + c), (px - c, py + c)])
        rows.append(("pogo", "pin", ref, r, "%s, %s side down, land %.2f x %.2f" % (
            "castellation" if side == "both" else "pad", "B" if down_b else "F", lw, lh), px, py, P["rx_pin_hole"],
            pad_margin(copper(board, tps[ref][3], down_layer), x, y)))
    cut_plate(support, sup_win)
    pocket = inflate(outline_set(board), P["rx_pocket_clearance"] + P["kerf"] / 2)
    for ch in poly_points(pocket):
        nest.polys.append(f.pts(ch))
    press.marks.append((0, 0, 1.5))
    press.text.append((-3, -bh / 2 - 6, 2.0, "clamp"))
    plates = [base, pogo, support, nest, press]
    for pl in plates:
        label(pl, station, rev, src)
    checks = {"pogo": min_web([hh for hh in pogo.holes if "stack" not in hh[3] and "rod" not in hh[3]])}
    return plates, rows, checks, (bw, bh)


# ------------------------------------------------------------------ writers
def fmt(v):
    return ("%.3f" % v).rstrip("0").rstrip(".")


def write_svg(path, plate):
    pad = 2
    W, H = plate.w + 2 * pad, plate.h + 2 * pad

    def t(x, y):
        return fmt(x + W / 2), fmt(H / 2 - y)

    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<svg xmlns="http://www.w3.org/2000/svg" width="%smm" height="%smm" viewBox="0 0 %s %s">' % (fmt(W), fmt(H), fmt(W), fmt(H)),
           '<!-- %s. Red: cut. Blue: engrave. Units mm. -->' % plate.note,
           '<g fill="none" stroke="#ff0000" stroke-width="0.1">']
    for ch in plate.contours():
        out.append('<polygon points="%s"/>' % " ".join(",".join(t(x, y)) for x, y in ch))
    for x, y, d, _ in plate.holes:
        cx_, cy_ = t(x, y)
        out.append('<circle cx="%s" cy="%s" r="%s"/>' % (cx_, cy_, fmt(d / 2)))
    out.append('</g><g fill="none" stroke="#0000ff" stroke-width="0.1">')
    for x, y, r in plate.marks:
        for x0, y0, x1, y1 in ((x - r, y, x + r, y), (x, y - r, x, y + r)):
            (a, b), (c, d) = t(x0, y0), t(x1, y1)
            out.append('<line x1="%s" y1="%s" x2="%s" y2="%s"/>' % (a, b, c, d))
    out.append('</g><g fill="#0000ff" font-family="sans-serif">')
    for x, y, s, txt in plate.text:
        tx_, ty_ = t(x, y)
        out.append('<text x="%s" y="%s" font-size="%s">%s</text>' % (tx_, ty_, fmt(s), txt.replace("&", "&amp;").replace("<", "&lt;")))
    out.append('</g></svg>')
    open(path, "w").write("\n".join(out) + "\n")


def write_dxf(path, plate):
    """DXF R12, layers CUT (lines, circles) and ENGRAVE (lines, text)."""
    e = []
    for ch in plate.contours():
        for i in range(len(ch)):
            (x0, y0), (x1, y1) = ch[i], ch[(i + 1) % len(ch)]
            e += ["0", "LINE", "8", "CUT", "10", fmt(x0), "20", fmt(y0), "11", fmt(x1), "21", fmt(y1)]
    for x, y, d, _ in plate.holes:
        e += ["0", "CIRCLE", "8", "CUT", "10", fmt(x), "20", fmt(y), "40", fmt(d / 2)]
    for x, y, r in plate.marks:
        for x0, y0, x1, y1 in ((x - r, y, x + r, y), (x, y - r, x, y + r)):
            e += ["0", "LINE", "8", "ENGRAVE", "10", fmt(x0), "20", fmt(y0), "11", fmt(x1), "21", fmt(y1)]
    for x, y, s, txt in plate.text:
        e += ["0", "TEXT", "8", "ENGRAVE", "10", fmt(x), "20", fmt(y), "40", fmt(s), "1", txt]
    head = ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC",
            "0", "SECTION", "2", "ENTITIES"]
    open(path, "w").write("\n".join(head + e + ["0", "ENDSEC", "0", "EOF"]) + "\n")


def write_station(station, cfg, rev, plates, rows, checks, size, src):
    d = os.path.join(HERE, station)
    os.makedirs(d, exist_ok=True)
    for pl in plates:
        stem = "%s_%s" % (station, pl.name)
        write_svg(os.path.join(d, stem + ".svg"), pl)
        write_dxf(os.path.join(d, stem + ".dxf"), pl)
    with open(os.path.join(d, "%s_contacts.csv" % station), "w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["plate", "kind", "ref", "net", "pin", "x_mm", "y_mm", "hole_mm", "copper_margin_mm"])
        for r in rows:
            wr.writerow([r[0], r[1], r[2], r[3], r[4], fmt(r[5]), fmt(r[6]), fmt(r[7]),
                         "" if r[8] is None else "%.2f" % r[8]])
    manifest = {
        "generated_by": "Station-Plates/generate.py",
        "station": station, "sku": cfg["sku"], "revision": rev,
        "source": src,
        "board_mm": [round(size[0], 3), round(size[1], 3)],
        "plates": [{"name": pl.name, "thickness_mm": pl.t, "size_mm": [pl.w, pl.h], "note": pl.note} for pl in plates],
        "min_web_mm": {k: (None if v is None else {"web": round(v[0], 3), "between": [v[1], v[2]]}) for k, v in checks.items()},
        "params": P,
    }
    json.dump(manifest, open(os.path.join(d, "manifest.json"), "w"), indent=1, sort_keys=True)
    open(os.path.join(d, "manifest.json"), "a").write("\n")
    return manifest


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("stations", nargs="*", default=list(STATIONS))
    ap.add_argument("--set", action="append", default=[], metavar="KEY=VALUE", help="override a parameter")
    ap.add_argument("--workspace", help="workspace root holding OpenDrone/hardware/<board> and production/")
    a = ap.parse_args()
    if a.workspace:
        set_workspace(os.path.abspath(a.workspace))
    for kv in a.set:
        k, v = kv.split("=", 1)
        if k not in P:
            sys.exit("unknown parameter %s" % k)
        P[k] = float(v)
    bad = 0
    for st in a.stations:
        cfg = STATIONS[st]
        rev, src = load_pack(cfg["sku"])
        board = load_board(src)
        build = {"esc": build_esc, "fc": build_fc, "rx": build_rx}[cfg["kind"]]
        plates, rows, checks, size = build(st, cfg, rev, board, read_tps(board), src)
        m = write_station(st, cfg, rev, plates, rows, checks, size, src)
        webs = ", ".join("%s %s" % (k, "-" if v is None else "%.2f mm" % v["web"]) for k, v in m["min_web_mm"].items())
        print("%-6s %s %s  %.2f x %.2f mm  plates %s  holes %d  min web: %s" % (
            st, cfg["sku"], rev, size[0], size[1], "/".join(p.name for p in plates),
            sum(len(p.holes) for p in plates), webs or "n/a"))
        for r in rows:
            if r[8] is not None and r[8] < P["tip_r"] - 1e-3:
                print("  FAIL %s %s: %.2f mm copper around the pin" % (r[2], r[3], r[8]))
                bad = 1
        for k, v in m["min_web_mm"].items():
            if v is not None and v["web"] < P["min_web"] - 1e-3:
                print("  FAIL %s: %.2f mm acrylic between %s and %s" % (k, v["web"], v["between"][0], v["between"][1]))
                bad = 1
    sys.exit(bad)


if __name__ == "__main__":
    main()
