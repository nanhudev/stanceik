extends Node3D
## Runtime loader for StanceIK in-place loops and their generated character variants.
## Manual animation time, local +Z travel. The caller owns world position and yaw.

const SIDES := ["Left", "Right"]
const MAX_BYTES := 32 * 1024 * 1024
const EPS := 0.000001

class Leg:
    var side: String
    var hip: int
    var knee: int
    var foot: int
    var toe: int
    var heel: int
    var thigh_m: float
    var shin_m: float
    var sole := PackedVector3Array()
    var vertices := PackedVector3Array()
    var neutral := Basis.IDENTITY
    var sole_height: float
    var half_width: float
    var width: float
    var toe_reach := 0.0
    var box_center: Vector3
    var box_axes: Basis

    func fit_boot() -> void:
        var hull := AABB(neutral*sole[0],Vector3.ZERO)
        for p in vertices:
            hull = hull.expand(neutral*p)
        if vertices.is_empty():
            hull = hull.expand(neutral*sole[1])
            hull.position -= Vector3.RIGHT*half_width
            hull.size += Vector3(half_width*2.,maxf(sole_height,.085),0.)
        box_center = neutral.inverse()*hull.get_center()
        box_axes = neutral.inverse()*Basis.from_scale(hull.size*.5)


    func clearance(rot: Basis) -> float:
        # Project the actual outsole, including the bevel that reaches the
        # ground as the heel lifts. Terrain height is zero in this controller.
        var axis := Vector3(-rot.x.y,-rot.y.y,-rot.z.y)
        var h := maxf(sole[0].dot(axis),sole[1].dot(axis))
        for vertex in vertices:
            h = maxf(h,vertex.dot(axis))
        return h

    func slide(old: Transform3D, new: Transform3D, common: int, use_skin: bool) -> float:
        # Measure material travel at the bottom of the boot. Subtracting the
        # centroids of two changing contact patches would hide heel-to-toe roll.
        var distance := 0.
        var count := 0
        if use_skin:
            var axis := (old.basis.transposed().y + new.basis.transposed().y)*.5
            var bottom := INF
            for point in vertices:
                bottom = minf(bottom,point.dot(axis))
            for point in vertices:
                if point.dot(axis) <= bottom+.00025:
                    distance += (new*point - old*point).slide(Vector3.UP).length()
                    count += 1
        else:
            for j in 2:
                if common & (1<<j):
                    distance += (new*sole[j] - old*sole[j]).slide(Vector3.UP).length()
                    count += 1
        return distance/maxi(count,1)

    func marker(pose: Transform3D, index: int) -> Vector3:
        return pose * sole[index]

    func lowest(pose: Transform3D) -> float:
        return minf(marker(pose, 0).y, marker(pose, 1).y)


var duration: float
var distance_m: float
var speed: float
var source_offset := Vector3.ZERO
var steps: Array[Dictionary] = []
var cuts := PackedFloat64Array()
var windows: Array = [[], [], [], []]
var legs: Array[Leg] = []
var player: AnimationPlayer
var skeleton: Skeleton3D
var hips: int
var root_track := -1
var action: StringName
var actor: Node3D
var centre: Node3D
var mean_height: float
var relax := {}
var spawn_phase := 0.0
var closed_error_m := 0.0
var closed_error_rad := 0.0
var label_source := ""
var source_file := ""
var use_boot_mesh := false
var fault := ""


func _invalid(reason: String) -> Error:
    fault = reason
    return ERR_INVALID_DATA


func _bytes(path: String, limit: int) -> PackedByteArray:
    var file := FileAccess.open(path, FileAccess.READ)
    if not file or file.get_length() > limit:
        return PackedByteArray()
    return file.get_buffer(file.get_length())


func _json(bytes: PackedByteArray) -> Dictionary:
    var parser := JSON.new()
    if parser.parse(bytes.get_string_from_utf8()) == OK and parser.data is Dictionary:
        return parser.data
    return {}


