extends "res://src/paint.gd"
## Logical canvas coordinates are shared by hit testing, dragging and drawing.

const Motor = preload("res://src/motor.gd")
const Course = preload("res://src/course.gd")
const Feedback = preload("res://src/feedback.gd")
const NONE := -2
const MOUSE := -1
const STICK_TRAVEL := 65.
signal command(action: String)

var labels: Dictionary
var actor: Motor
var course: Course
var fx: Feedback
var title := ""
var paused := false
var overhead := false
var debug_open := false
var boosting := false
var pad := false
var axis := Vector2.ZERO
var stage := Vector2(1280,800)
var unit := 1.
var portrait := false
var stats_position := Vector2.ZERO
var stick := Vector2.ZERO
var pivot := Vector2.ZERO
var stick_id := NONE
var boost_id := NONE
var virtual_axis := Vector2.ZERO
var hot := {}
var hover := ""
var bad_input := 0.0
var reading := 0.0
var base_reading := 0.0
var speed := 0.0
var sample_age := 0.0
var pulse := 0.0


func build(m: Motor, route: Course, feedback: Feedback) -> void:
    labels = JSON.parse_string(FileAccess.get_file_as_string("res://assets/labels.json"))
    actor = m
    course = route
    fx = feedback
    mouse_filter = Control.MOUSE_FILTER_IGNORE
    set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
    resized.connect(layout)
    layout()


func layout() -> void:
    var screen := size if size.x > 1. else Vector2(1280,800)
    portrait = screen.x/screen.y < .71
    var short_display := get_window().size.y < 570
    unit = screen.x/648. if portrait else minf(screen.x/1000.,screen.y/(665. if short_display else 800.))
    stage = screen/unit
    var w := stage.x
    var h := stage.y
    stick = Vector2(135,h-(227 if portrait else 138))
    stats_position = Vector2(w-310,202. if portrait else h-538.)
    pivot = stick
    if stick_id != NONE:
        release_all()
    hot = {
        "avatar":Rect2(26,24,218,72),
        "view":Rect2(w-232,29,60,60),
        "reset":Rect2(w-159,29,60,60),
        "pause":Rect2(w-86,29,60,60),
        "map":Rect2(31,113,122,122),
        "trails":Rect2(w*.5-155,h-93,310,65),
        "boost":Rect2(w-178,h-181,146,146),
        "sound":Rect2(w-256,h-93,60,60),
        "diagnostics":Rect2(w-244,h-169,60,60),
        "plant":Rect2(stats_position+Vector2(19,262),Vector2(246,47)),
        "play":Rect2(w*.5-156,h*.5+105,312,54),
    }
    if portrait:
        hot.map = Rect2(31,203,122,122)
        hot.trails = Rect2(w*.5-155,h-101,310,65)
        hot.boost = Rect2(w-188,h-294,146,146)
        hot.sound = Rect2(58,h-101,65,65)
        hot.diagnostics = Rect2(w-123,h-101,65,65)
    queue_redraw()


func release_all() -> void:
    stick_id = NONE
    boost_id = NONE
    pivot = stick
    virtual_axis = Vector2.ZERO
    hover = ""


func _hit(p: Vector2) -> String:
    if paused:
        return "pause" if hot.play.has_point(p) or hot.pause.has_point(p) else ""
    for key in hot:
        if key=="play" or (key=="plant" and not debug_open) or (key=="map" and overhead):
            continue
        var bounds: Rect2 = hot[key]
        if key in ["view","reset","pause","diagnostics","sound"]:
            bounds = bounds.grow(6.)
        if bounds.has_point(p):
            return key
    return ""


func _move(id: int, p: Vector2) -> void:
    if id == stick_id:
        var delta := (p-pivot)/STICK_TRAVEL
        var r := clampf((delta.length()-.10)/.90,0.,1.)
        virtual_axis = delta.normalized()*r
    elif id == MOUSE:
        hover = _hit(p)


func _pointer(id: int, p: Vector2, down: bool) -> void:
    if not down:
        if id == stick_id:
            stick_id = NONE
            virtual_axis = Vector2.ZERO
            pivot = stick
        if id == boost_id:
            boost_id = NONE
        return
    var button := _hit(p)
    if button == "boost":
        if boost_id == NONE:
            boost_id = id
    elif not button.is_empty():
        command.emit("view" if button=="map" else button)
    elif not paused and stick_id == NONE and p.x < stage.x*.54 and p.y > (190. if portrait else 97.):
        stick_id = id
        pivot = stick if stick.distance_to(p) < 119. else p.clamp(Vector2(110,119),stage-Vector2(110,110))
        _move(id,p)


