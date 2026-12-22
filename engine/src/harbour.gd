extends Node3D
## A floating instrument platform. Only the circular, level deck is walkable.

const P = preload("res://src/parts.gd")
const UP = Vector3.UP
const WATER := -1.12
const LIMIT := 5.18
const OUTER := 6.26

var sun: DirectionalLight3D
var tide: Node3D
var rotor: Node3D
var vanes: Array[Node3D] = []
var floats: Array[Node3D] = []
var glints: Node3D
var rng := RandomNumberGenerator.new()
var elapsed := 0.0


func build() -> void:
    rng.seed = 110429
    _lighting()
    _deck()
    _edge()
    _water()
    _islands()
    _tower(Vector3(-4.65,WATER,-8.23))
    _turbine(Vector3(4.95,WATER,-9.75),.576)
    _turbine(Vector3(7.40,WATER,-12.47),.45)
    _turbine(Vector3(-12.94,WATER,-8.98),.74)
    for pos in [Vector2(-7.1,1.6),Vector2(7.8,-1.8),Vector2(1.8,-9.3),
                Vector2(-3.8,-12.1),Vector2(6.2,6.8),Vector2(-5.2,7.7)]:
        _buoy(pos)


func _lighting() -> void:
    var world := WorldEnvironment.new()
    var env := Environment.new()
    env.background_mode = Environment.BG_COLOR
    env.background_color = Color("96d5dd")
    env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
    env.ambient_light_color = Color("d9eeff")
    env.ambient_light_energy = .73
    env.reflected_light_source = Environment.REFLECTION_SOURCE_DISABLED
    env.tonemap_mode = Environment.TONE_MAPPER_FILMIC
    env.tonemap_white = 2.1
    env.tonemap_exposure = 1.07
    world.environment = env
    add_child(world)
    sun = DirectionalLight3D.new()
    sun.name = "Sun"
    sun.light_color = Color("fff1d7")
    sun.light_energy = 1.55
    sun.shadow_enabled = true
    sun.directional_shadow_mode = DirectionalLight3D.SHADOW_PARALLEL_4_SPLITS
    sun.directional_shadow_max_distance = 42.0
    sun.directional_shadow_split_1 = .18
    sun.directional_shadow_split_2 = .38
    sun.directional_shadow_split_3 = .64
    sun.shadow_bias = .028
    sun.shadow_normal_bias = .52
    sun.shadow_blur = 1.4
    add_child(sun)
    sun.look_at(Vector3(.62,-1.0,-.46),UP)
    var rim := DirectionalLight3D.new()
    rim.name = "Sea bounce"
    rim.light_color = Color("a8edff")
    rim.light_energy = .36
    add_child(rim)
    rim.look_at(Vector3(-.46,-.25,.8),UP)


