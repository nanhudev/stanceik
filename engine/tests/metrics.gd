extends RefCounted
## Independent sampling at the test clock, never at the solver's internal substeps.
## Both trajectories use the same original support labels, including slips.

const Motor = preload("res://src/motor.gd")
const UP := Vector3.UP
const TURN_DEG_S := 45.0

class Series:
    var start := [Vector3.ZERO,Vector3.ZERO,Vector3.ZERO,Vector3.ZERO]
    var last := [Transform3D.IDENTITY,Transform3D.IDENTITY]
    var elapsed := 0.0
    var path := 0.0
    var worst := 0.0
    var velocities: Array[float] = []
    var surface_s := 0.0
    var surface_path := 0.0
    var turn_marker_s := 0.
    var turn_marker_path := 0.
    var turn_mesh_s := 0.
    var turn_mesh_path := 0.
    var lowest := INF
    var stance_error := 0.0
    var max_step := 0.0

    func read(leg, pose: Transform3D, side: int, mask: int, prev: int, dt: float, turning: bool) -> void:
        var old: Transform3D = last[side]
        var common := mask & prev
        for j in 2:
            if (mask & (1<<j)) == 0:
                continue
            var p: Vector3 = leg.sole[j]
            var sample := pose * p
            var idx := side*2+j
            if common & (1<<j):
                var ds := (sample - old*p).slide(UP).length()
                path += ds
                if turning:
                    turn_marker_s += dt
                    turn_marker_path += ds
                elapsed += dt
                worst = maxf(worst, (sample-start[idx]).slide(UP).length())
                velocities.append(ds/dt)
            else:
                start[idx] = sample
        var y: float = pose.origin.y - leg.clearance(pose.basis)
        lowest = minf(lowest,y)
        if mask:
            stance_error = maxf(stance_error,absf(y))
        if dt > 0.0:
            max_step = maxf(max_step,pose.origin.distance_to(old.origin))
        if common != 0 and not leg.vertices.is_empty():
            # Track the same material vertices across a step. Pick the lowest
            # 0.25 mm of the interpolated outsole, even if it has left the floor.
            # Average distances, not signed velocities that can cancel in a turn.
            var v: Vector3 = (old.basis.transposed().y + pose.basis.transposed().y)*.5
            var bottom := INF
            for point: Vector3 in leg.vertices:
                bottom = minf(bottom,v.dot(point))
            var sum := 0.0
            var samples := 0
            for point: Vector3 in leg.vertices:
                if v.dot(point) <= bottom + .00025:
                    sum += (pose*point - old*point).slide(UP).length()
                    samples += 1
            surface_path += sum/maxi(samples,1)
            surface_s += dt
            if turning:
                turn_mesh_path += sum/maxi(samples,1)
                turn_mesh_s += dt
        last[side] = pose

    func result() -> Dictionary:
        velocities.sort()
        var p95 := 0.0 if velocities.is_empty() else velocities[floori(.95*velocities.size())]
        return {"marker_seconds": elapsed, "marker_slip_cm_s": path*100.0/maxf(.00001,elapsed),
            "marker_p95_cm_s":p95*100, "peak_marker_excursion_mm":worst*1000,
            "outsole_seconds":surface_s, "outsole_slip_cm_s":surface_path*100.0/surface_s if surface_s > 0.0 else null,
            "turns":{"min_abs_yaw_deg_s":TURN_DEG_S,"marker_seconds":turn_marker_s,
                "marker_slip_cm_s":100.*turn_marker_path/turn_marker_s if turn_marker_s>0. else null,
                "outsole_seconds":turn_mesh_s,
                "outsole_slip_cm_s":100.*turn_mesh_path/turn_mesh_s if turn_mesh_s>0. else null},
            "min_height_mm":lowest*1000, "max_stance_height_error_mm":stance_error*1000,
            "max_ankle_step_mm":max_step*1000}


var previous := [0,0]
var base := Series.new()
var corrected := Series.new()
var max_leg_error := 0.0
var peak_reach_error := 0.0
var max_drop := 0.0
var max_knee_step := 0.0
var last_knees := [Quaternion.IDENTITY,Quaternion.IDENTITY]
var min_foot_spacing := INF
var deviation := 0.0
var samples := 0
var invalid := false
var boot_boxes := []
var least_clearance := INF
var overlapping := 0
var peak_shift := 0.
var peak_turn := 0.
var turn_time := 0.
var heading := 0.