func _input(event: InputEvent) -> void:
    if actor == null:
        return
    if event is InputEventScreenTouch:
        _pointer(event.index,event.position/unit,event.pressed and not event.canceled)
    elif event is InputEventScreenDrag:
        _move(event.index,event.position/unit)
    elif event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT:
        _pointer(MOUSE,event.position/unit,event.pressed)
    elif event is InputEventMouseMotion:
        _move(MOUSE,event.position/unit)
    else:
        return
    queue_redraw()
    get_viewport().set_input_as_handled()


func update_readings(dt: float) -> void:
    pulse += dt
    bad_input = maxf(0.,bad_input-dt)
    sample_age += dt
    if sample_age > .095:
        reading = actor.slide_cm_s
        base_reading = actor.baseline_cm_s
        speed = actor.speed_m_s
        sample_age = 0.
    queue_redraw()


func _draw() -> void:
    if not is_instance_valid(actor) or actor.clip == null:
        return
    draw_set_transform(Vector2.ZERO,0.,Vector2.ONE*unit)
    _layout_draw()


func _layout_draw() -> void:
    _avatar()
    _progress()
    for action in ["view","reset","pause"]:
        _button(action)
    if not overhead:
        _radar()
    if paused:
        _pause_menu()
    else:
        _joystick()
        _boost()
        _feet()
        for action in ["sound","diagnostics"]:
            _button(action)
        if debug_open:
            _readout()
        elif not actor.planting:
            var p := Vector2(stage.x-112.,stage.y-(340 if portrait else 223))
            panel(Rect2(p-Vector2(79,22),Vector2(158,44)))
            word(labels.baseline,p,18,AMBER)
        if course.hold > 0.0:
            _finish()
    if bad_input > 0.0:
        var pos := Vector2(stage.x*.5,236 if portrait else 141)
        panel(Rect2(pos-Vector2(195,23),Vector2(390,46)),DARK,POP)
        word(labels.errorInput,pos,17,TEXT)


func _avatar() -> void:
    var r: Rect2 = hot.avatar
    panel(r,DARK,MINT if hover=="avatar" else EDGE)
    var p := r.position+Vector2(38,36)
    var color := MINT if title=="Scout" else AMBER if title=="Hauler" else TEXT
    disk(p,24.,PLATE)
    box(Rect2(p-Vector2(16,12),Vector2(32,24)),color,8)
    box(Rect2(p-Vector2(12,7),Vector2(24,12)),DARK,5)
    for i in [-1,1]:
        disk(p+Vector2(5*i,-1),2.6,color)
        line(p+Vector2(18*i,-5),p+Vector2(18*i,5),color,3.)
    if title=="Scout":
        line(p-X*5-Y*11,p-X*10-Y*19,color,2.)
        disk(p-X*10-Y*19,2.75,color)
    elif title=="Hauler":
        line(p-X*12-Y*15,p+X*12-Y*15,color,3.)
    word(labels.testTrack,r.position+Vector2(74,21),15,SUB,-1)
    word(title,r.position+Vector2(73,46),21 if title==labels.original else 23,TEXT,-1)
    cap("X" if pad else "Tab",r.position+Vector2(184,36),40)


func _progress() -> void:
    var p := Vector2(stage.x*.5,149. if portrait else 60.)
    var n := Course.ROUTE.size()
    panel(Rect2(p-Vector2(178,36),Vector2(356,72)))
    gem(p+Vector2(-150,-10),9,AMBER)
    gem(p+Vector2(-150,-10),4,DARK)
    word(labels.marker,p+Vector2(-132,-11),16,SUB,-1)
    word("%d / %d"%[course.index,n],p+Vector2(-25,-11),18,TEXT,1)
    for i in n:
        var col := MINT if i < course.index else AMBER if i == course.index else EDGE
        box(Rect2(p+Vector2(-157+i*23,10),Vector2(18,7)),col,3)
    line(p-X*2-Y*19,p-X*2+Y*19,EDGE,1.)
    pictogram("time",p+Vector2(28,0),MINT)
    word(_clock(course.timer),p+Vector2(54,0),23,TEXT,-1)


