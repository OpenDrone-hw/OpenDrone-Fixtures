#!/usr/bin/env python3
"""STEP file, drawing (PDF) and picture of the test fixtures, from the generated plates.

    python3 Station-Plates/package.py [STATION...] --workspace <workspace root> --boards <folder>

Runs `generate.py` with KiCad's Python first, so the plates, the contact list
and this package come from one run. `--boards` holds one GLB per station
(ESC-20.glb, ...), exported from the released board with the origin at the
board centre: kicad-cli pcb export glb --subst-models --include-pads
--include-soldermask --include-silkscreen --user-origin <x>x<y>mm. Without it
the pictures are left as they are.

Needs the Python package cadquery-ocp, Typst and, for the pictures, Blender and
ImageMagick. KPY: KiCad's Python, default the one in the macOS app.
"""
import argparse
import html
import json
import math
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
KPY = os.environ.get("KPY", "/Applications/KiCad/KiCad.app/Contents/Frameworks/Python.framework/Versions/Current/bin/python3")
NAMES = {"OpenESC-20x20": "OpenESC 20x20", "OpenESC-30x30": "OpenESC 30x30", "OpenFC-Lite-Mini": "OpenFC Lite 20x20", "OpenFC-Lite": "OpenFC Lite 30x30",
         "OpenRX-Lite-UFL": "OpenRX Lite U.FL", "OpenRX-Mono": "OpenRX Mono"}
COLOUR = {"fr4": (0.72, 0.66, 0.38), "acrylic": (0.62, 0.80, 0.92), "steel": (0.7, 0.7, 0.72), "screw": (0.2, 0.2, 0.2), "brass": (0.8, 0.6, 0.25), "gold": (0.9, 0.7, 0.3),
          "pom": (0.92, 0.92, 0.9), "cast": (0.5, 0.5, 0.52), "grip": (0.7, 0.1, 0.1), "rubber": (0.1, 0.1, 0.1), "board": (0.08, 0.08, 0.1)}


def num(v, n=2):
    return ("%.*f" % (n, v)).rstrip("0").rstrip(".") if isinstance(v, (int, float)) else str(v)


