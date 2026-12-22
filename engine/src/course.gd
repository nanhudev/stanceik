extends Node3D
## Step through the lit pads. Trigger from the actual grounded sole, not the root.

const P = preload("res://src/parts.gd")
const Motor = preload("res://src/motor.gd")
const UP := Vector3.UP
const RADIUS := .78
const START := Vector3(0,0,1.36)
const ROUTE := [
    Vector3(2.82,0,-1.22), Vector3(-1.15,0,-3.74), Vector3(-3.79,0,-.88),
    Vector3(-2.29,0,2.70), Vector3(1.87,0,3.14), Vector3(0,0,0)]
const COMPLETION_HOLD := 2.4
signal collected(index: int, side: int, point: Vector3)
signal lap_finished(duration: float)

var index := 0
var laps := 0
var timer := 0.0
var last_time := 0.0
var best_time := 0.0
var running := false
var hold := 0.0
var elapsed := 0.0
var reverse := false
var hit_age := 12.0
var active: Node3D
var halo: MeshInstance3D
var diamond: MeshInstance3D
var trim: MeshInstance3D
var route_cursor: Node3D
var trail: Array[MeshInstance3D] = []
var done: Array[MeshInstance3D] = []
var burst := Node3D.new()
var shards: Array[MeshInstance3D] = []
var wave: MeshInstance3D


func location(n: int) -> Vector3:
    return ROUTE[ROUTE.size()-2-n] if reverse and n < ROUTE.size()-1 else ROUTE[n]


func destination() -> Vector3:
    return location(mini(index,ROUTE.size()-1))


func build() -> void:
    var tiles := P.new()
    var success := P.new()
    for j in 4:
        var a := j*PI*.5
        success.ring(P.MINT,UP*.013,.665,.75,a+.039,a+PI*.5-.039,20)
    success.line(P.JADE,Vector3(-.205,.013,.004),Vector3(-.045,.013,.14),.070)
    success.line(P.JADE,Vector3(-.055,.013,.14),Vector3(.232,.013,-.175),.070)
    var captured := success.mesh()
    for q in ROUTE:
        tiles.ring(P.SEAM,q+UP*.006,0.0,.80)
        tiles.ring(P.SLATE,q+UP*.007,.651,.773)
        tiles.ring(P.INK,q+UP*.008,.705,.739)
        tiles.ring(P.PEARL,q+UP*.008,0,.647)
        tiles.ring(P.SEAM,q+UP*.009,.510,.523)
        tiles.ring(P.WHITE,q+UP*.009,.536,.584)
        tiles.ticks(P.STEEL,q+UP*.009,.656,.759,24,.016,0,6)
        tiles.ticks(P.WHITE,q+UP*.009,.652,.768,4,.063)
        tiles.ring(P.SEAM,q+UP*.010,.12,.166,PI*.5,TAU+PI*.5,4)
        var item := MeshInstance3D.new()
        item.mesh = captured
        item.position = q
        item.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
        item.visible = false
        add_child(item)
        done.append(item)
    tiles.finish(self,"Pads",false)
    active = Node3D.new()
    active.name = "Target"
    add_child(active)
    var mat := P.new()
    mat.ring(P.FLAME,UP*.011,0,.662)
    mat.ring(P.GOLD,UP*.012,.05,.567)
    mat.ring(P.BEAM,UP*.012,.668,.75)
    mat.ring(P.SUN,UP*.013,.33,.52)
    mat.ring(P.WHITE,UP*.014,.122,.279,0.,TAU,4)
    mat.finish(active,"Landing",false)
    var rim := P.new()
    for j in 4:
        var a := j*PI*.5
        rim.ring(P.FLAME,UP*.012,.857,.916,a+.06,a+.825,14)
        rim.ring(P.SUN,UP*.012,.862,.907,a+.866,a+1.069,6)
        rim.arrow(P.FLAME,P.ray(a)*1.064+UP*.012,a+PI,.18)
    halo = rim.finish(active,"Pulse",false)
    var gem := P.new()
    for j in 6:
        var a := j*TAU/6.
        var b := a+TAU/6.
        var x := P.ray(a)*.209
        var y := P.ray(b)*.209
        gem.tri(P.GOLD if j%2 else P.SUN,x,y,UP*.309,x+y)
        gem.tri(P.FLAME if j%2 else P.DARK_ORANGE,x,y,-UP*.325,x+y)
        gem.tube(P.BEAM,x,y,.016,-1,5)
    diamond = gem.finish(active,"Relay")
    var spin := P.new()
    for j in 3:
        var a := j*TAU/3.
        for i in 7:
            var v := P.ray(a+.155*i)*.32
            var u := P.ray(a+.155*(i+1))*.32
            spin.tube(P.BEAM,v,u,.012,-1,4)
        spin.tube(P.SUN,P.ray(a)*.32-UP*.042,P.ray(a)*.32+UP*.042,.029,-1,6)
    trim = spin.finish(active,"Orbit",false)
    route_cursor = Node3D.new()
    route_cursor.name = "Guide"
    add_child(route_cursor)
    var way := P.new()
    way.arrow(P.DARK_ORANGE,Vector3.ZERO,0,.174)
    way.arrow(P.GOLD,UP*.002+Vector3.BACK*.034,0,.174)
    var vguide := way.mesh()
    for j in 14:
        var chevron := MeshInstance3D.new()
        chevron.mesh = vguide
        chevron.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
        route_cursor.add_child(chevron)
        trail.append(chevron)
    _make_burst()
    reset()


