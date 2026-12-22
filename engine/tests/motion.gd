extends SceneTree

const Motor = preload("res://src/motor.gd")
const Metrics = preload("res://tests/metrics.gd")
const Harbour = preload("res://src/harbour.gd")
const HZ := 120.0
const DT := 1.0/HZ
var failed := []
var events := []


func _initialize():
    call_deferred("run")


func check(ok: bool, label: String):
    if not ok:
        failed.append(label)
        push_error(label)


func _strike(side: int, point: Vector3, angle: float, wall: float, phase: float):
    events.append({"side":side,"wall":wall,"phase":phase,"point":point})
    check(point.is_finite() and is_finite(angle), "invalid footfall")


func continuity(m: Motor) -> Dictionary:
    m.radius = INF
    m.reset(Vector3.ZERO,.0,0.0,false)
    events.clear()
    var wall := 0.0
    var drift_m := 0.0
    var drift_s := 0.0
    var poses := []
    var max_angle := 0.0
    for b in m.clip.skeleton.get_bone_count():
        poses.append(m.clip.global_bone(b))
    var seam := 0.0
    var laps := 10
    for lap in laps:
        var n := 47 + lap*3
        var rate := .4 + .24*lap
        var start := wall
        for step in n:
            var tick := m.clip.duration/(rate*n)
            m.advance(tick,rate)
            wall += tick
            drift_m = maxf(drift_m,m.position.distance_to(Vector3.BACK*m.clip.speed*m.clock))
        for b in m.clip.skeleton.get_bone_count():
            var current := m.clip.global_bone(b)
            var rot: Quaternion = poses[b].basis.orthonormalized().get_rotation_quaternion()
            max_angle = maxf(max_angle,rot.angle_to(current.basis.orthonormalized().get_rotation_quaternion()))
            var point := current.origin - m.position
            seam = maxf(seam,point.distance_to(poses[b].origin))
        if events.size() == (lap+1)*m.clip.steps.size():
            for j in m.clip.steps.size():
                var expected := m.clip.steps[j]
                var event: Dictionary = events[lap*m.clip.steps.size()+j]
                check(event.side == expected.side,"step order")
                drift_s = maxf(drift_s,absf(event.wall-(start+expected.time/rate)))
    check(drift_m < .0001,"straight root accumulation")
    check(seam<.0002 and max_angle<.01,"closing pose")
    check(m.cycles == laps and events.size() == m.clip.steps.size()*laps,"missing footfall")
    check(drift_s < .00001,"footfall timing")
    var count := events.size()
    events.clear()
    m.reset(Vector3.ZERO,.0,0.0,false)
    m.advance(m.clip.duration*3.0/1.4,1.4)
    check(events.size() == 3*m.clip.steps.size(),"multi-loop tick")
    return {"laps":laps,"steps":count,"multi_loop_steps":events.size(),
        "max_event_time_error_ms":drift_s*1000,"max_root_error_mm":drift_m*1000,
        "max_closing_joint_position_error_mm":seam*1000,"max_closing_joint_rotation_error_deg":rad_to_deg(max_angle)}


func fixed(m: Motor, degrees: float, gain := 1.0) -> Dictionary:
    m.radius = INF
    m.reset(Vector3.ZERO,.0,.0,false)
    events.clear()
    var probe := Metrics.new()
    probe.capture(m,0.0)
    var omega := deg_to_rad(degrees)
    var count := roundi(m.clip.duration*HZ*4.0)
    for k in count:
        m.advance(DT,1.0,omega,gain)
        probe.capture(m,DT)
    var duration := count*DT
    var theta := omega*duration
    var v := m.clip.speed*gain
    var expected := Vector3.BACK * duration*v
    if absf(omega) > .00001:
        expected = Vector3(1-cos(theta),0,sin(theta))*(v/omega)
    var diff := m.position.distance_to(expected)
    var row := probe.result()
    row["heading_deg_s"] = degrees
    row["travel_gain"] = gain
    row["steps"] = events.size()
    row["root_error_mm"] = diff*1000.0
    check(diff < .0001, "arc integration")
    check(row.finite and row.max_segment_error_mm < .02, "fixed limb lengths")
    check(row.planted.marker_seconds > .1, "no contact samples")
    if absf(degrees)<=90.:
        quality(m,row,"arc %.1f"%degrees)
    if absf(degrees)>=45.:
        check(row.planted.turns.marker_seconds>.1,"no turn contact samples")
        check(row.planted.turns.marker_slip_cm_s < row.uncorrected.turns.marker_slip_cm_s,"turn improvement")
    return row


func quality(m: Motor, row: Dictionary, scenario: String) -> void:
    var label := m.clip.source_file+" "+scenario
    var p: Dictionary = row.planted
    check(p.marker_slip_cm_s<.12 and p.peak_marker_excursion_mm<1.,label+" planted drift")
    check(p.min_height_mm>-.5 and p.max_stance_height_error_mm<.5,label+" floor contact")
    check(p.max_ankle_step_mm<115. and row.peak_knee_step_deg<28.,label+" continuity")
    check(row.box_overlap_samples==0,label+" foot clearance")
    if m.clip.use_boot_mesh:
        check(p.outsole_seconds>.1 and p.outsole_slip_cm_s<1.5,label+" outsole travel")
    else:
        check(p.outsole_slip_cm_s==null,label+" no unsupported mesh claim")


