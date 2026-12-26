"""Pictures of a station: the whole fixture with the press open, or the board in its nest (Blender).

    blender -b -P Station-Plates/render.py -- <STATION>.json <folder with the board GLB files> <out.png> [fixture|nest] [width] [samples]

`package.py` calls it with the model that `generate.py --model` wrote. The board
files are `kicad-cli pcb export glb` of the released boards, origin at the board
centre. The factory cuts edge pads and half holes at the board outline, the export
does not: cut them on a copy of the board first, or they stick out in the picture.
Next to the picture it writes <out>.json: where every plate and body is in the
picture, for labels.
"""
import json
import math
import os
import sys

import bpy
from bpy_extras.object_utils import world_to_camera_view
from mathutils import Vector

A = sys.argv[sys.argv.index("--") + 1:]
M = json.load(open(A[0]))
BOARDS, OUT = A[1], A[2]
NEST = len(A) > 3 and A[3] == "nest"
WIDTH, SAMPLES = int(A[4]) if len(A) > 4 else 1800, int(A[5]) if len(A) > 5 else 64
FILES = {"OpenESC-20x20": "ESC-20", "OpenESC-30x30": "ESC-30", "OpenFC-Lite-Mini": "FC-20", "OpenFC-Lite": "FC-30", "OpenRX-Lite-UFL": "RX-LITE-UFL", "OpenRX-Mono": "RX-MONO"}
PRESS = bool(M["heights"])
LIFT = M["stroke"] if PRESS else 0

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


def material(name, rgb, rough=0.45, metal=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1)
    b.inputs["Roughness"].default_value = rough
    b.inputs["Metallic"].default_value = metal
    b.inputs["Alpha"].default_value = alpha
    return m


MAT = {
    "fr4": material("fr4", (0.50, 0.43, 0.20), 0.6), "acrylic": material("acrylic", (0.42, 0.66, 0.84), 0.15, alpha=0.45),
    "steel": material("steel", (0.62, 0.63, 0.65), 0.28, 1), "screw": material("screw", (0.10, 0.10, 0.11), 0.4, 0.6), "brass": material("brass", (0.80, 0.58, 0.22), 0.3, 1),
    "gold": material("gold", (0.95, 0.70, 0.25), 0.2, 1), "pom": material("pom", (0.88, 0.88, 0.86), 0.5), "cast": material("cast", (0.45, 0.46, 0.48), 0.45, 0.6),
    "grip": material("grip", (0.62, 0.03, 0.03), 0.45), "rubber": material("rubber", (0.03, 0.03, 0.03), 0.8), "wire": material("wire", (0.03, 0.03, 0.035), 0.5),
    "red": material("red", (0.65, 0.03, 0.03), 0.5), "bell": material("bell", (0.06, 0.06, 0.07), 0.35, 0.7),
}


def ring(x, y, d, n):
    return [(x + d / 2 * math.cos(2 * math.pi * (k + 0.5) / n), y + d / 2 * math.sin(2 * math.pi * (k + 0.5) / n)) for k in range(n)]


def extrude(name, loops, z0, z1, mat, bevel=0.15):
    """A flat shape with holes, z0 to z1."""
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions, cu.fill_mode = "2D", "BOTH"
    bevel = min(bevel, (z1 - z0) / 4)
    cu.extrude, cu.bevel_depth, cu.bevel_resolution, cu.offset = (z1 - z0) / 2 - bevel, bevel, 1, -bevel
    for loop in loops:
        sp = cu.splines.new("POLY")
        sp.points.add(len(loop) - 1)
        for p, (x, y) in zip(sp.points, loop):
            p.co = (x, y, 0, 1)
        sp.use_cyclic_u = True
    ob = bpy.data.objects.new(name, cu)
    ob.location.z = (z0 + z1) / 2
    ob.data.materials.append(MAT[mat])
    scene.collection.objects.link(ob)
    return ob


def tube(name, pts, d, mat):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions, cu.bevel_depth, cu.bevel_resolution = "3D", d / 2, 4
    sp = cu.splines.new("BEZIER")
    sp.bezier_points.add(len(pts) - 1)
    for b, p in zip(sp.bezier_points, pts):
        b.co, b.handle_left_type, b.handle_right_type = p, "AUTO", "AUTO"
    ob = bpy.data.objects.new(name, cu)
    ob.data.materials.append(MAT[mat])
    scene.collection.objects.link(ob)
    return ob