func load_stride(path: String, report_path: String = "") -> Error:
    if not is_inside_tree() or actor != null:
        return ERR_UNCONFIGURED
    if DirAccess.dir_exists_absolute(path):
        path = path.path_join("loop.glb")
    source_file = path.get_file()
    var blob := _bytes(path, MAX_BYTES)
    if blob.size() < 32 or blob.decode_u32(0) != 0x46546c67 or blob.decode_u32(4) != 2:
        return _invalid("Expected a GLB 2.0 stride")
    var head_size := blob.decode_u32(12)
    if blob.decode_u32(8) != blob.size() or blob.decode_u32(16)!=0x4e4f534a \
            or head_size%4!=0 or head_size > mini(blob.size()-28,4194304):
        return _invalid("Malformed GLB header")
    var doc := _json(blob.slice(20, 20+head_size))
    # Check the shape of game metadata before passing any buffer to the importer.
    for key in ["images","buffers","animations","nodes","skins","meshes","accessors","bufferViews"]:
        if not doc.get(key,[]) is Array:
            return _invalid("Malformed GLB table")
    if doc.get("buffers",[]).size()!=1 or doc.get("skins",[]).is_empty() or doc.get("meshes",[]).is_empty():
        return _invalid("Expected an embedded skinned character")
    for group in ["images","buffers"]:
        for item in doc.get(group, []):
            if not item is Dictionary or item.has("uri"):
                return _invalid("External resources are disabled")
    if blob.decode_u32(head_size+24)!=0x004e4942 or blob.decode_u32(head_size+20)!=blob.size()-head_size-28:
        return _invalid("Malformed embedded data")
    var animations: Array = doc.get("animations", [])
    if animations.is_empty() or animations.size() > 16 or doc.get("nodes", []).size() > 512:
        return _invalid("Expected a skinned game loop")
    var report: Dictionary = {}
    var sibling := path.get_basename() + ".json"
    if report_path.is_empty() and FileAccess.file_exists(sibling):
        report_path = sibling
    if not report_path.is_empty():
        report = _json(_bytes(report_path, 4194304))
        if report.is_empty():
            return _invalid("Unreadable stride report")
        for key in ["game","stride","character","contact_intervals"]:
            if not report.get(key,{}) is Dictionary:
                return _invalid("Malformed stride report")
        if report.has("sha256") and str(report.sha256) != FileAccess.get_sha256(path):
            return _invalid("Report and GLB do not match")
    var game: Dictionary = {}
    var clip_name := ""
    for a in animations:
        if not a is Dictionary or not a.get("name","") is String:
            return _invalid("Invalid animation entry")
        var extra = a.get("extras", {})
        if extra is Dictionary and extra.get("loop", false):
            game = extra
            clip_name = a.get("name", "")
            if game.get("in_place", false):
                break
    if game.is_empty():
        if report.has("stride") and report.stride is Dictionary:
            game = report.stride
        elif report.get("game", {}).get("loop", false):
            game = report.game
        elif path.get_file() == "loop.glb" and FileAccess.file_exists(path.get_base_dir().path_join("game.json")):
            var fallback := _json(_bytes(path.get_base_dir().path_join("game.json"), 4194304))
            if fallback.get("stride") is Dictionary:
                game = fallback.stride
    if not _number(game.get("duration_s")) or not game.get("step_events") is Array:
        return _invalid("Missing generated stride metadata")
    if game.get("up_axis","Y")!="Y":
        return _invalid("Expected Y-up motion")
    duration = float(game.duration_s)
    var offset = game.get("displacement_m", [])
    if not game.get("loop", false) or not (duration > 0.12 and duration <= 12.0) or not _vector_ok(offset):
        return _invalid("Missing generated stride metadata")
    var travel := Vector3(offset[0], 0.0, offset[2])
    distance_m = travel.length()
    speed = distance_m / duration
    if not is_finite(speed) or speed < 0.025 or speed > 12.0:
        return _invalid("Invalid stride travel")
    if game.step_events.is_empty() or game.step_events.size()>64:
        return _invalid("No usable footfall timeline")
    for event in game.step_events:
        if not event is Dictionary or not event.get("foot","") in SIDES or not _number(event.get("time_s")):
            return _invalid("Invalid footfall label")
        var stamp := float(event.get("time_s", -1.0))
        if stamp < 0.0 or stamp >= duration or not is_finite(stamp):
            return _invalid("Invalid footfall time")
        steps.append({"time": stamp, "side": SIDES.find(event.foot)})
    steps.sort_custom(func(a, b): return a.time < b.time)
    for i in range(1,steps.size()):
        if steps[i].side==steps[i-1].side and absf(steps[i].time-steps[i-1].time)<EPS:
            return _invalid("Duplicate footfall")
    var info: Dictionary = report.get("character",{})
    if not info.get("bones",{}) is Dictionary or not info.get("sole",{}) is Dictionary:
        return _invalid("Malformed character calibration")

    var loader := GLTFDocument.new()
    var state := GLTFState.new()
    if loader.append_from_buffer(blob, "", state) != OK:
        return _invalid("Godot could not decode this GLB")
    # An integer number of samples per loop keeps the closing key aligned.
    var sample_rate := roundf(duration * 120.0) / duration
    actor = loader.generate_scene(state, sample_rate, false, false) as Node3D
    if actor == null:
        return _invalid("Godot could not build the character")
    centre = Node3D.new()
    add_child(centre)
    centre.add_child(actor)
    var skeletons := actor.find_children("*", "Skeleton3D", true, false)
    var players := actor.find_children("*", "AnimationPlayer", true, false)
    if players.size() != 1 or skeletons.size() != 1:
        return _invalid("Expected a single armature and animation player")
    player = players[0]
    skeleton = skeletons[0]
    var names := player.get_animation_list()
    if names.is_empty() or (names.size() > 1 and not player.has_animation(clip_name)):
        return _invalid("No matching loop action")
    action = names[0] if names.size() == 1 else StringName(clip_name)
    var animation := player.get_animation(action)
    if absf(animation.length - duration) > .001:
        return _invalid("Metadata duration differs from animation")
    player.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
    animation.loop_mode = Animation.LOOP_NONE
    player.play(action)
    var names_map: Dictionary = info.get("bones", {})
    hips = _find_bone("Hips", names_map)
    if hips < 0:
        return _invalid("Missing pelvis")
    if not game.get("in_place", true):
        root_track = skeleton.find_bone(str(game.get("root_bone", "Root")))
        if root_track < 0:
            return _invalid("Travel clip needs a separate Root bone")
    sample(0.0)
    source_offset = to_local(global_bone(hips).origin) * Vector3(1,0,1)
    # The retargeted cycle may have a constant stride-sized pelvis offset.
    # Remove it in model space before rotating the locomotion controller.
    centre.basis = Basis(Vector3.UP, -atan2(travel.x, travel.z))
    centre.position = -(centre.basis * source_offset)
    for index in 2:
        if not _make_leg(index, names_map, info.get("sole", {})):
            return _invalid("Missing leg or sole calibration. Supply the generated .json beside the .glb")
    _outsoles()
    for leg in legs:
        leg.fit_boot()
    use_boot_mesh = not legs[0].vertices.is_empty() and not legs[1].vertices.is_empty()
    if not _calibrate():
        return _invalid("The stride has an open pose seam")
    if not _support(report, game):
        return _invalid("Invalid or missing support intervals")
    _boundaries()
    _rockers()
    _choose_spawn()
    return OK


