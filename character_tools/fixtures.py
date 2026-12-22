"""Original hard-surface bipeds for exercising different bind axes and proportions."""

from collections import defaultdict
from math import cos, sin, pi
from pathlib import Path

import bpy
import numpy as np


def normal(v):
    return v / np.linalg.norm(v)


def paint(name, rgb, metal, roughness, light=0):
    mat = bpy.data.materials.new(name)
    mat.use_nodes = True
    p = mat.node_tree.nodes.get("Principled BSDF")
    rgba = tuple((int(rgb[i : i + 2], 16) / 255.0) ** 2.2 for i in range(0, 6, 2)) + (
        1.0,
    )
    mat.diffuse_color = rgba
    for key, value in [
        ("Base Color", rgba),
        ("Metallic", metal),
        ("Roughness", roughness),
        ("Emission Color", rgba),
        ("Emission Strength", light),
    ]:
        p.inputs[key].default_value = value
    return mat


class Shell:
    """Loft a rounded or elliptical profile along each mechanical part."""

    def __init__(self, transform):
        self.vertices = []
        self.faces = []
        self.colours = []
        self.weights = defaultdict(list)
        self.transform = transform

    def loft(self, skin, mat, p, q, profile, exponent=0.58, n=16, hint=(1, 0, 0)):
        p, q = np.array(p), np.array(q)
        u = normal(q - p)
        if abs(u @ hint) > 0.98:
            hint = (0, 1, 0)
        v = normal(np.cross(u, hint))
        a = np.cross(v, u)
        angle = np.arange(n) * 2 * pi / n

        def curve(x):
            return np.sign(x) * np.abs(x) ** exponent

        c, s = curve(np.cos(angle))[:, None], curve(np.sin(angle))[:, None]
        base = len(self.vertices)
        before = len(self.faces)
        for row, (t, w, d) in enumerate(profile):
            ring = p + (q - p) * t + a * c * w + v * s * d
            self.vertices.extend((ring @ self.transform.T).tolist())
            mix = skin(t) if callable(skin) else skin
            if isinstance(mix, str):
                mix = {mix: 1.0}
            start = base + n * row
            for bone, weight in mix.items():
                if weight > 0:
                    self.weights[bone, round(weight, 6)].extend(range(start, start + n))
            if row:
                for k in range(n):
                    j = start + k
                    l = start + (k + 1) % n
                    self.faces.append((j - n, l - n, l, j))
        self.faces.extend(
            (tuple(reversed(range(base, base + n))), tuple(range(start, start + n)))
        )
        self.colours.extend([mat] * (len(self.faces) - before))

    def sleeve(self, skin, mat, p, q, w, d=None, end=1.0, ex=0.58, bevel=0.12, **kw):
        d = d or w
        b = bevel
        self.loft(
            skin,
            mat,
            p,
            q,
            [
                (0, 0.80 * w, 0.80 * d),
                (0.35 * b, 0.95 * w, 0.95 * d),
                (b, w, d),
                (1 - b, w * end, d * end),
                (1 - 0.35 * b, 0.95 * w * end, 0.95 * d * end),
                (1, 0.8 * w * end, 0.8 * d * end),
            ],
            ex,
            **kw,
        )

    def box(self, skin, mat, c, x, y, z, ex=0.42, hint=(1, 0, 0)):
        self.sleeve(
            skin,
            mat,
            c - [0.0, y, 0.0],
            c + [0.0, y, 0.0],
            x,
            z,
            ex=ex,
            bevel=0.20,
            hint=hint,
        )

    def knob(self, skin, mat, c, x, y=None, z=None):
        y, z = y or x, z or x
        ps = [
            ((1 + sin(t)) / 2, x * cos(t), z * cos(t))
            for t in np.linspace(-1.48, 1.48, 10)
        ]
        self.loft(skin, mat, c - [0.0, y, 0.0], c + [0.0, y, 0.0], ps, 1.0)

    def finish(self, arm, name, materials):
        mesh = bpy.data.meshes.new(name + " shell")
        mesh.from_pydata(self.vertices, [], self.faces)
        for material in materials:
            mesh.materials.append(material)
        mesh.polygons.foreach_set(
            "material_index", np.array(self.colours, dtype=np.int32)
        )
        mesh.polygons.foreach_set(
            "use_smooth", np.array([len(f) == 4 for f in self.faces])
        )
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.collection.objects.link(obj)
        for (bone, w), ids in self.weights.items():
            group = obj.vertex_groups.get(bone) or obj.vertex_groups.new(name=bone)
            group.add(ids, w, "REPLACE")
        obj.parent = arm
        obj.modifiers.new(name="Skin", type="ARMATURE").object = arm