func _clock(t: float) -> String:
    var ticks := floori(t*100.)
    return "%02d:%02d.%02d"%[ticks/6000,(ticks/100)%60,ticks%100]


func _button(which: String) -> void:
    var r: Rect2 = hot[which]
    var p := r.get_center()
    var active := (which=="view" and overhead) or (which=="diagnostics" and debug_open)
    var c := MINT if active else TEXT
    var mode := which
    if which=="sound" and not fx.sound:
        mode = "muted"
        c = SUB
    if which=="pause" and paused:
        mode = "play"
    var over := hover==which
    panel(r,PLATE if over or active else DARK,MINT if over or active else EDGE)
    pictogram(mode,p,c)
    if over and not paused:
        var key: String = {"reset":"R","view":"C","pause":"Space","sound":"M","diagnostics":"F"}[which]
        var token: String = labels.get(which,"")
        var header := key if token=="" else token+"  "+key
        var pos := p-X*110. if which in ["diagnostics","sound"] else p+Y*55.
        pos.x = clampf(pos.x,82.,stage.x-82.)
        box(Rect2(pos-Vector2(74,16),Vector2(148,32)),DARK,11)
        word(header,pos,15,TEXT)


func _radar() -> void:
    var p: Vector2 = hot.map.get_center()
    disk(p+Y*3,60,SHADOW)
    disk(p,60,FAINT)
    ring(p,59,MINT if hover=="map" else EDGE,1.5)
    ring(p,49,EDGE,1.25)
    ring(p,28,EDGE,1.)
    for i in 4:
        var d := Vector2.from_angle(i*PI*.5)
        line(p+d*47,p+d*54,SUB,2.)
    for i in Course.ROUTE.size():
        var point := course.location(i)
        var q := p+Vector2(point.x,point.z)*8.5
        if i==course.index:
            ring(q,8.+sin(pulse*5.),AMBER,1.6)
            gem(q,5.,AMBER)
        else:
            disk(q,3.4,MINT if i < course.index else SUB)
    var a := p+Vector2(actor.position.x,actor.position.z)*8.5
    var d := Vector2(sin(actor.yaw),cos(actor.yaw))
    var n := d.orthogonal()
    disk(a,7,DARK)
    poly([a+d*10.,a-d*5.+n*6.,a-d*2.,a-d*5.-n*6.],TEXT)


func _joystick() -> void:
    var p := pivot
    var active := axis.length_squared() > .005
    disk(p+Y*4,102.,SHADOW)
    disk(p,101.,FAINT)
    ring(p,100.,MINT if stick_id != NONE else EDGE,2.)
    ring(p,64.,EDGE,1.4)
    for i in 32:
        var d := Vector2.from_angle(i*TAU/32.)
        if i%8==0:
            word(["D","S","A","W"][i/8],p+d*82.,18,MINT if axis.dot(d)>.35 else TEXT)
        else:
            line(p+d*92.,p+d*(86. if i%4==0 else 89.),EDGE,1.75)
    if active:
        arc(p,98.,axis.angle()-.37,axis.angle()+.37,MINT,4.)
        line(p,p+axis*55.,EDGE,9.)
    var q := p + axis.limit_length(1.)*46.
    disk(q+Y*4,34,Color("041b2d"))
    disk(q,34,MINT if active else PLATE)
    ring(q,33,MINT if active else SUB,2)
    ring(q,23,DARK if active else EDGE,1.5)
    disk(q,6,DARK if active else MINT)


func _boost() -> void:
    var p: Vector2 = hot.boost.get_center()
    disk(p+Y*4,72.,SHADOW)
    disk(p,72.,DARK)
    ring(p,70.,AMBER if hover=="boost" or boosting else EDGE,2.5)
    disk(p,61,AMBER if boosting else PLATE)
    pictogram("speed",p-Y*(16. if boosting else 12.),DARK if boosting else AMBER)
    word("A" if pad else "Shift",p+Y*23,18,DARK if boosting else TEXT)


