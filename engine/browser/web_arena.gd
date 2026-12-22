extends "res://src/arena.gd"
## Only packaged pairs may be selected. No query text is a path.
const PAIRS := [
    ["scout","hauler","original"],
    ["06_scout","06_hauler","06_original"],
    ["08_scout","08_hauler","08_original"]
]
# Fields shared by the controller across a rig change. Feet, stance targets, boot
# calibration, offsets and balance depend on bone lengths and must be reconstructed.
const CARRY := [
    &"position", &"yaw", &"_px", &"_pz", &"pace", &"_walk_rate", &"_turn_command", &"_last_turn",
    &"_brake", &"move_blend", &"turn_rate", &"stride_scale", &"steps", &"cycles", &"travel_m",
    &"seconds", &"clock", &"_lean", &"_cushion", &"ik_mix"
]
var take := 0
var first_actor := 0
var _roster: Array[Motor.Stride] = []
var _screen: JavaScriptObject
var _frames := 0
var _start_ms := 0
var _sampled := false
var _pixel_budget := 750000.


func _ready() -> void:
    if OS.has_feature("web"):
        _screen = JavaScriptBridge.get_interface("stanceUI")
        take = int(_screen.take)
        first_actor = int(_screen.actor)
    if take<0 or take>=PAIRS.size() or first_actor<0 or first_actor>=ACTORS.size():
        get_tree().quit(2)
        return
    player.native_rate = take!=0
    super._ready()
    if not ready_to_play:
        return
    if _screen != null:
        if hud.install_glyphs(_screen.atlas):
            hud.labels = JSON.parse_string(FileAccess.get_file_as_string("res://assets/labels_zh.json"))
            if selected==2:
                hud.title = hud.labels.original
            _screen.localized()
        player.foot_strike.connect(_show_contact)
    # The compatibility renderer clamps bright contributions before tonemapping.
    # Preserve white calibration paint, separate from the off-white deck.
    var world := harbour.find_children("*", "WorldEnvironment", true, false)[0] as WorldEnvironment
    world.environment.ambient_light_energy = .32
    world.environment.tonemap_mode = Environment.TONE_MAPPER_LINEAR
    world.environment.tonemap_exposure = 1.
    harbour.sun.light_energy = .31
    harbour.get_node("Sea bounce").light_energy = .07
    harbour.sun.directional_shadow_mode = DirectionalLight3D.SHADOW_ORTHOGONAL
    harbour.sun.shadow_blur = 1.0
    get_window().size_changed.connect(_resolution)
    _resolution()
    if _screen != null:
        # Compile both skin shader variants behind the opaque loader, before input
        # starts advancing the course. Reveal only the requested rig.
        ready_to_play = false
        for rig in _roster:
            rig.show()
        await RenderingServer.frame_post_draw
        for rig in _roster:
            rig.visible = rig==player.clip
        await RenderingServer.frame_post_draw
        ready_to_play = true
        _screen.ready()


func _resolution() -> void:
    # Scale only the 3D layer. HUD text and touch targets keep the full backing resolution.
    var area := float(get_window().size.x) * get_window().size.y
    get_viewport().scaling_3d_scale = clampf(sqrt(_pixel_budget / maxf(1.,area)),.52,1.)


func _camera(dt: float, snap := false) -> void:
    super._camera(dt, snap)
    # Keep a single shadow map tight on the play area, even in portrait and overhead.
    harbour.sun.directional_shadow_max_distance = ceilf(camera.position.distance_to(focus)+8.)


func _process(_delta: float) -> void:
    if not ready_to_play:
        return
    if not _sampled and not paused:
        _frames += 1
        if _frames == 4:
            _start_ms = Time.get_ticks_msec()
        var elapsed := Time.get_ticks_msec() - _start_ms
        if _frames >= 13 and elapsed >= 1400:
            _sampled = true
            var frame_ms := float(elapsed) / (_frames - 4)
            if frame_ms > 42.:
                _pixel_budget = 405000.
            elif frame_ms < 19.:
                _pixel_budget = 1600000.
                get_viewport().msaa_3d = Viewport.MSAA_2X
            _resolution()


func _args(_unused: PackedStringArray) -> Dictionary:
    return {"avatar":ACTORS[first_actor]}


func _show_contact(side: int, _pos: Vector3, _yaw: float, _at: float, _phase: float) -> void:
    _screen.steps(player.steps, side)


func reset() -> void:
    super.reset()
    if _screen != null:
        _screen.steps(0,-1)


func command(action: String) -> void:
    super.command(action)
    if _screen != null and action=="pause":
        _screen.menu(paused)


func select_actor(i: int) -> bool:
    if i<0 or i>=ACTORS.size():
        return false
    var switching := selected >= 0
    var fraction := player.phase/player.clip.duration if switching else 0.
    var previous := {}
    if switching:
        for field in CARRY:
            previous[field] = player.get(field)
        previous.relative_speed = player.speed_m_s/player.clip.speed
    var cue_count := feedback.cue_count
    # Import just this clip's three skins once while the loading overlay is up.
    # Keep the inactive skeletons hidden. Switching never reparses a GLB.
    if _roster.is_empty():
        for key in PAIRS[take]:
            var rig := Motor.Stride.new()
            player.add_child(rig)
            rig.hide()
            if rig.load_stride("res://assets/"+key+".bin","res://assets/"+key+".json")!=OK:
                player.fault = rig.fault
                return false
            _roster.append(rig)
    if switching:
        player.clip.hide()
    player.clip = _roster[i]
    player.clip.show()
    _switched(i)
    if switching:
        # Rebuild contacts with the new bone lengths. Preserve the phase and the actual
        # number of steps, including a switch while a held direction is accelerating.
        player.reset(previous.position,previous.yaw,fraction*player.clip.duration,previous.pace<=.0001)
        for field in CARRY:
            player.set(field,previous[field])
        player.speed_m_s = player.clip.speed*previous.relative_speed
        for foot in player.feet:
            foot.last_flat += player.clock
            foot.released += player.clock
            foot.released_wall += player.seconds
        feedback.impact_count = player.steps
        feedback.cue_count = cue_count
        hud.update_readings(0.)
    if _screen != null:
        _screen.rig(i,player.clip.duration,player.clip.distance_m)
    return true