labels = {}
floor = 0
table = min(q[-2] for i in M["asm"] if i["name"] == "Rubber foot" for q in i["prims"])
for p in M["plates"]:
    if NEST and PRESS and p["name"] not in ("pin-plate", "support", "nest"):
        continue
    up = LIFT if p["name"] in ("press", "clamp-plate") else 0
    loops = p["contours"] + [ring(x, y, d, 40) for x, y, d, _, _ in p["holes"]]
    dx, dy, z = 0, 0, p["z"] + up
    if p["beside"]:
        dx, dy, z = 160, -22, table + 20
        loops = [[(x + dx, y + dy) for x, y in l] for l in loops]
        for x, y, d, what, _ in p["holes"]:
            if "standoff" in what:
                extrude("Standoff", [ring(x + dx, y + dy, 8, 6)], z - 20, z, "brass")
                extrude("Screw M4", [ring(x + dx, y + dy, 7, 24)], z + p["t"], z + p["t"] + 4, "screw")
            if what.startswith("shaft"):
                a = z + p["t"]
                extrude("Motor", [ring(x + dx, y + dy, 26, 64), ring(x + dx, y + dy, 9, 24)], a, a + 4, "steel")
                extrude("Motor", [ring(x + dx, y + dy, 28.5, 64)], a + 5, a + 17, "bell", 0.8)
                extrude("Motor", [ring(x + dx, y + dy, 5, 24)], a + 17, a + 29, "steel")
    extrude(p["name"], loops, z, z + p["t"], "fr4" if "FR4" in p["material"] else "acrylic", 0.3)
    labels[p["name"]] = (dx + p["w"] / 2, dy - p["h"] / 2, z + p["t"] / 2)
    floor = min(floor, z)
for i in M["asm"]:
    if NEST and PRESS and (i["moves"] or i["name"].startswith(("Toggle", "Guide rod", "Screw", "Standoff", "Rubber foot", "Nut M6"))):
        continue
    up = LIFT if i["moves"] else 0
    for q in i["prims"]:
        k = q[0]
        if k == "ycyl":        # the handle: along y when closed, up when the press is open
            _, x, y, z, d, length = q
            extrude(i["name"], [ring(0, -20, d, 32)], z + 8, z + 8 + length, i["material"], 3)
            extrude(i["name"], [ring(0, -20, 9, 24)], z - 6, z + 8, "steel")
            labels["handle"] = (0, -20, z + 8 + length / 2)
            continue
        holes = [ring(c[1], c[2], c[3], 32) for c in i["cut"] if c[3] and (k != "box" or q[1] < c[1] < q[3] and q[2] < c[2] < q[4])]
        if k == "cyl":
            loops = [ring(q[1], q[2], q[3], 40)] + holes
        elif k == "hex":
            loops = [ring(q[1], q[2], q[3] / math.cos(math.pi / 6), 6)]
        else:
            loops = [[(q[1], q[2]), (q[3], q[2]), (q[3], q[4]), (q[1], q[4])]] + holes
        extrude(i["name"], loops, q[-2] + up, q[-1] + up, i["material"])
        labels.setdefault(i["name"], (q[1], q[2], (q[-2] + q[-1]) / 2 + up))
    for a, b in i.get("cable", []):
        # connectors on the lower side of the test board, on the upper side of the motor driver board
        out = 1 if b[0] > a[0] else -1
        za, zb = M["boards"][1]["z"] + 1.6 + 1.6, M["boards"][0]["z"] - 1.6
        tube("Cable", [(a[0] + out * 3, a[1], za), (a[0] + out * 11, a[1], za + 1), (b[0] - out * 11, b[1], zb), (b[0] - out * 3, b[1], zb)], 0.9, "wire")

for b in M["boards"]:
    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=os.path.join(BOARDS, FILES[b["sku"]] + ".glb"))
    new = [o for o in bpy.data.objects if o not in before]
    root = bpy.data.objects.new(b["sku"], None)
    scene.collection.objects.link(root)
    for o in new:
        if o.parent is None:
            o.parent = root
    root.scale = (1000, 1000, 1000)
    z = b["z"] + (b["t"] if b["flip"] else 0)
    root.rotation_euler = (0, math.pi if b["flip"] else 0, math.radians(b["rot"])) if b["flip"] else (0, 0, math.radians(b["rot"]))
    root.rotation_mode = "XYZ"
    root.location = (b["x"], b["y"], z)
    labels.setdefault("board" if b is M["boards"][0] else "helper", (b["x"], b["y"], b["z"] + 2))

