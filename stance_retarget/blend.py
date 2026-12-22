"""Trusted local Blender armature import. Executed in a fresh background process."""

from __future__ import annotations
from pathlib import Path
from tempfile import TemporaryDirectory

from .gltf import Asset


def load_blend(path, armature_name=None):
    try:
        import bpy
    except ImportError as exc:
        raise ValueError("Use the Blender CLI bridge for .blend targets") from exc
    if (
        not bpy.app.background
        or bpy.context.preferences.filepaths.use_scripts_auto_execute
    ):
        raise ValueError(
            "Run Blender with --background --factory-startup --disable-autoexec"
        )
    bpy.ops.wm.open_mainfile(
        filepath=str(Path(path).resolve()), load_ui=False, use_scripts=False
    )
    scene = bpy.context.scene
    candidates = [
        o
        for o in scene.objects
        if o.type == "ARMATURE" and (not armature_name or o.name == armature_name)
    ]
    if len(candidates) != 1:
        raise ValueError(
            "Select one scene armature with --armature. Found "
            + str([o.name for o in candidates])
        )
    armature = candidates[0]
    meshes = [
        o
        for o in scene.objects
        if o.type == "MESH"
        and any(m.type == "ARMATURE" and m.object == armature for m in o.modifiers)
    ]
    if not meshes:
        raise ValueError("Armature needs a bound mesh with an Armature modifier")
    if bpy.data.libraries:
        raise ValueError("Make linked Blender data local before export")
    armature.data.pose_position = "REST"
    bpy.ops.object.select_all(action="DESELECT")
    for obj in [armature, *meshes]:
        obj.hide_set(False)
        obj.hide_select = False
        obj.hide_viewport = False
        obj.select_set(True)
    bpy.context.view_layer.objects.active = armature
    bpy.context.view_layer.update()
    with TemporaryDirectory(prefix="bind-") as tmp:
        glb = Path(tmp) / "character.glb"
        status = bpy.ops.export_scene.gltf(
            filepath=str(glb),
            export_format="GLB",
            use_selection=True,
            export_animations=False,
            export_current_frame=False,
            export_rest_position_armature=True,
            export_apply=False,
            export_def_bones=False,
            export_yup=True,
            export_skins=True,
            export_all_influences=True,
        )
        if "FINISHED" not in status:
            raise ValueError("Blender could not export selected armature")
        return Asset.read(glb)


def target_asset(path, armature=None):
    return (
        load_blend(path, armature)
        if Path(path).suffix.lower() == ".blend"
        else Asset.read(path)
    )
