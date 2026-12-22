extends Node3D

const Motor = preload("res://src/motor.gd")
const Harbour = preload("res://src/harbour.gd")
const Course = preload("res://src/course.gd")
const Feedback = preload("res://src/feedback.gd")
const Hud = preload("res://src/hud.gd")
const ACTORS := ["scout","hauler","original"]
const COMMANDS := { KEY_R:"reset", KEY_TAB:"avatar", KEY_C:"view", KEY_T:"trails",
    KEY_SPACE:"pause", KEY_ESCAPE:"pause", KEY_F:"diagnostics", KEY_B:"plant", KEY_M:"sound" }
const BUTTONS := { JOY_BUTTON_B:"reset", JOY_BUTTON_X:"avatar", JOY_BUTTON_Y:"view",
    JOY_BUTTON_RIGHT_SHOULDER:"trails", JOY_BUTTON_START:"pause",
    JOY_BUTTON_LEFT_SHOULDER:"diagnostics", JOY_BUTTON_RIGHT_STICK:"plant" }

var harbour := Harbour.new()
var course := Course.new()
var player := Motor.new()
var feedback := Feedback.new()
var camera := Camera3D.new()
var hud := Hud.new()
var selected := -1
var paused := false
var overhead := false
var zoom := 1.0
var live_zoom := 1.0
var view_mix := 0.0
var focus := Vector3.ZERO
var pad_vector := Vector2.ZERO
var pad_buttons := {}
var keys := {}
var pad_id := -1
var ready_to_play := false


func _ready() -> void:
    harbour.name = "Harbour"
    add_child(harbour)
    harbour.build()
    course.name = "Route"
    add_child(course)
    course.build()
    feedback.name = "Footfalls"
    add_child(feedback)
    feedback.build()
    player.name = "Player"
    player.radius = Harbour.LIMIT
    add_child(player)
    player.foot_strike.connect(_footprint)
    course.collected.connect(feedback.collected)
    camera.name = "Camera"
    camera.near = .12
    camera.far = 110.0
    add_child(camera)
    camera.current = true
    var layer := CanvasLayer.new()
    add_child(layer)
    layer.add_child(hud)
    hud.build(player,course,feedback)
    hud.command.connect(command)
    var args := _args(OS.get_cmdline_user_args())
    var first := maxi(0,ACTORS.find(args.get("avatar","").to_lower()))
    if not select_actor(first):
        push_error(player.fault)
        get_tree().quit(1)
        return
    if args.has("stride"):
        if not load_file(args.stride,args.get("report","")):
            print("Stride: ",player.fault)
            if DisplayServer.get_name()=="headless":
                get_tree().quit(2)
                return
    if args.has("top"):
        overhead = true
        hud.overhead = true
    get_window().files_dropped.connect(_files)
    Input.joy_connection_changed.connect(_joy_connection)
    reset()
    ready_to_play = true


func _footprint(side: int, _contact: Vector3, heading: float, _wall: float, _stamp: float) -> void:
    var pose := player.feet[side].actual
    var leg := player.clip.legs[side]
    var a := leg.marker(pose,0)
    var b := leg.marker(pose,1)
    feedback.strike(side,(a+b)*.5,heading,a.distance_to(b))


func _args(args: PackedStringArray) -> Dictionary:
    var out := {}
    var i := 0
    while i < args.size():
        var word := args[i].trim_prefix("--")
        var key := word.get_slice("=",0)
        if key=="top":
            out[key] = true
        elif key in ["avatar","stride","report"]:
            if "=" in word:
                out[key] = word.substr(key.length()+1)
            elif i+1 < args.size():
                i += 1
                out[key] = args[i]
        i += 1
    return out


func _files(files: PackedStringArray) -> void:
    var path := ""
    var report := ""
    for file in files:
        if file.get_extension().to_lower()=="glb" or DirAccess.dir_exists_absolute(file):
            if path.is_empty():
                path = file
            else:
                hud.bad_input = 3.
                return
        elif file.get_extension().to_lower()=="json":
            report = file
    if not path.is_empty():
        load_file(path,report)
    else:
        hud.bad_input = 3.


func load_file(path: String, report: String = "") -> bool:
    if player.configure(path,report) != OK:
        hud.bad_input = 3.
        return false
    _switched(-1)
    return true


func select_actor(i: int) -> bool:
    if i < 0 or i >= ACTORS.size():
        return false
    if player.configure("res://assets/"+ACTORS[i]+".bin") != OK:
        hud.bad_input = 3.
        return false
    _switched(i)
    return true


func _switched(i: int) -> void:
    selected = i
    hud.title = ["Scout","Hauler",hud.labels.original,hud.labels.input][i if i >= 0 else 3]
    hud.bad_input = 0.
    hud.sample_age = 1.
    feedback.reset()
    hud.queue_redraw()


func reset() -> void:
    player.reset(Course.START)
    feedback.reset()
    course.reset()
    hud.release_all()
    hud.sample_age = 1.
    hud.axis = Vector2.ZERO
    hud.boosting = false
    zoom = 1.0
    _camera(0.,true)
    hud.update_readings(0.)


func command(action: String) -> void:
    if not ready_to_play or (paused and action!="pause"):
        return
    match action:
        "reset": reset()
        "avatar": select_actor((selected+1)%ACTORS.size())
        "pause":
            paused = not paused
            hud.paused = paused
            _release()
        "view":
            overhead = not overhead
            hud.overhead = overhead
        "sound":
            feedback.sound = not feedback.sound
            if not feedback.sound:
                for v in feedback.voices:
                    v.stop()
        "trails": feedback.trails = not feedback.trails
        "diagnostics": hud.debug_open = not hud.debug_open
        "plant":
            player.planting = not player.planting
            hud.debug_open = true
    hud.queue_redraw()


