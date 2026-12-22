extends Node3D
## Pool the sole impressions. All earcons are local PCM, synthesized once on load.

const P = preload("res://src/parts.gd")
const RATE := 22050
const LIFETIME := 3.0
const COUNT := 18
var trails := true
var sound := true
var cursor := 0
var tracks: Array[MeshInstance3D] = []
var stamps: Array[ArrayMesh] = []
var ages := PackedFloat64Array()
var lengths := PackedFloat32Array()
var voices: Array[AudioStreamPlayer] = []
var stride_sfx: AudioStreamWAV
var note_sfx: AudioStreamWAV
var cue_count := 0
var impact_count := 0
var contact_age := [5.0,5.0]


func build() -> void:
    for side in 2:
        var mat: String = [P.JADE,P.SLATE][side]
        var mark := P.new()
        mark.ring(mat,Vector3(0,0,-.058),0,.045,0,TAU,8)
        for i in 3:
            var c := Vector3(0,0,.035*i+.005)
            var extent := .047 if i < 2 else .037
            mark.line(mat,c-Vector3.RIGHT*extent,c+Vector3.RIGHT*extent,.025)
        mark.arrow(P.MINT if side==0 else P.GOLD,Vector3(0,0,.12),0.,.065)
        stamps.append(mark.mesh())
    for i in COUNT:
        var trace := MeshInstance3D.new()
        trace.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
        add_child(trace)
        tracks.append(trace)
        ages.append(LIFETIME)
        lengths.append(1.)
    for i in 4:
        var voice := AudioStreamPlayer.new()
        voice.max_polyphony = 3
        add_child(voice)
        voices.append(voice)
    stride_sfx = _tone(false)
    note_sfx = _tone(true)
    reset()


func _tone(chime: bool) -> AudioStreamWAV:
    var rng := RandomNumberGenerator.new()
    rng.seed = 2149
    var count := roundi(RATE * (.425 if chime else .125))
    var signal_bytes := PackedByteArray()
    signal_bytes.resize(2*count)
    var smooth := 0.0
    for i in count:
        var t := i/float(RATE)
        var v := 0.0
        if chime:
            var a := TAU*493.883*t
            v = .53*sin(a)*exp(-10.0*t)+.21*sin(2.004*a)*exp(-18.*t)+.09*sin(3.0*a)*exp(-29.*t)
        else:
            smooth = lerpf(smooth,rng.randf_range(-1.,1.),.56)
            v = .52*sin(TAU*(146.-370.*t)*t)*exp(-43.0*t)+.38*smooth*exp(-58.0*t)
            v += .12*sin(TAU*970.*t)*exp(-140.0*t)
        v *= smoothstep(.0,.002,t)*smoothstep(0.,.014,(count-i)/float(RATE))
        signal_bytes.encode_s16(2*i,roundi(clampf(v,-1.0,1.0)*32767.0))
    var stream := AudioStreamWAV.new()
    stream.format = AudioStreamWAV.FORMAT_16_BITS
    stream.mix_rate = RATE
    stream.stereo = false
    stream.data = signal_bytes
    return stream


func reset() -> void:
    for i in tracks.size():
        tracks[i].visible = false
        ages[i] = LIFETIME
    for voice in voices:
        voice.stop()
    cursor = 0
    impact_count = 0
    cue_count = 0
    contact_age = [5.0,5.0]


func strike(side: int, point: Vector3, heading: float, span_m: float) -> void:
    contact_age[side] = 0.
    impact_count += 1
    var t := tracks[cursor]
    t.mesh = stamps[side]
    lengths[cursor] = clampf(span_m/.268,.55,1.35)
    t.position = Vector3(point.x,.021+.00015*cursor,point.z) - P.ray(heading)*.026*lengths[cursor]
    t.rotation.y = heading
    t.scale = Vector3(1.,1.,lengths[cursor])
    t.visible = trails
    ages[cursor] = 0.
    cursor = (cursor+1)%COUNT
    if sound and DisplayServer.get_name() != "headless":
        var voice := voices[side]
        if voice.stream == null:
            voice.stream = stride_sfx
        voice.volume_db = -17.
        voice.pitch_scale = 1.02 if side==0 else .95
        voice.play()


func collected(index: int, _side: int, _point: Vector3) -> void:
    cue_count += 1
    if not sound or DisplayServer.get_name() == "headless":
        return
    var v := voices[2]
    if v.stream == null:
        v.stream = note_sfx
    var semis: float = [0.,2.,4.,7.,9.,12.][(index-1)%6]
    v.pitch_scale = pow(2.,semis/12.)
    v.volume_db = -14.
    v.play()
    if index == 6:
        voices[3].stream = note_sfx
        voices[3].pitch_scale = 1.5
        voices[3].volume_db = -19.
        voices[3].play()


func advance(dt: float) -> void:
    for i in ages.size():
        if ages[i] >= LIFETIME:
            continue
        ages[i] += dt
        var q := 1.-smoothstep(LIFETIME-.73,LIFETIME,ages[i])
        tracks[i].visible = trails and q > .025
        if tracks[i].visible:
            tracks[i].scale = Vector3(q,1,q*lengths[i])
    for side in 2:
        contact_age[side] += dt
