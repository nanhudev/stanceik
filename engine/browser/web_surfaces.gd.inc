# Combine equal finishes using vertex albedo. Preserve all positions and unique normals.
func mesh() -> ArrayMesh:
    var result := ArrayMesh.new()
    var groups := {}
    for key in batches:
        var finish := material(key)
        var kind := String(key) if finish.emission_enabled else str(finish.metallic)
        if not groups.has(kind):
            groups[kind] = []
        groups[kind].append(key)
    for kind in groups:
        var verts := PackedVector3Array()
        var norms := PackedVector3Array()
        var colors := PackedColorArray()
        var surface := material(groups[kind][0]).duplicate() as StandardMaterial3D
        surface.shading_mode = BaseMaterial3D.SHADING_MODE_PER_VERTEX
        surface.vertex_color_use_as_albedo = true
        surface.vertex_color_is_srgb = true
        surface.albedo_color = Color.WHITE
        for key in groups[kind]:
            var batch: Batch = batches[key]
            var tint := PackedColorArray()
            tint.resize(batch.verts.size())
            tint.fill(Color(key))
            verts.append_array(batch.verts)
            norms.append_array(batch.normals)
            colors.append_array(tint)
        var arrays := []
        arrays.resize(Mesh.ARRAY_MAX)
        arrays[Mesh.ARRAY_VERTEX] = verts
        arrays[Mesh.ARRAY_NORMAL] = norms
        arrays[Mesh.ARRAY_COLOR] = colors
        if verts.size()>512:
            var tool := SurfaceTool.new()
            tool.create_from_arrays(arrays, Mesh.PRIMITIVE_TRIANGLES)
            tool.index()
            arrays = tool.commit_to_arrays()
        result.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, arrays)
        result.surface_set_material(result.get_surface_count()-1, surface)
    return result
