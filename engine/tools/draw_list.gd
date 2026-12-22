extends "res://src/hud.gd"
## Offline layout check only. Reuse the game's actual widget geometry and font metrics.

var commands := []


func box(r: Rect2, c: Color, radius: int, edge := Color.TRANSPARENT, thickness := 1) -> void:
    commands.append(["box",r.position.x,r.position.y,r.end.x,r.end.y,radius,c.to_html(),edge.to_html(),thickness])


func disk(at: Vector2, radius: float, c: Color) -> void:
    commands.append(["disk",at.x,at.y,radius,c.to_html()])


func arc(at: Vector2, radius: float, a: float, b: float, c: Color, w := 2.) -> void:
    commands.append(["arc",at.x,at.y,radius,rad_to_deg(a),rad_to_deg(b),c.to_html(),w])


func line(a: Vector2, b: Vector2, c: Color, w := 2.) -> void:
    commands.append(["line",a.x,a.y,b.x,b.y,c.to_html(),w])


func poly(points: PackedVector2Array, c: Color) -> void:
    var pts := []
    for p in points:
        pts.append_array([p.x,p.y])
    commands.append(["poly",pts,c.to_html()])


func word(s: String, p: Vector2, size_px: int, c := TEXT, align := 0) -> void:
    commands.append(["text",s,p.x,p.y,size_px,c.to_html(),align])


func extract() -> Array:
    commands.clear()
    _layout_draw()
    return commands