func _deck() -> void:
    var p := P.new()
    # Raised hull and segmented rim. The top surface is exactly Y = 0.
    p.tube(P.NIGHT,-UP*1.36,-UP*.39,5.65,6.14,64)
    p.tube(P.JADE,-UP*.41,-UP*.25,6.18,6.24,64)
    p.tube(P.SLATE,-UP*.28,-UP*.048,6.35,6.35,64)
    p.tube(P.INK,-UP*.054,-UP*.019,6.35,6.33,64)
    p.tube(P.SEAM,-UP*.025,-UP*.004,OUTER,OUTER,96)
    p.ring(P.DECK,Vector3.ZERO,0,1.35,0,TAU,128)
    for lane in 3:
        var lo: float = [1.36,2.95,4.39][lane]
        var hi: float = [2.94,4.38,5.45][lane]
        var n: int = [12,18,24][lane]
        for i in n:
            var a := (i+.5*(lane%2))*TAU/n
            var b := a+TAU/n
            var finish: String = [P.DECK,"d7dcd2","d0d8d1","d5dbd4"][(i*7+lane)%4]
            p.ring(finish,Vector3.ZERO,lo,hi,a+.004/lo,b-.004/lo,8)
            for d in [-1.,1.]:
                var q: Vector3 = P.ray(a+d*.05/hi)*(hi-.052)
                p.ring(P.SEAM,q+UP*.002,0,.014,0.,TAU,6)
    # Segmented metal service lane.
    for i in 32:
        var a := i*TAU/32.
        p.ring(P.SLATE if i%2 else "406170",UP*.001,5.465,6.115,a+.002,a+TAU/32.-.002,6)
        p.ring(P.PEARL,UP*.001,6.136,6.255,a+.002,a+TAU/32.-.002,6)
        var radial := P.ray(a+PI/32.)
        var along := UP.cross(radial)
        for j in range(-3,4):
            var m := radial*5.92+along*j*.074+UP*.004
            p.line(P.INK,m-radial*.084,m+radial*.084,.042)
        if i%4 == 1:
            p.ring(P.GOLD,UP*.005,5.47,5.57,a+.01,a+.18,4)
        else:
            p.line(P.STEEL,radial*5.52+UP*.003,radial*5.68+UP*.003,.024)
    p.finish(self,"Deck")
    var marks := P.new()
    marks.ring(P.WHITE,UP*.003,5.30,5.37,0,TAU,160)
    marks.ring(P.JADE,UP*.004,5.395,5.439,0,TAU,160)
    marks.ticks(P.WHITE,UP*.004,5.18,5.28,112,.022,0,7)
    marks.ticks(P.JADE,UP*.004,5.04,5.27,16,.046)
    marks.ring(P.WHITE,UP*.002,1.065,1.09,0,TAU,96)
    marks.ticks(P.WHITE,UP*.003,1.10,1.205,48,.024,.0,4)
    marks.ticks(P.SLATE,UP*.003,1.09,1.255,12,.035)
    for i in 4:
        var a := i*PI*.5
        var r := P.ray(a)
        marks.ring(P.WHITE,UP*.003,2.856,2.884,a+.055,a+PI*.5-.055,36)
        marks.arrow(P.JADE,r*4.84+UP*.005,a+PI,.18)
        marks.arrow(P.JADE,r*4.63+UP*.005,a+PI,.18)
        for j in 6:
            marks.line(P.WHITE,r*(1.43+.5*j)+UP*.003,r*(1.64+.5*j)+UP*.003,.039)
    for i in 8:
        var a := (i+.5)*TAU/8.
        for j in 6:
            var angle := a+(j-2.5)*.044
            marks.ring(P.WHITE,UP*.002,4.282,4.326,angle,angle+.024,2)
    marks.finish(self,"Calibration",false)


func _edge() -> void:
    var p := P.new()
    for i in 16:
        var a := i*TAU/16.
        var axis := P.ray(a)
        var right := UP.cross(axis)
        var point := axis*6.15
        var front := axis.z>.34
        var h := .21 if front else .55
        p.box(P.INK,point-UP*.15,Vector3(.57,.49,.59),.08,a)
        p.box(P.STEEL,point+UP*.063,Vector3(.49,.15,.49),.07,a)
        p.box(P.NIGHT,point+UP*(.10+h*.5),Vector3(.27,h,.32),.047,a)
        p.box(P.JADE if i%2 else P.FLAME,point+UP*(h+.045),Vector3(.33,.152,.39),.047,a)
        p.box(P.WHITE,point+UP*(h+.14),Vector3(.34,.065,.39),.038,a)
        p.box(P.LAMP,point+UP*(h+.058)-axis*.198,Vector3(.19,.051,.021),.01,a)
        for d in [-1.,1.]:
            var top: Vector3 = point+UP*.12+d*right*.185
            p.tube(P.INK,top,top+UP*.054,.033,.033,8)
        var next := P.ray(a+TAU/16.)
        if not front and next.z<.34:
            for y in [.33,.58]:
                p.tube(P.INK,axis*6.18+UP*y,next*6.18+UP*y,.024,-1,8)
            p.tube(P.WHITE,axis*6.18+UP*.612,next*6.18+UP*.612,.017,-1,8)
        if i%4 == 1:
            p.tube(P.NIGHT,point-UP*.21,point+axis*.7-UP*.77,.14,.16,8)
            p.tube(P.FLAME,point+axis*.42-UP*.905,point+axis*.42-UP*.66,.394,.382,12)
    # Painted maintenance strips and directional lamps outside the play area.
    for i in 4:
        var a := PI*.25+i*PI*.5
        var r := P.ray(a)
        var tangent := UP.cross(r)
        for j in range(-3,4):
            var q := r*5.67+UP*.008 + tangent*j*.117
            p.line(P.GOLD,q-.074*r-.044*tangent,q+.074*r+.044*tangent,.066)
        p.box(P.NIGHT,r*6.38-UP*.10,Vector3(1.02,.29,.45),.05,a)
        p.box(P.JADE,r*6.43+UP*.061,Vector3(.89,.11,.31),.03,a)
    p.finish(self,"Fenders")


