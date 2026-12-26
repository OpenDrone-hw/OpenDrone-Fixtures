#!/usr/bin/env python3
"""Check the written plate files against the released boards (KiCad's Python).

Reads only what a workshop gets (the DXF files and the contact list) and the
board file at the released commit, and recalculates the positions with its own
arithmetic; nothing comes from `generate.py`. It tries all eight ways to lay the
board in the fixture and accepts exactly one:

- every spring pin stands in its hole of the DXF, on copper of the net in the
  list, with the whole tip on that copper and no copper of another net under it;
- every locating pin stands in the middle of a mount hole and is thinner;
- the board outline fits in the pocket of the nest;
- no part on the lower side touches the support, no part on the upper side
  touches a pusher or the blade;
- connectors and LED are in their openings.

    $KPY Station-Plates/check.py [STATION...] [--workspace <workspace root>]
"""
import argparse
import csv
import json
import math
import os
import subprocess
import sys
import tempfile

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
mm = pcbnew.ToMM
TIP = {"P75": 0.35, "P100": 0.75}      # copper needed round the point of a spear, radius of a crown
NET = {"/CSA+": "BATT+", "+BATT": "BATT+ (8-pin row)", "/CURR": "CURR", "GND": "GND", "+5V": "+5V"}


def dxf(path):
    """Closed loops and circles (x, y, d) of the CUT and DRILL layers."""
    t = [l.strip() for l in open(path)]
    pairs = list(zip(t[::2], t[1::2]))
    ents, cur = [], None
    for code, val in pairs:
        if code == "0":
            cur = {"type": val}
            ents.append(cur)
        elif cur is not None:
            cur[code] = val
    loops, circles, loop = [], [], []
    for e in ents:
        if e["type"] == "CIRCLE" and e["8"] in ("CUT", "DRILL"):
            circles.append((float(e["10"]), float(e["20"]), 2 * float(e["40"])))
        if e["type"] == "LINE" and e["8"] == "CUT":
            a, b = (float(e["10"]), float(e["20"])), (float(e["11"]), float(e["21"]))
            if loop and math.dist(loop[-1], a) > 1e-6:
                sys.exit("%s: open contour" % path)
            loop.append(b)
            if math.dist(loop[-1], loop[0]) < 1e-6 and len(loop) > 1 or len(loop) > 2 and math.dist(b, start) < 1e-6:
                loops.append(loop)
                loop = []
            elif len(loop) == 1:
                start = a
    return loops, circles


def dist(loop, x, y):
    """Signed distance to a closed loop: positive inside."""
    best, odd = 1e9, False
    for (ax, ay), (bx, by) in zip(loop, loop[1:] + loop[:1]):
        dx, dy = bx - ax, by - ay
        l2 = dx * dx + dy * dy
        t = min(max(((x - ax) * dx + (y - ay) * dy) / l2, 0), 1) if l2 else 0
        best = min(best, math.hypot(x - ax - t * dx, y - ay - t * dy))
        if (ay > y) != (by > y) and x < ax + (y - ay) / (by - ay) * (bx - ax):
            odd = not odd
    return best if odd else -best


def solid(loops, x, y):
    """Positive: inside the material of a plate, by this much."""
    return min([dist(loops[0], x, y)] + [-dist(l, x, y) for l in loops[1:]])


def edge_points(b, step=0.25):
    x0, y0, x1, y1 = b
    nx, ny = max(1, int((x1 - x0) / step)), max(1, int((y1 - y0) / step))
    return [(x0 + (x1 - x0) * i / nx, y) for i in range(nx + 1) for y in (y0, y1)] + [(x, y0 + (y1 - y0) * i / ny) for i in range(ny + 1) for x in (x0, x1)]


