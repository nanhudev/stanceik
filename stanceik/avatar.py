"""An original parametric, clothed training figure. No third-party assets."""

import numpy as np


def avatar(rig, palette="ocean"):
    bones = rig.indices
    rest = {b.name: b.rest for b in rig.bones}
    scale = float(np.clip((rest["Chest"][1] - rest["LeftAnkle"][1]) / 1.42, 0.55, 1.6))
    parts = []
    skin, shadow, hair = "bd805d", "854732", "211d22"
    if palette == "ember":
        jacket, trim, pants, detail, shoe = (
            "de4922",
            "ffab4f",
            "1d2536",
            "fef3cc",
            "f8f4e1",
        )
    else:
        jacket, trim, pants, detail, shoe = (
            "218787",
            "6cf1ca",
            "1d2d40",
            "cde3d6",
            "f0f7eb",
        )
    dark = "162128"
    mid = "33495b"

    def part(bone, points, faces, color):
        pts = np.asarray(points, float) * scale + rest[bone]
        tri = np.asarray(faces, np.int32)
        corners = pts[tri]
        cross = np.cross(corners[:, 1] - corners[:, 0], corners[:, 2] - corners[:, 0])
        if (cross * (corners.mean(axis=1) - pts.mean(axis=0))).sum() < 0:
            tri = tri[:, ::-1]
            cross = -cross
        normals = np.zeros_like(pts)
        for k in range(3):
            np.add.at(normals, tri[:, k], cross)
        normals /= np.maximum(np.linalg.norm(normals, axis=1, keepdims=True), 1e-20)
        color = np.array(list(bytes.fromhex(color))) / 255.0
        linear = np.where(
            color > 0.04045, ((color + 0.055) / 1.055) ** 2.4, color / 12.92
        )
        parts.append(
            (
                pts,
                tri,
                normals,
                np.broadcast_to(linear, pts.shape),
                np.full(len(pts), bones[bone]),
            )
        )

    def rings(bone, sections, color, axis=1, sign=1, origin=(0, 0, 0), n=18):
        # Sections give axial coordinate, two radii, and optional centre offsets.
        pts = []
        faces = []
        th = np.arange(n) * (2 * np.pi / n)
        for j, ring in enumerate(sections):
            h, a, b, dx, dz = (*ring, *([0.0] * (5 - len(ring))))
            row = np.empty((n, 3))
            row[:, axis] = sign * h
            i, k = [v for v in range(3) if v != axis]
            row[:, i] = dx + a * np.cos(th)
            row[:, k] = dz + b * np.sin(th)
            pts.extend(row + origin)
            if j:
                for ix in range(n):
                    s = (j - 1) * n + ix
                    t = (j - 1) * n + (ix + 1) % n
                    faces.extend([(s, t, t + n), (s, t + n, s + n)])
        end = (len(sections) - 1) * n
        for k in range(1, n - 1):
            faces.append((0, k + 1, k))
            faces.append((end, end + k, end + k + 1))
        part(bone, pts, faces, color)

    def oval(bone, center, rad, color, n=16):
        rings(
            bone,
            [
                (rad[1] * np.sin(a), rad[0] * np.cos(a), rad[2] * np.cos(a))
                for a in np.linspace(-1.52, 1.52, 10)
            ],
            color,
            origin=center,
            n=n,
        )

    def span(bone, child):
        return float(np.linalg.norm(rest[child] - rest[bone]) / scale)

    def band(bone, h, w, r, color, **params):
        rings(bone, [(h, w, r), (h + 0.014, w, r)], color, **params)

    width = np.clip(abs(rest["LeftHip"][0]) / scale, 0.07, 0.136)
    upper = np.clip(abs(rest["LeftShoulder"][0]) / scale, 0.15, 0.245)
    waist = rest["Spine"][1] / scale
    chest = (rest["Chest"][1] - rest["Spine"][1]) / scale
    shoulder = span("Chest", "Neck")
    neck = span("Neck", "Head")
    # A track jacket, overlapping hem, collar and shoulder yoke track the torso.
    oval("Hips", (0, 0.007, -0.012), (width + 0.081, 0.124, 0.128), pants)
    rings(
        "Hips",
        [
            (-0.025, width + 0.083, 0.129, 0, -0.004),
            (0.08, 0.167, 0.112),
            (0.125, 0.162, 0.107),
        ],
        pants,
    )
    rings(
        "Hips",
        [
            (0.073, 0.174, 0.122),
            (0.099, 0.18, 0.123),
            (0.15, 0.169, 0.116),
            (waist * 0.92, 0.159, 0.108),
            (waist + 0.062, 0.163, 0.108),
        ],
        jacket,
    )
    band("Hips", 0.08, 0.18, 0.124, trim)
    rings(
        "Spine",
        [
            (-0.061, 0.169, 0.115),
            (0.026, 0.167, 0.112, 0, 0.006),
            (chest * 0.54, upper + 0.007, 0.133, 0, 0.012),
            (chest * 0.87, upper + 0.027, 0.135, 0, 0.003),
            (chest + 0.004, upper + 0.018, 0.111),
            (chest + 0.043, 0.11, 0.092),
            (chest + 0.051, 0.074, 0.064),
        ],
        jacket,
        n=26,
    )
    oval("Spine", (0.086, chest * 0.63, 0.136), (0.029, 0.006, 0.004), detail)
    rings(
        "Chest",
        [(-0.034, 0.086, 0.078), (0.022, 0.092, 0.09), (shoulder * 0.89, 0.092, 0.087)],
        trim,
    )
    rings(
        "Neck",
        [(-0.041, 0.065, 0.065), (0.01, 0.06, 0.06), (neck * 0.89, 0.057, 0.061)],
        skin,
    )
    # Distinct cap, shaded visor and simplified facial features on an adult mannequin.
    rings(
        "Head",
        [
            (-0.098, 0.036, 0.053, 0, 0.034),
            (-0.084, 0.057, 0.071, 0, 0.018),
            (-0.046, 0.073, 0.087, 0, 0.01),
            (0.004, 0.085, 0.101),
            (0.052, 0.082, 0.097),
            (0.086, 0.065, 0.075),
            (0.105, 0.037, 0.047),
        ],
        skin,
        n=24,
    )
    oval("Head", (0, -0.018, 0.092), (0.015, 0.024, 0.025), skin)
    oval("Head", (0, -0.054, 0.094), (0.023, 0.003, 0.003), shadow)
    oval("Head", (0, 0.015, -0.034), (0.087, 0.095, 0.083), hair)
    for sign in (-1, 1):
        oval("Head", (0.08 * sign, -0.013, -0.001), (0.015, 0.025, 0.017), skin)
        oval("Head", (0.035 * sign, 0.012, 0.093), (0.011, 0.004, 0.006), hair)
    rings(
        "Head",
        [
            (0.029, 0.094, 0.111),
            (0.052, 0.095, 0.114),
            (0.099, 0.079, 0.094),
            (0.126, 0.045, 0.061),
            (0.13, 0.016, 0.029),
        ],
        pants,
        n=22,
    )
    oval("Head", (0, 0.041, 0.108), (0.09, 0.011, 0.079), pants)
    oval("Head", (0, 0.08, 0.108), (0.009, 0.015, 0.004), trim)

    for side, s in [("Left", 1), ("Right", -1)]:
        a, b, c = [side + k for k in ("Shoulder", "Elbow", "Wrist")]
        th, sh, ank = [side + k for k in ("Hip", "Knee", "Ankle")]
        length = span(a, b)
        fore = span(b, c)
        oval(a, (0, 0, 0), (0.087, 0.082, 0.091), jacket)
        rings(
            a,
            [
                (0.002, 0.069, 0.071),
                (0.067, 0.074, 0.072),
                (0.143, 0.065, 0.068),
                (0.67 * length, 0.063, 0.064),
                (0.73 * length, 0.064, 0.066),
            ],
            jacket,
            axis=0,
            sign=s,
        )
        band(a, 0.67 * length, 0.067, 0.068, trim, axis=0, sign=s)
        rings(
            a,
            [
                (length * 0.56, 0.053, 0.057),
                (length * 0.75, 0.054, 0.055),
                (length, 0.043, 0.043),
            ],
            skin,
            axis=0,
            sign=s,
        )
        oval(b, (0, 0, 0), (0.048, 0.046, 0.045), skin)
        rings(
            b,
            [
                (0, 0.043, 0.044),
                (0.26 * fore, 0.049, 0.048),
                (0.59 * fore, 0.041, 0.042),
                (0.96 * fore, 0.029, 0.033),
                (fore + 0.008, 0.028, 0.031),
            ],
            skin,
            axis=0,
            sign=s,
        )
        if s == 1:
            band(b, fore * 0.81, 0.039, 0.039, dark, axis=0)
            oval(b, (fore * 0.845, 0, 0.039), (0.022, 0.02, 0.009), dark)
            oval(b, (fore * 0.845, 0, 0.047), (0.014, 0.014, 0.002), trim)
        oval(c, (s * 0.049, 0.0, 0.0), (0.081, 0.033, 0.046), skin)
        oval(c, (s * 0.047, -0.006, 0.038), (0.045, 0.02, 0.024), skin)
        # Tapered warm-up trousers. Distinct knee construction maintains leg readability.
        femur = span(th, sh)
        tibia = span(sh, ank)
        oval(th, (0, -0.032, 0), (0.091, 0.091, 0.103), pants)
        rings(
            th,
            [
                (0, 0.087, 0.105),
                (0.25 * femur, 0.093, 0.109),
                (0.55 * femur, 0.078, 0.092),
                (0.83 * femur, 0.063, 0.068),
                (femur, 0.057, 0.061),
            ],
            pants,
            sign=-1,
        )
        band(th, femur * 0.52, 0.083, 0.096, mid, sign=-1)
        oval(sh, (0, 0, 0), (0.059, 0.066, 0.066), pants)
        rings(
            sh,
            [
                (0, 0.056, 0.06),
                (0.27 * tibia, 0.062, 0.074, 0, -0.011),
                (0.49 * tibia, 0.056, 0.063, 0, -0.01),
                (0.8 * tibia, 0.041, 0.045),
                (0.9 * tibia, 0.044, 0.047),
            ],
            pants,
            sign=-1,
        )
        band(sh, tibia * 0.838, 0.045, 0.049, mid, sign=-1)
        rings(
            sh, [(0.88 * tibia, 0.039, 0.043), (tibia, 0.034, 0.039)], detail, sign=-1
        )
        # Derive the sole plane from the calibrated toe and heel contacts.
        heel = (rest[side + "Heel"] - rest[ank]) / scale
        toe = (rest[side + "Toe"] - rest[ank]) / scale
        sole = heel[1]
        z0, z1 = heel[2] - 0.017, toe[2] + 0.03
        length = z1 - z0
        rings(
            ank,
            [
                (z0, 0.038, 0.012, 0, sole + 0.016),
                (z0 + 0.021, 0.051, 0.017, 0, sole + 0.017),
                (z0 + 0.70 * length, 0.058, 0.017, 0, sole + 0.017),
                (z1 - 0.017, 0.05, 0.015, 0, sole + 0.018),
                (z1, 0.027, 0.01, 0, sole + 0.024),
            ],
            shoe,
            axis=2,
        )
        rings(
            ank,
            [
                (z0 + 0.007, 0.036, 0.035, 0, sole + 0.054),
                (0.005, 0.052, 0.05, 0, sole + 0.069),
                (z0 + 0.56 * length, 0.055, 0.039, 0, sole + 0.056),
                (z1 - 0.05, 0.055, 0.023, 0, sole + 0.044),
                (z1 - 0.005, 0.032, 0.015, 0, sole + 0.039),
            ],
            mid,
            axis=2,
        )
        oval(
            ank,
            (s * 0.05, sole + 0.056, z0 + length * 0.57),
            (0.011, 0.009, 0.06),
            trim,
            n=10,
        )

    columns = []
    off = 0
    for pts, f, n, col, b in parts:
        columns.append((pts, f + off, n, col, b))
        off += len(pts)
    v, f, n, col, b = [np.concatenate(column) for column in zip(*columns)]
    return v, f, n, col, b