func _release() -> void:
    keys.clear()
    pad_buttons.clear()
    pad_vector = Vector2.ZERO
    hud.release_all()
    hud.axis = Vector2.ZERO
    hud.boosting = false


func _notification(what: int) -> void:
    if what == NOTIFICATION_APPLICATION_FOCUS_OUT and ready_to_play and not paused:
        command("pause")


func _joy_connection(id: int, connected: bool) -> void:
    if not connected and id==pad_id:
        pad_vector = Vector2.ZERO
        pad_buttons.clear()
        pad_id = -1
        hud.pad = false


func _input(event: InputEvent) -> void:
    if not ready_to_play:
        return
    if event is InputEventKey and not event.echo:
        var key: Key = event.physical_keycode if event.physical_keycode != KEY_NONE else event.keycode
        if event.pressed and (event.alt_pressed or event.meta_pressed or event.ctrl_pressed):
            return
        hud.pad = false
        if event.pressed and COMMANDS.has(key):
            command(COMMANDS[key])
            get_viewport().set_input_as_handled()
        elif not paused:
            keys[key] = event.pressed
    elif event is InputEventJoypadMotion:
        if event.axis in [JOY_AXIS_LEFT_X,JOY_AXIS_LEFT_Y]:
            pad_id = event.device
            pad_vector[0 if event.axis==JOY_AXIS_LEFT_X else 1] = event.axis_value
            if absf(event.axis_value)>.18:
                hud.pad = true
    elif event is InputEventJoypadButton:
        pad_id = event.device
        hud.pad = true
        if event.pressed and BUTTONS.has(event.button_index):
            command(BUTTONS[event.button_index])
        elif not paused:
            pad_buttons[event.button_index] = event.pressed
    elif event is InputEventMouseButton and event.pressed and not paused:
        if event.button_index in [MOUSE_BUTTON_WHEEL_UP,MOUSE_BUTTON_WHEEL_DOWN]:
            var step := -1. if event.button_index==MOUSE_BUTTON_WHEEL_UP else 1.
            zoom = clampf(zoom + step*.075,.65,1.38)


func _pressed(a: Key, b: Key, d: JoyButton) -> float:
    return 1. if keys.get(a,false) or keys.get(b,false) or pad_buttons.get(d,false) else 0.


func direction() -> Vector2:
    var x := _pressed(KEY_D,KEY_RIGHT,JOY_BUTTON_DPAD_RIGHT)-_pressed(KEY_A,KEY_LEFT,JOY_BUTTON_DPAD_LEFT)
    var z := _pressed(KEY_S,KEY_DOWN,JOY_BUTTON_DPAD_DOWN)-_pressed(KEY_W,KEY_UP,JOY_BUTTON_DPAD_UP)
    var digital := Vector2(x,z)
    if hud.stick_id != Hud.NONE:
        return hud.virtual_axis
    if digital.length_squared() > 0.:
        return digital.normalized()
    return pad_vector.normalized()*clampf((pad_vector.length()-.16)/.84,0.,1.)


func _physics_process(dt: float) -> void:
    if ready_to_play and not paused:
        var fast: bool = keys.get(KEY_SHIFT,false) or hud.boost_id!=Hud.NONE or pad_buttons.get(JOY_BUTTON_A,false)
        advance(dt,direction(),fast)


func advance(dt: float, axis: Vector2, fast: bool = false) -> void:
    if paused:
        return
    hud.axis = axis
    hud.boosting = fast
    feedback.advance(dt)
    player.control(dt,axis,fast)
    course.advance(dt,player)
    harbour.advance(dt)
    _camera(dt)
    hud.update_readings(dt)


func _camera(dt: float, snap := false) -> void:
    # Keep screen north fixed so the direction of every input remains stable.
    var target := 1. if overhead else 0.
    view_mix = target if snap else lerpf(view_mix,target,1.-exp(-dt*7.7))
    var mix_view := smoothstep(0.,1.,view_mix)
    var aim := player.position*.87 + player.global_basis.z*clampf(player.speed_m_s*.21,0.,.54)
    aim.y = clampf(player.clip.mean_height*.78,.65,1.02)
    aim = aim.lerp(Vector3.ZERO,mix_view)
    focus = aim if snap else focus.lerp(aim,1.-exp(-dt*8.5))
    var viewport := get_viewport().get_visible_rect().size
    var aspect := viewport.x / maxf(1.,viewport.y)
    var near_offset := Vector3(0,4.18,8.45) * lerpf(.90,1.0,clampf(player.clip.mean_height-.4,.0,1.))
    var far_offset := Vector3(0,16.25,3.12)
    var width_gain := lerpf(1.02,.84,smoothstep(.48,.82,aspect))
    var distance_gain := maxf(1.,lerpf(width_gain,1.06,mix_view)/aspect)
    live_zoom = zoom if snap else lerpf(live_zoom,zoom,1.-exp(-dt*12.))
    var offset := (near_offset*live_zoom).lerp(far_offset,mix_view)*distance_gain
    camera.position = focus+offset
    camera.fov = lerpf(40.0,48.0,mix_view)
    camera.look_at(focus,Vector3.UP)
