extends Node3D
## A distance-driven motor for a circular, flat play surface. Local +Z is forward.
## The authored clip remains untouched. Every correction is applied to this instance.

const Stride = preload("res://src/stride.gd")
const EPS := 0.00000003
const UP := Vector3.UP

signal foot_strike(side: int, point: Vector3, heading: float, at_s: float, phase_s: float)

class Plant:
    var mask := 0
    var ready := false
    var heading := 0.0
    var target := Transform3D.IDENTITY
    var raw := Transform3D.IDENTITY
    var actual := Transform3D.IDENTITY
    var offset := Vector3.ZERO
    var twist := Quaternion.IDENTITY
    var released := -10.0
    var released_wall := -10.0
    var reach_error := 0.0
    var previous_raw := Transform3D.IDENTITY
    var previous_actual := Transform3D.IDENTITY
    var previous_mask := 0
    var lateral_m := 0.0
    var last_flat := -10.0

var clip: Stride
var feet: Array[Plant] = []
var fault := ""
var planting := true
var ik_mix := 1.0
var radius := INF
var phase := 0.0
var cycles := 0
var clock := 0.0
var seconds := 0.0
var travel_m := 0.0
var yaw := 0.0
var pace := 0.0
var speed_m_s := 0.0
var move_blend := 0.0
var turn_rate := 0.0
var stride_scale := 1.0
var steps := 0
var slide_cm_s := 0.0
var baseline_cm_s := 0.0
var lower_m := 0.0
var balance := Vector3.ZERO
var _px := 0.0
var _pz := 0.0
var _lean := 0.0
var _cushion := 0.0
var _priming := false
var _steering := false
var _last_turn := 1.0
var _walk_rate := 0.0
var _turn_command := 0.0
var _brake := 1.0


func configure(path: String, report: String = "") -> Error:
    var source := Stride.new()
    add_child(source)
    var err := source.load_stride(path, report)
    if err != OK:
        fault = source.fault
        source.free()
        return err
    if is_instance_valid(clip):
        clip.free()
    clip = source
    fault = ""
    reset(position, rotation.y)
    return OK


func reset(origin: Vector3 = Vector3.ZERO, heading: float = 0.0,
           start_s: float = -1.0, stationary: bool = true) -> void:
    ik_mix = 1.0 if planting else 0.0
    _px = origin.x
    _pz = origin.z
    yaw = heading
    transform = Transform3D(Basis(UP, yaw), Vector3(_px, 0.0, _pz))
    phase = clip.spawn_phase if start_s < 0.0 else fposmod(start_s, clip.duration)
    cycles = 0
    steps = 0
    seconds = 0.0
    travel_m = 0.0
    clock = 0.0
    _walk_rate = 0.0
    _turn_command = 0.0
    _brake = 1.0
    _last_turn = 1.0
    stride_scale = 1.0
    move_blend = 0.0 if stationary else 1.0
    pace = 0.0 if stationary else 1.0
    turn_rate = 0.0
    lower_m = 0.0
    balance = Vector3.ZERO
    _lean = 0.0
    _cushion = 0.0
    speed_m_s = clip.speed * pace
    slide_cm_s = 0.0
    baseline_cm_s = 0.0
    feet = [Plant.new(), Plant.new()]
    if stationary or not planting:
        _pose(0.0)
        return
    # A moving start can be midway through an existing support. Reconstruct
    # that contact from the preceding cycle, without emitting fictitious events.
    _priming = true
    var cap := radius
    radius = INF
    _px -= sin(yaw)*clip.distance_m
    _pz -= cos(yaw)*clip.distance_m
    position = Vector3(_px,0,_pz)
    _pose(0.0)
    advance(clip.duration,1.0)
    for foot in feet:
        foot.last_flat -= clock
        foot.released -= clock
        foot.released_wall -= seconds
    _priming = false
    radius = cap
    seconds = 0.0
    clock = 0.0
    cycles = 0
    travel_m = 0.0
    slide_cm_s = 0.0
    baseline_cm_s = 0.0


