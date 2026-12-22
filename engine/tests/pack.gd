extends SceneTree
## Run externally against a --main-pack in an empty directory.

func _initialize() -> void:
    call_deferred("run")


func key(code: Key, pressed: bool) -> void:
    var event := InputEventKey.new()
    event.physical_keycode = code
    event.pressed = pressed
    Input.parse_input_event(event)
    Input.flush_buffered_events()


func run() -> void:
    root.size = Vector2i(1280,800)
    var arena = load("res://arena.tscn").instantiate()
    root.add_child(arena)
    var result := {"assets":{},"steps":0}
    for i in 3:
        var title: String = arena.hud.title
        key(KEY_S,true)
        for k in 104:
            await physics_frame
        key(KEY_S,false)
        var actor = arena.player
        var marker: float = actor.position.z-arena.Course.START.z
        var distance: float = actor.travel_m
        result.assets[title] = {"sha256":FileAccess.get_sha256("res://assets/"+arena.ACTORS[i]+".bin"),
            "travel_m":distance,"steps":actor.steps,"time_s":actor.seconds,"world_z_m":marker}
        result.steps += actor.steps
        if actor.steps<1 or distance<.65 or absf(distance-marker)>.0001 or not arena.camera.current:
            print(JSON.stringify(result))
            quit(1)
            return
        key(KEY_TAB,true)
        key(KEY_TAB,false)
        key(KEY_R,true)
        key(KEY_R,false)
    print(JSON.stringify(result))
    arena.free()
    quit(0 if result.assets.size()==3 else 1)
