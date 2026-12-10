extends Node

# Observe the ordinary-input story route at the exact tick of a quest or leash transition.
var output: FileAccess
var poses: FileAccess
var previous := []
var last_pose_tick := -500
var last_dog: Node
var bark_ticks := []
var early_tick := -1
var early_up := false
var shovel_detail := false

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var dir := args[args.find("--walk-output") + 1]
	shovel_detail = args.has("--shovel-detail")
	output = FileAccess.open(dir.path_join("events.jsonl"), FileAccess.WRITE)
	poses = FileAccess.open(dir.path_join("transition-poses.jsonl"), FileAccess.WRITE)
	process_priority = 1010

func blade_contact(objects: Node, ctx: Node) -> Dictionary:
	var blade: MeshInstance3D = objects.meshes["shovel/GEO_shovel_blade"]
	var low := Vector3(0., INF, 0.)
	var surface_id := 0
	var vertex_id := 0
	for i in blade.mesh.get_surface_count():
		var verts: PackedVector3Array = blade.mesh.surface_get_arrays(i)[Mesh.ARRAY_VERTEX]
		for j in verts.size():
			var at := blade.global_transform * verts[j]
			if at.y < low.y:
				low = at
				surface_id = i
				vertex_id = j
	var start := low + Vector3.UP * .45
	var ray := PhysicsRayQueryParameters3D.create(start, low - Vector3.UP * 2.5, 512 | 32 | 64 | 1)
	ray.exclude = [ctx.pinda.get_rid(), ctx.chocomel.get_rid()]
	var hit := blade.get_world_3d().direct_space_state.intersect_ray(ray)
	var entry := {"point":objects.xyz(low), "surface":surface_id, "vertex":vertex_id, "origin":objects.xyz(start)}
	if not hit.is_empty():
		entry.support = objects.xyz(hit.position)
		entry.object = str(hit.collider.get_path())
	ray.collision_mask = 0xffffffff
	var all_solids := blade.get_world_3d().direct_space_state.intersect_ray(ray)
	if not all_solids.is_empty():
		entry.first_solid = objects.xyz(all_solids.position)
		entry.first_solid_object = str(all_solids.collider.get_path())
		entry.first_solid_layers = all_solids.collider.collision_layer
	return entry

func bark_observed() -> void:
	bark_ticks.append(Engine.get_physics_frames())

func _process(_delta: float) -> void:
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.leash):
		return
	var walk := get_node_or_null("/root/WalkingTest")
	if not walk:
		return
	if last_dog != ctx.chocomel:
		last_dog = ctx.chocomel
		last_dog.has_barked.connect(bark_observed)
	var tick := Engine.get_physics_frames()
	var phase := str(get_node("/root/GameStatus").game_states.keys()[get_node("/root/GameStatus").current_game_state])
	var intro: Node = ctx.sequence_intro
	var opening := str(intro.sequence_states.keys()[intro.sequence_state]) if is_instance_valid(intro) else ""
	var gate: Node = ctx.sequence_gate
	var gate_step := str(gate.sequence_states.keys()[gate.current_sequence_state]) if is_instance_valid(gate) and gate.active_sequence else ""
	var child: Node = ctx.pinda
	var branch: Node = walk.item("branch")
	var distance: float = ctx.chocomel.global_position.distance_to(branch.global_position)
	if early_tick < 0 and phase == "INTRO" and opening == "PEBBLE" and not get_tree().paused and distance > 3.:
		early_tick = tick
		walk.button(JOY_BUTTON_X, true)
		early_up = true
	elif early_up and tick >= early_tick + 8:
		walk.button(JOY_BUTTON_X, false)
		early_up = false
	var items := []
	for label in ["branch", "tennis_ball", "shovel", "traffic_cone"]:
		items.append(int(walk.item(label).item_state))
	var held := str(ctx.leash.leash_handle_states.keys()[ctx.leash.current_leash_handle_state])
	var state := str(child.character_states.keys()[child.current_character_state])
	var animation := str(child.current_animation_state)
	var prompt := ""
	if is_instance_valid(intro) and is_instance_valid(intro.branch_emote_bubble):
		var bubble: Node = intro.branch_emote_bubble
		prompt = str(bubble.emote_states.keys()[bubble.current_anim_emote_state])
	var interaction := str(child.interaction_types.keys()[child.current_interaction_type])
	var idle_type := str(child.idle_types.keys()[child.current_idle_type])
	var interesting := phase in ["INTRO","ENDING"] or gate_step != "" or state in ["INTERACTION","REWARD"]
	var key := [phase, opening, gate_step, items, held, state if interesting else "", animation if interesting else "", prompt,
		bool(child.queued_reward), walk.item("tennis_ball").is_visible_in_tree(), ctx.leash.visual_leash_line.is_visible_in_tree(),
		interaction if interesting else "", idle_type if state=="IDLE" else ""]
	var event := key != previous or not bark_ticks.is_empty() or tick == early_tick + 24
	if not event and tick - last_pose_tick < (30 if interesting else 180):
		return
	var native := get_node("/root/NativeState")
	var pose: Dictionary = native.sample_world()
	if pose.is_empty():
		return
	var objects := get_node("/root/GameObjects")
	var leash: Node = ctx.leash
	var row := {"tick":tick, "phase":phase, "intro":opening, "gate_step":gate_step, "items":items,
		"state":state, "animation":animation, "dog_animation":str(ctx.chocomel.current_animation_state),
		"interaction":interaction, "idle_type":idle_type, "reward_time_left_s":child.remember_reward_timer,
		"handle":held, "secured_anchor":objects.xyz(leash.snowman_leash_handle_transform.origin),
		"hand_anchor":objects.xyz(leash.pinda_hand_transform.origin), "handle_origin":objects.xyz(leash.leash_handle.global_position),
		"collar":objects.xyz(leash.chocomel_collar_position), "queued_reward":child.queued_reward, "prompt":prompt,
		"ball_visible":walk.item("tennis_ball").is_visible_in_tree(), "bark_ticks":bark_ticks.duplicate(),
		"branch_distance_m":distance, "early_input_tick":early_tick, "paused":get_tree().paused}
	if shovel_detail and (child.global_position.distance_to(walk.item("shovel").global_position) < 7.0 or phase == "ENDING"):
		row.shovel_tip = blade_contact(objects, ctx)
	output.store_line(JSON.stringify(row))
	poses.store_line(JSON.stringify(pose))
	if event:
		output.flush()
		poses.flush()
	last_pose_tick = tick
	previous = key
	bark_ticks.clear()