# ---------------------------------------------------------------------- STEP
def step(m, path):
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Vec
    from OCP.Interface import Interface_Static
    from OCP.IFSelect import IFSelect_RetDone
    from OCP.Message import Message, Message_Fail
    from OCP.Quantity import Quantity_Color, Quantity_TOC_RGB
    from OCP.ShapeFix import ShapeFix_Face
    from OCP.STEPCAFControl import STEPCAFControl_Writer
    from OCP.STEPControl import STEPControl_AsIs
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name
    from OCP.TDocStd import TDocStd_Document
    from OCP.TopoDS import TopoDS_Compound
    from OCP.XCAFDoc import XCAFDoc_ColorSurf, XCAFDoc_DocumentTool

    def loop(pts, z):
        p = BRepBuilderAPI_MakePolygon()
        for x, y in pts:
            p.Add(gp_Pnt(x, y, z))
        p.Close()
        return p.Wire()

    def round_(x, y, d, z):
        return BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(x, y, z), gp_Dir(0, 0, 1)), d / 2)).Edge()).Wire()

    def prism(outer, inner, vec):
        f = BRepBuilderAPI_MakeFace(outer, True)
        for w in inner:
            f.Add(w)
        fix = ShapeFix_Face(f.Face())
        fix.FixOrientation()
        return BRepPrimAPI_MakePrism(fix.Face(), gp_Vec(*vec)).Shape()

    for printer in Message.DefaultMessenger_s().Printers():
        printer.SetTraceLevel(Message_Fail)
    doc = TDocStd_Document(TCollection_ExtendedString("fixture"))
    shapes, colours = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main()), XCAFDoc_DocumentTool.ColorTool_s(doc.Main())

    def add(name, shape, material):
        lab = shapes.AddShape(shape, False)
        TDataStd_Name.Set_s(lab, TCollection_ExtendedString(name))
        colours.SetColor(lab, Quantity_Color(*COLOUR.get(material, (0.6, 0.6, 0.6)), Quantity_TOC_RGB), XCAFDoc_ColorSurf)

    for p in m["plates"]:
        dx = 160 if p["beside"] else 0
        z = m["heights"]["base"] - 15 + 20 if p["beside"] else p["z"]        # on the table, like the feet of the base
        at = lambda pts: [(x + dx, y) for x, y in pts]
        body = prism(loop(at(p["contours"][0]), z), [loop(at(c), z) for c in p["contours"][1:]] + [round_(x + dx, y, d, z) for x, y, d, _, _ in p["holes"]], (0, 0, p["t"]))
        add(p["name"], body, "fr4" if "FR4" in p["material"] else "acrylic")
    for i in m["asm"]:
        comp, build = TopoDS_Compound(), BRep_Builder()
        build.MakeCompound(comp)
        for q in i["prims"]:
            z0, z1 = q[-2:]
            inside = lambda c: q[0] != "box" or q[1] < c[1] < q[3] and q[2] < c[2] < q[4]      # a hole beside this body cuts nothing
            holes = [round_(c[1], c[2], c[3], z0) for c in i["cut"] if c[3] and inside(c)]
            if q[0] == "cyl":
                s = prism(round_(q[1], q[2], q[3], z0), holes, (0, 0, z1 - z0))
            elif q[0] == "hex":
                r = q[3] / 2 / math.cos(math.pi / 6)
                s = prism(loop([(q[1] + r * math.cos(math.pi * k / 3), q[2] + r * math.sin(math.pi * k / 3)) for k in range(6)], z0), holes, (0, 0, z1 - z0))
            elif q[0] == "box":
                s = prism(loop([(q[1], q[2]), (q[3], q[2]), (q[3], q[4]), (q[1], q[4])], z0), holes, (0, 0, z1 - z0))
            else:                                    # ycyl: x, y, z, d, length along y
                ring = gp_Circ(gp_Ax2(gp_Pnt(q[1], q[2], q[3]), gp_Dir(0, 1, 0)), q[4] / 2)
                s = prism(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(ring).Edge()).Wire(), [], (0, q[5], 0))
            build.Add(comp, s)
        if i["prims"]:
            add(i["name"], comp, i["material"])
    for b in m["boards"]:
        add("%s %s" % (NAMES[b["sku"]], b["rev"]), prism(loop(b["outline"][0], b["z"]), [loop(c, b["z"]) for c in b["outline"][1:]], (0, 0, b["t"])), "board")
    w = STEPCAFControl_Writer()                                  # loads the settings below
    Interface_Static.SetCVal_s("write.step.schema", "AP214IS")
    Interface_Static.SetIVal_s("write.surfacecurve.mode", 0)     # half the file size, same shapes
    w.SetNameMode(True)
    w.SetColorMode(True)
    w.Transfer(doc, STEPControl_AsIs)
    if w.Write(path) != IFSelect_RetDone:
        sys.exit("STEP not written: %s" % path)


# ------------------------------------------------------------------- drawing
INK, THIN, DIM, FILL = "#111", "#777", "#0a4d8c", "#eef4f9"