func _water() -> void:
    var ocean := P.new()
    var tones := ["157787","177e8a","19868e","208e94","23959a","2c9fa2","3caaad"]
    var row := 1.95
    for i in range(-26,26):
        for j in range(-26,26):
            var x := i*row
            var z := j*row
            var tone := 3 + roundi(1.32*sin(.55*x+.78*z)+.89*cos(.35*x-.31*z))
            var color: String = tones[clampi(tone,0,6)]
            var p := Vector3(x,WATER,z)
            var u := Vector3.RIGHT*row
            var v := Vector3.BACK*row
            ocean.tri(color,p,p+u,p+v,UP)
            ocean.tri(tones[clampi(tone+rng.randi_range(-1,1),0,6)],p+u+v,p+u,p+v,UP)
    ocean.ring("2a969f",UP*(WATER-.08),39.,130.,0.,TAU,48)
    ocean.finish(self,"Sea",false)
    var foam := P.new()
    for i in 54:
        var a := i*TAU/54.
        var r := 6.3+rng.randf_range(.0,.52)
        foam.ring("6bd6c7",UP*(WATER+.014),r,r+.035,a,a+rng.randf_range(.03,.11),5)
    for i in 480:
        var center := Vector3(rng.randf_range(-18.,18.), WATER+.018, rng.randf_range(-20.,10.))
        if center.length() < 6.7:
            continue
        var h := rng.randf_range(.055,.33)*Vector3.RIGHT
        var w := Vector3.BACK*rng.randf_range(.014,.047)
        foam.quad("48b9b7" if i%4 else "a1ebe0",center-h,center-w,center+h,center+w,UP)
    tide = foam.finish(self,"Foam",false)
    var flecks := P.new()
    for i in 168:
        var center := Vector3(rng.randf_range(-15.,15.),WATER+.026,rng.randf_range(-18.,11.))
        if center.length() < 6.35:
            continue
        var h := rng.randf_range(.06,.185)*Vector3.RIGHT
        flecks.line("85dfd6",center-h,center+h,.02)
    glints = flecks.finish(self,"Reflections",false)


func _islands() -> void:
    var p := P.new()
    for group in [Vector3(-4.7,.87,-8.61), Vector3(-13.,.82,-7.),
                  Vector3(5.1,.69,-9.87), Vector3(7.47,.65,-12.56),
                  Vector3(-2.,.78,-24.), Vector3(16.,1.4,-5.2), Vector3(-9.3,.45,7.8)]:
        var center := Vector3(group.x,WATER,group.z)
        var scale_m: float = group.y
        for i in 14:
            var radial := rng.randf_range(.05,1.64)*scale_m
            var q := center + P.ray(rng.randf_range(0,TAU))*radial
            var rock := rng.randf_range(.32,.92)*scale_m
            var height := (.74*scale_m+rock*.53)*(1.0-radial/(2.1*scale_m))
            var peak := q+UP*height+Vector3.RIGHT*rng.randf_range(-.23,.23)
            var sides := rng.randi_range(5,8)
            var col: String = ["344e60","42616c","3f6871","54777a"][i%4]
            p.tube(col,q-UP*.25,peak,rock,rock*.72,sides)
            if height>.25 and i%3!=2:
                p.tube("527f6c",peak-UP*.026,peak+UP*.078,rock*.73,rock*.68,sides)
                p.tube("83aa70",peak+UP*.076,peak+UP*.112,rock*.68,rock*.57,sides)
                for j in 4:
                    var t := peak+UP*.077+P.ray(j*1.61)*(rock*.27)
                    p.tube("99be76",t,t+UP*rng.randf_range(.14,.42)+P.ray(j*1.61)*.13,.081,.003,4)
            p.ring("64cabc",q+UP*(.035+i*.0008),rock*1.11,rock*1.11+.045,.22*i,1.85+.22*i,10)
    p.finish(self,"Basalt")


