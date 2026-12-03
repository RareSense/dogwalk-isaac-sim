extends Node

# Offline authoring only. The USD animation and its collision proxies share these poses.
var elapsed := 0
var output: FileAccess
var reference_dir := ""

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	output = FileAccess.open(args[args.find("--motion-out") + 1], FileAccess.WRITE)
	if args.has("--face-reference"):
		reference_dir = args[args.find("--face-reference") + 1]
	get_node("/root/Settings").auto_save = false

func face_view(actor: Node3D, nose: MeshInstance3D, distance: float) -> Transform3D:
	var skel: Skeleton3D = actor.skeleton
	var left := skel.to_global(skel.get_bone_global_pose(skel.find_bone("eye-L")).origin)
	var right := skel.to_global(skel.get_bone_global_pose(skel.find_bone("eye-R")).origin)
	var eyes := (left + right) * 0.5
	var tip := nose.to_global(nose.get_aabb().get_center())
	var forward := tip - eyes
	forward.y = 0.
	forward = forward.normalized()
	var side := Vector3.UP.cross(forward)
	var target := eyes.lerp(tip, .25)
	var eye := target + (forward + .20*side + .12*Vector3.UP).normalized()*distance
	return Transform3D(Basis.IDENTITY,eye).looking_at(target,Vector3.UP)

func capture_faces(views: Dictionary) -> void:
	var windows := {}
	for label in views:
		var view := SubViewport.new()
		view.size = Vector2i(512,512)
		view.world_3d = get_viewport().world_3d
		view.render_target_update_mode = SubViewport.UPDATE_ALWAYS
		add_child(view)
		var camera := Camera3D.new()
		view.add_child(camera)
		camera.global_transform = views[label]
		camera.fov = 40.
		camera.near = .025
		camera.far = 160.
		camera.attributes = CameraAttributesPractical.new()
		camera.make_current()
		windows[label] = view
	# Hold the release at exactly the same pose used to bake the final USD sample.
	get_tree().paused = true
	for i in range(3):
		await RenderingServer.frame_post_draw
	for label in windows:
		var picture: Image = windows[label].get_texture().get_image()
		if picture == null or picture.save_png(reference_dir.path_join(label + ".png")) != OK:
			push_error("Could not save the released face reference for " + label)
			get_tree().quit(3)
			return
	var matrices := {}
	for label in views:
		matrices[label] = get_node("/root/GameObjects").affine(views[label])
	FileAccess.open(reference_dir.path_join("cameras.json"),FileAccess.WRITE).store_string(JSON.stringify(matrices))
	get_tree().quit()

func _physics_process(_dt: float) -> void:
	elapsed += 1
	if elapsed < 840 or (elapsed - 840) % 4:
		return
	var actor_models := get_node("/root/CharacterVisuals")
	var observer := get_node("/root/GameObjects")
	var ctx := get_node("/root/Context")
	var frame: Dictionary = actor_models.sample()
	frame.actors = {}
	frame.face_cameras = {}
	var views := {}
	for label in ["Dog", "Child"]:
		var actor: Node3D = ctx.chocomel if label == "Dog" else ctx.pinda
		var collider: CollisionShape3D = actor.get_node("CollisionShape")
		var pose := collider.global_transform
		var sc := pose.basis.get_scale().abs()
		var item := {"m": observer.affine(pose.orthonormalized()),
			"radius": collider.shape.radius * maxf(sc.x, sc.z)}
		if collider.shape is CapsuleShape3D:
			item.height = collider.shape.height * sc.y
		frame.actors[label] = item
		var nose: MeshInstance3D = actor_models.pieces["Dog/GEO_chocomel_nose" if label == "Dog" else "Child/GEO_pinda_nose"]
		views[label] = face_view(actor,nose,1.3 if label == "Dog" else .85)
		frame.face_cameras[label] = observer.affine(views[label])
	var camera := get_viewport().get_camera_3d()
	frame.camera = {"m":observer.affine(camera.global_transform), "fov_y":camera.fov}
	frame.tick = (elapsed - 840) * 4
	output.store_line(JSON.stringify(frame))
	if elapsed >= 1320:
		output.close()
		set_physics_process(false)
		print("DOGWALK_NATIVE_MOTION_CAPTURED")
		if reference_dir:
			capture_faces(views)
		else:
			get_tree().quit()