class Svg:
    def __init__(self, x0, y0, x1, y1, scale):
        self.x0, self.y1, self.k = x0, y1, scale
        self.w, self.h = (x1 - x0) * scale, (y1 - y0) * scale
        self.out = []

    def p(self, x, y):
        return (x - self.x0) * self.k, (self.y1 - y) * self.k

    def path(self, loops, fill=FILL, stroke=INK, width=0.25, dash=""):
        d = " ".join("M" + " L".join("%.3f %.3f" % self.p(*q) for q in l) + " Z" for l in loops)
        self.out.append('<path d="%s" fill="%s" fill-rule="evenodd" stroke="%s" stroke-width="%s"%s/>' % (d, fill, stroke, width, ' stroke-dasharray="%s"' % dash if dash else ""))

    def circle(self, x, y, d, fill="white", stroke=INK, width=0.25):
        a, b = self.p(x, y)
        self.out.append('<circle cx="%.3f" cy="%.3f" r="%.3f" fill="%s" stroke="%s" stroke-width="%s"/>' % (a, b, d / 2 * self.k, fill, stroke, width))

    def line(self, x0, y0, x1, y1, stroke=DIM, width=0.18, dash=""):
        a, b = self.p(x0, y0), self.p(x1, y1)
        self.out.append('<line x1="%.3f" y1="%.3f" x2="%.3f" y2="%.3f" stroke="%s" stroke-width="%s"%s/>' % (*a, *b, stroke, width, ' stroke-dasharray="%s"' % dash if dash else ""))

    def text(self, x, y, s, size=2.8, fill=INK, anchor="middle", turn=0, weight=400):
        a, b = self.p(x, y)
        t = ' transform="rotate(%d %.3f %.3f)"' % (turn, a, b) if turn else ""
        self.out.append('<text x="%.3f" y="%.3f" font-family="Inter" font-size="%.2f" font-weight="%d" fill="%s" text-anchor="%s" dominant-baseline="central"%s>%s</text>' % (a, b, size, weight, fill, anchor, t, html.escape(s)))

    def dim(self, x0, y0, x1, y1, s, off):
        """Dimension between two points, `off` paper mm away (horizontal or vertical)."""
        o = off / self.k
        if abs(y0 - y1) < 1e-6:
            self.line(x0, y0, x0, y0 + o), self.line(x1, y1, x1, y1 + o), self.line(x0, y0 + o, x1, y1 + o)
            self.text((x0 + x1) / 2, y0 + o + math.copysign(2.2 / self.k, o), s, fill=DIM)
            ends = [(x0, y0 + o), (x1, y0 + o)]
        else:
            self.line(x0, y0, x0 + o, y0), self.line(x1, y1, x1 + o, y1), self.line(x0 + o, y0, x1 + o, y1)
            self.text(x0 + o + math.copysign(2.2 / self.k, o), (y0 + y1) / 2, s, fill=DIM, turn=-90)
            ends = [(x0 + o, y0), (x0 + o, y1)]
        for x, y in ends:
            t = 1.0 / self.k
            self.line(x - t, y - t, x + t, y + t, width=0.3)

    def save(self, path):
        open(path, "w").write('<svg xmlns="http://www.w3.org/2000/svg" width="%.2fmm" height="%.2fmm" viewBox="0 0 %.3f %.3f">%s</svg>' % (self.w, self.h, self.w, self.h, "".join(self.out)))


def places(at):
    """Where holes of one kind are, in words: ± only when all four mirror images are there."""
    pts = {(round(x, 2) + 0.0, round(y, 2) + 0.0) for x, y in at}
    xs, ys = sorted({x for x, _ in pts}), sorted({y for _, y in pts})
    words = lambda vs: " and ".join(num(v) for v in vs)
    if pts == {(x, y) for x in xs for y in ys}:              # a grid
        def sign(a, vs):
            if vs != [-v for v in reversed(vs)] or vs == [0]:
                return "%s %s" % (a, words(vs))
            return "%s %s±%s" % (a, "0 and " if 0 in vs else "", words([v for v in vs if v > 0]))
        return "%s, %s" % (sign("x", xs), sign("y", ys))
    if all((-x, y) in pts and (x, -y) in pts for x, y in pts):
        quarter = sorted((x, y) for x, y in pts if x >= 0 and y >= 0)
        if len(quarter) < 5:
            return ", ".join("x ±%s y ±%s" % (num(x), num(y)) for x, y in quarter)
    return ", ".join("x %s y %s" % (num(x), num(y)) for x, y in sorted(pts)) if len(pts) < 7 else "see the DXF"


