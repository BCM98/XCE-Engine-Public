extends SceneTree

func _initialize() -> void:
    probe.call_deferred()

func probe() -> void:
    var args = OS.get_cmdline_user_args()
    if args.size() != 2:
        quit(1)
        return
    var doc = GLTFDocument.new()
    var state = GLTFState.new()
    if doc.append_from_file(args[0], state) != OK:
        quit(2)
        return
    var model = doc.generate_scene(state)
    root.add_child(model)
    var rigs = model.find_children("*","Skeleton3D",true,false)
    var players = model.find_children("*","AnimationPlayer",true,false)
    var parts = model.find_children("*","MeshInstance3D",true,false)
    if rigs.size() != 1 or players.size() != 1 or parts.is_empty():
        quit(3)
        return
    var rig = rigs[0]
    var player = players[0]
    var names = []
    for i in rig.get_bone_count():
        names.append(rig.get_bone_name(i))
    var clips = {}
    for part in parts:
        if not part.skin or part.get_node_or_null(part.skeleton) != rig or not part.mesh.surface_get_material(0):
            quit(4)
            return
    for key in player.get_animation_list():
        if key == "RESET":
            continue
        player.play(key)
        player.advance(0)
        var start = []
        for i in rig.get_bone_count():
            start.append(rig.get_bone_pose_rotation(i))
        player.advance(player.current_animation_length * 0.25)
        var peak = 0.0
        for i in rig.get_bone_count():
            peak = max(peak, start[i].angle_to(rig.get_bone_pose_rotation(i)))
        if not is_finite(peak) or peak < 0.001:
            quit(5)
            return
        clips[key] = {"seconds":player.current_animation_length, "max_rotation_rad":peak}
    var file = FileAccess.open(args[1],FileAccess.WRITE)
    file.store_string(JSON.stringify({"engine":Engine.get_version_info().string,"file":FileAccess.get_sha256(args[0]), "meshes":parts.size(),"bones":names,"playback":clips},"  "))
    file.close()
    model.free()
    quit(0)
