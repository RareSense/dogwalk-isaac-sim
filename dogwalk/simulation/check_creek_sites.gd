extends Node

const WATER := preload("res://assets/sets/world/creek_water_surface.tres")
var loaded_water: StandardMaterial3D
var material_observation := {}
var folder: String
var sites: Array
var views := []
var contacts := []
var active_ticks := 0
var capturing := false
var view: SubViewport
var camera: Camera3D
var shots := []
var shot := 0
var settle := 0
var traverse := false
var moving_frame := 0
var pending_frame := {}
# The game's state (NativeState.sample_world, the native player's trace format) behind the views being
# captured, so a native render of a view can pose the characters where the release had them.
var paused_frame := {}

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	traverse = args.has("--creek-traverse")
	folder = args[args.find("--walk-output") + 1]
	sites = JSON.parse_string(FileAccess.get_file_as_string(folder.path_join("sites.json")))
	loaded_water = load("res://assets/sets/world/creek_water_surface.tres")
	print("CREEK_SWEEP ", sites.size(), " sites, ", folder)
	get_node("/root/Settings").auto_save = false
	get_window().set_flag(Window.FLAG_NO_FOCUS, true)

func vector(coordinates: Array) -> Vector3:
	return Vector3(coordinates[0], coordinates[1], coordinates[2])

func setup_view() -> void:
	view = SubViewport.new()
	view.size = Vector2i(640, 360)
	view.world_3d = get_viewport().world_3d
	view.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	add_child(view)
	camera = Camera3D.new()
	view.add_child(camera)
	var original := get_viewport().get_camera_3d()
	if original.attributes is CameraAttributesPractical:
		camera.attributes = original.attributes.duplicate()
		camera.attributes.dof_blur_near_enabled = false
		camera.attributes.dof_blur_far_enabled = false
	camera.fov = 48.
	camera.make_current()

func read_contacts(site: Dictionary) -> void:
	var space := get_viewport().world_3d.direct_space_state
	var objects := get_node("/root/GameObjects")
	for label in site.probes:
		var pos := vector(site.probes[label])
		var ray := PhysicsRayQueryParameters3D.create(pos + Vector3.UP * 3., pos - Vector3.UP * 5.)
		for kind in ["solid", "area"]:
			ray.collide_with_bodies = kind == "solid"
			ray.collide_with_areas = kind == "area"
			ray.collision_mask = 512 | 32 | 64 | 1 if kind == "solid" else 16
			var hit := space.intersect_ray(ray)
			var row := {"site":site.name, "probe":label, "kind":kind, "origin":objects.xyz(pos)}
			if hit:
				row.collider = str(hit.collider.get_path())
				row.point = objects.xyz(hit.position)
				row.layer = hit.collider.collision_layer
			contacts.append(row)

func _physics_process(_delta: float) -> void:
	if traverse:
		advance_crossing()
		return
	if capturing or not get_viewport().get_camera_3d():
		return
	active_ticks += 1
	if active_ticks != 180 and active_ticks != 480:
		return
	capturing = true
	print("CREEK_SWEEP capture at ", active_ticks)
	var water_mesh: MeshInstance3D = get_tree().current_scene.find_child("GEO-creek-east-water", true, false)
	var active: StandardMaterial3D = water_mesh.get_active_material(0)
	var animator := get_tree().current_scene.find_child("SL-world-creek-IMPORT", true, false)
	material_observation = {"bound":active.get_uv1_offset().y, "lookup":loaded_water.get_uv1_offset().y,
		"script":animator.creek_mat.get_uv1_offset().y, "constant":WATER.uv1_offset.y,
		"resource_ids":[active.get_instance_id(), loaded_water.get_instance_id(), WATER.get_instance_id()],
		"paused":get_tree().paused}
	var native_state := get_node_or_null("/root/NativeState")
	if native_state:
		paused_frame = native_state.sample_world()
		material_observation.native_state = paused_frame.get("creek_v")
	if not view:
		setup_view()
		for site in sites:
			read_contacts(site)
	get_tree().paused = true
	shots.clear()
	for site in sites:
		for label in site.views:
			shots.append({"site":site.name, "label":label, "view":site.views[label]})
	shot = 0
	select_camera()

func select_camera() -> void:
	var definition: Dictionary = shots[shot].view
	camera.global_position = vector(definition.eye)
	camera.look_at(vector(definition.target), Vector3.UP)
	settle = 0

