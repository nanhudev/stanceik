"""Split locomotion from the pose; find a repeatable stride, if supported.

All alignment uses estimates available to the export process. Ground truth
never enters the seam search or the game exports.
"""

from dataclasses import replace
import json
import numpy as np
from scipy.spatial.transform import Rotation

from .export import glb
from .rig import continuous


def _events(time, contacts, loop=False):
    events = []
    for i, c in enumerate(contacts):
        if not i and not loop:
            continue
        if loop and i == len(time) - 1:
            continue
        prev = contacts[i - 1 if i else -2]
        for j, label in enumerate(("Left", "Right")):
            if c[j] and not prev[j]:
                events.append(dict(time_s=float(time[i]), foot=label))
    return events


def _range(rig, usable):
    """Look for two matching single supports with complementary swing in between."""
    c = rig.contacts
    t = rig.time
    if t[-1] < 0.68 or len(t) < 15:
        return None
    hop = max(1, int(round(0.09 / np.median(np.diff(t)))))
    pad = max(2, hop + 1)
    hip = rig.bones[0].position
    points = np.stack(
        [
            rig.bones[rig.indices[side + joint]].position - hip
            for side in ("Left", "Right")
            for joint in ("Knee", "Ankle", "Wrist", "Toe", "Elbow")
        ],
        1,
    )
    # Endpoints can be inside a support rather than exactly at impact.
    one = np.flatnonzero(c.sum(axis=1) == 1)
    good = one[(one >= pad) & (one < len(t) - pad)]
    strike = np.diff(c.astype(int), axis=0, prepend=c[:1]) > 0
    counts = np.cumsum(strike, axis=0)
    bad = np.cumsum(~usable)
    best = None
    for a in good:
        lo, hi = np.searchsorted(good, [a + 1, np.searchsorted(t, t[a] + 1.95)])
        end = good[lo:hi]
        end = end[
            (t[end] - t[a] >= 0.46)
            & (c[end] == c[a]).all(1)
            & ((counts[end] - counts[a]) == 1).all(1)
        ]
        if not end.size:
            continue
        end = end[(bad[end] - bad[a] <= (end - a) * 0.25) & usable[end] & usable[a]]
        if not end.size:
            continue
        side = int(c[a, 1])
        foot = rig.bones[rig.indices[("Left", "Right")[side] + "Toe"]].position
        delta = (foot[end] - foot[a]).copy()
        delta[:, 1] = 0
        dist = np.linalg.norm(delta, axis=1)
        # No cyclic export for shuffling in place, non-recurrent, or highly curved takes.
        travel = np.linalg.norm((hip[end] - hip[a]) - delta, axis=1)
        pose = np.sqrt(((points[a] - points[end]) ** 2).sum(2).mean(1))
        velocity = (points[a + hop] - points[a - hop]) - (
            points[end + hop] - points[end - hop]
        )
        mismatch = np.sqrt(np.mean(np.sum(velocity**2, axis=2), axis=1))
        angles = np.mean(
            [
                1.0 - np.minimum(1.0, np.abs(b.local[end] @ b.local[a]))
                for b in rig.bones
            ],
            0,
        )
        contact = np.mean(
            [np.logical_xor(c[a + k], c[end + k]).mean(axis=1) for k in (-hop, hop)], 0
        )
        scores = pose + 0.42 * mismatch + 0.5 * travel + 1.5 * angles + 0.08 * contact
        for i, b in enumerate(end):
            if (
                dist[i] < 0.18
                or travel[i] > 0.18
                or pose[i] > 0.185
                or angles[i] > 0.085
            ):
                continue
            if best is not None and best[0] <= scores[i]:
                continue
            if b - a < 8:
                continue
            if not np.all(c[a - 1 : a + 2, side]) or not np.all(c[b - 1 : b + 2, side]):
                continue
            direction = delta[i] / dist[i]
            drift = hip[a : b + 1] - hip[a]
            drift[:, 1] = 0.0
            lateral = drift - (drift @ direction)[:, None] * direction
            if np.max(np.linalg.norm(lateral, axis=1)) > max(0.18, dist[i] * 0.32):
                continue
            best = float(scores[i]), int(a), int(b), delta[i], float(pose[i])
    return best


def _rebuild(rig, time, root, quats, contacts):
    bones = []
    for b, q in zip(rig.bones, quats):
        w = Rotation.from_quat(q).as_matrix()
        pos = root
        if b.parent >= 0:
            par = bones[b.parent]
            w = par.world @ w
            pos = par.position + par.world @ b.offset
        bones.append(replace(b, world=w, position=pos, local=q))
    return replace(rig, time=time, bones=bones, contacts=contacts)