class Board:
    """What the checks need, in mm from the board centre, y up, seen on F.Cu."""

    def __init__(self, repo, commit, path):
        blob = subprocess.check_output(["git", "-C", repo, "show", "%s:%s" % (commit, path)])
        with tempfile.NamedTemporaryFile(suffix=".kicad_pcb", delete=False) as fh:
            fh.write(blob)
        self.b = pcbnew.LoadBoard(fh.name)
        os.unlink(fh.name)
        edges = [d for d in self.b.GetDrawings() if d.GetLayer() == pcbnew.Edge_Cuts] + \
                [g for fp in self.b.GetFootprints() for g in fp.GraphicalItems() if g.GetLayer() == pcbnew.Edge_Cuts]
        ps = pcbnew.SHAPE_POLY_SET()
        self.b.GetBoardPolygonOutlines(ps, True)
        ch = ps.Outline(0)
        raw = [(mm(ch.CPoint(i).x), mm(ch.CPoint(i).y)) for i in range(ch.PointCount())]
        xs, ys = [p[0] for p in raw], [p[1] for p in raw]
        self.cx, self.cy = (min(xs) + max(xs)) / 2, (min(ys) + max(ys)) / 2
        self.w, self.h = max(xs) - min(xs), max(ys) - min(ys)
        self.outline = [self.at(*p) for p in raw]
        assert edges, "no board edge"
        self.holes, self.parts, areas = [], {}, {}
        for fp in self.b.GetFootprints():
            for pd in fp.Pads():
                if mm(pd.GetDrillSizeX()) >= 2.5:
                    self.holes.append((*self.at(mm(pd.GetPosition().x), mm(pd.GetPosition().y)), mm(pd.GetDrillSizeX())))
                for layer in (pcbnew.F_Cu, pcbnew.B_Cu):
                    if pd.IsOnLayer(layer):
                        area = areas.setdefault((layer, pd.GetNetname()), [pcbnew.SHAPE_POLY_SET(), []])
                        pd.TransformShapeToPolygon(area[0], layer, 0, pcbnew.FromMM(0.005), pcbnew.ERROR_INSIDE)
                        if mm(pd.GetDrillSizeX()) > 0.7:
                            area[1].append((*self.at(mm(pd.GetPosition().x), mm(pd.GetPosition().y)), mm(pd.GetDrillSizeX())))
            if list(fp.Models()) and fp.Pads():
                side = [g for g in fp.GraphicalItems() if g.GetLayer() in (pcbnew.F_Fab, pcbnew.B_Fab) and g.GetClass() == "PCB_SHAPE"]
                bb = [g.GetBoundingBox() for g in side] + [p.GetBoundingBox() for p in fp.Pads()]
                (x0, y0), (x1, y1) = self.at(min(mm(b.GetLeft()) for b in bb), max(mm(b.GetBottom()) for b in bb)), self.at(max(mm(b.GetRight()) for b in bb), min(mm(b.GetTop()) for b in bb))
                self.parts[fp.GetReference()] = (fp.GetLayer(), (x0, y0, x1, y1))

        self.copper = []                 # (layer, net, loop, drills): the pads of one net that touch are one area
        for (layer, net), (area, drills) in areas.items():
            area.Simplify()
            for k in range(area.OutlineCount()):
                o = area.Outline(k)
                self.copper.append((layer, net, [self.at(mm(o.CPoint(i).x), mm(o.CPoint(i).y)) for i in range(o.PointCount())], drills))

    def at(self, x, y):
        return x - self.cx, self.cy - y