def build(directory, heavy=False):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.context.preferences.filepaths.save_version = 0
    name = "hauler" if heavy else "scout"
    # Colours are authored locally. The two meshes share no external resources.
    dark, metal, body, trim, accent, glass, light = range(7)
    materials = [
        paint("Carbon", "192737", 0.25, 0.44),
        paint("Socket", "557084", 0.71, 0.28),
        paint("Lacquer", "ED6426" if heavy else "058D97", 0.42, 0.32),
        paint("Porcelain", "E1CE99" if heavy else "E5F5E8", 0.15, 0.34),
        paint("Safety", "FFB527" if heavy else "FF7842", 0.23, 0.29),
        paint("Optics", "0B1828", 0.63, 0.23),
        paint("Signal", "8AF6FF" if heavy else "FFE991", 0.03, 0.22, 2.2),
    ]
    legx, thigh, shin, ankle = (
        (0.159, 0.276, 0.223, 0.105) if heavy else (0.116, 0.592, 0.552, 0.12)
    )
    width = 0.272 if heavy else 0.194
    g = 0.604 if heavy else 0.545
    hips = thigh + shin + ankle + 0.043
    yaw = -0.62 if heavy else 0.0
    # Convert design metres (Y up, +Z forward) to Blender world, with a turned bind pose.
    conv = np.array([[cos(yaw), 0, sin(yaw)], [sin(yaw), 0, -cos(yaw)], [0, 1, 0]])
    m = Shell(conv)
    V = lambda x, y, z: np.array([x, y, z], float)
    O = V(0, hips, 0)
    up = V(0, 1, 0)
    fwd = V(0, 0, 1)
    h = O + up * g
    ar = bpy.data.armatures.new(name + " bind")
    arm = bpy.data.objects.new(name + " rig", ar)
    bpy.context.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")

    def bone(key, p, q, parent=None):
        full = key if heavy or key == "Root" else "mixamorig:" + key
        b = ar.edit_bones.new(full)
        b.head = conv @ p
        b.tail = conv @ q
        b.roll = 1.7 * sin(len(ar.edit_bones) * 2.09) + (0.74 if heavy else -0.32)
        if parent:
            b.parent = ar.edit_bones[parent]
        return full

    root = bone("Root", V(0, 0, 0), V(0, 0, 0.15))
    pelvis = bone("Hips", O, O + up * 0.09, root)
    spine = bone("Spine", O + up * 0.09, O + up * g * 0.37, pelvis)
    mid = bone(
        "Chest" if heavy else "Spine1", O + up * g * 0.37, O + up * g * 0.55, spine
    )
    chest = bone("UpperChest" if heavy else "Spine2", O + up * g * 0.55, h, mid)
    neck = bone("Neck", h, h + 0.097 * up, chest)
    head = bone("Head", h + 0.097 * up, h + 0.30 * up, neck)

    # A stretch undersuit uses continuously blended weights across the spine.
    m.box(pelvis, dark, O, legx + 0.045, 0.098, 0.112)
    m.box(pelvis, body, O + up * 0.028, legx + 0.057, 0.064, 0.128)
    m.box(pelvis, metal, O + 0.03 * up + 0.126 * fwd, 0.062, 0.036, 0.013)
    m.box(pelvis, accent, O + 0.03 * up + 0.141 * fwd, 0.034, 0.016, 0.006)

    def spine_weights(t):
        z = 3 * t
        return {
            k: max(0.0, 1 - abs(z - j))
            for j, k in enumerate([pelvis, spine, mid, chest])
        }

    m.loft(
        spine_weights,
        dark,
        O + 0.048 * up,
        O + up * g * 0.70,
        [
            (t, width * (0.66 - 0.10 * sin(pi * t)), width * 0.51)
            for t in np.linspace(0, 1, 13)
        ],
        0.72,
    )
    for j in range(4):
        c = O + up * (0.114 + j * 0.045)
        m.box(
            spine if j < 2 else mid,
            metal if j == 0 else dark,
            c,
            width * 0.69,
            0.018,
            width * 0.55,
            0.73,
        )
    depth = 0.198 if heavy else 0.139
    m.loft(
        chest,
        body,
        O + up * g * 0.35,
        h + 0.047 * up,
        [
            (0, width * 0.63, depth * 0.72),
            (0.09, width * 0.77, depth * 0.92),
            (0.62, width * 1.01, depth),
            (0.84, width * 0.98, depth * 0.99),
            (0.98, width * 0.75, depth * 0.81),
            (1, width * 0.64, depth * 0.69),
        ],
        0.50,
    )
    m.box(
        chest,
        dark,
        h - depth * 0.73 * fwd - 0.127 * up,
        width * 0.82,
        0.182,
        depth * 0.68,
    )
    m.box(
        chest,
        trim,
        h - depth * 1.27 * fwd - 0.124 * up,
        width * 0.74,
        0.132,
        depth * 0.22,
    )
    for j in range(3):
        m.box(
            chest,
            dark,
            h - depth * 1.482 * fwd - (0.075 + 0.046 * j) * up,
            width * 0.52,
            0.009,
            0.012,
        )
    center = h - 0.119 * up + fwd * depth
    m.box(chest, trim, center, width * 0.70, 0.093, 0.022)
    m.box(chest, dark, center + fwd * 0.022, width * 0.59, 0.064, 0.016)
    for j in range(3):
        m.box(
            chest,
            light if j == 0 else accent,
            center + fwd * 0.039 + V((j - 1) * width * 0.28, 0, 0),
            width * 0.082,
            0.025,
            0.006,
        )
    m.sleeve(neck, metal, h - 0.01 * up, h + up * 0.16, 0.074 if heavy else 0.059, ex=1)
    m.sleeve(
        chest, dark, h + 0.017 * up, h + 0.063 * up, width * 0.63, width * 0.52, ex=0.87
    )

    # Different heads and instruments distinguish the two silhouettes.
    size = 0.182 if heavy else 0.136
    helmet = h + up * (0.207 if heavy else 0.217) + fwd * 0.018
    m.box(head, body if heavy else trim, helmet, size, 0.138, size * 0.89, 0.60)
    m.box(head, dark, helmet + fwd * size * 0.56, size * 0.959, 0.086, size * 0.56, 0.6)
    m.box(
        head, glass, helmet + fwd * size * 0.77, size * 0.889, 0.070, size * 0.40, 0.61
    )
    if heavy:
        for j in (-1, 1):
            loc = helmet + V(0.070 * j, 0.002, size * 1.147)
            for k, (r, mat) in enumerate(
                [(0.067, metal), (0.052, dark), (0.040, light)]
            ):
                m.sleeve(
                    head,
                    mat,
                    loc + fwd * (k * 0.014),
                    loc + fwd * (0.021 + k * 0.014),
                    r,
                    ex=1,
                    n=24,
                )
        m.box(
            head,
            accent,
            helmet + 0.103 * up + fwd * 0.035,
            size * 1.02,
            0.025,
            size * 1.06,
        )
        for j in (-1, 0, 1):
            m.box(
                head, metal, helmet + V(0.047 * j, 0.133, -0.016), 0.010, 0.013, 0.086
            )
    else:
        for j in (-1, 1):
            m.box(
                head,
                light,
                helmet + V(0.049 * j, 0.005, size * 1.149),
                0.013,
                0.033,
                0.007,
                0.84,
            )
        tip = helmet + V(-0.128, 0.242, -0.014)
        m.sleeve(head, dark, helmet + V(-0.091, 0.059, 0), tip, 0.008, ex=1.0)
        m.knob(head, accent, tip, 0.022)
        m.box(head, body, helmet + up * 0.128, 0.027, 0.014, 0.083)
    for j in (-1, 1):
        loc = helmet + V(j * size * 0.90, 0, -0.01)
        for k, (r, mat) in enumerate(
            [(0.087, dark), (0.064, body if not heavy else metal), (0.027, accent)]
        ):
            p = loc + V(j * 0.023 * k, 0, 0)
            m.sleeve(head, mat, p, p + V(j * 0.035, 0, 0), r, ex=1.0)

    for side, k in [("Left", 1.0), ("Right", -1.0)]:
        across = V(k, 0, 0)
        hip = V(k * legx, hips - 0.043, 0)
        knee = V(k * (legx + 0.009), ankle + shin, 0.016 if heavy else 0.031)
        foot = V(k * (legx + 0.014), ankle, 0)
        toeout = k * (0.13 if heavy else 0.076)
        front = V(sin(toeout), 0, cos(toeout))
        lateral = V(cos(toeout), 0, -sin(toeout))
        toe = foot + (0.149 if heavy else 0.175) * front - 0.067 * up
        thigh_b = bone(side + ("UpperLeg" if heavy else "UpLeg"), hip, knee, pelvis)
        shin_b = bone(side + ("LowerLeg" if heavy else "Leg"), knee, foot, thigh_b)
        shoe = bone(side + "Foot", foot, toe, shin_b)
        bone(side + ("Toes" if heavy else "ToeBase"), toe, toe + 0.069 * front, shoe)
        w = 0.098 if heavy else 0.075

        def plate(b, mat, p, q, start, end, r, d=1.0, taper=1.0, offset=0.0):
            v = q - p
            m.sleeve(
                b,
                mat,
                p + start * v + fwd * offset,
                p + end * v + fwd * offset,
                r,
                r * d,
                end=taper,
            )

        m.knob(thigh_b, metal, hip, w * 0.93)
        plate(thigh_b, dark, hip, knee, 0.03, 0.95, w * 0.77)
        plate(thigh_b, trim, hip, knee, 0.18, 0.84, w, 1.11, 0.86)
        plate(thigh_b, body, hip, knee, 0.65, 0.76, w * 0.96, 1.12)
        m.knob({thigh_b: 0.38, shin_b: 0.62}, dark, knee, w * 0.90)
        m.sleeve(
            shin_b,
            metal,
            knee - w * 0.87 * across,
            knee + w * 0.87 * across,
            w * 0.63,
            ex=1.0,
        )
        m.sleeve(
            shin_b,
            accent,
            knee + w * 0.84 * across,
            knee + w * 0.98 * across,
            w * 0.39,
            ex=1.0,
        )
        plate(shin_b, dark, knee, foot, 0.0, 0.98, w * 0.67)
        plate(shin_b, body, knee, foot, 0.14, 0.83, w * 1.07, 1.14, 0.74)
        plate(shin_b, trim, knee, foot, 0.21, 0.62, w * 0.49, 0.49, 0.79, 0.91 * w)
        plate(shin_b, metal, knee, foot, 0.76, 0.88, w * 0.88, 1.10)
        m.box(
            shin_b,
            body if heavy else trim,
            knee + fwd * w * 0.74,
            w * 0.81,
            w * 0.82,
            w * 0.43,
        )
        m.knob(shoe, dark, foot, w * 0.76)
        bottom = foot - up * ankle
        wide = 0.108 if heavy else 0.086
        deep = 0.168 if heavy else 0.168
        base = bottom + front * (0.050 if heavy else 0.062)
        # Flat outsole contact patch and turned toe boxes, with no helper colliders.
        m.box(shoe, dark, base + 0.024 * up, wide, 0.024, deep, 0.44, lateral)
        m.box(
            shoe,
            accent,
            base + 0.047 * up,
            wide * 0.99,
            0.010,
            deep * 0.98,
            0.45,
            lateral,
        )
        m.box(
            shoe,
            body,
            base + 0.078 * up,
            wide * 0.98,
            0.032,
            deep * 0.96,
            0.49,
            lateral,
        )
        m.box(
            shoe,
            metal if heavy else trim,
            base + 0.084 * up + 0.103 * front,
            wide,
            0.036,
            0.062,
            0.56,
            lateral,
        )
        m.box(shoe, dark, foot + 0.015 * up, wide * 0.87, 0.048, 0.085, 0.75, lateral)

        angle = 0.085 if heavy else 0.60
        direction = across * cos(angle) - up * sin(angle)
        arm_base = h + across * (width + (0.098 if heavy else 0.071)) - 0.034 * up
        elbow = arm_base + direction * (0.324 if heavy else 0.347)
        wrist = (
            elbow
            + direction * (0.275 if heavy else 0.308)
            + fwd * (0.032 if heavy else 0.048)
        )
        clavicle = bone(side + "Shoulder", h + across * 0.05, arm_base, chest)
        upper = bone(side + ("UpperArm" if heavy else "Arm"), arm_base, elbow, clavicle)
        lower = bone(
            side + ("LowerArm" if heavy else "ForeArm"),
            elbow,
            (elbow + wrist) * 0.5,
            upper,
        )
        helper = bone(side + "Twist", (elbow + wrist) * 0.5, wrist, lower)
        hand = bone(side + "Hand", wrist, wrist + direction * 0.126, helper)
        r = 0.105 if heavy else 0.073
        m.knob(upper, dark, arm_base, r * 1.10)

        def arm_part(b, mat, p, q, t0, t1, rad, taper=1.0, ex=0.63):
            axis = q - p
            m.sleeve(
                b,
                mat,
                p + t0 * axis,
                p + t1 * axis,
                rad,
                end=taper,
                ex=ex,
                hint=(0, 0, 1),
            )

        arm_part(upper, dark, arm_base, elbow, 0.02, 0.99, r * 0.68)
        arm_part(upper, trim, arm_base, elbow, 0.21, 0.82, r * 0.87, 0.85)
        arm_part(upper, body, arm_base, elbow, -0.12, 0.36, r * 1.22, 1.05)
        arm_part(upper, accent, arm_base, elbow, 0.25, 0.31, r * 1.31, 1.00)
        m.knob({lower: 0.66, upper: 0.34}, metal, elbow, r * 0.77)
        arm_part(lower, dark, elbow, wrist, 0.0, 1.0, r * 0.67)
        arm_part(lower, body, elbow, wrist, 0.14, 0.81, r * 1.06, 0.87)
        arm_part(helper, metal, elbow, wrist, 0.72, 0.90, r * 0.99, 0.94)
        arm_part(helper, accent, elbow, wrist, 0.80, 0.85, r * 1.01)
        m.knob(hand, dark, wrist, r * 0.61)
        m.box(hand, dark, wrist + direction * 0.068, r * 0.74, r * 0.76, r * 0.76, 0.63)
        arm_part(
            hand,
            trim if not heavy else body,
            wrist,
            wrist + direction * 0.13,
            0.18,
            0.85,
            r * 0.84,
        )
        for j in range(3):
            p = wrist + direction * 0.092 + fwd * (j - 1) * r * 0.44
            m.sleeve(
                hand,
                metal,
                p,
                p + direction * 0.062,
                r * 0.20,
                r * 0.31,
                hint=(0, 0, 1),
            )
        m.knob(hand, dark, wrist + direction * 0.057 + fwd * r * 0.77, r * 0.35)

    bpy.ops.object.mode_set(mode="OBJECT")
    m.finish(arm, name, materials)
    bpy.context.view_layer.update()
    directory = Path(directory).resolve()
    bpy.ops.wm.save_as_mainfile(
        filepath=str(directory / (name + ".blend")), compress=True, check_existing=False
    )
    bpy.ops.export_scene.gltf(
        filepath=str(directory / (name + ".glb")),
        export_format="GLB",
        export_animations=False,
        export_rest_position_armature=True,
        export_skins=True,
        export_all_influences=True,
    )
    from skin_roots import normalize

    normalize(directory / (name + ".glb"))
    return name