func control(delta: float, direction: Vector2, fast: bool = false) -> void:
    if delta <= 0.0:
        return
    var magnitude := minf(1.0, direction.length())
    var wants_move := magnitude > .04
    var error := 0.0
    if wants_move:
        error = angle_difference(yaw, atan2(direction.x, direction.y))
        if absf(error) > PI-.001:
            error = _last_turn * PI
        elif absf(error) > .02:
            _last_turn = signf(error)
    # The short-legged character uses a higher cadence, not longer bones.
    var natural := clampf(1.42 / clip.speed, .8, 1.85)
    var ceiling := natural * (1.48 if fast else 1.0)
    var cruise := ceiling * (.15 + .85*magnitude) if wants_move else 0.0
    var target_speed := cruise
    # A reversal uses more, shorter steps. Bound yaw per unit of phase so
    # the old support can lift before the legs twist across one another.
    if wants_move:
        target_speed = maxf(target_speed, 2.52*smoothstep(.12,.74,absf(error)))
    _walk_rate = move_toward(_walk_rate, target_speed, delta*maxf(1.55,natural)*(10.5 if wants_move else 9.3))
    var pivot_rate := minf(5.0, 1.86 * _walk_rate)
    var turn := clampf(error * 13.5, -pivot_rate, pivot_rate)
    _turn_command = move_toward(_turn_command, turn, delta*41.0)
    if not wants_move or _turn_command * error <= 0.0:
        _turn_command = 0.0
    if absf(_turn_command*delta) > absf(error):
        _turn_command = error / delta
    # Pivot with short steps rather than continuing in the old direction.
    var desired_scale := smoothstep(.10,.96,cos(error))
    if wants_move:
        desired_scale *= minf(1.0,cruise/maxf(.01,_walk_rate))
    elif _walk_rate > ceiling:
        desired_scale = _brake
    var angular := absf(_turn_command)/maxf(.1,_walk_rate)
    desired_scale = minf(desired_scale,1.0-.42*smoothstep(1.0,1.96,angular))
    _brake = move_toward(_brake, desired_scale, delta*(10.0 if desired_scale < _brake else 4.9))
    if pace < .001 and wants_move:
        _brake = desired_scale
    var run := _walk_rate
    var gain := _brake
    if is_finite(radius):
        var pos := Vector2(_px, _pz)
        var facing := Vector2(sin(yaw), cos(yaw))
        var into_wall := facing.dot(pos.normalized())
        if into_wall > .0 and pos.length() > radius - .14:
            var buffer := clampf((radius - pos.length())/.14, 0.0, 1.0)
            var fraction := maxf(buffer, sqrt(maxf(0.0, 1.0-into_wall*into_wall)))
            if fraction < .10:
                fraction = 0.0
            run *= maxf(fraction, minf(1.0, absf(_turn_command) / 2.0))
            gain *= lerpf(fraction,1.0, smoothstep(.0,.65,fraction))
    # Handle a partial stride at restart. Retain the step clock but reduce
    # forward travel if it would leave an existing contact beyond leg reach.
    var heading := global_basis.z
    var reach_gain := 1.0
    for s in 2:
        if not feet[s].mask:
            continue
        var leg := clip.legs[s]
        var away := (clip.global_bone(leg.hip).origin - feet[s].target.origin).slide(UP)
        if away.dot(heading) > 0.0:
            var ratio := away.length()/(leg.thigh_m+leg.shin_m)
            reach_gain = minf(reach_gain, 1.0-smoothstep(.45,.57,ratio))
    # Reserve knee flexion at game cadences. At full extension a millimetre
    # of ankle motion can otherwise snap a short leg through a large angle.
    _cushion = move_toward(_cushion,smoothstep(1.04,2.31,run),delta*6.0)
    var moving := smoothstep(0.0, .43*natural, run)
    move_blend = move_toward(move_blend, moving, delta*5.8)
    _steering = true
    advance(delta, run, _turn_command, gain, move_blend, reach_gain)
    _steering = false