lowest = floor if NEST and PRESS else table
ground = bpy.data.meshes.new("ground")
g = 4000
ground.from_pydata([(-g, -g, lowest - 0.1), (g, -g, lowest - 0.1), (g, g, lowest - 0.1), (-g, g, lowest - 0.1)], [], [(0, 1, 2, 3)])
go = bpy.data.objects.new("ground", ground)
scene.collection.objects.link(go)
go.is_shadow_catcher = True

world = bpy.data.worlds.new("w")
scene.world = world
world.use_nodes = True
world.node_tree.nodes["Background"].inputs[0].default_value = (1, 1, 1, 1)
world.node_tree.nodes["Background"].inputs[1].default_value = 0.62


def lamp(x, y, z, size, power, target):
    d = bpy.data.lights.new("l", "AREA")
    d.size, d.energy = size, power
    o = bpy.data.objects.new("l", d)
    o.location = (x, y, z)
    o.rotation_euler = (Vector(target) - Vector((x, y, z))).to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(o)


beside = any(p["beside"] for p in M["plates"])
if NEST:
    b = M["boards"][0]
    xs, ys = [q[0] for q in b["outline"][0]], [q[1] for q in b["outline"][0]]
    pad, z = (max(max(xs) - min(xs), max(ys) - min(ys)) * 0.45 + 6 if PRESS else 26), b["z"]
    frame = [(x, y, z) for x in (min(xs) - pad, max(xs) + pad) for y in (min(ys) - pad * 1.25, max(ys) + pad * 0.8)]
    if not PRESS:
        q = [c for c in M["boards"][1]["outline"][0]]
        frame += [(min(c[0] for c in q) - 8, min(ys), z), (max(c[0] for c in q) + 8, min(ys), z)]
    direction, ratio = Vector((0.10, -0.62, 1.0)), 1.5
else:
    frame = [tuple(o.matrix_world @ Vector(c)) for o in bpy.data.objects if o.type in ("CURVE", "MESH") and o is not go for c in o.bound_box]
    direction, ratio = (Vector((0.55, -1.0, 0.42)), 1.3 if beside else 0.86) if PRESS else (Vector((0.16, -1.0, 1.15)), 1.75)
centre = sum((Vector(c) for c in frame), Vector()) / len(frame)
lamp(-500, -500, 800, 500, 1.1e7, centre)
lamp(700, -200, 500, 400, 0.45e7, centre)
cam = bpy.data.cameras.new("c")
cam.lens, cam.clip_end = 85, 10000
co = bpy.data.objects.new("c", cam)
scene.collection.objects.link(co)
scene.camera = co
co.location = centre + direction.normalized() * 1000
co.rotation_euler = (-direction).to_track_quat("-Z", "Y").to_euler()

r = scene.render
r.engine = "CYCLES"
r.resolution_x, r.resolution_y, r.resolution_percentage = WIDTH, int(WIDTH / ratio), 100
r.film_transparent = True
r.image_settings.file_format, r.image_settings.color_mode = "PNG", "RGBA"
r.filepath = os.path.abspath(OUT)
scene.cycles.samples, scene.cycles.use_denoising = SAMPLES, True
scene.cycles.transparent_max_bounces = 24
scene.view_settings.view_transform = "Standard"
try:
    prefs = bpy.context.preferences.addons["cycles"].preferences
    prefs.compute_device_type = "METAL"
    prefs.get_devices()
    for dev in prefs.devices:
        dev.use = True
    scene.cycles.device = "GPU"
except Exception as err:
    print("no GPU:", err)
bpy.context.view_layer.update()
co.location = co.camera_fit_coords(bpy.context.evaluated_depsgraph_get(), [v for c in frame for v in c])[0]
co.location += direction.normalized() * (co.location - centre).length * (0.0 if NEST else 0.04)
bpy.context.view_layer.update()
at = {}
for k, v in labels.items():
    q = world_to_camera_view(scene, co, Vector(v))
    at[k] = [round(q.x, 4), round(1 - q.y, 4)]
json.dump(at, open(os.path.splitext(OUT)[0] + ".json", "w"), indent=1)
bpy.ops.render.render(write_still=True)
