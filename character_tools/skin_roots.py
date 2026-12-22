"""Normalize the two generated fixtures after Blender glTF export."""

from stance_retarget.gltf import Asset


def normalize(path):
    asset = Asset.read(path)
    doc = asset.doc
    scene = doc["scenes"][doc.get("scene", 0)]
    for idx in list(scene["nodes"]):
        root = doc["nodes"][idx]
        if set(root) - {"children", "name"}:
            continue
        for child in list(root.get("children", [])):
            mesh = doc["nodes"][child]
            if "skin" not in mesh:
                continue
            # Identity armature container only. All joint globals stay untouched.
            assert len(root["children"]) >= 2
            root["children"].remove(child)
            scene["nodes"].append(child)
    path.write_bytes(asset.as_glb())
