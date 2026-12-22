extends SceneTree
## Headless integration tests. Inject actual input events into the main scene.

const Scene = preload("res://arena.tscn")
const Arena = preload("res://src/arena.gd")
const Course = preload("res://src/course.gd")
const Metrics = preload("res://tests/metrics.gd")
const DT := 1.0/120.0
var a: Arena
var failures := []
var checks := 0
var report := {"godot":Engine.get_version_info().string,"physics_hz":120,"inputs":{},"screens":[],"routes":{},"imports":[]}
var hits := []


func _initialize() -> void:
    call_deferred("run")


func check(ok: bool, label: String) -> void:
    checks += 1
    if not ok and label not in failures:
        failures.append(label)
        push_error(label)


func inject(event: InputEvent) -> void:
    Input.parse_input_event(event)
    Input.flush_buffered_events()


func key(code: Key, pressed: bool) -> void:
    var e := InputEventKey.new()
    e.physical_keycode = code
    e.pressed = pressed
    inject(e)


func tap(code: Key) -> void:
    key(code,true)
    key(code,false)


func joy_axis(axis: JoyAxis, value: float) -> void:
    var e := InputEventJoypadMotion.new()
    e.axis = axis
    e.axis_value = value
    e.device = 1
    inject(e)


func joy_button(button: JoyButton, pressed: bool) -> void:
    var e := InputEventJoypadButton.new()
    e.button_index = button
    e.pressed = pressed
    e.device = 1
    inject(e)


func at(p: Vector2) -> Vector2:
    return root.get_final_transform() * (p*a.hud.unit)


func touch(id: int, p: Vector2, pressed: bool) -> void:
    var e := InputEventScreenTouch.new()
    e.position = at(p)
    e.pressed = pressed
    e.index = id
    inject(e)


func drag(id: int, p: Vector2) -> void:
    var e := InputEventScreenDrag.new()
    e.position = at(p)
    e.index = id
    inject(e)


func mouse(p: Vector2, which: MouseButton, down: bool) -> void:
    var e := InputEventMouseButton.new()
    e.position = at(p)
    e.button_index = which
    e.pressed = down
    inject(e)


func ticks(frames: int) -> void:
    for i in frames:
        a._physics_process(DT)


func controls() -> void:
    var tests := {"wasd":[],"arrows":[]}
    for row in [["wasd",KEY_W,KEY_A,KEY_S,KEY_D],["arrows",KEY_UP,KEY_LEFT,KEY_DOWN,KEY_RIGHT]]:
        for i in 4:
            var v: Vector2 = [Vector2.UP,Vector2.LEFT,Vector2.DOWN,Vector2.RIGHT][i]
            var code: Key = row[i+1]
            key(code,true)
            tests[row[0]].append([a.direction().x,a.direction().y])
            check(a.direction().is_equal_approx(v),row[0]+" direction")
            key(code,false)
            check(a.direction().is_zero_approx(),"key released")
    key(KEY_D,true)
    key(KEY_W,true)
    check(absf(a.direction().length()-1.) < .0001, "diagonal normalized")
    key(KEY_D,false)
    key(KEY_W,false)
    key(KEY_S,true)
    ticks(175)
    tests.walk_speed_m_s = a.player.speed_m_s
    key(KEY_SHIFT,true)
    ticks(75)
    tests.fast_speed_m_s = a.player.speed_m_s
    check(tests.fast_speed_m_s > tests.walk_speed_m_s*1.25,"boost")
    check(a.feedback.impact_count==a.player.steps and a.player.steps>1,"footfall signals")
    check(a.feedback.tracks[0].visible,"marks visible")
    tap(KEY_T)
    ticks(1)
    check(not a.feedback.tracks[0].visible,"marks hidden")
    tap(KEY_T)
    tap(KEY_M)
    check(not a.feedback.sound,"mute")
    var previous := a.player.transform
    tap(KEY_SPACE)
    var time := a.course.timer
    var phase := a.player.phase
    ticks(35)
    check(a.paused and a.course.timer == time and a.player.phase==phase and a.player.transform==previous,"pause")
    await process_frame
    touch(2,a.hud.hot.play.get_center(),true)
    touch(2,a.hud.hot.play.get_center(),false)
    check(not a.paused and a.direction().is_zero_approx(),"resume without sticky key")
    tap(KEY_TAB)
    check(a.selected==1 and a.player.transform.is_equal_approx(previous),"switch in place")
    tap(KEY_TAB)
    check(a.selected==2,"original")
    tap(KEY_TAB)
    check(a.selected==0,"switch back")
    tap(KEY_R)
    check(a.player.position==Course.START and a.course.index==0 and a.course.timer==0. and a.player.steps==0,"reset")
    tap(KEY_F)
    await process_frame
    check(a.hud.debug_open,"diagnostics")
    tap(KEY_B)
    check(not a.player.planting,"baseline")
    tap(KEY_B)
    tap(KEY_F)
    tap(KEY_C)
    ticks(160)
    check(a.overhead and a.view_mix > .99,"camera")
    for pos in Course.ROUTE:
        check(a.camera.is_position_in_frustum(pos),"pad in overhead")
    tap(KEY_C)
    ticks(125)
    mouse(Vector2(420,415),MOUSE_BUTTON_WHEEL_UP,true)
    check(a.zoom<1.,"zoom")
    mouse(a.hud.stick+Vector2(65,0),MOUSE_BUTTON_LEFT,true)
    check(a.direction().x>.95,"mouse joystick")
    mouse(Vector2(12,12),MOUSE_BUTTON_LEFT,false)
    check(a.direction().is_zero_approx(),"mouse release")
    joy_axis(JOY_AXIS_LEFT_X,.11)
    check(a.direction().is_zero_approx(),"gamepad deadzone")
    joy_axis(JOY_AXIS_LEFT_X,.6)
    tests.pad_proportional = a.direction().length()
    check(a.direction().x>.4 and a.direction().x<.65,"gamepad analog")
    joy_axis(JOY_AXIS_LEFT_X,0.)
    joy_button(JOY_BUTTON_DPAD_LEFT,true)
    joy_button(JOY_BUTTON_A,true)
    ticks(20)
    check(a.hud.boosting and a.direction()==Vector2.LEFT,"gamepad dpad and boost")
    a._joy_connection(1,false)
    ticks(1)
    check(not a.hud.boosting and a.direction()==Vector2.ZERO,"disconnect")
    tap(KEY_R)
    report.inputs = tests


