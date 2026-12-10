extends Node3D

# The release owns gameplay. Read its live state after input and publish it to USD.
# Only the game's user interface is drawn over the native camera.
const HUD_LAYER := 1 << 19
var creek_material: StandardMaterial3D = preload("res://assets/sets/world/creek_water_surface.tres")
var scene_id := 0
var wildlife_names := []
var print_nodes := {}
var ice_nodes := []
var epoch := 0
var hud_only := false
var original_camera_masks := {}
var capture: FileAccess
var capture_at := -120
var capture_state := ""

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	hud_only = args.has("--native-gameplay")
	var i := args.find("--capture-native")
	if i >= 0:
		capture = FileAccess.open(args[i+1],FileAccess.WRITE)
		assert(capture != null)
		get_node("/root/Settings").auto_save = false
	process_priority = 999
	set_process(hud_only or capture != null)

func _process(_delta: float) -> void:
	var scene := get_tree().current_scene
	var ctx := get_node("/root/Context")
	if not is_instance_valid(scene) or not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.pinda): return
	if hud_only:
		refresh(scene,ctx)
		var camera := get_viewport().get_camera_3d()
		if camera: isolate_camera(camera)
	if capture == null: return
	var status := get_node("/root/GameStatus")
	var ids: Dictionary = get_node("/root/Constants").interactable_ids
	var label := str([scene.get_instance_id(),status.current_game_state,status.gate_opened])
	for item in ["BRANCH","TENNIS_BALL","SHOVEL","TRAFFIC_CONE"]:
		label += str(ctx.interactable_nodes[ids[item]].item_state)
	var tick := Engine.get_physics_frames()
	if label != capture_state or tick-capture_at >= 120:
		var frame := sample_world()
		if not frame.is_empty():
			capture.store_line(JSON.stringify(frame))
			capture.flush()
			capture_at = tick
			capture_state = label

func refresh(scene: Node, ctx: Node) -> void:
	if scene_id == scene.get_instance_id():
		return
	scene_id = scene.get_instance_id()
	original_camera_masks.clear()
	epoch += 1
	var wildlife := get_node("/root/WildlifePoses")
	wildlife.catalog("{}")
	wildlife_names = wildlife.actors.keys()
	print_nodes.clear()
	ice_nodes.clear()
	for label in ["Dog","Child"]:
		var actor: Node3D = ctx.chocomel if label == "Dog" else ctx.pinda
		for node in actor.find_children("*", "Node3D", true, false):
			if node.get("footstep_instances") is MultiMeshInstance3D:
				print_nodes[label] = node
			elif node.get("line_3d") != null and node.get("point_birth") != null:
				ice_nodes.append(node)
	if not OS.get_cmdline_user_args().has("--native-gameplay"):
		return
	get_viewport().transparent_bg = true
	# The 2D menu is composited over Isaac. The title and the bone-attached
	# paper prompts are visible from the native player and robot cameras.

func isolate_camera(camera: Camera3D) -> void:
	var id := camera.get_instance_id()
	if not original_camera_masks.has(id):original_camera_masks[id]=camera.cull_mask
	camera.cull_mask=HUD_LAYER

func reference_view(enabled: bool) -> bool:
	var viewport:=get_viewport()
	var camera:=viewport.get_camera_3d()
	if not hud_only or not is_instance_valid(camera) or not original_camera_masks.has(camera.get_instance_id()):return false
	if enabled:camera.cull_mask=original_camera_masks[camera.get_instance_id()]
	else:isolate_camera(camera)
	viewport.transparent_bg=not enabled
	RenderingServer.force_draw(false,0.)
	return true

func capture_reference(path: String) -> bool:
	if not reference_view(true):return false
	var picture:=get_viewport().get_texture().get_image()
	reference_view(false)
	return picture!=null and not picture.is_empty() and picture.save_png(path)==OK

