extends SceneTree

const Stride = preload("res://stride.gd")
var events: Array[String] = []
var failures := 0

func _initialize():
    call_deferred("verify")

func check(condition: bool, label: String):
    if not condition:
        push_error(label)
        failures += 1

func verify():
    for directory in OS.get_cmdline_user_args():
        var driver := Stride.new()
        root.add_child(driver)
        if driver.load_stride(directory) != OK:
            check(false,directory)
            driver.queue_free()
            continue
        events.clear()
        driver.foot_strike.connect(func(side, _point): events.append(side))
        var skel: Skeleton3D = driver.skeleton
        check(skel.get_bone_count() == 22,"skin")
        var pose := []
        for i in skel.get_bone_count():
            pose.append(skel.get_bone_global_pose(i))
        var laps := 10
        var last := Vector3.ZERO
        var seam_error := 0.0
        var worst_travel := 0.0
        var expected := Vector3.ZERO
        for lap in laps:
            # Each lap lasts a different amount of real time. No sample lands
            # on every event, so this also checks missed or doubled contacts.
            var n := 47 + lap * 3
            var speed := 0.4 + 0.24 * lap
            for step in n:
                var increment = driver.advance(driver.length_s/(speed*n),speed)
                expected += increment
                worst_travel = maxf(worst_travel,(driver.position - expected).length())
            for i in skel.get_bone_count():
                seam_error = maxf(seam_error,(pose[i].origin - skel.get_bone_global_pose(i).origin).length())
            last = driver.position
        var end_error := last.distance_to(driver.velocity * (driver.length_s * laps))
        check(end_error < .00025 and worst_travel < .0001,"root")
        check(seam_error < .00005,"seam")
        check(events.size() == 2 * laps,"events")
        for i in range(1,events.size()):
            check(events[i] != events[i-1],"step order")
        print(JSON.stringify({"clip":directory.get_file(),"steps":events.size(),"seam_m":seam_error,"trajectory_error_m":end_error,"travel_m":last.length(),"laps":laps}))
        driver.queue_free()
    quit(1 if failures else 0)