func screen(dim: Vector2i) -> void:
    root.size = dim
    await process_frame
    await process_frame
    a.reset()
    var h := a.hud
    var stick := h.stick
    var button: Vector2 = h.hot.boost.get_center()
    touch(5,stick,true)
    drag(5,stick+Vector2(0,-62))
    touch(6,button,true)
    ticks(125)
    var point := a.camera.unproject_position(a.player.position)
    var hit_size := 72.*h.unit*root.get_final_transform().x.length()
    var info := {"size":[dim.x,dim.y],"hud_unit":h.unit,"axis":[a.direction().x,a.direction().y],
        "view_button_hit_width_px":hit_size,
        "boost":h.boosting,"root_m":[a.player.position.x,a.player.position.z],
        "viewport":[h.size.x,h.size.y],"root_pixel":[point.x,point.y]}
    report.screens.append(info)
    check(a.direction().y < -.9 and h.boosting and a.player.travel_m > .1,"touch+boost "+str(dim))
    check(Rect2(Vector2.ZERO,h.size).has_point(point),"follow projection "+str(dim))
    check(not h.hot.plant.intersects(h.hot.diagnostics),"touch layout")
    check(hit_size>=40.,"touch target width")
    var control_bounds := Rect2(stick-Vector2.ONE*102,Vector2.ONE*204)
    check(not control_bounds.intersects(h.hot.trails) and not h.hot.trails.intersects(h.hot.boost),"stick spacing")
    touch(5,stick,false)
    ticks(1)
    check(a.direction().is_zero_approx() and h.boosting,"independent multi-touch release")
    touch(6,button,false)
    ticks(1)
    check(not h.boosting,"boost release")
    touch(8,h.hot.avatar.get_center(),true)
    touch(8,h.hot.avatar.get_center(),false)
    check(a.selected==1,"touch avatar")
    a.select_actor(0)
    var p := (h.stage*.41)
    touch(9,p,true)
    drag(9,p+Vector2(64.,0.))
    check(a.direction().x>.96,"floating stick")
    a._notification(Node.NOTIFICATION_APPLICATION_FOCUS_OUT)
    check(a.paused and h.stick_id==h.NONE,"focus loss")
    tap(KEY_ESCAPE)
    check(not a.paused and a.direction().is_zero_approx(),"escape")


