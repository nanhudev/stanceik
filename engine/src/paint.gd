extends Control
## Canvas drawing primitives in one set of logical units.

const DARK := Color("0a2538f4")
const FAINT := Color("102d40dd")
const PLATE := Color("1d4052")
const EDGE := Color("436374")
const SUB := Color("add0d6")
const TEXT := Color("fffcef")
const MINT := Color("67ffe2")
const AMBER := Color("ffca52")
const POP := Color("ff8552")
const SHADOW := Color("051f3235")
const WHITE := Color("ffffff")
const X := Vector2.RIGHT
const Y := Vector2.DOWN
var boxes := {}


func box(r: Rect2, color: Color, corner: int, edge := Color.TRANSPARENT, thickness := 1) -> void:
    var key := [color,corner,edge,thickness]
    if not boxes.has(key):
        var style := StyleBoxFlat.new()
        style.bg_color = color
        style.set_corner_radius_all(corner)
        style.border_color = edge
        style.set_border_width_all(0 if edge.a==0 else thickness)
        style.anti_aliasing = true
        boxes[key] = style
    draw_style_box(boxes[key],r)


func disk(at: Vector2, radius: float, color: Color) -> void:
    draw_circle(at,radius,color,true,-1.,true)


func line(a: Vector2, b: Vector2, color: Color, weight := 2.) -> void:
    draw_line(a,b,color,weight,true)


func arc(at: Vector2, radius: float, a: float, b: float, color: Color, weight := 2.) -> void:
    draw_arc(at,radius,a,b,maxi(12,ceili(absf(b-a)*radius*.45)),color,weight,true)


func ring(at: Vector2, radius: float, color: Color, weight := 2.) -> void:
    arc(at,radius,0.,TAU,color,weight)


func poly(points: PackedVector2Array, color: Color) -> void:
    draw_colored_polygon(points,color)


func word(s: String, p: Vector2, size_px: int, color := TEXT, align := 0) -> void:
    var font := ThemeDB.fallback_font
    var dim := font.get_string_size(s,HORIZONTAL_ALIGNMENT_LEFT,-1,size_px)
    var x := p.x - (0. if align < 0 else dim.x if align > 0 else .5*dim.x)
    var y := p.y + (font.get_ascent(size_px) - font.get_descent(size_px)) * .5
    draw_string(font,Vector2(x,y).round(),s,HORIZONTAL_ALIGNMENT_LEFT,-1,size_px,color)


func panel(rect: Rect2, c := DARK, border := EDGE) -> void:
    box(Rect2(rect.position+Y*4,rect.size),SHADOW,19)
    box(rect,c,19,border)


func cap(s: String, p: Vector2, w := 42.) -> void:
    box(Rect2(p-Vector2(w*.5,12),Vector2(w,24)),PLATE,7,EDGE)
    word(s,p,14,TEXT)


func check(p: Vector2, c: Color, scale_px := 1.) -> void:
    line(p+Vector2(-7,0)*scale_px,p+Vector2(-1,5)*scale_px,c,3*scale_px)
    line(p+Vector2(-2,5)*scale_px,p+Vector2(8,-6)*scale_px,c,3*scale_px)


func gem(p: Vector2, r: float, c: Color) -> void:
    poly([p-Y*r,p+X*r,p+Y*r,p-X*r],c)


func pictogram(kind: String, p: Vector2, c: Color) -> void:
    match kind:
        "pause":
            for s in [-1,1]:
                box(Rect2(p+Vector2(s*6-3,-11),Vector2(6,22)),c,2)
        "play": poly([p+Vector2(-8,-12),p+Vector2(12,0),p+Vector2(-8,12)],c)
        "reset":
            arc(p,10.3,-PI*.86,PI*.77,c,3)
            poly([p+Vector2(-11,-13),p+Vector2(-12,-1),p+Vector2(0,-5)],c)
        "view":
            for z in [-5,3]:
                var q: Vector2 = p+Y*z
                line(q+X*14,q+Y*7,c,2.75)
                line(q-X*14,q+Y*7,c,2.75)
            line(p+Vector2(-14,-5),p-Y*12,c,2.75)
            line(p+Vector2(14,-5),p-Y*12,c,2.75)
        "sound","muted":
            poly([p+Vector2(-14,-5),p+Vector2(-8,-5),p+Vector2(-1,-11),
                  p+Vector2(-1,11),p+Vector2(-8,5),p+Vector2(-14,5)],c)
            if kind == "sound":
                for r in [8,14]:
                    arc(p-X*2,r,-.76,.76,c,2.6)
            else:
                line(p+Vector2(4,-5),p+Vector2(13,5),c,2.6)
                line(p+Vector2(13,-5),p+Vector2(4,5),c,2.6)
        "diagnostics":
            var points := [Vector2(-14,2),Vector2(-8,2),Vector2(-4,-10),
                           Vector2(2,10),Vector2(7,-3),Vector2(10,2),Vector2(15,2)]
            for i in range(1,points.size()):
                line(p+points[i-1],p+points[i],c,2.8)
        "speed":
            for i in 2:
                var q := p + (i*13.-10.)*Y
                poly([q+Vector2(-17,10),q,q+Vector2(17,10),q+Vector2(17,17),
                      q+Y*7,q+Vector2(-17,17)],c)
        "time":
            ring(p+Y*2,9.,c,2.)
            line(p-Y*3,p+Y*2+X*3,c,2.)
            line(p-Y*10-X*4,p-Y*10+X*4,c,2.)
            line(p+Vector2(7,-6),p+Vector2(10,-9),c,2.)
        "steps":
            for s in [-1,1]:
                var q := p+Vector2(6*s,-4*s)
                box(Rect2(q-Vector2(4,-3),Vector2(8,6)),c,3)
                box(Rect2(q-Vector2(4,10),Vector2(8,11)),c,4)