func advance(delta: float, rate: float, yaw_per_s: float = 0.0,
             scale_forward: float = 1.0, blend: float = 1.0, reach_gain: float = 1.0) -> void:
    # Split at every footfall and support boundary. Long ticks or high cadences
    # can cross multiple contacts or even a complete loop.
    if delta <= 0.0 or not is_instance_valid(clip):
        return
    move_blend = clampf(blend,0.0,1.0)
    pace = maxf(rate,0.0)
    turn_rate = yaw_per_s
    stride_scale = scale_forward
    var before := travel_m
    if pace < .00001:
        seconds += delta
        speed_m_s = 0.0
        turn_rate = 0.0
        _pose(delta)
        return
    var rest := delta * pace
    while rest > EPS:
        var cut := clip.duration
        for t in clip.cuts:
            if t - phase > EPS:
                cut = t
                break
        var dt := minf(rest, minf(cut - phase, 1.0/90.0))
        var wall := dt / pace
        _integrate(wall, dt, reach_gain)
        seconds += wall
        phase += dt
        clock += dt
        rest -= dt
        var boundary := absf(phase-cut) < EPS
        if boundary:
            phase = cut
        if phase >= clip.duration-EPS:
            cycles += 1
            phase = 0.0
        _pose(wall)
        if boundary and not _priming:
            for event in clip.steps:
                if absf(event.time-phase) < .000002:
                    _emit_step(event.side, event.time)
    speed_m_s = (travel_m-before) / delta


func _integrate(wall: float, dt: float, reach_gain: float) -> void:
    # Exact circular-arc integral for constant rate over this substep.
    var half_turn := .5 * turn_rate * wall
    var mid := yaw + half_turn
    var ds := dt * clip.speed * stride_scale * reach_gain
    var chord := ds if absf(half_turn) < .000001 else ds * sin(half_turn) / half_turn
    # A planted forefoot ahead of the pelvis can sweep across the other
    # leg on a pivot. Shift the body around that support. This correction
    # belongs to steering only. Scripted constant-radius paths stay exact.
    var side := 0.0
    if _steering and absf(turn_rate)>.05:
        var lateral := Vector3(cos(mid),0,-sin(mid))
        var forward := Vector3(sin(mid),0,cos(mid))
        for s in 2:
            if not feet[s].mask:
                continue
            var sign_x := 1. if s==0 else -1.
            var v := feet[s].target.origin - position
            var z := v.dot(forward)
            if turn_rate*sign_x<=0. or z<.01:
                continue
            var width := clip.legs[s].width
            var x := v.dot(lateral)*sign_x
            var weight := 1.-smoothstep(width+.005,width+.095,x)
            var inward := absf(turn_rate)*z + maxf(width-x,0.)*5.5
            side -= sign_x*minf(inward,1.8)*weight*wall
            var carry := smoothstep(.11,.38,z)*smoothstep(.5,3.8,absf(turn_rate))
            chord = maxf(chord,wall*carry*.95)
            ds = maxf(ds,chord)
    var nx := _px + sin(mid)*chord + cos(mid)*side
    var nz := _pz + cos(mid)*chord - sin(mid)*side
    var extent := sqrt(nx*nx+nz*nz)
    if extent > radius:
        nx *= radius/extent
        nz *= radius/extent
        travel_m += sqrt((nx-_px)* (nx-_px) + (nz-_pz)*(nz-_pz))
    else:
        travel_m += sqrt(ds*ds+side*side)
    _px = nx
    _pz = nz
    yaw = wrapf(yaw+2.0*half_turn,-PI,PI)
    transform = Transform3D(Basis(UP,yaw), Vector3(nx,0.0,nz))


func _emit_step(side: int, stamp: float) -> void:
    steps += 1
    var leg := clip.legs[side]
    var pose := feet[side].actual
    var a := leg.marker(pose,0)
    var b := leg.marker(pose,1)
    var point := b if b.y < a.y-.002 else a
    foot_strike.emit(side,point,atan2(b.x-a.x,b.z-a.z),seconds,stamp)


func _relax() -> void:
    var weight := 1.0 - move_blend
    if weight < .0001:
        return
    var skel := clip.skeleton
    for i in clip.relax:
        var q: Quaternion = skel.get_bone_pose_rotation(i)
        var idle: Quaternion = clip.relax[i]
        skel.set_bone_pose_rotation(i, q.slerp(idle, weight).normalized())
    var height := clip.mean_height + .004 * sin(seconds*2.35)
    var shift := Vector3(0.0,height,0.0) - to_local(clip.global_bone(clip.hips).origin)
    clip.position += shift * weight


