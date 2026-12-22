extends RefCounted
## Local, deterministic hard-surface geometry. One ArrayMesh surface per finish.

const UP := Vector3.UP
const INK := "142e41"
const NIGHT := "0c2233"
const SLATE := "375869"
const BLUE := "44899b"
const STEEL := "7495a0"
const FOG := "abc3c6"
const WHITE := "f7f7e8"
const PEARL := "e6e8d9"
const DECK := "d3d9d1"
const SEAM := "99adb0"
const JADE := "00878b"
const MINT := "47ebc9"
const ICE := "9ffff4"
const FLAME := "fc5e30"
const GOLD := "ffaf2e"
const SUN := "ffdc68"
const BEAM := "fff2b3"
const LAMP := "27e1ce"
const GLASS := "10536a"
const DARK_ORANGE := "b44427"


class Batch:
    var verts := PackedVector3Array()
    var normals := PackedVector3Array()
    func put(a: Vector3, b: Vector3, c: Vector3, normal: Vector3) -> void:
        verts.append(a)
        verts.append(b)
        verts.append(c)
        normals.append(normal)
        normals.append(normal)
        normals.append(normal)

static var finishes := {}
var batches := {}


static func material(key: String) -> StandardMaterial3D:
    if finishes.has(key):
        return finishes[key]
    var mat := StandardMaterial3D.new()
    mat.resource_name = "P_" + key
    mat.albedo_color = Color(key)
    mat.roughness = .78
    if key in [INK, SLATE, STEEL, JADE, DARK_ORANGE]:
        mat.metallic = .27
        mat.roughness = .48
    if key == GLASS:
        mat.metallic = .55
        mat.roughness = .19
    if key in [LAMP, BEAM, ICE, MINT, SUN]:
        mat.emission_enabled = true
        mat.emission = Color(key)
        mat.emission_energy_multiplier = .54 if key in [LAMP,MINT,SUN] else 1.0
    finishes[key] = mat
    return mat


static func ray(angle: float) -> Vector3:
    return Vector3(sin(angle),0,cos(angle))


func tri(key: String, a: Vector3, b: Vector3, c: Vector3, outward: Vector3) -> void:
    var norm := (b-a).cross(c-a)
    if norm.length_squared() < 1e-16:
        return
    norm = norm.normalized()
    if not batches.has(key):
        batches[key] = Batch.new()
    # Godot uses clockwise front faces.
    if norm.dot(outward) < 0:
        batches[key].put(a,b,c,-norm)
    else:
        batches[key].put(a,c,b,norm)


func quad(key: String,a: Vector3,b: Vector3,c: Vector3,d: Vector3,normal: Vector3) -> void:
    tri(key,a,b,c,normal)
    tri(key,c,d,a,normal)


func bar(key: String, center: Vector3, size: Vector3, axes := Basis.IDENTITY) -> void:
    for k in 3:
        var normal := axes[k] * size[k]*.5
        var u := axes[(k+1)%3] * size[(k+1)%3]*.5
        var v := axes[(k+2)%3] * size[(k+2)%3]*.5
        for sign_dir in [-1.,1.]:
            var face: Vector3 = center + sign_dir*normal
            quad(key,face-u-v,face+u-v,face+u+v,face-u+v,face-center)


func box(key: String, p: Vector3, size: Vector3, bevel: float = .035,
         angle: float = 0.0, cap: String = "") -> void:
    var r := Basis(UP,angle)
    if bevel <= .0001:
        bar(key,p,size,r)
        return
    var h := size.y*.5
    var x := size.x*.5
    var z := size.z*.5
    var b := minf(minf(x,z)*.8,bevel)
    var e := minf(h*.45,b*.52)
    var ring := [Vector3(x-b,0,z), Vector3(-x+b,0,z), Vector3(-x,0,z-b), Vector3(-x,0,-z+b),
                 Vector3(-x+b,0,-z), Vector3(x-b,0,-z), Vector3(x,0,-z+b), Vector3(x,0,z-b)]
    var prev: Array[Vector3] = []
    for row in 4:
        var y: float = [-h,-h+e,h-e,h][row]
        var scale_v := Vector3(1-e/x,1,1-e/z) if row in [0,3] else Vector3.ONE
        var now: Array[Vector3] = []
        for a in ring:
            now.append(p + r*(a*scale_v) + UP*y)
        for i in 8:
            var j := (i+1)%8
            if row:
                quad(key,prev[i],prev[j],now[j],now[i],(now[i]+now[j])*.5-p)
            if row == 0:
                tri(key,p-UP*h,now[j],now[i],-UP)
            if row == 3:
                tri(cap if not cap.is_empty() else key,p+UP*h,now[i],now[j],UP)
        prev = now


func tube(key: String, a: Vector3, b: Vector3, start_r: float, end_r: float = -1.,
          sides: int = 12, caps: bool = true, phase: float = 0.0) -> void:
    var axis := (b-a).normalized()
    var tangent := axis.cross(Vector3.RIGHT if absf(axis.x)<.93 else UP).normalized()
    var side := axis.cross(tangent)
    if end_r < 0:
        end_r = start_r
    for j in sides:
        var t := phase + j*TAU/sides
        var next := phase + (j+1)*TAU/sides
        var r := tangent*cos(t)+side*sin(t)
        var q := tangent*cos(next)+side*sin(next)
        quad(key,a+r*start_r,a+q*start_r,b+q*end_r,b+r*end_r,r+q)
        if caps:
            tri(key,a,a+r*start_r,a+q*start_r,-axis)
            tri(key,b,b+r*end_r,b+q*end_r,axis)


func ring(key: String, p: Vector3, inner: float, outer: float, start := 0.0, end := TAU,
          steps := 64, rotation := Basis.IDENTITY) -> void:
    for i in steps:
        var u := rotation*ray(lerpf(start,end,float(i)/steps))
        var v := rotation*ray(lerpf(start,end,float(i+1)/steps))
        quad(key,p+u*inner,p+u*outer,p+v*outer,p+v*inner,rotation.y)


func line(key: String, a: Vector3, b: Vector3, width: float) -> void:
    var offset := (b-a).cross(UP).normalized() * width * .5
    quad(key,a+offset,b+offset,b-offset,a-offset,UP)


func ticks(key: String, p: Vector3, inner: float, outer: float, count: int, width: float,
           shift := 0., skip := 0) -> void:
    for i in count:
        if skip > 0 and i%skip == 0:
            continue
        var u := ray(shift + i*TAU/count)
        line(key,p+u*inner,p+u*outer,width)


func arrow(key: String, p: Vector3, angle: float, scale_m: float) -> void:
    var r := Basis(UP,angle)
    for s in [-1.,1.]:
        quad(key,p+r*Vector3(0,0,.6)*scale_m,p+r*Vector3(s*.72,0,-.05)*scale_m,
             p+r*Vector3(s*.72,0,-.48)*scale_m,p+r*Vector3(0,0,.14)*scale_m,UP)


func mesh() -> ArrayMesh:
    var result := ArrayMesh.new()
    for key in batches:
        var batch: Batch = batches[key]
        var arrays := []
        arrays.resize(Mesh.ARRAY_MAX)
        arrays[Mesh.ARRAY_VERTEX] = batch.verts
        arrays[Mesh.ARRAY_NORMAL] = batch.normals
        result.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES,arrays)
        result.surface_set_material(result.get_surface_count()-1,material(key))
    return result


func finish(parent: Node3D, label: String, shadows := true) -> MeshInstance3D:
    var node := MeshInstance3D.new()
    node.name = label
    node.mesh = mesh()
    if not shadows:
        node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
    parent.add_child(node)
    return node
