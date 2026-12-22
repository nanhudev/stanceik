"""Independent check of in-place joint animation before gameplay IK."""
from bisect import bisect_right
import json
from math import acos, degrees, dist, sin, sqrt
import struct
from catalog import check, dumps


def channels(path):
    blob = path.read_bytes()
    n = struct.unpack_from("<I",blob,12)[0]
    doc = json.loads(blob[20:20+n])
    animation = doc["animations"][0]

    def read(idx):
        obj = doc["accessors"][idx]
        check(obj["componentType"]==5126 and "sparse" not in obj,"expected dense float keys")
        view = doc["bufferViews"][obj["bufferView"]]
        offset = n+28+view.get("byteOffset",0)+obj.get("byteOffset",0)
        width = {"SCALAR":1,"VEC3":3,"VEC4":4}[obj["type"]]
        stride = view.get("byteStride",4*width)
        return [struct.unpack_from("<%df" % width,blob,offset+i*stride) for i in range(obj["count"])]

    for ch in animation["channels"]:
        dest = ch["target"]
        name = doc["nodes"][dest["node"]]["name"].replace(":","_")
        sampler = animation["samplers"][ch["sampler"]]
        check(sampler.get("interpolation","LINEAR")=="LINEAR","unexpected interpolation")
        t = [v[0] for v in read(sampler["input"])]
        v = read(sampler["output"])
        check(len(t)==len(v)>1 and all(b>a for a,b in zip(t,t[1:])),"invalid animation time")
        check(dest["path"] in ("translation","rotation"),"unexpected channel type")
        yield name,dest["path"],t,v


def unit(q):
    length = sqrt(sum(x*x for x in q))
    return [x/length for x in q]


def interpolate(kind, times, values, t):
    i = max(0,min(bisect_right(times,t)-1,len(times)-2))
    f = min(1.,max(0.,(t-times[i])/(times[i+1]-times[i])))
    a,b = values[i:i+2]
    l,r = 1.-f,f
    if kind=="rotation":
        a,b = unit(a),unit(b)
        dot = sum(x*y for x,y in zip(a,b))
        if dot<0:
            b = [-y for y in b]
        if abs(dot)<.999999:
            theta = acos(abs(dot))
            l,r = sin(l*theta)/sin(theta),sin(r*theta)/sin(theta)
    return [l*x+r*y for x,y in zip(a,b)]


def schedule(folder, file):
    # Include every authored time and off-grid samples between frames.
    plan = {}
    for asset in sorted(folder.glob("*.bin")):
        tracks = list(channels(asset))
        keys = {t for _,_,times,_ in tracks for t in times}
        extra = {max(keys)*(i+.5)/23 for i in range(23)}
        plan[asset.name] = {"times":sorted(keys|extra),"joints":sorted({x[0] for x in tracks})}
    file.write_text(dumps(plan),encoding="utf-8")
    return plan


def measure(asset, schedule, frames):
    samples = schedule["times"]
    check(len(samples)==len(frames),"incomplete pose samples")
    stats = {"frames":len(samples), "channels":0, "keys":0, "comparisons":0,
             "max_position_m":0., "max_rotation_deg":0.}
    for name,kind,times,values in channels(asset):
        j = schedule["joints"].index(name)
        stats["channels"] += 1
        stats["keys"] += len(times)
        for t,frame in zip(samples,frames):
            v = interpolate(kind,times,values,t)
            got = frame[j]
            if kind=="rotation":
                cosine = abs(sum(x*y for x,y in zip(unit(v),unit(got[3:]))))
                error = degrees(2*acos(min(cosine,1.)))
                field = "max_rotation_deg"
            else:
                error = dist(v,got[:3])
                field = "max_position_m"
            stats[field] = max(stats[field],error)
            stats["comparisons"] += 1
    return stats