func _tower(pos: Vector3) -> void:
    var p := P.new()
    var island := Node3D.new()
    add_child(island)
    island.position = pos
    island.scale = Vector3.ONE*.78
    var o := UP*.83
    p.tube(P.INK,o-UP*.30,o+UP*.16,.835,.84,12)
    p.tube(P.WHITE,o+UP*.16,o+UP*1.02,.627,.54,16)
    p.tube(P.FLAME,o+UP*1.02,o+UP*1.69,.54,.452,16)
    p.tube(P.WHITE,o+UP*1.69,o+UP*2.28,.452,.391,16)
    p.tube(P.NIGHT,o+UP*2.28,o+UP*2.43,.67,.70,16)
    p.tube(P.GLASS,o+UP*2.43,o+UP*3.04,.381,.38,12)
    p.tube(P.BEAM,o+UP*2.59,o+UP*2.87,.39,.39,12)
    for i in 10:
        var r := P.ray(i*TAU/10.)
        p.tube(P.INK,o+r*.39+UP*2.42,o+r*.39+UP*3.05,.032,-1,6)
        p.tube(P.WHITE,o+r*.657+UP*2.42,o+r*.657+UP*2.74,.016,-1,6)
        p.tube(P.WHITE,o+r*.657+UP*2.74,o+P.ray((i+1)*TAU/10.)*.657+UP*2.74,.021,-1,6)
    p.tube(P.FLAME,o+UP*3.03,o+UP*3.31,.55,.18,16)
    p.tube(P.INK,o+UP*3.31,o+UP*3.61,.04,-1,8)
    p.box(P.SLATE,o+Vector3(0,.57,.58),Vector3(.32,.66,.067),.04)
    p.box(P.GLASS,o+Vector3(0,1.995,.413),Vector3(.18,.29,.07),.02)
    p.finish(island,"Beacon")
    var radar := P.new()
    radar.box(P.INK,Vector3.ZERO,Vector3(.99,.096,.14))
    radar.box(P.FLAME,Vector3(.421,0,0),Vector3(.185,.145,.191))
    rotor = radar.finish(island,"Scanner")
    rotor.position = o+UP*3.59


func _turbine(pos: Vector3, scale_m: float) -> void:
    var p := P.new()
    var top := pos+UP*4.38*scale_m
    p.tube(P.SLATE,pos-UP*.33,pos+UP*.29*scale_m,.55*scale_m,.53*scale_m,10)
    p.tube(P.WHITE,pos+UP*.28*scale_m,top,.18*scale_m,.09*scale_m,12)
    p.tube(P.GOLD,pos+UP*.57*scale_m,pos+UP*.91*scale_m,.194*scale_m,.169*scale_m,12)
    p.box(P.WHITE,top,Vector3(.32,.31,.76)*scale_m,.08)
    p.finish(self,"Turbine")
    var p2 := P.new()
    p2.tube(P.FLAME,-Vector3.BACK*.06,Vector3.BACK*.19,.19,.08,12)
    for i in 3:
        var r := Basis(Vector3.BACK,i*TAU/3.)
        var blade := r*UP
        p2.tube(P.WHITE,blade*.10,blade*.48,.053,.106,7)
        p2.tube(P.PEARL,blade*.48,blade*1.51+r*Vector3.RIGHT*.17,.106,.049,7)
        p2.tube(P.FLAME,blade*1.51+r*Vector3.RIGHT*.17,blade*1.72+r*Vector3.RIGHT*.20,.05,.023,7)
    var hub := p2.finish(self,"Wind")
    hub.position = top+Vector3.BACK*.427*scale_m
    hub.scale = Vector3.ONE*scale_m
    hub.rotation.z = vanes.size()*1.15
    vanes.append(hub)


func _buoy(xz: Vector2) -> void:
    var p := P.new()
    p.tube(P.NIGHT,-UP*.12,UP*.094,.235,.235,12)
    p.tube(P.FLAME,UP*.094,UP*.23,.24,.128,12)
    p.tube(P.WHITE,UP*.23,UP*.36,.128,.104,12)
    p.tube(P.FLAME,UP*.36,UP*.47,.104,.078,12)
    p.tube(P.INK,UP*.46,UP*.68,.036,.033,8)
    p.tube(P.SUN,UP*.68,UP*.76,.066,.059,8)
    var item := p.finish(self,"Buoy")
    item.position = Vector3(xz.x,WATER,xz.y)
    floats.append(item)
    var wake := P.new()
    wake.ring("9adfd1",item.position+UP*.042,.38,.407,0,TAU,24)
    wake.finish(self,"Wake",false)


func advance(dt: float) -> void:
    elapsed += dt
    rotor.rotate_y(dt*1.25)
    for hub in vanes:
        hub.rotate_z(dt*.68)
    tide.position.x = sin(elapsed*.53)*.13
    tide.position.z = cos(elapsed*.40)*.09
    glints.position.x = cos(elapsed*.6)*.26
    glints.position.z = sin(elapsed*.25)*.14
    for i in floats.size():
        var t := elapsed*1.7+i*1.333
        floats[i].position.y = WATER + sin(t)*.046
        floats[i].rotation.z = cos(t)*.082