def plate_view(p, path, scale):
    """One plate with its outer size and its hole pattern."""
    pad = 13 / scale
    s = Svg(-p["w"] / 2 - pad, -p["h"] / 2 - pad, p["w"] / 2 + 4 / scale, p["h"] / 2 + 4 / scale, scale)
    s.path(p["contours"])
    kinds = {}
    for x, y, d, what, drill in p["holes"]:
        s.circle(x, y, d, stroke="#a01818" if drill else INK)
        kinds.setdefault((round(d, 2), "drilled, see the table" if drill else what.split(",")[0]), []).append((x, y))
    s.dim(-p["w"] / 2, -p["h"] / 2, p["w"] / 2, -p["h"] / 2, num(p["w"]), -7)
    s.dim(-p["w"] / 2, -p["h"] / 2, -p["w"] / 2, p["h"] / 2, num(p["h"]), -7)
    s.save(path)
    rows = []
    for (d, what), at in kinds.items():
        pos = "" if "table" in what else places(at)
        rows.append((len(at), d, what, pos))
    return rows


def pin_view(m, plate, path, size):
    """The middle of the plate that holds the spring pins, every hole numbered."""
    rows = [r for r in m["rows"] if r["plate"] == plate["name"] and r["group"] != "opening"]
    b = m["boards"][0]
    xs, ys = [q[0] for q in b["outline"][0]], [q[1] for q in b["outline"][0]]
    half = max(max(map(abs, xs)), max(map(abs, ys))) + 4
    k = size / (2 * half)
    s = Svg(-half, -half, half, half, k)
    s.path([[(-half, -half), (half, -half), (half, half), (-half, half)]], stroke="none")
    s.path(b["outline"], fill="white", stroke=THIN, width=0.2, dash="1.2 0.8")
    s.line(-half, 0, half, 0, stroke=THIN, width=0.12, dash="4 1 1 1"), s.line(0, -half, 0, half, stroke=THIN, width=0.12, dash="4 1 1 1")
    s.text(0.6 / k, half - 2 / k, "x = 0", 2.2, THIN, "start"), s.text(half - 1 / k, 1.8 / k, "y = 0", 2.2, THIN, "end")
    for r in rows:
        s.circle(r["x"], r["y"], r["hole"], stroke="#a01818", width=0.35)
        inside = r["hole"] * k > 5.5
        s.text(r["x"], r["y"] if inside else r["y"] + r["hole"] / 2 + 1.7 / k, r["id"], 2.6, weight=600)
    s.save(path)
    return rows


def blade_view(item, path):
    """The blade: from the front, from the side and from below."""
    (_, x0, y0, x1, y1, z0, z1), (_, a0, b0, a1, b1, c0, _) = item["prims"]
    k = 2.6
    side, low = x1 + 16, c0 - 17 - (y1 - y0)            # where the side view starts, where the lowest view starts
    s = Svg(x0 - 14, low - 6, side + (y1 - y0) + 14, z1 + 12, k)
    s.path([[(x0, z1), (x0, z0), (a0, z0), (a0, c0), (a1, c0), (a1, z0), (x1, z0), (x1, z1)]])
    s.dim(x0, z1, x1, z1, num(x1 - x0), 7), s.dim(a0, c0, a1, c0, num(a1 - a0), -7)
    s.dim(x0, c0, x0, z1, num(z1 - c0), -13), s.dim(x0, z0, x0, z1, num(z1 - z0), -5)
    s.path([[(side, z1), (side, c0), (side + b1 - b0, c0), (side + b1 - b0, z0), (side + y1 - y0, z0), (side + y1 - y0, z1)]])
    s.dim(side, z1, side + y1 - y0, z1, num(y1 - y0), 7), s.dim(side, c0, side + b1 - b0, c0, num(b1 - b0), -7)
    s.path([[(x0, low), (x1, low), (x1, low + y1 - y0), (x0, low + y1 - y0)]])
    s.path([[(a0, low), (a1, low), (a1, low + b1 - b0), (a0, low + b1 - b0)]], fill="white")
    holes = [(c[1], low + c[2] - y0, c[3]) for c in item["cut"]]
    for x, y, d in holes:
        s.circle(x, y, d)
    s.dim(holes[0][0], low, holes[-1][0], low, num(holes[-1][0] - holes[0][0]), -6)
    s.dim(x1, low, x1, holes[-1][1], num(holes[-1][1] - low), 6)
    s.save(path)
    return "%d x hole %s" % (len(holes), num(holes[0][2]))


