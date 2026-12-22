"""Independent CPU layout preview from tools/scene.gd. Run inside Blender in background."""

import json
import math
import sys
from pathlib import Path

import bpy
import numpy as np
from mathutils import Matrix

TMP = Path(__file__).resolve().parents[1] / ".local"
args = sys.argv[sys.argv.index("--") + 1 :]
name = Path(args[0]).name
frame = json.loads((TMP / (name + ".json")).read_text())
data = (TMP / (name + ".mesh")).read_bytes()
bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene
scene.render.engine = "CYCLES"
scene.cycles.samples = int(args[1]) if len(args) > 1 else 8
scene.cycles.device = "CPU"
scene.cycles.max_bounces = 1
scene.cycles.use_denoising = True
scene.cycles.use_adaptive_sampling = False
scene.cycles.seed = 24
scene.render.resolution_x = int(frame["w"])
scene.render.resolution_y = int(frame["h"])
scene.render.resolution_percentage = 100
scene.render.image_settings.file_format = "PNG"
scene.render.film_transparent = False
scene.view_settings.view_transform = "Standard"
scene.view_settings.exposure = -0.13
scene.world = bpy.data.worlds.new("Sea")
scene.world.use_nodes = True
ambient = scene.world.node_tree.nodes.get("Background")
ambient.inputs[0].default_value = (0.72, 0.89, 1.0, 1.0)
ambient.inputs[1].default_value = 0.7
# X stays right, Y becomes up, Z becomes -Y.
coord = Matrix(((1, 0, 0, 0), (0, 0, -1, 0), (0, 1, 0, 0), (0, 0, 0, 1)))
materials = {}


def mat4(cols):
    return (
        coord @ Matrix(cols).transposed().to_4x4()
        if len(cols) == 3
        else coord
        @ Matrix([[*v, 1 if i == 3 else 0] for i, v in enumerate(cols)]).transposed()
    )


def rgb(srgb):
    return tuple(
        (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4) for c in srgb
    )


def material(info):
    tag = info["name"]
    if tag in materials:
        return materials[tag]
    mat = bpy.data.materials.new(tag)
    mat.use_nodes = True
    nodes = mat.node_tree.nodes
    bsdf = nodes.get("Principled BSDF")
    bsdf.inputs["Base Color"].default_value = (*rgb(info["albedo"]), 1.0)
    if info["colors"]:
        attr = nodes.new("ShaderNodeVertexColor")
        attr.layer_name = "Color"
        mat.node_tree.links.new(attr.outputs["Color"], bsdf.inputs["Base Color"])
    bsdf.inputs["Roughness"].default_value = info["rough"]
    bsdf.inputs["Metallic"].default_value = info["metalness"]
    bsdf.inputs["Emission Color"].default_value = (*rgb(info["emission"]), 1.0)
    bsdf.inputs["Emission Strength"].default_value = info["glow"]
    materials[tag] = mat
    return mat


def add(label, data_block):
    obj = bpy.data.objects.new(label, data_block)
    scene.collection.objects.link(obj)
    return obj


for s in frame["materials"]:
    count = int(s["n"])
    offset = int(s["offset"])
    idx = int(s["indices"])
    raw = np.frombuffer(data, np.float32, count * 3, offset).reshape(-1, 3)
    vertices = raw[:, [0, 2, 1]].copy()
    vertices[:, 1] *= -1.0
    offset += 12 * count
    faces = (
        np.frombuffer(data, np.int32, idx, offset)
        if idx
        else np.arange(count, dtype=np.int32)
    )
    faces = faces.reshape(-1, 3)[:, ::-1]
    mesh = bpy.data.meshes.new(s["node"])
    mesh.from_pydata(vertices.tolist(), [], faces.tolist())
    mesh.materials.append(material(s))
    if s["colors"]:
        colors = np.frombuffer(data, np.float32, count * 4, offset + idx * 4)
        attr = mesh.color_attributes.new("Color", "FLOAT_COLOR", "POINT")
        attr.data.foreach_set("color", colors)
    mesh.update()
    obj = add(s["node"], mesh)
    obj.visible_shadow = s["shadow"]
for l in frame["lights"]:
    light = bpy.data.lights.new("Light", "SUN")
    light.color = rgb(l["rgb"])
    light.energy = 1.7 * l["power"]
    light.angle = math.radians(1.2)
    light.use_shadow = l["shadow"]
    add("Sun", light).matrix_world = mat4(l["matrix"])
cam = bpy.data.cameras.new("Arena")
cam.sensor_fit = "VERTICAL"
cam.sensor_height = 24
cam.lens = 0.5 * cam.sensor_height / math.tan(0.5 * math.radians(frame["fov"]))
scene.camera = add("Camera", cam)
scene.camera.matrix_world = mat4(frame["camera"])
scene.render.filepath = str(TMP / (name + ".world.png"))
bpy.ops.render.render(write_still=True)