def _cycle(rig, match):
    score, a, b, delta, pose = match
    t = rig.time
    time = t[a : b + 1] - t[a]
    w = min(
        a,
        len(t) - b - 1,
        max(2, int(np.rint(0.112 / np.median(np.diff(t))))),
        (b - a) // 4,
    )
    # Align two local neighbourhoods on the planted sole. Each output sample
    # in the overlap is evaluated exactly once, including the shared endpoint.
    k = np.arange(-w, w + 1)
    beta = (k / w + 1.0) * 0.5
    beta = (beta**3 * (10.0 - 15.0 * beta + 6.0 * beta**2))[:, None]
    d = np.mod(k, b - a)
    src = rig.bones[0].position
    x = src[a : b + 1].copy()
    x[d] = (
        (src[b + k] - delta) * (1.0 - beta)
        + src[a + k] * beta
        + (k < 0)[:, None] * delta
    )
    x[-1] = x[0] + delta
    x[:, [0, 2]] -= x[0, [0, 2]]
    qs = []
    for bone in rig.bones:
        q = bone.local
        part = q[a : b + 1].copy()
        l, r = Rotation.from_quat(q[b + k]), Rotation.from_quat(q[a + k])
        blended = l * Rotation.from_rotvec((l.inv() * r).as_rotvec() * beta)
        part[d] = blended.as_quat()
        part[-1] = part[0]
        qs.append(continuous(Rotation.from_quat(part).as_matrix()))
    result = _rebuild(rig, time, x, qs, rig.contacts[a : b + 1])
    # Project only residual sole intersections introduced by the quaternion blend.
    markers = np.stack(
        [b.position for b in result.bones if b.name.endswith(("Heel", "Toe"))], 1
    )
    lift = np.maximum(0.0, -markers[:, :, 1].min(axis=1))
    for bone in result.bones:
        bone.position[:, 1] += lift
    return (
        result,
        delta,
        dict(
            source_frames=[a, b],
            overlap_samples=w,
            pose_error_before_m=pose,
            max_lift_m=float(lift.max()),
            matching_cost=score,
        ),
    )


def _pair(rig, folder, label, flat_label, *, cycle=False, info=None, leg_keys=None):
    x = rig.bones[0].position
    t = rig.time
    path = x.copy()
    path[:, 1] = 0
    path -= path[0]
    delta = path[-1].copy()
    if cycle:
        path = (t / t[-1])[:, None] * delta
    local = x - path
    body = replace(rig, bones=[replace(rig.bones[0], position=local), *rig.bones[1:]])
    meta = {
        "loop": cycle,
        "duration_s": float(t[-1]),
        "step_events": _events(t, rig.contacts, cycle),
        "displacement_m": delta.tolist(),
        "mean_velocity_m_s": (delta / t[-1]).tolist(),
        "root_bone": "Root",
        "hips_bone": "Hips",
        "up_axis": "Y",
        **(info or {}),
    }
    if cycle:
        meta["seam_position_m"] = float(np.linalg.norm(local[-1] - local[0]))
        meta["seam_angle_deg"] = max(
            float(
                np.rad2deg(
                    (
                        Rotation.from_quat(b.local[-1])
                        * Rotation.from_quat(b.local[0]).inv()
                    ).magnitude()
                )
            )
            for b in rig.bones
        )
        meta["contacts"] = rig.contacts.astype(int).tolist()
        meta["times"] = t.tolist()
    for name, offset in [(label, path), (flat_label, np.zeros_like(path))]:
        data = glb(
            body,
            root_motion=offset,
            leg_keys=leg_keys,
            clip=name,
            metadata={**meta, "in_place": name == flat_label},
        )
        (folder / (name + ".glb")).write_bytes(data)
    return meta


def game_export(rig, folder, usable=None, *, leg_keys=None):
    if usable is None:
        usable = np.ones(len(rig.time), bool)
    full = _pair(rig, folder, "root", "inplace", leg_keys=leg_keys)
    game = {"format": "stanceik/game/1", "full": full, "stride": None}
    match = _range(rig, usable)
    if match is not None:
        cycle, _, extra = _cycle(rig, match)
        loop_keys = None
        if leg_keys is not None:
            from .subframes import rotations

            loop_keys = rotations(cycle)
        game["stride"] = _pair(
            cycle, folder, "cycle", "loop", cycle=True, info=extra, leg_keys=loop_keys
        )
    (folder / "game.json").write_text(
        json.dumps(game, allow_nan=False, indent=2) + "\n"
    )
    return game