func _number(value: Variant) -> bool:
    return (value is float or value is int) and is_finite(float(value))


func _times_ok(times: Variant) -> bool:
    if not times is Array or times.size()<2 or times.size()>8192:
        return false
    var last := -1.0
    for t in times:
        if not _number(t) or t<=last or t<0.0 or t>duration+EPS:
            return false
        last = t
    return absf(times[0])<EPS and absf(last-duration)<.001


func _vector_ok(row: Variant) -> bool:
    if not row is Array or row.size() != 3:
        return false
    for x in row:
        if not _number(x):
            return false
    return true


func _find_bone(role: String, names: Dictionary) -> int:
    var entry = names.get(role, role)
    var key := str(entry.get("name", role)) if entry is Dictionary else str(entry)
    # Godot sanitizes colons in glTF names imported as Skeleton3D bones.
    return skeleton.find_bone(key.replace(":", "_").replace("/", "_"))


func _make_leg(index: int, names: Dictionary, soles: Dictionary) -> bool:
    var leg := Leg.new()
    var side: String = SIDES[index]
    leg.side = side
    leg.hip = _find_bone(side+"Hip", names)
    leg.knee = _find_bone(side+"Knee", names)
    leg.foot = _find_bone(side+"Ankle", names)
    leg.toe = _find_bone(side+"Toe", names)
    leg.heel = _find_bone(side+"Heel", names)
    if mini(leg.hip, mini(leg.knee, leg.foot)) < 0:
        return false
    var hip_rest := _rest(leg.hip)
    var knee_rest := _rest(leg.knee)
    var foot_rest := _rest(leg.foot)
    leg.thigh_m = hip_rest.origin.distance_to(knee_rest.origin)
    leg.shin_m = knee_rest.origin.distance_to(foot_rest.origin)
    if minf(leg.thigh_m, leg.shin_m) < .025:
        return false
    leg.width = (hip_rest.origin - _rest(hips).origin).slide(Vector3.UP).length()
    if leg.toe >= 0 and leg.heel >= 0:
        for joint in [leg.heel,leg.toe]:
            leg.sole.append(foot_rest.affine_inverse() * _rest(joint).origin)
    else:
        if not soles.get(side) is Dictionary:
            return false
        var markers = soles[side].get("markers_m", [])
        if not markers is Array or markers.size() != 2:
            return false
        var ahead := centre.basis.z
        if leg.toe >= 0:
            ahead = (_rest(leg.toe).origin-foot_rest.origin).slide(Vector3.UP).normalized()
        if ahead.length_squared() < .9:
            return false
        var shoe := Basis(Vector3.UP.cross(ahead), Vector3.UP, ahead)
        for row in markers:
            if not _vector_ok(row):
                return false
            leg.sole.append(foot_rest.basis.inverse() * shoe * Vector3(row[0],row[1],row[2]))
    var flat := (foot_rest.basis * (leg.sole[1]-leg.sole[0])).slide(Vector3.UP)
    if flat.length() < .01:
        return false
    leg.neutral = Basis(Vector3.UP,-atan2(flat.x,flat.z)) * foot_rest.basis
    leg.sole_height = -minf((leg.neutral * leg.sole[0]).y,(leg.neutral * leg.sole[1]).y)
    leg.half_width = minf(.066, (leg.thigh_m+leg.shin_m)*.068)
    legs.append(leg)
    return true