func _make_burst() -> void:
    add_child(burst)
    burst.name = "Signal"
    var p := P.new()
    p.ring(P.ICE,UP*.025,.95,1.)
    wave = p.finish(burst,"Wave",false)
    var spark := P.new()
    spark.box(P.MINT,Vector3.ZERO,Vector3(.051,.133,.044),.011)
    var spr := spark.mesh()
    for j in 18:
        var part := MeshInstance3D.new()
        part.mesh = spr
        if j%3 == 0:
            part.material_override = P.material(P.SUN)
        part.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
        burst.add_child(part)
        shards.append(part)


func reset() -> void:
    reverse = false
    index = 0
    laps = 0
    timer = 0.0
    last_time = 0.0
    running = false
    hold = 0.0
    elapsed = 0.0
    hit_age = 12.0
    _refresh()
    _visuals(START)


func _refresh() -> void:
    active.visible = index < ROUTE.size()
    route_cursor.visible = active.visible
    active.position = destination()
    for i in done.size():
        done[i].position = location(i)
        done[i].visible = i < index


func _collect(side: int, point: Vector3) -> void:
    burst.position = destination()
    hit_age = 0.0
    index += 1
    collected.emit(index,side,point)
    if index == ROUTE.size():
        laps += 1
        last_time = timer
        if best_time <= 0.0 or timer < best_time:
            best_time = timer
        running = false
        hold = COMPLETION_HOLD
        lap_finished.emit(last_time)
    _refresh()


func advance(dt: float, actor: Motor) -> void:
    elapsed += dt
    hit_age += dt
    if hold > 0.0:
        hold = maxf(0,hold-dt)
        if hold == 0:
            index = 0
            timer = 0.0
            reverse = not reverse
            _refresh()
    elif actor.speed_m_s > .015:
        running = true
    if running:
        timer += dt
        if actor.position.distance_to(destination()) < RADIUS+1.3:
            for s in 2:
                var f := actor.feet[s]
                for j in 2:
                    if f.mask & (1<<j):
                        var point := actor.clip.legs[s].marker(f.actual,j)
                        if absf(point.y) < .035 and point.slide(UP).distance_to(destination()) <= RADIUS:
                            _collect(s,point)
                            _visuals(actor.position)
                            return
    _visuals(actor.position)


func _visuals(player: Vector3) -> void:
    var vec := destination()-player
    var d := vec.length()
    var w := 1.0+.043*sin(elapsed*4.8)
    halo.scale = Vector3(w,1,w)
    halo.rotation.y = elapsed*.44
    diamond.position.y = .96+.085*sin(elapsed*3.4)
    diamond.rotation.y = elapsed*1.99
    diamond.scale = Vector3.ONE*(.68+.32*smoothstep(.8,2.0,d))
    trim.position.y = diamond.position.y
    trim.rotation = Vector3(.37, -elapsed*1.38, .20)
    trim.scale = diamond.scale
    route_cursor.position = player + UP*.018
    route_cursor.rotation.y = atan2(vec.x,vec.z)
    for i in trail.size():
        var z := .83+i*.54+fposmod(elapsed*.62,.54)
        var vis := smoothstep(.83,1.3,z)*smoothstep(.97,1.32,d-z)
        trail[i].visible = vis > .03
        if trail[i].visible:
            trail[i].position.z = z
            trail[i].scale = Vector3(vis,1.,vis)
    burst.visible = hit_age < .82
    if not burst.visible:
        return
    var q := hit_age/.82
    var k := .77+1.06*(1.-pow(1.-q,3.0))
    wave.scale = Vector3(k,1,k)
    wave.visible = q < .79
    for i in shards.size():
        var x := P.ray(i*TAU/shards.size())
        var h := (1.47+sin(i*11.)*.54)*(4.*q*(1.-q))
        shards[i].position = x*(.36+q*(.57+.38*cos(i*7.0))) + UP*(h+.09)
        shards[i].rotation = Vector3(i+q*6.,q*3.,i*.52)
        shards[i].scale = Vector3.ONE*maxf(.01,1.-q*q)
