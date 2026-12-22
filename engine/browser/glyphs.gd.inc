# Browser-rendered glyphs live only in this tab. The built-in font handles ASCII.
var _sheet: ImageTexture
var _slots := {}


func install_glyphs(atlas: JavaScriptObject) -> bool:
    if atlas == null:
        return false
    var chars := str(atlas.chars)
    var pixels := JavaScriptBridge.js_buffer_to_packed_byte_array(atlas.pixels)
    var width := int(atlas.width)
    var height := int(atlas.height)
    if width!=512 or height<64 or height>2048 or pixels.size()!=width*height*4:
        return false
    var img := Image.create_from_data(width,height,false,Image.FORMAT_RGBA8,pixels)
    img.generate_mipmaps()
    _sheet = ImageTexture.create_from_image(img)
    texture_filter = CanvasItem.TEXTURE_FILTER_LINEAR_WITH_MIPMAPS
    for i in chars.length():
        _slots[chars[i]] = Vector2((i%8)*64,(i>>3)*64)
    return true


func _localized_word(s: String, p: Vector2, size_px: int, color: Color, align: int) -> void:
    var font := ThemeDB.fallback_font
    var n := 0
    while n<s.length() and _slots.has(s[n]):
        n += 1
    var suffix := s.substr(n)
    var width := n*size_px + font.get_string_size(suffix,HORIZONTAL_ALIGNMENT_LEFT,-1,size_px).x
    var x := p.x - (0. if align<0 else width if align>0 else .5*width)
    var tile := Vector2.ONE*size_px*(64.0/54.0)
    for i in n:
        var at := Vector2(x+size_px*.5,p.y)
        draw_texture_rect_region(_sheet,Rect2(at-tile*.5,tile),Rect2(_slots[s[i]],Vector2(64,64)),color)
        x += size_px
    if not suffix.is_empty():
        var y := p.y+(font.get_ascent(size_px)-font.get_descent(size_px))*.5
        draw_string(font,Vector2(x,y).round(),suffix,HORIZONTAL_ALIGNMENT_LEFT,-1,size_px,color)