func imports() -> void:
    var dir := ProjectSettings.globalize_path("res://").path_join("../stanceik/viewer/demo").simplify_path()
    if DirAccess.dir_exists_absolute(dir):
        for file in ["","cycle.glb","scout_loop.glb","hauler_loop.glb"]:
            var path := dir if file=="" else dir.path_join(file)
            a._files(PackedStringArray([path]))
            var ok := a.hud.bad_input==0. and a.selected==-1
            check(ok,"drop "+file)
            if ok:
                ticks(2)
                report.imports.append({"file":a.player.clip.source_file,"contacts":a.player.clip.label_source,
                    "action":a.player.clip.action,"root_track":a.player.clip.root_track})
        var model := a.player.clip
        a._files(PackedStringArray([dir.path_join("motion.glb")]))
        check(a.player.clip == model and a.hud.bad_input>0.,"reject non-loop")
    a.select_actor(0)
    var current := a.player.clip
    check(not a.load_file("res://assets/scout.bin","res://assets/hauler.json"),"wrong sidecar")
    check(not a.load_file("res://assets/labels.json"),"non-GLB rejection")
    var cache := ProjectSettings.globalize_path("res://.local")
    DirAccess.make_dir_recursive_absolute(cache)
    var report_path := cache.path_join("rejected.json")
    for field in ["time_s","contact_intervals","character"]:
        var test: Dictionary = JSON.parse_string(FileAccess.get_file_as_string("res://assets/scout.json"))
        if field=="time_s":
            test.time_s[2] = -1.
        elif field=="contact_intervals":
            test.contact_intervals.LeftHeel = [[0,200000]]
        else:
            test.character.sole.Left = {"markers_m":[[1],null]}
        var output := FileAccess.open(report_path,FileAccess.WRITE)
        output.store_string(JSON.stringify(test))
        output.close()
        check(not a.load_file("res://assets/scout.bin",report_path),"malformed "+field)
    DirAccess.remove_absolute(report_path)
    check(a.player.clip==current,"preserve active model on failure")
    a.reset()


func mechanics() -> void:
    var m := a.player
    m.reset(Course.ROUTE[0])
    m.speed_m_s = 1.
    for f in m.feet:
        f.mask = 0
    a.course.advance(DT,m)
    check(a.course.index==0,"root alone cannot collect")
    for f in m.feet:
        f.mask = 3
        f.actual.origin.y += .14
    a.course.advance(DT,m)
    check(a.course.index==0,"airborne foot cannot collect")
    a.reset()
    var samples := {}
    for i in 3:
        a.select_actor(i)
        a.reset()
        var reverse := 0.0
        var align_s := 0.
        var start := m.position
        for k in 180:
            a.advance(DT,Vector2.UP)
            reverse = maxf(reverse,m.position.z-start.z)
            if align_s==0. and absf(m.yaw)>deg_to_rad(171.):
                align_s = (k+1)*DT
        check(reverse<.04 and align_s>0. and align_s<1.,"reversal from rest")
        var step := 0.
        var bypass := 0.
        var planted := 0.
        for k in 560:
            if k in [83,168,310,442]:
                a.command("plant")
            var prior := [m.feet[0].actual,m.feet[1].actual]
            a.advance(DT,Vector2.from_angle(.021*k))
            for s in 2:
                var f := m.feet[s]
                step = maxf(step,f.actual.origin.distance_to(prior[s].origin))
                if m.ik_mix==0. and m.move_blend==1.:
                    bypass = maxf(bypass,f.actual.origin.distance_to(f.raw.origin))
                if m.ik_mix==1. and f.mask:
                    planted = maxf(planted,f.actual.origin.distance_to(f.target.origin))
        check(step<.12 and bypass<.0001 and planted<.001,"diagnostic blend")
        samples[a.ACTORS[i]] = {"reverse_backtrack_m":reverse,"time_to_171_deg_s":align_s,
            "toggle_peak_ankle_step_mm":step*1000,"bypass_pose_error_mm":bypass*1000,
            "active_stance_error_mm":planted*1000}
    a.hud.debug_open = false
    report["response"] = samples


func boundary() -> void:
    # Approach the circular rim from 12 different bearings. Hold the outward
    # input through the stop, then reverse while continuing to hold boost.
    var m := a.player
    var rows := {}
    for id in 3:
        a.select_actor(id)
        var stopped := 0.
        var nearest := INF
        var outside := 0.
        for i in 12:
            var theta := i*TAU/12.
            var axis := Vector2(sin(theta),cos(theta))
            m.reset(Vector3(axis.x,0.,axis.y)*(m.radius-.12),theta)
            for k in 75:
                m.control(DT,axis,true)
                outside = maxf(outside,m.position.length()-m.radius)
            stopped = maxf(stopped,m.speed_m_s)
            for k in 190:
                m.control(DT,-axis,true)
                outside = maxf(outside,m.position.length()-m.radius)
            nearest = minf(nearest,m.radius-m.position.length())
        rows[a.ACTORS[id]] = {"bearings":12,"max_stop_speed_m_s":stopped,
            "max_overshoot_mm":outside*1000.,"min_reentry_m":nearest}
        check(stopped<.001 and outside<.00001 and nearest>1.0,"rim "+a.ACTORS[id])
    report.boundary = rows


