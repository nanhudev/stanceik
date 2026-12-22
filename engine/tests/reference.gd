extends SceneTree
## Compare the original demo to the unchanged app/godot driver. The driver
## is staged by tools/check.py so no project cache is written under app/.

const Motor = preload("res://src/motor.gd")
var events := []
var old_events := []


func _initialize():
    call_deferred("run")


func run():
    var path := OS.get_cmdline_user_args()[0]
    var ref = load(OS.get_cmdline_user_args()[1]).new()
    var m := Motor.new()
    root.add_child(ref)
    root.add_child(m)
    m.planting = false
    if ref.load_stride(path)!=OK or m.configure(path)!=OK:
        quit(1)
        return
    var heading := atan2(ref.velocity.x,ref.velocity.z)
    m.reset(Vector3.ZERO,heading,.0,false)
    ref.foot_strike.connect(func(side, point): old_events.append([side,point]))
    m.foot_strike.connect(func(side, point, _angle, _wall, _phase):
        events.append([m.clip.SIDES[side],point]))
    var root_error := 0.
    var pose_error := 0.
    var phase_error := 0.
    var landing_error := 0.
    var sides_match := true
    var samples := 0
    for lap in 10:
        var count := 47 + lap*3
        var rate := .4 + .24*lap
        for step in count:
            var dt: float = ref.length_s/(count*rate)
            ref.advance(dt,rate)
            m.advance(dt,rate)
            samples += 1
            root_error = maxf(root_error,m.position.distance_to(ref.position))
            var elapsed := absf(m.phase-ref.elapsed)
            phase_error = maxf(phase_error,minf(elapsed,absf(elapsed-m.clip.duration)))
            for i in ref.skeleton.get_bone_count():
                var name: String = ref.skeleton.get_bone_name(i)
                var j := m.clip.skeleton.find_bone(name)
                var p: Vector3 = ref.skeleton.to_global(ref.skeleton.get_bone_global_pose(i).origin)
                pose_error = maxf(pose_error,p.distance_to(m.clip.global_bone(j).origin))
    if events.size()==old_events.size():
        for i in events.size():
            sides_match = sides_match and events[i][0]==old_events[i][0]
            landing_error = maxf(landing_error,events[i][1].distance_to(old_events[i][1]))
    else:
        sides_match = false
    var ok := sides_match and events.size()==20 and root_error<.0001 and phase_error<.0001
    ok = ok and pose_error<.0001 and landing_error<.0001
    var row := {"reference":"app/godot/stride.gd","unplanted":true,"laps":10,"samples":samples,
        "events":events.size(),"reference_events":old_events.size(),"same_feet":sides_match,
        "max_root_delta_mm":root_error*1000,"max_phase_delta_ms":phase_error*1000,
        "max_bone_position_delta_mm":pose_error*1000,"max_strike_point_delta_mm":landing_error*1000,
        "passed":ok}
    print(JSON.stringify(row))
    m.free()
    ref.free()
    quit(0 if ok else 1)