func _clearance(m: Motor) -> float:
    # Independent oriented box test (15 separating axes). A positive gap
    # proves separation. Overlapping envelopes alone do not prove penetration.
    var centers := []
    var spans := []
    var axes := []
    for s in 2:
        var leg := m.clip.legs[s]
        if boot_boxes.size()<=s:
            var box := AABB(leg.neutral*leg.sole[0],Vector3.ZERO)
            for vertex in leg.vertices:
                box = box.expand(leg.neutral*vertex)
            if leg.vertices.is_empty():
                box = box.expand(leg.neutral*leg.sole[1])
                box.position -= Vector3.RIGHT*leg.half_width
                box.size += Vector3(leg.half_width*2,maxf(leg.sole_height,.085),0.)
            boot_boxes.append(box)
        var bounds: AABB = boot_boxes[s]
        var pose := m.clip.global_bone(leg.foot)*Transform3D(leg.neutral.inverse(),Vector3.ZERO)
        centers.append(pose*bounds.get_center())
        for i in 3:
            axes.append(pose.basis[i])
            spans.append(pose.basis[i]*(bounds.size[i]*.5))
    for i in 3:
        for j in range(3,6):
            var direction: Vector3 = axes[i].cross(axes[j])
            if direction.length_squared() > .00000001:
                axes.append(direction.normalized())
    var offset: Vector3 = centers[0]-centers[1]
    var gap := -INF
    for axis: Vector3 in axes:
        var projection := absf(axis.dot(offset))
        for v in spans:
            projection -= absf(axis.dot(v))
        gap = maxf(gap,projection)
    return gap


func capture(m: Motor, dt: float) -> void:
    var clip := m.clip
    samples += 1
    var yaw_rate := 0. if dt==0. else absf(rad_to_deg(angle_difference(heading,m.yaw)))/dt
    heading = m.yaw
    var turning := yaw_rate>=TURN_DEG_S-.0001
    if turning:
        turn_time += dt
    peak_turn = maxf(peak_turn,yaw_rate)
    peak_shift = maxf(peak_shift,m.balance.length())
    var clearance := _clearance(m)
    if clearance<-.00001:
        overlapping += 1
    least_clearance = minf(least_clearance,clearance)
    for s in 2:
        var leg := clip.legs[s]
        var f := m.feet[s]
        var mask := clip.support(m.phase,s)
        var actual := clip.global_bone(leg.foot)
        var h := clip.global_bone(leg.hip)
        var k := clip.global_bone(leg.knee)
        invalid = invalid or not (h.is_finite() and k.is_finite() and actual.is_finite())
        var bend := clip.skeleton.get_bone_pose_rotation(leg.knee)
        if dt > 0.0:
            max_knee_step = maxf(max_knee_step,bend.angle_to(last_knees[s]))
        last_knees[s] = bend
        max_leg_error = maxf(max_leg_error,absf(h.origin.distance_to(k.origin)-leg.thigh_m))
        max_leg_error = maxf(max_leg_error,absf(k.origin.distance_to(actual.origin)-leg.shin_m))
        max_drop = maxf(max_drop,m.lower_m)
        if mask != 0:
            peak_reach_error = maxf(peak_reach_error,f.reach_error)
        base.read(leg,f.raw,s,mask,previous[s],dt,turning)
        corrected.read(leg,actual,s,mask,previous[s],dt,turning)
        previous[s] = mask
        deviation = maxf(deviation, f.raw.origin.distance_to(actual.origin))
    min_foot_spacing = minf(min_foot_spacing,m.feet[0].actual.origin.distance_to(m.feet[1].actual.origin))


func result() -> Dictionary:
    return {"samples":samples,"uncorrected":base.result(),"planted":corrected.result(),
        "max_segment_error_mm":max_leg_error*1000,"max_pelvis_drop_mm":max_drop*1000,
        "peak_stance_reach_error_mm":peak_reach_error*1000,"peak_knee_step_deg":rad_to_deg(max_knee_step),
        "min_ankle_spacing_m":min_foot_spacing,"max_ankle_correction_m":deviation,
        "peak_pelvis_shift_mm":peak_shift*1000,"turning_s":turn_time,"peak_yaw_deg_s":peak_turn,
        "min_boot_box_gap_mm":least_clearance*1000,"box_overlap_samples":overlapping,
        "finite":not invalid}