func sample_marks(objects: Node) -> Dictionary:
	var out := {}
	for label in print_nodes:
		var owner_node: Node = print_nodes[label]
		var inst: MultiMeshInstance3D = owner_node.footstep_instances
		var mm := inst.multimesh
		var marks := []
		for i in maxi(0, mm.visible_instance_count):
			if owner_node.instance_ages[i] >= 12.0:
				continue
			var tr := inst.global_transform * mm.get_instance_transform(i)
			if tr.basis.x.length_squared() < 0.00001:
				continue
			var clr := mm.get_instance_color(i)
			marks.append([objects.affine(tr), clr.r, clr.a])
		out[label] = {"size":[mm.mesh.size.x, mm.mesh.size.y], "marks":marks}
	var ice := []
	for node in ice_nodes:
		var line := []
		for v in node.line_3d.points:
			line.append(objects.xyz(v))
		ice.append(line)
	out.ice = ice
	return out

func sample_world() -> Dictionary:
	var scene := get_tree().current_scene
	var ctx := get_node("/root/Context")
	if not is_instance_valid(scene) or not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.pinda):
		return {}
	refresh(scene, ctx)
	var objects := get_node("/root/GameObjects")
	var camera := get_viewport().get_camera_3d()
	if not camera:
		return {}
	if OS.get_cmdline_user_args().has("--native-gameplay"):
		isolate_camera(camera)
	var actors := {}
	for key in ["Dog", "Child"]:
		var actor: Node3D = ctx.chocomel if key == "Dog" else ctx.pinda
		var shape: CollisionShape3D = actor.get_node("CollisionShape")
		actors[key] = {"m":objects.affine(shape.global_transform.orthonormalized()),
			"state":str(actor.current_animation_state)}
	var world: Dictionary = objects.sample()
	var wildlife := get_node("/root/WildlifePoses")
	var size := get_viewport().get_visible_rect().size
	var optics := {"m":objects.affine(camera.global_transform), "fov":camera.fov,
		"aspect":size.x/maxf(1.,size.y),"keep_width":camera.keep_aspect==Camera3D.KEEP_WIDTH,
		"near":camera.near, "far":camera.far}
	# Whether the release runs its FXAA (settings.gd ss_aa), for the native picture's (simulation/release_fxaa.py).
	optics.fxaa = get_viewport().screen_space_aa == Viewport.SCREEN_SPACE_AA_FXAA
	# The release's depth of field as the camera has it this frame (camera.gd set_dof_blur moves the near
	# distance; the settings' focus blur switches it), for the native picture's (simulation/release_dof.py).
	var dof := camera.attributes as CameraAttributesPractical
	if dof:
		optics.dof = {"near_enabled":dof.dof_blur_near_enabled, "near_distance":dof.dof_blur_near_distance,
			"near_transition":dof.dof_blur_near_transition, "amount":dof.dof_blur_amount}
	var handle_rig: Skeleton3D = ctx.leash.leash_handle_skeleton
	var handle_bones := PackedFloat32Array()
	for i in handle_rig.get_bone_count():
		handle_bones.append_array(PackedFloat32Array(objects.affine(handle_rig.global_transform * handle_rig.get_bone_global_pose(i))))
	var handle_pose := {"visible":handle_rig.is_visible_in_tree(),"bones":Marshalls.raw_to_base64(handle_bones.to_byte_array())}
	var effects := get_node_or_null("/root/NativeEffects")
	return {"epoch":epoch, "tick":Engine.get_physics_frames(), "paused":get_tree().paused,
		"creek_v":creek_material.get_uv1_offset().y,
		"camera":optics, "actors":actors, "world":world,"characters":get_node("/root/CharacterVisuals").sample(),
		"wildlife":wildlife.sample_actors(wildlife_names), "marks":sample_marks(objects), "handle":handle_pose,
		"effects":effects.sample(scene,ctx,objects) if effects else {}}