func _feet() -> void:
    var r: Rect2 = hot.trails
    var p := r.get_center()
    panel(r,DARK,MINT if hover=="trails" else EDGE)
    for s in 2:
        var q := p+X*(-121.+32.*s)
        var c := MINT if s==0 else AMBER
        var mask := actor.feet[s].mask
        if fx.contact_age[s] < .15:
            disk(q,15.,PLATE)
        box(Rect2(q-Vector2(9,18),Vector2(18,20)),c if mask&2 else EDGE,7)
        box(Rect2(q-Vector2(8,-6),Vector2(16,12)),c if mask&1 else EDGE,5)
    line(p-X*58-Y*18,p-X*58+Y*18,EDGE,1.)
    word("%.2f"%speed,p-X*36,24,TEXT,-1)
    word("m/s",p+X*40,16,SUB,-1)
    line(p+X*91-Y*18,p+X*91+Y*18,EDGE,1.)
    pictogram("steps",p+X*122,MINT if fx.trails else EDGE)


func _readout() -> void:
    var p := stats_position
    panel(Rect2(p,Vector2(284,328)))
    word(labels.diagnostics,p+Vector2(20,27),20,TEXT,-1)
    word(labels.mesh if actor.clip.use_boot_mesh else labels.marker,p+Vector2(217,27),14,SUB,1)
    cap("F",p+Vector2(247,27),32.)
    line(p+Vector2(19,51),p+Vector2(265,51),EDGE,1.)
    var values := ["%.3f cm/s"%reading,"%.2f cm/s"%base_reading,
                   "%.2f m"%actor.travel_m,"%.3f s"%actor.phase]
    for i in 4:
        var q := p+Y*(78.+36*i)
        var key: String = ["slideSpeed","baseline","travel","timing"][i]
        word(labels[key],q+X*20,16,SUB,-1)
        word(values[i],q+X*264,17,MINT if i==0 else TEXT,1)
    for j in 2:
        var q := p+Vector2(20,213+j*13)
        box(Rect2(q,Vector2(244,8)),PLATE,4)
        for interval in actor.clip.windows[2*j]+actor.clip.windows[2*j+1]:
            var a: float = 244.*interval.x/actor.clip.duration
            var b: float = 244.*interval.y/actor.clip.duration
            box(Rect2(q+X*a,Vector2(maxf(b-a,1.),8)),MINT if j==0 else AMBER,3)
    var cursor := p+Vector2(20.+244.*actor.phase/actor.clip.duration,210)
    line(cursor,cursor+Y*27,TEXT,2.5)
    var r: Rect2 = hot.plant
    box(r,PLATE,11,MINT if hover=="plant" else EDGE)
    cap("B",r.position+Vector2(25,23),29.)
    word(labels.footPlant,r.position+Vector2(52,23),17,TEXT,-1)
    var v := r.position+Vector2(214,23)
    box(Rect2(v-Vector2(16,9),Vector2(32,18)),MINT if actor.planting else EDGE,9)
    disk(v+X*(7. if actor.planting else -7.),7.,DARK)


func _finish() -> void:
    var p := Vector2(stage.x*.5,243. if portrait else 156.)
    panel(Rect2(p-Vector2(182,36),Vector2(364,72)),DARK,MINT)
    disk(p-X*147,18.,MINT)
    check(p-X*147,DARK,1.25)
    word(labels.loop+"  %d"%course.laps,p-X*110,18,TEXT,-1)
    word(_clock(course.last_time),p+X*152,25,MINT,1)


func _pause_menu() -> void:
    box(Rect2(Vector2.ZERO,stage),Color("04182786"),0)
    var p := stage*.5
    panel(Rect2(p-Vector2(240,190),Vector2(480,380)),DARK,EDGE)
    word(labels.controls,p-Y*151,25,TEXT)
    line(p-X*209-Y*122,p+X*209-Y*122,EDGE,1.)
    for i in 8:
        var q := p+Vector2(-177+(i%2)*212,-88+(i/2)*48)
        var key: String = ["Tab","Shift","C","T","R","F","Space","B"][i]
        if pad:
            key = ["X","A","Y","RB","B","LB","Start","RS"][i]
        var label: String = ["avatar","speed","view","trails","reset","diagnostics","pause","footPlant"][i]
        cap(key,q,56.)
        word(labels[label],q+X*40.,16,TEXT,-1)
    var r: Rect2 = hot.play
    box(r,MINT,13)
    pictogram("play",r.get_center()-X*38,DARK)
    word(labels.play,r.get_center()+X*12,20,DARK)