func controlled(m: Motor, scenario: String) -> Dictionary:
    m.radius = Harbour.LIMIT
    m.reset(Vector3.ZERO,0.0)
    events.clear()
    var probe := Metrics.new()
    probe.capture(m,0.0)
    var peak_rate := 0.0
    var pre_stop := Vector3.ZERO
    var rng := RandomNumberGenerator.new()
    rng.seed = 1751
    var until := 0
    var requested := Vector2.ZERO
    var boost := false
    for k in 1200:
        var axis := Vector2.ZERO
        var fast := false
        var t := k*DT
        if t < 9.0:
            match scenario:
                "taps", "steering":
                    if k>=until:
                        requested = Vector2.from_angle(rng.randf_range(-PI,PI))
                        until = k+(rng.randi_range(5,22) if scenario=="taps" else rng.randi_range(23,68))
                        if rng.randf()<.18:
                            requested = Vector2.ZERO
                        boost = rng.randf()>.37
                    axis = requested
                    fast = boost
                "corners":
                    axis = [Vector2.DOWN, Vector2.RIGHT, Vector2.UP, Vector2.LEFT][floori(t/1.5)%4]
                "reversals":
                    axis = Vector2.UP if floori(t/.95)%2 == 0 else Vector2.DOWN
                    fast = true
                "circle":
                    axis = Vector2(sin(PI*.5*t),cos(PI*.5*t))
                "boundary":
                    axis = Vector2.DOWN
                    fast = true
                "stop_go":
                    if fmod(t,.92)<.47:
                        axis = Vector2.from_angle(floor(t/.92)*.8)
            pre_stop = m.position
        m.control(DT,axis,fast)
        peak_rate = maxf(peak_rate,absf(m.turn_rate))
        check(m.position.length() <= m.radius+.00001, "arena boundary")
        probe.capture(m,DT)
    var row := probe.result()
    row["travel_m"] = m.travel_m
    row["footfalls"] = events.size()
    row["stop_distance_m"] = m.position.distance_to(pre_stop)
    row["peak_yaw_deg_s"] = rad_to_deg(peak_rate)
    check(m.speed_m_s < .0001 and m.move_blend < .001,"failed to settle")
    check(row.finite and row.max_segment_error_mm < .02,"controlled limb lengths")
    quality(m,row,scenario)
    return row


func cadence(m: Motor, fast: bool) -> Dictionary:
    # Measure held-input speed once acceleration settles. Compare the actual
    # root to integrated stride travel through multiple support changes.
    m.radius = INF
    m.reset()
    for i in 240:
        m.control(DT,Vector2.DOWN,fast)
    var start := m.position.z
    var start_time := m.clock
    var minimum := INF
    var maximum := 0.
    var error := 0.
    var before := m.steps
    for i in 360:
        m.control(DT,Vector2.DOWN,fast)
        var expected := (m.clock-start_time)*m.clip.speed
        error = maxf(error,absf(m.position.z-start-expected))
        minimum = minf(minimum,m.speed_m_s)
        maximum = maxf(maximum,m.speed_m_s)
    check(maximum-minimum<.0002 and minimum>.1,m.clip.source_file+" held speed")
    check(error<.00001,m.clip.source_file+" held root accumulation")
    return {"seconds":360*DT,"footfalls":m.steps-before,"min_speed_m_s":minimum,
        "max_speed_m_s":maximum,"peak_root_delta_mm":error*1000.}


func run():
    var result := {"godot":Engine.get_version_info().string,"sample_rate_hz":HZ,"actors":{}}
    for id in ["scout","hauler","original"]:
        var motor := Motor.new()
        root.add_child(motor)
        var path: String = "res://assets/"+id+".bin"
        if motor.configure(path) != OK:
            check(false,"load "+id+": "+motor.fault)
            motor.free()
            continue
        motor.foot_strike.connect(_strike)
        var clip := motor.clip
        var actor := {"hash":FileAccess.get_sha256(path),"duration_s":clip.duration,
            "step_events":clip.steps,"label_source":clip.label_source,
            "rigid_boot_vertices":[clip.legs[0].vertices.size(),clip.legs[1].vertices.size()],
            "displacement_m":clip.distance_m,"native_speed_m_s":clip.speed,
            "removed_xz_offset_m":[clip.source_offset.x,clip.source_offset.z],
            "source_seam_mm":clip.closed_error_m*1000.0,"continuity":continuity(motor),
            "paths":{}}
        result.actors[id] = actor
        for setting in [["straight",0],["arc_45",45],["arc_90",90],["arc_minus_90",-90],["forced_180",180],["forced_minus_180",-180]]:
            actor.paths[setting[0]] = fixed(motor,setting[1])
        for scenario in ["corners","circle","reversals","stop_go","boundary","taps","steering"]:
            actor.paths[scenario] = controlled(motor,scenario)
        actor["walk"] = cadence(motor,false)
        actor["boost"] = cadence(motor,true)
        print(id, " ", actor.continuity)
        motor.free()
    result["failures"] = failed
    var output := FileAccess.open("res://results/motion.json", FileAccess.WRITE)
    output.store_string(JSON.stringify(result,"  ",false,true)+"\n")
    output.close()
    quit(0 if failed.is_empty() else 1)
