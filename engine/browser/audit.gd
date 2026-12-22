extends SceneTree
## Launched outside the shipped game with --main-pack play/index.pck.
## Read the exported scene, advance it at the project's physics rate, and capture
## measurements for checks.py. Never inject bindings into the released application.

const CLIPS := ["walk", "06", "08"]
const ACTORS := ["scout", "hauler", "original"]
const DT := 1.0/120.0
var events := []
var schedule := {}


func _initialize() -> void:
    call_deferred("_run")


func _strike(side: int, _point: Vector3, _yaw: float, at: float, stamp: float) -> void:
    events.append({"foot":["Left","Right"][side], "time_s":stamp, "wall_s":at})


func _straight(p, boost: bool) -> Dictionary:
    # Warm up, then measure three seconds of constant input. No wall contact.
    for i in 120:
        p.control(DT,Vector2.DOWN,boost)
    var before: Vector3 = p.position
    var start: float = p.travel_m
    var phase: float = p.phase
    var t0: float = p.seconds
    var clock: float = p.clock
    var steps: int = p.steps
    events.clear()
    var low := INF
    var high := 0.0
    for i in 360:
        p.control(DT,Vector2.DOWN,boost)
        low = minf(low,p.speed_m_s)
        high = maxf(high,p.speed_m_s)
    return {"initial_phase_s":phase, "start_s":t0, "duration_s":p.seconds-t0, "clock_s":p.clock-clock,
            "metres":p.travel_m-start, "root_m":p.position.distance_to(before),
            "min_m_s":low, "max_m_s":high, "steps":p.steps-steps, "events":events.duplicate()}


func _route(arena) -> Dictionary:
    # Aim a full-strength stick at each successive marker. Collect only via grounded feet.
    var p = arena.player
    arena.reset()
    events.clear()
    var slip := 0.
    var raw := 0.
    var support := 0.
    var max_extent := 0.
    for tick in 5400:
        var target: Vector3 = arena.course.destination()-p.position
        var olds := []
        for foot in p.feet:
            olds.append([foot.mask,foot.actual,foot.raw])
        arena.advance(DT,Vector2(target.x,target.z).normalized())
        max_extent = maxf(max_extent,p.position.length())
        for side in 2:
            var f = p.feet[side]
            var common: int = f.mask & olds[side][0]
            if common:
                var leg = p.clip.legs[side]
                slip += leg.slide(olds[side][1],f.actual,common,p.clip.use_boot_mesh)
                raw += leg.slide(olds[side][2],f.raw,common,p.clip.use_boot_mesh)
                support += DT
        if arena.course.laps>0:
            break
    return {"pads":arena.course.index, "laps":arena.course.laps, "time_s":arena.course.last_time,
            "steps":p.steps, "strikes":events.size(), "footprints":arena.feedback.impact_count,
            "cues":arena.feedback.cue_count, "max_extent_m":max_extent, "limit_m":p.radius,
            "contact_foot_s":support, "supported_cm_s":100.*slip/maxf(DT,support),
            "uncorrected_cm_s":100.*raw/maxf(DT,support)}


func _switch(arena) -> Array:
    var p = arena.player
    arena.reset()
    events.clear()
    var changes := []
    for i in 3:
        for tick in 91:
            arena.advance(DT,[Vector2.LEFT,Vector2.UP,Vector2.RIGHT][i])
        var pos: Vector3 = p.position
        var f: float = p.phase/p.clip.duration
        var n: int = p.steps
        var heading: float = p.yaw
        var seconds: float = arena.course.timer
        arena.command("avatar")
        changes.append({"asset":p.clip.source_file, "root_change_m":pos.distance_to(p.position),
            "phase_change":absf(f-p.phase/p.clip.duration), "turn_change_rad":absf(p.yaw-heading),
            "time_change_s":absf(seconds-arena.course.timer), "steps_before":n, "steps_after":p.steps,
            "strikes":events.size(), "footprints":arena.feedback.impact_count, "pace":p.pace})
    return changes


func _samples(c) -> Array:
    var plan: Dictionary = schedule[c.source_file]
    var frames := []
    var indices := []
    for name in plan.joints:
        var index: int = c.skeleton.find_bone(name)
        if index < 0:
            push_error("Missing animated joint "+name)
            return []
        indices.append(index)
    for t in plan.times:
        c.sample(t)
        var frame := []
        for index in indices:
            var p: Vector3 = c.skeleton.get_bone_pose_position(index)
            var q: Quaternion = c.skeleton.get_bone_pose_rotation(index)
            frame.append([p.x,p.y,p.z,q.x,q.y,q.z,q.w])
        frames.append(frame)
    return frames


func _measure(scene, take: int, actor: int) -> Dictionary:
    var arena = scene.instantiate()
    arena.take = take
    arena.first_actor = actor
    root.add_child(arena)
    arena.set_physics_process(false)
    arena.set_process(false)
    arena.feedback.sound = false
    var p = arena.player
    p.foot_strike.connect(_strike)
    var c = p.clip
    var asset := "res://assets/"+str(c.source_file)
    var row := {"clip":CLIPS[take], "actor":ACTORS[actor], "asset":c.source_file,
                "glb_sha256":FileAccess.get_sha256(asset),
                "json_sha256":FileAccess.get_sha256(asset.get_basename()+".json"),
                "label_source":c.label_source, "boot_mesh":c.use_boot_mesh,
                "bones":c.skeleton.get_bone_count(), "duration_s":c.duration, "distance_m":c.distance_m,
                "native_m_s":c.speed, "seam_m":c.closed_error_m, "seam_rad":c.closed_error_rad}
    row.samples = _samples(c)
    var radius: float = p.radius
    p.radius = INF
    p.reset(Vector3.ZERO,0.,0.,false)
    events.clear()
    p.advance(c.duration,1.)
    row.cycle = {"steps":p.steps, "phase_s":p.phase, "distance_m":p.position.length(),
                 "loops":p.cycles, "events":events.duplicate()}
    p.reset()
    row.normal = _straight(p,false)
    row.boost = _straight(p,true)
    for i in 120:
        p.control(DT,Vector2.ZERO,false)
    row.after_release_m_s = p.speed_m_s
    p.radius = radius
    row.route = _route(arena)
    row.switches = _switch(arena)
    arena.command("reset")
    row.after_reset = {"steps":p.steps, "asset":p.clip.source_file, "pads":arena.course.index}
    for i in 690:
        arena.advance(DT,Vector2.DOWN,true)
    row.wall = {"extent_m":p.position.length(),"speed_m_s":p.speed_m_s}
    arena.free()
    return row


func _run() -> void:
    schedule = JSON.parse_string(FileAccess.get_file_as_string(OS.get_cmdline_user_args()[1]))
    var scene = load("res://arena.tscn")
    var rows := []
    for take in CLIPS.size():
        for actor in ACTORS.size():
            rows.append(_measure(scene,take,actor))
    var output := FileAccess.open(OS.get_cmdline_user_args()[0],FileAccess.WRITE)
    output.store_string(JSON.stringify(rows,"",false,true))
    output.close()
    quit()