func _hit(index: int, side: int, point: Vector3) -> void:
    var distance := point.slide(Vector3.UP).distance_to(a.course.location(index-1))
    check(distance<=Course.RADIUS+.0001 and absf(point.y)<.035,"foot inside checkpoint")
    check(a.player.feet[side].mask!=0,"checkpoint with grounded foot")
    hits.append({"pad":index,"side":side,"t":a.course.timer,"radius_m":distance,"height_mm":point.y*1000.})


func route(id: int) -> void:
    check(a.select_actor(id),"select actor")
    a.reset()
    hits = []
    var m := a.player
    var c := a.course
    var probe := Metrics.new()
    probe.capture(m,0.)
    var n := 0
    var speed := 0.
    var yaw := 0.
    var min_margin := INF
    var laps := []
    # Steer by the current destination alone. No teleport, phase or pose intervention.
    while n<120*80 and c.laps<2:
        var vec := c.destination() - m.position
        var axis := Vector2(vec.x,vec.z).normalized() if c.hold==0. else Vector2.ZERO
        a.advance(DT,axis,c.laps==1)
        probe.capture(m,DT)
        speed = maxf(speed,m.speed_m_s)
        yaw = maxf(yaw,absf(m.turn_rate))
        if c.laps > laps.size():
            laps.append(c.last_time)
        for world in [m.position,m.clip.global_bone(m.clip.hips).origin]:
            var p := a.camera.unproject_position(world)/a.hud.size
            min_margin = minf(min_margin,minf(minf(p.x,p.y),minf(1.-p.x,1.-p.y)))
        n += 1
    var title: String = a.ACTORS[id]
    var row := {"laps_s":laps,"hits":hits,"travel_m":m.travel_m,"max_m_s":speed,"max_yaw_deg_s":rad_to_deg(yaw),
             "footfalls":m.steps,"step_cues":a.feedback.impact_count,"viewport_min_margin":min_margin,"metrics":probe.result()}
    report.routes[title] = row
    check(laps.size()==2 and c.reverse and hits.size()==12,title+" forward and return")
    check(a.feedback.cue_count==hits.size() and m.steps==a.feedback.impact_count,title+" feedback")
    check(row.metrics.finite and row.metrics.max_segment_error_mm<.02,title+" valid IK")
    check(min_margin > .1,title+" framing")
    check(row.metrics.box_overlap_samples==0,title+" boot clearance")
    var p: Dictionary = row.metrics.planted
    check(row.metrics.turning_s>3. and p.turns.marker_slip_cm_s<.1,title+" turn measurement")
    check(p.max_stance_height_error_mm<.5 and p.peak_marker_excursion_mm<1.,title+" floor and lock")
    if m.clip.use_boot_mesh:
        check(p.turns.outsole_seconds>2. and p.turns.outsole_slip_cm_s<2.,title+" mesh during turns")
    print(title," laps ",laps,"  steps ",m.steps,"  slip ",row.metrics.planted.marker_slip_cm_s,"  outsole ",row.metrics.planted.outsole_slip_cm_s)


func run() -> void:
    root.size = Vector2i(1280,800)
    a = Scene.instantiate()
    root.add_child(a)
    a.set_physics_process(false)
    a.course.collected.connect(_hit)
    await process_frame
    await process_frame
    check(a.ready_to_play and a.harbour.sun.shadow_enabled,"loaded with sun shadows")
    check(a.feedback.stride_sfx.data.size()>4000 and a.feedback.note_sfx.data.size()>10000,"PCM cues")
    await controls()
    for dim in [Vector2i(1280,800),Vector2i(844,390),Vector2i(390,844),Vector2i(1024,768)]:
        await screen(dim)
    root.size = Vector2i(1280,800)
    await process_frame
    imports()
    mechanics()
    boundary()
    for id in 3:
        route(id)
    a.free()
    report["checks"] = checks
    report["failures"] = failures
    var output := FileAccess.open("res://results/game.json",FileAccess.WRITE)
    output.store_string(JSON.stringify(report,"  ",false,true)+"\n")
    output.close()
    print("checks ",checks," failed ",failures.size())
    quit(0 if failures.is_empty() else 1)
