class_name StanceStride
extends Node3D
## Driver for loop.glb. This component owns animation time. Its parent can
## apply the returned travel through move_and_slide or another controller.

signal foot_strike(side: String, position: Vector3)

var player: AnimationPlayer
var skeleton: Skeleton3D
var data: Dictionary
var model: Node
var elapsed := 0.0
var length_s: float
var velocity: Vector3
var clip: StringName

func load_stride(directory: String) -> Error:
    if model != null or not is_inside_tree():
        return ERR_ALREADY_IN_USE
    var config := FileAccess.open(directory.path_join("game.json"), FileAccess.READ)
    if config == null:
        return ERR_FILE_NOT_FOUND
    var game = JSON.parse_string(config.get_as_text())
    if not game is Dictionary or game.get("format") != "stanceik/game/1" or not game.get("stride") is Dictionary:
        return ERR_INVALID_DATA
    data = game.stride
    length_s = float(data.duration_s)
    if length_s <= 0.0:
        return ERR_INVALID_DATA
    var v = data.mean_velocity_m_s
    velocity = Vector3(v[0], v[1], v[2])
    var doc := GLTFDocument.new()
    var state := GLTFState.new()
    var status := doc.append_from_file(directory.path_join("loop.glb"),state)
    if status != OK:
        return status
    model = doc.generate_scene(state, 60.0, false, false)
    if model == null:
        return ERR_CANT_CREATE
    add_child(model)
    var players := model.find_children("*","AnimationPlayer",true,false)
    var rigs := model.find_children("*","Skeleton3D",true,false)
    if players.size() != 1 or rigs.size() != 1:
        model.queue_free()
        model = null
        return ERR_INVALID_DATA
    player = players[0]
    skeleton = rigs[0]
    clip = player.get_animation_list()[0]
    player.get_animation(clip).loop_mode = Animation.LOOP_LINEAR
    player.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
    player.play(clip)
    player.seek(0.0,true)
    return OK

func advance(delta_s: float, rate := 1.0, apply_motion := true) -> Vector3:
    if not is_instance_valid(player) or delta_s <= 0.0 or rate <= 0.0:
        return Vector3.ZERO
    var remaining := delta_s * rate
    var travel := velocity * remaining
    while remaining > 1e-10:
        var dt := minf(remaining, length_s - elapsed)
        for event in data.step_events:
            var at := float(event.time_s)
            if at < elapsed or at >= elapsed + dt:
                continue
            player.seek(at,true)
            var bone := skeleton.find_bone(str(event.foot) + "Heel")
            var point := skeleton.to_global(skeleton.get_bone_global_pose(bone).origin)
            if apply_motion:
                point += global_basis * velocity * (at - elapsed)
            foot_strike.emit(event.foot, point)
        if apply_motion:
            position += basis * velocity * dt
        elapsed += dt
        remaining -= dt
        if elapsed >= length_s - 1e-10:
            elapsed = 0.0
    player.seek(elapsed,true)
    return travel