func _pose(dt: float) -> void:
    clip.position = Vector3.ZERO
    clip.sample(phase)
    for s in 2:
        var f := feet[s]
        f.previous_actual = f.actual
        f.previous_raw = f.raw
        f.previous_mask = f.mask
        f.raw = clip.global_bone(clip.legs[s].foot)
        f.mask = clip.support(phase, s)
    _relax()
    # Blend the diagnostic bypass in local joint space. Keep solving the same
    # anchors off screen, so returning to a live plant does not teleport a foot.
    ik_mix = move_toward(ik_mix,1.0 if planting else 0.0,dt*5.5)
    var weight := 1.0 - (1.0-smoothstep(0.,1.,ik_mix))*smoothstep(.0,1.,move_blend)
    var relaxed := clip.position
    var raw_rot := {}
    if weight < 1.0:
        for leg in clip.legs:
            for i in [leg.hip,leg.knee,leg.foot]:
                raw_rot[i] = clip.skeleton.get_bone_pose_rotation(i)
    var lead := clampf(turn_rate/maxf(.2,pace)*.17,-.50,.50)
    _lean = lerpf(_lean, lead, 1.0-exp(-dt*13.0))
    var need := 0.0
    for s in 2:
        _target(s)
    for s in 2:
        if feet[s].mask == 0 or (feet[s].previous_mask & feet[s].mask) == 0:
            _clear_swing(s,dt)
    _balance(dt)
    for s in 2:
        var leg := clip.legs[s]
        var v := clip.global_bone(leg.hip).origin - feet[s].target.origin
        var span := (leg.thigh_m+leg.shin_m)*(.9975-.024*_cushion)
        var rise := sqrt(maxf(0.0,span*span-v.x*v.x-v.z*v.z))
        need = maxf(need, minf(span*.15,v.y - rise))
    lower_m = maxf(need, lower_m*exp(-dt*maxf(pace,.1)*26.0))
    clip.position.y -= lower_m
    for s in 2:
        _solve(s)
    if weight < 1.0:
        clip.position = relaxed.lerp(clip.position,weight)
        for i in raw_rot:
            var q := clip.skeleton.get_bone_pose_rotation(i)
            clip.skeleton.set_bone_pose_rotation(i,raw_rot[i].slerp(q,weight).normalized())
        for s in 2:
            feet[s].actual = clip.global_bone(clip.legs[s].foot)
    _meter(dt)


func _balance(dt: float) -> void:
    # A wide stance can exhaust vertical reach on the outside of a tight
    # bend. Shift the pelvis a bounded distance toward the planted foot.
    # This does not move the game root or shorten the prescribed path.
    var shift := Vector3.ZERO
    var limit := INF
    for s in 2:
        if not feet[s].mask:
            continue
        var leg := clip.legs[s]
        var span := leg.thigh_m+leg.shin_m
        limit = minf(limit,.21*span)
        var v := feet[s].target.origin - clip.global_bone(leg.hip).origin
        var vertical := maxf(0.0,-v.y-span*.09)
        var reach := sqrt(maxf(0.0,span*span*.994-vertical*vertical))
        var flat := v.slide(UP)
        shift += flat.normalized()*maxf(flat.length()-reach,0.0)
    var goal := shift.limit_length(limit) if shift.length_squared() > 0.0 else Vector3.ZERO
    balance = balance.lerp(goal,1.0-exp(-27.0*dt*maxf(pace,.75)))
    clip.position += global_basis.inverse()*balance