func _outsoles() -> void:
    # Preserve the original rig's analytical end sites. The character boots
    # have rigidly weighted outsole vertices in the actual imported skin.
    if legs[0].heel >= 0 and legs[1].heel >= 0:
        return
    for mesh: MeshInstance3D in actor.find_children("*","MeshInstance3D",true,false):
        var skin := mesh.skin
        if skin == null or mesh.mesh == null:
            continue
        var matches := {}
        for b in skin.get_bind_count():
            var bone := skin.get_bind_bone(b)
            if bone < 0:
                bone = skeleton.find_bone(skin.get_bind_name(b))
            for side in 2:
                if bone == legs[side].foot:
                    matches[b] = side
        if matches.is_empty():
            continue
        for i in mesh.mesh.get_surface_count():
            var arrays := mesh.mesh.surface_get_arrays(i)
            if arrays[Mesh.ARRAY_WEIGHTS] == null:
                continue
            var weights: PackedFloat32Array = arrays[Mesh.ARRAY_WEIGHTS]
            var joints: PackedInt32Array = arrays[Mesh.ARRAY_BONES]
            var points: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
            var n := int(weights.size()/maxi(points.size(),1))
            for k in points.size():
                for j in n:
                    var b := joints[k*n+j]
                    if weights[k*n+j] < .99 or not matches.has(b):
                        continue
                    var leg := legs[matches[b]]
                    var v := skin.get_bind_pose(b)*points[k]
                    if v.length() < .85*(leg.thigh_m+leg.shin_m) and leg.vertices.size() < 4096:
                        leg.vertices.append(v)
                        leg.half_width = maxf(leg.half_width, absf((leg.neutral*v).x))


func _rest(index: int) -> Transform3D:
    return global_transform.affine_inverse() * skeleton.global_transform * skeleton.get_bone_global_rest(index)


func global_bone(index: int) -> Transform3D:
    return skeleton.global_transform * skeleton.get_bone_global_pose(index)


func sample(time: float) -> void:
    # Sample the authored local transforms afresh, before any world-space IK.
    player.seek(clampf(time,0.0,duration), true)
    if root_track >= 0:
        skeleton.set_bone_pose_position(root_track, skeleton.get_bone_rest(root_track).origin)


func _calibrate() -> bool:
    sample(0)
    var origin := []
    for i in skeleton.get_bone_count():
        origin.append(skeleton.get_bone_global_pose(i))
    sample(duration)
    for i in origin.size():
        var other := skeleton.get_bone_global_pose(i)
        closed_error_m = maxf(closed_error_m, other.origin.distance_to(origin[i].origin))
        var q0: Quaternion = origin[i].basis.orthonormalized().get_rotation_quaternion()
        var q1 := other.basis.orthonormalized().get_rotation_quaternion()
        closed_error_rad = maxf(closed_error_rad, q0.angle_to(q1))
    if closed_error_m > .01 or closed_error_rad > .08:
        return false
    for k in 24:
        sample(duration * k / 24.0)
        mean_height += global_bone(hips).origin.y / 24.0
        for i in skeleton.get_bone_count():
            var q := skeleton.get_bone_pose_rotation(i)
            relax[i] = q if k == 0 else (relax[i] as Quaternion).slerp(q,1.0/(k+1)).normalized()
    return true