func _process(_delta: float) -> void:
	if traverse:
		if not pending_frame.is_empty():
			save_crossing()
		return
	if not capturing or shots.is_empty():
		return
	settle += 1
	if settle < 6:
		return
	RenderingServer.force_draw(false, 1. / 60.)
	var item: Dictionary = shots[shot]
	var file := "%s-%s-%d.png" % [item.site, item.label, active_ticks]
	print("CREEK_SWEEP writing ", file)
	var pixels := view.get_texture().get_image()
	if not pixels or pixels.save_png(folder.path_join(file)) != OK:
		get_tree().quit(2)
		return
	var objects := get_node("/root/GameObjects")
	views.append({"file":file, "site":item.site, "view":item.label, "m":objects.affine(camera.global_transform),
		"size":[640,360], "fov_y":camera.fov, "creek_v":material_observation.bound,
		"material":material_observation, "ticks":active_ticks, "frame":paused_frame})
	var f := FileAccess.open(folder.path_join("original.json"), FileAccess.WRITE)
	f.store_string(JSON.stringify({"views":views, "contacts":contacts}, "  "))
	f.close()
	shot += 1
	if shot < shots.size():
		select_camera()
	elif active_ticks == 480:
		set_process(false)
		get_tree().quit()
	else:
		get_tree().paused = false
		capturing = false

func read_crossing_support(site: Dictionary) -> void:
	var a := vector(site.probes["approach-bank-a"])
	var b := vector(site.probes["approach-bank-b"])
	var space := get_viewport().world_3d.direct_space_state
	var objects := get_node("/root/GameObjects")
	var points := {}
	for i in range(13):
		points["cross-%02d" % i] = a.lerp(b, i / 12.0)
	for label in ["bank-a", "bank-b"]:
		points[label] = vector(site.probes[label])
	for label in points:
		var pos: Vector3 = points[label]
		for height in [3.0, 1.0]:
			for kind in ["game-solid", "all-bodies"]:
				var ray := PhysicsRayQueryParameters3D.create(pos + Vector3.UP * height, pos - Vector3.UP * 5.0)
				ray.collision_mask = 512 | 32 | 64 | 1 if kind == "game-solid" else 0xffffffff
				var hit := space.intersect_ray(ray)
				var row := {"site":site.name, "probe":label, "kind":kind, "origin":objects.xyz(pos), "from_height":height}
				if hit:
					row.point = objects.xyz(hit.position)
					row.collider = str(hit.collider.get_path())
					row.layer = hit.collider.collision_layer
				contacts.append(row)

func advance_crossing() -> void:
	if not pending_frame.is_empty() or not get_viewport().get_camera_3d():
		return
	active_ticks += 1
	if active_ticks < 180 or (active_ticks - 180) % 6 != 0:
		return
	if not view:
		setup_view()
		for site in sites:
			read_crossing_support(site)
	const FRAMES_PER_SITE := 24
	var site_index := floori(float(moving_frame) / FRAMES_PER_SITE)
	var site: Dictionary = sites[site_index]
	var index := moving_frame % FRAMES_PER_SITE
	var a := vector(site.probes["approach-bank-a"])
	var b := vector(site.probes["approach-bank-b"])
	var side := vector(site.probes.water) - vector(site.probes.deck)
	side.y = 0.0
	side = side.normalized()
	var pos := a.lerp(b, float(index) / (FRAMES_PER_SITE - 1))
	camera.global_position = pos + Vector3.UP * 2.0 - side
	camera.look_at(pos + side * 2.25 + (b - a).normalized() * 1.2, Vector3.UP)
	var water := get_tree().current_scene.find_child("GEO-creek-east-water", true, false) as MeshInstance3D
	var mat := water.get_active_material(0) as StandardMaterial3D
	pending_frame = {"site":site.name, "file":"%s-walk-%02d.png" % [site.name, index],
		"view":"walk", "m":get_node("/root/GameObjects").affine(camera.global_transform),
		"fov_y":camera.fov, "creek_v":mat.uv1_offset.y, "ticks":active_ticks}
	var native_state := get_node_or_null("/root/NativeState")
	if native_state:
		pending_frame.frame = native_state.sample_world()

func save_crossing() -> void:
	RenderingServer.force_draw(false, 1.0 / 60.0)
	var pixels := view.get_texture().get_image()
	if not pixels or pixels.save_png(folder.path_join(pending_frame.file)) != OK:
		get_tree().quit(2)
		return
	views.append(pending_frame)
	pending_frame = {}
	moving_frame += 1
	if moving_frame == 24 * sites.size():
		var file := FileAccess.open(folder.path_join("original.json"), FileAccess.WRITE)
		file.store_string(JSON.stringify({"views":views, "contacts":contacts}, "  "))
		file.close()
		set_physics_process(false)
		set_process(false)
		get_tree().quit()
