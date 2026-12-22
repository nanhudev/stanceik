extends SceneTree
## Export a measured frame for independent offline CPU inspection when headless uses Dummy.
## No replacement motion or substitute camera is used.

const Arena = preload("res://src/arena.gd")
const DrawList = preload("res://tools/draw_list.gd")
var data: FileAccess
var surfaces := []
var verts := 0
var tris := 0


func _initialize():
    call_deferred("run")


func skin_matrices(node: MeshInstance3D) -> Array[Transform3D]:
    var matrices: Array[Transform3D] = []
    if node.skin:
        var skin := node.skin
        var skel := node.get_node(node.skeleton) as Skeleton3D
        for slot in skin.get_bind_count():
            var bone := skin.get_bind_bone(slot)
            if bone < 0:
                bone = skel.find_bone(skin.get_bind_name(slot))
            matrices.append(skel.global_transform*skel.get_bone_global_pose(bone)*skin.get_bind_pose(slot))
    return matrices


func capture(node: MeshInstance3D) -> void:
    if not node.is_visible_in_tree() or not node.mesh:
        return
    var joints := skin_matrices(node)
    for i in node.mesh.get_surface_count():
        var arr := node.mesh.surface_get_arrays(i)
        var positions: PackedVector3Array = arr[Mesh.ARRAY_VERTEX]
        if not joints.is_empty():
            var weights: PackedFloat32Array = arr[Mesh.ARRAY_WEIGHTS]
            var bones: PackedInt32Array = arr[Mesh.ARRAY_BONES]
            var n := weights.size()/positions.size()
            for k in positions.size():
                var point := positions[k]
                var deformed := Vector3.ZERO
                for j in n:
                    var idx := k*n+j
                    if weights[idx]>0.:
                        deformed += (joints[bones[idx]]*point)*weights[idx]
                positions[k] = deformed
        else:
            positions = node.global_transform*positions
        var mat := node.get_active_material(i) as StandardMaterial3D
        var indices := PackedInt32Array()
        if arr[Mesh.ARRAY_INDEX]!=null:
            indices = arr[Mesh.ARRAY_INDEX]
        var has_colors := arr[Mesh.ARRAY_COLOR]!=null
        surfaces.append({"node":node.name,"name":mat.resource_name,"n":positions.size(),
            "indices":indices.size(),"colors":has_colors,"offset":data.get_position(),
            "albedo":rgb(mat.albedo_color),"metalness":mat.metallic,"rough":mat.roughness,
            "emission":rgb(mat.emission),"glow":mat.emission_energy_multiplier if mat.emission_enabled else 0.,
            "shadow":node.cast_shadow!=GeometryInstance3D.SHADOW_CASTING_SETTING_OFF})
        data.store_buffer(positions.to_byte_array())
        data.store_buffer(indices.to_byte_array())
        if has_colors:
            data.store_buffer(arr[Mesh.ARRAY_COLOR].to_byte_array())
        verts += positions.size()
        tris += (indices.size() if indices.size() > 0 else positions.size())/3


func rgb(c: Color) -> Array:
    return [c.r,c.g,c.b]


func vec(v: Vector3) -> Array:
    return [v.x,v.y,v.z]


func matrix(t: Transform3D) -> Array:
    return [vec(t.basis.x),vec(t.basis.y),vec(t.basis.z),vec(t.origin)]


func run() -> void:
    DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path("res://.local"))
    var arena := Arena.new()
    var overlay := DrawList.new()
    arena.hud.free()
    arena.hud = overlay
    var args := {}
    for option in OS.get_cmdline_user_args():
        args[option.get_slice("=",0).trim_prefix("--")] = option.get_slice("=",1)
    var ticks := int(args.get("ticks","0"))
    var path := "res://.local/"+str(args.get("name","frame")).validate_filename()
    root.size = Vector2i(int(args.get("w",1280)),int(args.get("h",800)))
    root.add_child(arena)
    arena.set_physics_process(false)
    await process_frame
    await process_frame
    if args.has("info"):
        arena.command("diagnostics")
    if args.has("scale"):
        arena.zoom = float(args.scale)
    for n in ticks:
        var to := arena.course.destination()-arena.player.position
        var axis := Vector2(to.x,to.z).normalized()
        if args.has("dir"):
            axis = Vector2.from_angle(deg_to_rad(float(args.dir)))
        arena.advance(1./120.,axis,args.has("boost"))
    if args.has("pause"):
        arena.command("pause")
    data = FileAccess.open(path+".mesh",FileAccess.WRITE)
    for node in arena.find_children("*","MeshInstance3D",true,false):
        capture(node)
    data.close()
    var lights := []
    for lamp in arena.find_children("*","DirectionalLight3D",true,false):
        lights.append({"matrix":matrix(lamp.global_transform),"rgb":rgb(lamp.light_color),
            "power":lamp.light_energy,"shadow":lamp.shadow_enabled})
    var frame := {"godot":Engine.get_version_info().string,"ticks":ticks,"actor":overlay.title,
        "stage":[overlay.stage.x,overlay.stage.y],"hud":overlay.extract(),"materials":surfaces,
        "w":root.size.x,"h":root.size.y,"lights":lights,"tris":tris,"verts":verts,
        "camera":matrix(arena.camera.global_transform),"fov":arena.camera.fov,
        "position":vec(arena.player.position),"yaw":arena.player.yaw,"phase":arena.player.phase}
    var out := FileAccess.open(path+".json",FileAccess.WRITE)
    out.store_string(JSON.stringify(frame))
    out.close()
    var font := ThemeDB.fallback_font as FontFile
    if font and not font.data.is_empty():
        var fd := FileAccess.open("res://.local/hud-font.bin",FileAccess.WRITE)
        fd.store_buffer(font.data)
        fd.close()
    print(overlay.title,"  triangles=",tris," vertices=",verts," surfaces=",surfaces.size()," canvas=",overlay.commands.size()," ",path)
    arena.free()
    quit()