func _support(report: Dictionary, game: Dictionary) -> bool:
    if report.has("contact_intervals") and report.has("time_s"):
        label_source = "retarget_intervals"
        if not _times_ok(report.time_s):
            return false
        var times: Array = report.time_s
        for i in 4:
            var key: String = SIDES[i >> 1] + ("Heel" if i % 2 == 0 else "Toe")
            var spans = report.contact_intervals.get(key,[])
            if not spans is Array or spans.size()>times.size():
                return false
            var end := 0
            for interval in spans:
                if not interval is Array or interval.size()!=2 or not _number(interval[0]) or not _number(interval[1]):
                    return false
                var a := int(interval[0])
                var b := int(interval[1])
                if a!=interval[0] or b!=interval[1] or a<end or b>times.size() or b<=a:
                    return false
                end = b
                windows[i].append(Vector2(times[a],times[b-1]))
    else:
        # The original StanceIK clip labels whole feet. Resolve heel vs toe once
        # from their *source* heights at the provided labels, before control.
        label_source = "source_foot_labels_and_height"
        if not _times_ok(game.get("times")) or not game.get("contacts") is Array:
            return false
        var times: Array = game.times
        var contacts: Array = game.contacts
        if contacts.size()!=times.size():
            return false
        var first := [-1,-1,-1,-1]
        for k in times.size():
            if not contacts[k] is Array or contacts[k].size()!=2:
                return false
            for bit in contacts[k]:
                if not bit is bool and (not _number(bit) or (bit!=0 and bit!=1)):
                    return false
            sample(times[k])
            for side in 2:
                var leg := legs[side]
                var foot := global_bone(leg.foot)
                var lo := leg.lowest(foot)
                for j in 2:
                    var i := 2*side+j
                    var on := bool(contacts[k][side]) and leg.marker(foot,j).y < lo + .005
                    if on and first[i] < 0:
                        first[i] = k
                    if first[i] >= 0 and (not on or k == times.size()-1):
                        windows[i].append(Vector2(times[first[i]],times[k if on else k-1]))
                        first[i] = -1
    for side in 2:
        if windows[side*2].is_empty() and windows[side*2+1].is_empty():
            return false
    return true


func support(time: float, side: int) -> int:
    var result := 0
    for j in 2:
        for interval in windows[side*2+j]:
            if time >= interval.x-EPS and time <= interval.y+EPS:
                result |= 1 << j
    return result


func _boundaries() -> void:
    var values := [duration]
    for event in steps:
        values.append(event.time)
    for row in windows:
        for pair in row:
            values.append(pair.x)
            values.append(pair.y)
    values.sort()
    for t in values:
        if t > EPS and (cuts.is_empty() or t > cuts[-1] + EPS):
            cuts.append(t)
    cuts[-1] = duration


func _rockers() -> void:
    # A distinct bound for each shoe, from the imported stance pitch. The
    # forward-most vertex of the box can travel beyond its planted toe.
    var count := ceili(duration*60.)
    var probes := cuts.duplicate()
    for i in count:
        probes.append(duration*i/count)
    for t in probes:
        sample(t)
        for side in 2:
            var leg := legs[side]
            var pitch := 0.
            if support(t,side)==2:
                var foot := global_bone(leg.foot)
                var ray := foot.basis*(leg.sole[1]-leg.sole[0])
                pitch = clampf(-asin(clampf(ray.normalized().y,-1.,1.)),0.,PI*.5)
            var corner := leg.neutral*(leg.box_center+leg.box_axes.y+leg.box_axes.z-leg.sole[1])
            leg.toe_reach = maxf(leg.toe_reach,corner.y*sin(pitch)+corner.z*cos(pitch))


func _choose_spawn() -> void:
    # Start at single support with the standing foot closest to the pelvis.
    var best := INF
    for k in 60:
        var stamp := k*duration/60.0
        for side in 2:
            if support(stamp,side) != 3 or support(stamp,1-side) != 0:
                continue
            sample(stamp)
            var foot := to_local(global_bone(legs[side].foot).origin)
            var score := absf(foot.z)+.35*absf(absf(foot.x)-legs[side].width)
            if score < best:
                best = score
                spawn_phase = stamp
    sample(spawn_phase)
