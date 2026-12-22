"""Render the two retargeted example GLBs together in a plain studio, using CPU Cycles."""

from pathlib import Path
import sys
from math import atan2, radians

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path[:0] = [
    str(Path(__file__).resolve().parent),
    str(Path(__file__).resolve().parents[1]),
]
from blender_audit import empty, import_pair


def studio(folder, frame=62, width=1200, samples=12, video=0):
    scene = empty()
    scene.name = "Walking rigs"
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.render.resolution_x = width
    scene.render.resolution_y = 2 * round(width * 0.36)
    scene.render.resolution_percentage = 100
    scene.cycles.samples = samples
    scene.cycles.use_denoising = True
    scene.cycles.max_bounces = 4
    scene.render.image_settings.file_format = "PNG"
    scene.view_settings.view_transform = "AgX"
    scene.view_settings.look = "AgX - Medium High Contrast"
    scene.world = bpy.data.worlds.new("Studio skylight")
    scene.world.use_nodes = True
    sky = scene.world.node_tree.nodes["Background"]
    sky.inputs[0].default_value = (0.55, 0.68, 0.88, 1)
    sky.inputs[1].default_value = 0.47
    scene.frame_set(frame)
    for name, x, y, facing, prefix in [
        ("scout", -0.725, 0.10, 24, "mixamorig:"),
        ("hauler", 0.70, -0.17, -28, ""),
    ]:
        arm, obj = import_pair(folder / (name + "_walk.glb"))
        # Track the two horizontal paths with separate studio offsets. No
        # edits to the imported armature action or the characters' vertical motion.
        last = round(arm.animation_data.action.frame_range[1])
        points = []
        for key in range(last + 1):
            scene.frame_set(key)
            points.append(
                tuple(arm.matrix_world @ arm.pose.bones[prefix + "Hips"].head)
            )
        points = np.asarray(points)
        direction = points[-1] - points[0]
        angle = radians(facing) - atan2(direction[0], -direction[1])
        carrier = bpy.data.objects.new(name + " framing", None)
        scene.collection.objects.link(carrier)
        carrier.rotation_euler.z = angle
        arm.parent = carrier
        indices = np.arange(len(points))
        for key in indices.tolist() if video else [frame]:
            # Local linear regression follows turns without removing hip sway.
            t = indices - key
            w = np.exp(-0.5 * (t / 6.0) ** 2)
            basis = np.stack([np.ones(len(t)), t], axis=1)
            pos = np.linalg.lstsq(basis * w[:, None], points * w[:, None], rcond=None)[
                0
            ][0]
            carrier.location = Vector((x, y, 0)) - Matrix.Rotation(
                angle, 3, "Z"
            ) @ Vector((pos[0], pos[1], 0))
            if video:
                carrier.keyframe_insert(data_path="location", frame=key)
        scene.frame_set(frame)
    bpy.ops.mesh.primitive_plane_add(size=200, location=(0, 0, -0.0003))
    ground = bpy.context.object
    mat = bpy.data.materials.new("Powder blue sweep")
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (0.255, 0.339, 0.432, 1)
    bsdf.inputs["Roughness"].default_value = 0.84
    ground.data.materials.append(mat)

    def aim(obj, target):
        obj.rotation_euler = (
            (Vector(target) - obj.location).to_track_quat("-Z", "Y").to_euler()
        )

    for label, pos, size, power, color in [
        ("Key", (-3.4, -4.1, 5.6), 3.5, 680, (1, 0.91, 0.76)),
        ("Edge", (2.2, 2.6, 4.4), 2.3, 820, (0.70, 0.89, 1.0)),
        ("Fill", (3.5, -3, 2.8), 3.0, 275, (0.85, 0.94, 1.0)),
    ]:
        bpy.ops.object.light_add(type="AREA", location=pos)
        lamp = bpy.context.object
        lamp.name = label
        lamp.data.shape = "DISK"
        lamp.data.size = size
        lamp.data.energy = power
        lamp.data.color = color
        aim(lamp, (0, 0, 1.1))
    bpy.ops.object.camera_add(location=(0, -8, 3.05))
    cam = bpy.context.object
    cam.data.type = "ORTHO"
    cam.data.ortho_scale = 3.94
    aim(cam, (0.025, 0, 1.114))
    scene.camera = cam
    if video:
        scene.frame_start = 0
        scene.frame_end = last if video == 1 else min(video - 1, last)
        scene.render.filepath = str(folder / "preview.mp4")
        scene.render.use_file_extension = False
        scene.render.image_settings.media_type = "VIDEO"
        scene.render.image_settings.file_format = "FFMPEG"
        scene.render.ffmpeg.format = "MPEG4"
        scene.render.ffmpeg.codec = "H264"
        scene.render.ffmpeg.constant_rate_factor = "HIGH"
        scene.render.ffmpeg.audio_codec = "NONE"
        bpy.ops.render.render(animation=True)
    else:
        scene.render.filepath = str(folder / "preview.png")
        bpy.ops.render.render(write_still=True)


if __name__ == "__main__":
    args = sys.argv[sys.argv.index("--") + 1 :]
    studio(Path(args[0]).resolve(), *map(int, args[1:]))