def front_view(m, path, size):
    """The fixture from the front, press closed, with the heights above the pin plate."""
    h = m["heights"]
    x1 = max(p["w"] for p in m["plates"]) / 2
    z0 = min(p["z"] for p in m["plates"] if not p["beside"]) - (16 if h else 18)
    z1 = max([p["z"] + p["t"] for p in m["plates"]] + [q[-1] if q[0] != "ycyl" else q[3] + q[4] / 2 for i in m["asm"] for q in i["prims"]]) + (3 if h else 26)
    k = min(size[1] / (z1 - z0), size[0] / (2 * x1 + 100))
    s = Svg(-x1 - 5, z0, x1 + 95, z1, k)
    bars = []
    grey = {"steel": "#d3d6da", "screw": "#8a8d91", "brass": "#e8d3a0", "gold": "#e0a830", "pom": "#fafafa", "cast": "#b8bbc0", "grip": "#d99", "rubber": "#777"}
    for i in m["asm"]:
        for q in i["prims"]:
            if q[0] == "ycyl":
                bars.append((-1e3, q[1] - q[4] / 2, q[1] + q[4] / 2, q[3] - q[4] / 2, q[3] + q[4] / 2, grey["grip"]))
            elif q[0] == "box":
                bars.append((q[2], q[1], q[3], q[5], q[6], grey.get(i["material"], "#ddd")))
            else:
                bars.append((q[2] - q[3] / 2, q[1] - q[3] / 2, q[1] + q[3] / 2, q[-2], q[-1], grey.get(i["material"], "#ddd")))
    for p in m["plates"]:
        if not p["beside"]:
            bars.append((-p["h"] / 2 + (60 if h else 0), -p["w"] / 2, p["w"] / 2, p["z"], p["z"] + p["t"], "#e9e2c4" if "FR4" in p["material"] else "#dbeaf5"))
    for b in m["boards"]:
        xs = [q[0] for q in b["outline"][0]]
        bars.append((-500, min(xs), max(xs), b["z"], b["z"] + b["t"], "#222"))
    for y, a, b, c, d, col in sorted(bars, key=lambda t: -t[0]):
        s.path([[(a, c), (b, c), (b, d), (a, d)]], fill=col, width=0.15)
    if h:
        step = 6.2 / k
        marks = sorted((p["z"], "%s, %s mm" % (p["name"].replace("-", " "), num(p["t"])) + ("; board, %s mm" % num(m["board"][2]) if p["z"] == h["stop"] else "")) for p in m["plates"] if not p["beside"])
        y = -1e9
        for z, what in marks:
            y = max(y + step, z + 1)
            s.line(x1 + 2, z, x1 + 12, y, stroke=THIN), s.line(-x1, z, x1 + 2, z, stroke=THIN, width=0.08, dash="1 1")
            s.text(x1 + 14, y, "%s   %s" % (("%+.1f" % z) if z else "0", what), 2.8, anchor="start")
    else:
        y = -1e9
        for z, what in sorted([(p["z"], "%s, %s mm" % (p["name"], num(p["t"]))) for p in m["plates"]] + [(m["boards"][0]["z"], "board under test"), (m["boards"][1]["z"], "motor driver board")]):
            y = max(y + 6.2 / k, z)
            s.line(x1 - 14, z, x1 + 12, y, stroke=THIN)
            s.text(x1 + 14, y, "%s   %s" % (("%+.1f" % z) if z else "0", what), 2.8, anchor="start")
    s.save(path)