func _target(side: int) -> void:
    var leg := clip.legs[side]
    var f := feet[side]
    var sign_x := 1.0 if side == 0 else -1.0
    var point := to_local(f.raw.origin)
    # Preserve the motion's natural lateral sway. Wider shoes need a minimum
    # swing lane when the two soles pass side by side.
    var width := leg.width + .012
    var near := 1.0 - smoothstep(.05,.36,absf(point.z))
    var lane := width * (.46 + .37*near)
    point.x = sign_x * maxf(sign_x * point.x, lane)
    point.x = lerpf(sign_x*width,point.x,stride_scale)
    # Lay the stride along an arc. The inner and outer lanes traverse
    # different distances, although the pelvis advances by the same phase.
    var angular := _lean/.17
    if absf(angular) > .01:
        var theta := clampf(point.z / clip.speed, -.37, .37)*angular
        var r := clip.speed*stride_scale/angular
        var outward := r-point.x
        point.x = r-outward*cos(theta)
        point.z = outward*sin(theta)
    else:
        point.z *= stride_scale
    var neutral := Vector3(sign_x*width,leg.sole_height,0.0)
    point = neutral.lerp(point,move_blend)
    var lead := _lean * move_blend
    var pos := to_global(point)
    var idle := global_basis * Basis(UP,sign_x*.06) * leg.neutral
    var rot := idle.slerp(Basis(UP,lead)*f.raw.basis,move_blend).orthonormalized()
    var common := f.previous_mask & f.mask
    if f.mask != 0:
        var front := (rot * (leg.sole[1]-leg.sole[0])).normalized()
        var pitch := -asin(clampf(front.y,-1.0,1.0))
        if f.mask & 1:
            pitch = minf(0.0, pitch)
        if f.mask & 2:
            pitch = maxf(0.0, pitch)
        if f.mask == 3:
            f.last_flat = clock
        # Some analytical source clips release a flat sole over a single
        # sample. Ease the ankle rocker to avoid snapping the knee straight.
        if leg.heel >= 0:
            pitch *= smoothstep(0.0,.117,clock-f.last_flat)
        if not f.ready or common == 0:
            f.heading = atan2(front.x,front.z)
        rot = Basis(UP,f.heading) * Basis(Vector3.RIGHT,pitch) * leg.neutral
        if f.ready and common:
            # A toe-off or heel roll rotates around the surviving marker.
            var marker := leg.sole[0 if common & 1 else 1]
            pos = f.target * marker - rot * marker
        pos.y = leg.clearance(rot)
    else:
        if f.ready and f.previous_mask:
            f.lateral_m = 0.0
            f.released = clock
            f.released_wall = seconds
            f.offset = f.target.origin-pos
            f.twist = (f.target.basis * rot.inverse()).orthonormalized().get_rotation_quaternion()
        var age := maxf(clock-f.released, (seconds-f.released_wall)*.68)
        var blend_out := 1.0 - smoothstep(0.0,clip.duration*.197,age)
        if blend_out > 0.0:
            pos += f.offset*blend_out
            rot = Basis(Quaternion.IDENTITY.slerp(f.twist,blend_out))*rot
        pos.y = maxf(pos.y, leg.clearance(rot))
    f.target = Transform3D(rot, pos)
    f.ready = true


func _clear_swing(s: int, dt: float) -> void:
    # Move only the swing leg. Project the two oriented, skinned boot
    # envelopes onto their four ground-plane axes, including heel bevels.
    var moving := feet[s]
    var other := feet[1-s]
    var leg := clip.legs[s]
    var opposite := clip.legs[1-s]
    var a := moving.target.basis * leg.box_axes
    var b := other.target.basis * opposite.box_axes
    var separation := moving.target*leg.box_center - other.target*opposite.box_center
    # The ankle rolls around the planted toe before it releases. Reserve
    # the swept volume of the rising heel and toe cap at the next landing.
    var sweep := Vector3.ZERO
    if other.mask & 2:
        var front := Vector3(sin(other.heading),0.,cos(other.heading))
        var extension := (other.target.basis*(opposite.sole[1]-opposite.box_center)).dot(front)
        extension += opposite.toe_reach
        for j in 3:
            extension -= absf(b[j].dot(front))
        sweep = front * maxf(0.,extension*.5)
        separation -= sweep
    var lateral := global_basis.x * (1.0 if s==0 else -1.0)
    var need := INF
    # The departing toe is still close to the surface. Start clearing the
    # opposite boot before the swing crosses it, not just after lift-off.
    var departing := 1.-smoothstep(.09,.215,clock-moving.released)
    var padding := .018 + maxf(.051*departing,.026*smoothstep(.012,.065,leg.lowest(moving.target)))
    for probe: Vector3 in [a.x,a.z,b.x,b.z,lateral]:
        var axis := probe.slide(UP).normalized()
        var r := padding+absf(sweep.dot(axis))
        for j in 3:
            r += absf(a[j].dot(axis))+absf(b[j].dot(axis))
        var gap := separation.dot(axis)
        if absf(gap) >= r:
            need = 0.0
            break
        var gain := lateral.dot(axis)
        if absf(gain)>.001:
            need = minf(need,(r-signf(gain)*gap)/absf(gain))
    var span := leg.thigh_m+leg.shin_m
    var amount := minf(.36*span,need)
    var limit := (maxf(1.33,span*1.84)*maxf(.75,pace)+absf(turn_rate)*.2)*dt
    moving.lateral_m = move_toward(moving.lateral_m,amount,limit)
    moving.target.origin += moving.lateral_m*lateral