def lay(flip, rot, ox=0.0, oy=0.0):
    """Board mm -> plate mm and back."""
    c, s = [(1, 0), (0, 1), (-1, 0), (0, -1)][rot // 90]

    def fwd(p):
        x, y = -p[0] if flip else p[0], p[1]
        return x * c - y * s + ox, x * s + y * c + oy

    def back(p):
        x, y = p[0] - ox, p[1] - oy
        u, v = x * c + y * s, y * c - x * s
        return (-u if flip else u), v
    return fwd, back


def turned(fwd, b):
    p, q = fwd(b[:2]), fwd(b[2:])
    return min(p[0], q[0]), min(p[1], q[1]), max(p[0], q[0]), max(p[1], q[1])


def same_net(listed, net):
    if listed.startswith("M") and " phase " in listed:
        return net == "/ESC%s/Motor%s" % (listed[1], listed[-1])
    if listed.endswith(" signal"):
        return net == "/" + listed[:2]
    if listed in ("RX", "TX"):
        return ("U0%sD" % listed) in net
    if listed == "BOOT":
        return net.endswith("/BOOT")
    return NET.get(net) == listed


def swd_net(board, listed):
    """SWDIO/SWCLK chN: the net on pin PA13/PA14 of the controller in sheet ESCn."""
    pin = {"SWDIO": "PA13", "SWCLK": "PA14"}[listed.split()[0]]
    for fp in board.b.GetFootprints():
        if fp.GetReference().startswith("U") and "ESC" + listed[-1] in fp.GetSheetname():
            for pd in fp.Pads():
                if pd.GetPinFunction().startswith(pin):
                    return pd.GetNetname()


def contacts(board, rows, flip, rot):
    """Problems with this way to lay the board, and the smallest margins."""
    _, back = lay(flip, rot)
    bad, copper = [], 1e9
    for r in rows:
        x, y = back((float(r["x_mm"]), float(r["y_mm"])))
        below = r["plate"] == "pin-plate"
        layer = pcbnew.F_Cu if below == flip else pcbnew.B_Cu       # the face that looks at this plate
        if r["group"] == "locating pin":
            h = min(board.holes, key=lambda q: math.dist(q[:2], (x, y)))
            if math.dist(h[:2], (x, y)) > 0.02 or not 0.1 <= h[2] - float(r["hole_mm"]) <= 0.4:
                bad.append("%s: not in a mount hole" % r["id"])
            continue
        if r["pin"] not in TIP:
            continue
        want = swd_net(board, r["net"]) if r["net"].startswith("SW") else None
        hits, need = [], TIP[r["pin"]]
        for lay_, net, loop, drills in board.copper:
            if lay_ != layer:
                continue
            d = dist(loop, x, y)
            mine = net == want if want else same_net(r["net"], net)
            if mine and d > 0:
                hits.append(min([d, dist(board.outline, x, y)] + [math.dist(q[:2], (x, y)) - q[2] / 2 for q in drills]))
            if not mine and d > -0.1:
                bad.append("%s %s: %s within 0.1 mm" % (r["id"], r["net"], net))
        if not hits or max(hits) < need - 0.011:
            bad.append("%s %s: %s" % (r["id"], r["net"], "%.2f mm of copper round the tip" % max(hits) if hits else "no copper of this net"))
        else:
            copper = min(copper, max(hits))
    return bad, copper


def station(name, hw):
    d = os.path.join(HERE, name)
    man = json.load(open(os.path.join(d, "manifest.json")))
    src = man["source"]
    board = Board(os.path.join(hw, os.path.basename(src["repository"])), src["commit"], src["path"])
    rows = list(csv.DictReader(open(os.path.join(d, name + "_contacts.csv"))))
    plates = {p["name"]: dxf(os.path.join(d, "%s_%s.dxf" % (name, p["name"]))) for p in man["plates"]}
    bad, note = [], []
    for r in rows:
        if r["pin"] in TIP or r["group"] in ("locating pin", "pusher"):
            if not any(math.dist(c[:2], (float(r["x_mm"]), float(r["y_mm"]))) < 0.002 and abs(c[2] - float(r["hole_mm"])) < 0.002 for c in plates[r["plate"]][1]):
                bad.append("%s %s: no such hole in the DXF of the %s" % (r["id"], r["net"], r["plate"]))
    pins = [r for r in rows if r["pin"] in TIP]
    if pins:
        good = [(f, q) for f in (False, True) for q in (0, 90, 180, 270) if not contacts(board, rows, f, q)[0]]
        if len(good) != 1:
            return ["%d ways to lay the board match the contact list" % len(good)] + (contacts(board, rows, name.startswith("ESC"), 180 if name.startswith("RX") else 0)[0]), note
        places = [(*good[0], 0.0, 0.0)]
        note.append("%d pins on their nets, %.2f mm of copper round the tip or more" % (len(pins), contacts(board, rows, *good[0])[1]))
    else:
        places, support_loops = [], plates["support"][0]
        for r in rows:
            if r["group"] == "pocket":
                ox, oy = float(r["x_mm"]), float(r["y_mm"])
                near = {q["ref"]: (float(q["x_mm"]), float(q["y_mm"])) for q in rows if q["group"] == "opening" and abs(float(q["x_mm"]) - ox) < 50}
                fits = []
                for q in (0, 90, 180, 270):
                    fwd, _ = lay(False, q, ox, oy)
                    at_slot = True
                    for ref, (sx, sy) in near.items():           # each connector at its own opening, USB-C at the front
                        t = turned(fwd, board.parts[ref][1])
                        across = abs((t[0] + t[2]) / 2 - sx) if ref != "P1" else abs((t[1] + t[3]) / 2 - sy)
                        at_slot &= across < 1.0 and solid_free(support_loops, t)
                    usb = turned(fwd, board.parts["USB1"][1])
                    if at_slot and (usb[1] + usb[3]) / 2 < oy - board.h / 4:
                        fits.append(q)
                if len(fits) != 1:
                    bad.append("%s: %d ways to lay the board" % (r["ref"], len(fits)))
                else:
                    places.append((False, fits[0], ox, oy))
        note.append("USB-C, 8-pin plug and memory card at their openings in %d slots" % len(places))
    pocket, support = plates["nest"][0], plates["support"][0]
    room = 1e9
    for flip, rot, ox, oy in places:
        fwd, _ = lay(flip, rot, ox, oy)
        room = min(room, min(-solid(pocket, *fwd(p)) for p in board.outline))
        lower = pcbnew.B_Cu if not flip else pcbnew.F_Cu
        gap, held = 1e9, 0
        for ref, (layer, box) in board.parts.items():
            t = turned(fwd, box)
            if layer == lower:
                gap = min(gap, min(-solid(support, *p) for p in edge_points(t)))
        x0, y0, x1, y1 = turned(fwd, (-board.w / 2, -board.h / 2, board.w / 2, board.h / 2))
        loop = [fwd(p) for p in board.outline]
        n = 0.25
        for i in range(int((x1 - x0) / n)):
            for j in range(int((y1 - y0) / n)):
                x, y = x0 + (i + 0.5) * n, y0 + (j + 0.5) * n
                held += n * n * (dist(loop, x, y) > 0 and solid(support, x, y) > 0)
        if gap < 0.15:
            bad.append("a part on the lower side is %.2f mm from the support" % gap)
        if held < 20:
            bad.append("only %.0f mm2 of the board rests on the support" % held)
        note.append("support: %.0f mm2 under the board, %.2f mm to the nearest part" % (held, gap))
        for r in rows:
            x, y = float(r["x_mm"]), float(r["y_mm"])
            if r["group"] == "pusher":
                g = min(math.hypot(max(t[0] - x, x - t[2], 0), max(t[1] - y, y - t[3], 0)) for layer, b in board.parts.values() if layer != lower for t in [turned(fwd, b)])
                if g < float(r["hole_mm"]) / 2 + 0.15 or solid(support, x, y) < 0.5:
                    bad.append("pusher %s: %.2f mm to the nearest part, ledge %.2f mm" % (r["id"], g - float(r["hole_mm"]) / 2, solid(support, x, y)))
            if r["group"] == "opening" and r["ref"] in ("J1", "D1"):
                t = turned(fwd, board.parts[r["ref"]][1])
                if board.parts[r["ref"]][0] == lower:
                    bad.append("%s faces down" % r["ref"])
                where = plates["nest"][0] if r["ref"] == "J1" else plates["press"][0]
                if max(solid(where, *p) for p in edge_points(t)) > 0:
                    bad.append("%s is not free above" % r["ref"])
    if room < 0.05:
        bad.append("the board does not fit in the pocket: %.2f mm" % room)
    note.append("pocket: %.2f mm round the board" % room)
    return bad, note


def solid_free(loops, box):
    return max(solid(loops, *p) for p in edge_points(box)) < -0.1


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("stations", nargs="*")
    ap.add_argument("--workspace", default=os.path.join(HERE, "..", "..", "..", ".."))
    a = ap.parse_args()
    hw = os.path.join(os.path.abspath(a.workspace), "OpenDrone", "hardware")
    names = a.stations or sorted(n for n in os.listdir(HERE) if os.path.exists(os.path.join(HERE, n, "manifest.json")))
    failed = 0
    for n in names:
        bad, note = station(n, hw)
        print("%-11s %s" % (n, "FAIL" if bad else "OK"))
        for line in note + bad:
            print("  " + line)
        failed |= bool(bad)
    sys.exit(failed)


if __name__ == "__main__":
    main()