TYP = r"""
#set page(paper: "a3", flipped: true, margin: (x: 12mm, top: 12mm, bottom: 10mm), footer: context [#set text(8pt); {title} #h(1fr) {source} #h(1fr) CERN-OHL-S-2.0 #h(1fr) sheet #counter(page).display() of #counter(page).final().first()])
#set text(font: "Inter", size: 8.5pt)
#set table(stroke: 0.4pt + rgb("#999"), inset: (x: 4pt, y: 2.6pt), align: left + horizon)
#show table.cell.where(y: 0): set text(weight: 600)
#let head(t, s) = [#text(18pt, weight: 700)[#t] #h(6mm) #text(10pt)[#s] #v(1mm)]
"""


def typ(s):
    return "".join("\\" + c if c in "#$*_`<>@[]\\~" else c for c in str(s))


def table(head, rows, widths=None):
    cells = lambda row: ", ".join("[%s]" % typ(c) for c in row)
    return "#table(columns: %s, table.header(%s), %s)" % (widths or len(head), cells(head), ", ".join(cells(r) for r in rows))


def drawing(m, picture, path):
    st, b = m["station"], m["boards"][0]
    h = m["heights"]
    title = "Test fixture %s for %s %s" % (st, NAMES[b["sku"]], b["rev"])
    with tempfile.TemporaryDirectory() as t:
        out = TYP.replace("{title}", typ(title)).replace("{source}", "board file %s" % m["source"]["commit"][:8])
        subprocess.run(["cp", picture, os.path.join(t, "p.jpg")], check=True)
        front_view(m, os.path.join(t, "front.svg"), (190, 150) if m["heights"] else (250, 60))
        parts = table(["Part", "Qty", "Size", "Fits"], [[p["item"], p["qty"], p["spec"], p["sets"]] for p in m["parts"]], "(auto, auto, 1fr, auto)")
        plates = [[p["name"].replace("-", " "), num(p["t"]) + " mm", "%s x %s mm" % (num(p["w"]), num(p["h"])), p["material"]] for p in m["plates"]]
        if m["heights"]:
            press = "the pushers" if any(r["group"] == "pusher" for r in m["rows"]) else "the blade" if any(r["group"] == "blade" for r in m["rows"]) else ""
            notes = "\n#v(3mm) #text(10pt)[*Setting:* a board in the nest, clamp locked. Turn the two M8 nuts until the press plate stands %s mm above the pin plate%s. Lock the nuts.]\n" % (num(h["press"]), " and %s just touch%s the board" % (press, "" if press.endswith("s") else "es") if press else "")
            notes += "\n#v(1mm) #text(10pt)[*Other spring pins:* the hole follows the receptacle, the support thickness and the length of the %s follow the pin.]" % ("blade" if any(r["group"] == "blade" for r in m["rows"]) else "pushers" if any(r["group"] == "pusher" for r in m["rows"]) else "press travel")
        sheet1 = table(["Plate", "Thickness", "Size", "Material"], plates, "(auto, auto, auto, 1fr)") + (notes if h else "")
        out += "#head[%s][Dimensions in mm. Heights are above the %s. Files: %s]\n" % (typ(title), "pin plate" if m["heights"] else "base plate", typ("github.com/OpenDrone-hw/OpenDrone-Fixtures/tree/main/Station-Plates/" + st))
        if m["heights"]:
            out += '#grid(columns: (1fr, 1.15fr), gutter: 8mm, [#image("p.jpg", width: 100%%, height: 118mm, fit: "contain") #v(2mm) %s], [#image("front.svg") #v(2mm) %s])\n' % (sheet1, parts)
        else:
            out += '#grid(columns: (1.25fr, 1fr), gutter: 8mm, [#image("p.jpg", width: 100%%) #v(2mm) #image("front.svg", width: 100%%)], [%s #v(3mm) %s])\n' % (sheet1, parts)
        for p in m["plates"]:
            if any(r["plate"] == p["name"] and r.get("pin") in ("PL75", "P100") for r in m["rows"]):
                rows = pin_view(m, p, os.path.join(t, p["name"] + "_pins.svg"), 200)
                tab = table(["No.", "Signal", "Pin", "Receptacle", "Out of the plate, to the board", "Hole", "x", "y"],
                            [[r["id"], r["net"] or r["group"], r["pin"], r.get("receptacle", ""), num(r["set_mm"]) if "set_mm" in r else "", num(r["hole"]), "%.2f" % r["x"], "%.2f" % r["y"]] for r in rows])
                for item in m["asm"]:
                    if item["name"] == "Blade":
                        holes = blade_view(item, os.path.join(t, "blade.svg"))
                        tab += '\n#v(6mm) #text(10pt)[*Blade* #h(2mm) POM, milled. %s, countersunk 90 degrees from below for M3. Views: front, side, from below.]\n#image("blade.svg")' % holes
                out += '#pagebreak()\n#head[%s][Seen from above, front at the bottom. x and y from the middle of the plate. Dashed: outline of the board.]\n#grid(columns: (auto, 1fr), gutter: 8mm, image("%s_pins.svg"), text(10pt)[%s])\n' % (
                    typ(p["name"].replace("-", " ").capitalize()), p["name"], tab)
        scale = 0.7 if m["heights"] else 0.62
        cells = []
        for p in m["plates"]:
            holes = plate_view(p, os.path.join(t, p["name"] + ".svg"), min(scale, 77 / p["w"] if m["heights"] else scale))
            pocket = "pocket: outline of the board + %s mm \\ " % num(m["params"]["pocket_clearance" if not st.startswith("RX") else "rx_pocket_clearance"]) if p["name"] == "nest" else ""
            cells.append('[*%s* #h(2mm) %s mm, %s\\ #text(8pt)[%s]\\ #image("%s.svg")\n#text(9pt)[%s%s]]' % (typ(p["name"].replace("-", " ")), num(p["t"]), typ(p["material"]), typ("%s_%s.dxf" % (st, p["name"])), p["name"], pocket,
                         " \\ ".join(typ("%d x hole %s: %s%s" % (n, num(d), w, " (%s)" % pos if pos else "")) for n, d, w, pos in holes)))
        per = 4 if m["heights"] else 2
        for k in range(0, len(cells), 2 * per):
            chunk = cells[k:k + 2 * per]
            out += "#pagebreak()\n#head[Plates][Seen from above, front at the bottom. Every contour is in the DXF file, 1:1. Tolerance ±0.1 mm, position of a drilled hole ±0.05 mm.]\n#grid(columns: %d, column-gutter: 5mm, row-gutter: 6mm, %s)\n" % (per, ", ".join(chunk))
        f = os.path.join(t, "d.typ")
        open(f, "w").write(out)
        r = subprocess.run(["typst", "compile", f, path], capture_output=True, text=True)
        if r.returncode:
            sys.exit(r.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("stations", nargs="*", default=["ESC-20", "ESC-30", "FC-20", "FC-30", "RX-LITE-UFL", "RX-MONO"])
    ap.add_argument("--workspace")
    ap.add_argument("--boards")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as t:
        cmd = [KPY, os.path.join(HERE, "generate.py"), *a.stations, "--model", t] + (["--workspace", a.workspace] if a.workspace else [])
        if subprocess.run(cmd).returncode:
            sys.exit("generate.py failed")
        for st in a.stations:
            m = json.load(open(os.path.join(t, st + ".json")))
            d = os.path.join(HERE, st)
            picture = os.path.join(d, st + ".jpg")
            for view in ("fixture", "nest") if a.boards else ():
                png = os.path.join(t, st + "_" + view + ".png")
                subprocess.run(["blender", "-b", "-P", os.path.join(HERE, "render.py"), "--", os.path.join(t, st + ".json"), os.path.abspath(a.boards), png, view], check=True, stdout=subprocess.DEVNULL)
                subprocess.run(["magick", png, "-background", "white", "-flatten", "-quality", "86", picture if view == "fixture" else os.path.join(d, st + "_nest.jpg")], check=True)
            step(m, os.path.join(d, st + ".step"))
            drawing(m, picture, os.path.join(d, st + "_drawing.pdf"))
            print(st, "STEP, drawing" + (", picture" if a.boards else ""))


if __name__ == "__main__":
    main()