func _arc(a: Vector3, b: Vector3) -> Quaternion:
    # Retain tiny corrections below the engine constructor's parallel threshold.
    var axis := a.cross(b)
    var scalar := 1.0+a.dot(b)
    if scalar < 0.00001:
        return Quaternion(a,b)
    return Quaternion(axis.x,axis.y,axis.z,scalar).normalized()


func _solve(side: int) -> void:
    var leg := clip.legs[side]
    var f := feet[side]
    var h := clip.global_bone(leg.hip)
    var k := clip.global_bone(leg.knee)
    var a := clip.global_bone(leg.foot)
    var u := leg.thigh_m
    var v := leg.shin_m
    var line := f.target.origin-h.origin
    var d := clampf(line.length(),absf(u-v)+.0001,(u+v)*.99999)
    var axis := line.normalized()
    var end := h.origin + d*axis
    var along := (u*u-v*v+d*d)/(2.0*d)
    var height := sqrt(maxf(0.0,u*u-along*along))
    var reference := (a.origin-h.origin).normalized()
    var bend := (k.origin-h.origin).slide(reference)
    var forward := global_basis.z.slide(axis).normalized()
    var pole := (_arc(reference, axis) * bend).normalized()
    var mix := smoothstep(.015,.07,bend.length()/(u+v))
    pole = forward.lerp(pole,mix).normalized()
    var knee := h.origin + axis*along + pole*height
    var hip_turn := _arc((k.origin-h.origin).normalized(), (knee-h.origin).normalized())
    var shin_turn := _arc((a.origin-k.origin).normalized(), (end-knee).normalized())
    _world_basis(leg.hip, Basis(hip_turn)*h.basis)
    _world_basis(leg.knee, Basis(shin_turn)*k.basis)
    _world_basis(leg.foot, f.target.basis)
    f.actual = clip.global_bone(leg.foot)
    f.reach_error = f.actual.origin.distance_to(f.target.origin)


func _world_basis(index: int, wanted: Basis) -> void:
    var skel := clip.skeleton
    var parent := skel.get_bone_parent(index)
    var reference := clip.global_bone(parent).basis if parent >= 0 else skel.global_basis
    var local := (reference.inverse()*wanted).orthonormalized()
    skel.set_bone_pose_rotation(index, local.get_rotation_quaternion().normalized())


func _meter(dt: float) -> void:
    # A short exponential reading for the HUD. The test harness independently
    # accumulates paths at fixed wall-clock intervals, with no time smoothing.
    if dt < .00001:
        return
    var total := 0.0
    var base := 0.0
    var count := 0
    for s in 2:
        var f := feet[s]
        var common := f.mask & f.previous_mask
        if common:
            total += clip.legs[s].slide(f.previous_actual,f.actual,common,clip.use_boot_mesh)
            base += clip.legs[s].slide(f.previous_raw,f.raw,common,clip.use_boot_mesh)
            count += 1
    if count > 0:
        var weight := 1.0-exp(-dt*4.0)
        slide_cm_s = lerpf(slide_cm_s,total*100.0/(dt*count),weight)
        baseline_cm_s = lerpf(baseline_cm_s,base*100.0/(dt*count),weight)
