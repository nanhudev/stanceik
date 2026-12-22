"""Compare observations from the exported game against the incoming GLB/JSON pairs."""
from catalog import ACTORS, check, dumps

EPS = 0.00001


def check_events(observed, pair, rate, label):
    # Integrate the independent sidecar clock, starting at the observed phase.
    start = observed.get("initial_phase_s", 0)
    t0 = observed.get("start_s", 0)
    duration = pair["duration_s"]
    elapsed = rate * observed.get("duration_s", duration)
    expected = []
    for i in range(int((start+elapsed)/duration)+1):
        for event in pair["events"]:
            dt = event["time_s"] + i*duration - start
            if 1e-7 < dt <= elapsed+1e-7:
                expected.append((event["foot"], event["time_s"], t0+dt/rate))
    check(len(expected) == observed["steps"] == len(observed["events"]), label+" event count")
    errors = []
    for (foot, stamp, wall), actual in zip(expected, observed["events"]):
        check(foot == actual["foot"] and abs(stamp-actual["time_s"]) < EPS, label+" side/phase")
        errors.append(abs(wall-actual["wall_s"]))
    check(errors and max(errors) < EPS, label+" event schedule")
    return max(errors)


def verify(rows, report, results):
    pairs = report["pairs"]
    keys = [(r["clip"],r["actor"]) for r in rows]
    check(keys == [(clip,a) for clip in pairs for a in ACTORS], "incomplete audit")
    for row in rows:
        take, actor = row["clip"], row["actor"]
        key = take+"/"+actor
        prefix = "" if take == "walk" else take+"_"
        pair = pairs[take][actor]
        check(row["asset"] == prefix+actor+".bin",key+" wrong rig")
        for name in ("bones","glb_sha256","json_sha256"):
            check(row[name] == pair[name],key+" "+name)
        for name in ("duration_s","distance_m","native_m_s"):
            check(abs(row[name]-pair[name]) < EPS,key+" "+name)
        pose = row["pose"]
        check(pose["comparisons"]>=pose["keys"]>0 and pose["max_position_m"]<5e-6
              and pose["max_rotation_deg"]<.001,key+" imported channel fidelity")
        check(row["seam_m"] < .001 and row["seam_rad"] < .005,key+" pose closure")
        check(row["boot_mesh"] == (actor!="original"),key+" contact geometry")
        check(row["label_source"] == ("source_foot_labels_and_height" if actor=="original"
                                      else "retarget_intervals"),key+" contact calibration")
        cycle = row["cycle"]
        check(cycle["loops"] == 1 and abs(cycle["phase_s"]) < EPS and
              abs(cycle["distance_m"]-pair["distance_m"]) < EPS,key+" cycle")
        cycle["max_event_error_s"] = check_events(cycle, pair, 1., key)
        nominal = pair["native_m_s"]
        cadence = min(1.85, max(.8,1.42/nominal)) if take=="walk" else 1.
        for mode, factor in (("normal",1.),("boost",1.48)):
            observed = row[mode]
            label = key+" "+mode
            rate = cadence*factor
            expected = nominal*rate
            elapsed = observed["duration_s"]
            check(abs(elapsed-3.) < EPS and abs(observed["clock_s"]-rate*elapsed)<EPS,label+" clock")
            measured = observed["root_m"]/elapsed
            check(max(abs(v-expected) for v in (measured,observed["metres"]/elapsed,observed["min_m_s"],
                  observed["max_m_s"])) < EPS,label+" speed")
            observed["expected_m_s"] = expected
            observed["measured_m_s"] = measured
            observed["max_event_error_s"] = check_events(observed, pair, rate, label)
        check(row["after_release_m_s"] < EPS,key+" failed to stop")
        route = row["route"]
        check(route["pads"] == route["cues"] == 6 and route["laps"] == 1 and route["time_s"]>0
              and route["contact_foot_s"]>0 and route["max_extent_m"] <= route["limit_m"]+EPS,key+" route")
        check(route["steps"] == route["strikes"] == route["footprints"] > 0,key+" footprint count")
        check(len(row["switches"]) == 3,key+" switch count")
        for i, change in enumerate(row["switches"],1):
            target = ACTORS[(ACTORS.index(actor)+i)%3]
            check(change["asset"] == prefix+target+".bin" and change["pace"]>0,key+" rig switch")
            check(change["steps_before"] == change["steps_after"] == change["strikes"] ==
                  change["footprints"] > 0,key+" switch strikes")
            check(all(change[field] < EPS for field in ("phase_change","root_change_m","turn_change_rad",
                  "time_change_s")),key+" discontinuity")
        check(row["after_reset"] == {"steps":0,"asset":row["asset"],"pads":0},key+" reset")
        check(row["wall"]["speed_m_s"] < EPS and
              route["limit_m"]-.15 < row["wall"]["extent_m"] <= route["limit_m"]+EPS,key+" wall")
        print("%-14s %6.3f m/s  %6.3f boosted  %2d steps  %6.3f s" % (
              key,row["normal"]["measured_m_s"],row["boost"]["measured_m_s"],route["steps"],route["time_s"]))
    proof = {"status":"pass", "archive_sha256":report["archive_sha256"],
             "pck_sha256":report["files"]["index.pck"]["sha256"], "physics_hz":120,
             "pose":"local joint transforms before gameplay IK vs glTF LINEAR at authored and off-grid times",
             "import_hz":480,
             "normal_and_boost":"straight full input, wall disabled, one second warmup per mode",
             "route":"aim at successive pads, count on grounded feet, default wall and stance IK",
             "supported_cm_s":"horizontal path of lowest boot material (original uses sole markers) / supported foot time",
             "uncorrected_cm_s":"same support windows before the gameplay foot correction",
             "rows":rows}
    (results/"motion.json").write_text(dumps(proof),encoding="utf-8")
