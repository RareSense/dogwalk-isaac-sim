extends Node

# Use location checkpoints for travel. The release runs the gate interactions,
# collection, decoration, ending and credits through its usual game logic.
const COLLECT := ["tennis_ball", "shovel", "traffic_cone"]
var ctx: Node
var status: Node
var driver: Node
var rover: Node
var stage := ""
var age := 0.
var clock := 0.
var press_time := -10.
var released := true
var slot := 0
var robot_throttle := 0.
var robot_crossed := false
var clear_since := -1
var departure := {}
# --robot-blocks-gate (launch_isaac.py --check story-blocking): the robot starts inside the gate leaf's
# swing, stays while Pinda pushes the physical gate, then drives off along the fence.
const BLOCK_SECONDS := 4.0
const DRIVE_AWAY_SECONDS := 2.5
# Stop driving away early when the robot's front beam sees something this close (the fence bends
# across its path about two metres past the latch post).
const DRIVE_AWAY_CLEARANCE_M := 0.6
var blocking := false
var held_since := -1.
var held_seconds := 0.
var drove_away_at := -1.
var range_closed := {}
var range_open := {}
var events: Array[String] = []
var item_history := {}
var centers := {}
var max_error := 0.
var crossed_at := 0.
var last_debug := -1
var gate_step := -1
var gate_step_time := 0.
var gate_walk_checkpoints: Array = []
var sensor_images := {}
var sensor_dir := ""
var ice_pull_direction := 1.
var last_pull_turn := -10.
var complete_credits := false
var credit_scene_id := 0
var credit_slides := {}
var credit_slide_count := 0
var credit_video_s := 0.

func _ready() -> void:
	set_process(false)
	# Read now, not in begin(): PondReplay picks the robot's start pose from this flag with its very
	# first wheel command, which can be sent before the story begins.
	blocking = OS.get_cmdline_user_args().has("--robot-blocks-gate")

func _input(event: InputEvent) -> void:
	# Movie recording runs in a desktop window. Only the test controller steers Chocomel.
	if event is InputEventMouseMotion or event is InputEventMouseButton:
		get_viewport().set_input_as_handled()

func begin() -> void:
	ctx = get_node("/root/Context")
	status = get_node("/root/GameStatus")
	driver = get_node("/root/GameplayCheck")
	rover = get_node_or_null("/root/PondReplay")
	var args := OS.get_cmdline_user_args()
	complete_credits = args.has("--complete-credits")
	if args.has("--sensor-dir"):
		sensor_dir = args[args.find("--sensor-dir")+1]
	# Quest checkpoints are an automated run. Keep the player's existing save slot intact.
	get_node("/root/Settings").auto_save = false
	set_process(true)
	change("finish intro")

func change(next: String) -> void:
	stage = next
	age = 0.
	events.append(next)
	print("DOGWALK_QUEST ", next, " t=", snappedf(clock,.01))

func checkpoint(child: Vector3, dog: Vector3) -> void:
	ctx.pinda.global_position = child + Vector3.UP * .05
	ctx.chocomel.global_position = dog + Vector3.UP * .05
	ctx.pinda.velocity = Vector3.ZERO
	ctx.chocomel.velocity = Vector3.ZERO
	ctx.pinda.reset_point_of_interest()
	ctx.leash.reset()
	ctx.camera.global_position = dog

func bark() -> void:
	if released and clock - press_time > 2.0:
		driver.button(JOY_BUTTON_X, true)
		released = false
		press_time = clock

func steer_dog(direction: Vector3) -> void:
	var flat := Vector2(direction.x, direction.z).normalized()
	driver.stick(JOY_AXIS_LEFT_X,flat.x)
	driver.stick(JOY_AXIS_LEFT_Y,flat.y)

func fail(message: String) -> void:
	push_error("DOGWALK_QUEST failed in " + stage + ": " + message)
	set_process(false)
	get_tree().quit(9)

func get_item(name: String) -> Node:
	var ids: Dictionary = get_node("/root/Constants").interactable_ids
	return ctx.interactable_nodes[ids[name.to_upper()]]

func sample() -> void:
	for name in ["branch", "tennis_ball", "shovel", "traffic_cone"]:
		var value: int = get_item(name).item_state
		if not item_history.has(name):
			item_history[name] = [0,1] if name == "branch" and driver.branch_states == [0,1,2] else []
		var values: Array = item_history[name]
		if values.is_empty() or values.back() != value:
			values.append(value)
	if not rover or rover.latest_world.is_empty():
		return
	var world: Dictionary = rover.latest_world
	max_error = maxf(max_error, world.object_error_m)
	var hits: Array = world.gate_rays
	# The released closed collider, or the physical leaf's box when Isaac swings the gate.
	var is_leaf := func(path) -> bool: return "COL_collision_primitive_CLOSED_" in str(path) or "GEO_fence_gate/Collision" in str(path)
	if range_closed.is_empty() and world.gate_enabled == [true,false] and hits.all(is_leaf) \
			and (blocking or is_leaf.call(world.rover_scan[2][1])):
		range_closed = world.duplicate(true)
		print("DOGWALK_SENSOR closed ",world.gate_rays," front=",world.rover_scan[2])
	if range_open.is_empty() and world.gate_enabled == [false,true] and hits == ["","",""] \
			and (blocking or not is_leaf.call(world.rover_scan[2][1])):
		range_open = world.duplicate(true)
		print("DOGWALK_SENSOR open ",world.gate_rays," front=",world.rover_scan[2])
	for key in world.mesh_centers:
		var group: String = key.get_slice("/",0)
		var phase = str(int(world.items[group]))
		if not centers.has(key):
			centers[key] = {}
		centers[key][phase] = world.mesh_centers[key]

func capture_sensor(label: String) -> void:
	if sensor_dir.is_empty() or sensor_images.has(label):
		return
	var name := "DOGWALK-rover-" + label + ".png"
	var reading: Dictionary = rover.latest_world
	sensor_images[label] = {"file":name, "sequence":reading.sequence, "five_range_beams":reading.rover_scan,
		"gate_enabled":reading.gate_enabled, "rover_gate_offset_m":reading.rover_gate_offset_m}
	if not await rover.capture_robot_camera(sensor_dir.path_join(name)):
		fail("Could not write the robot camera frame " + label)

func drive_gate() -> void:
	if blocking:
		block_gate()
		return
	if not rover or range_closed.is_empty() or robot_crossed:
		return
	var reading: Dictionary = rover.latest_world
	var beam: Array = reading.rover_scan[2]
	if departure.is_empty():
		# Start only after the onboard beam has seen a clear braking distance for
		# three simulated seconds. The game's gate and quest flags are not inputs.
		if beam[0] != null and float(beam[0]) <= 1.35:
			clear_since = -1
			return
		var sequence := int(reading.sequence)
		if clear_since < 0:
			clear_since = sequence
			return
		if sequence - clear_since < 60:
			return
		departure = {"sequence":sequence, "range":beam, "clear_commands":sequence-clear_since}
		capture_sensor("open")
	robot_throttle = .48
	if reading.rover_gate_offset_m >= .8:
		robot_throttle = 0.
		robot_crossed = true
		crossed_at = reading.rover_gate_offset_m
		print("DOGWALK_SENSOR crossed ",crossed_at," t=",snappedf(clock,.01))
		capture_sensor("crossed")

## Blocking variant: stay put inside the leaf's swing while the gate is held, then drive off along the
## fence so the leaf can open. The robot's wheels are idle until then.
func block_gate() -> void:
	if not rover:
		return
	robot_throttle = 0.
	if rover.gate_hold and held_since < 0.:
		held_since = clock
		print("DOGWALK_SENSOR gate held by the robot t=", snappedf(clock,.01))
	if held_since >= 0. and drove_away_at < 0.:
		held_seconds = clock - held_since
		if held_seconds >= BLOCK_SECONDS:
			drove_away_at = clock
			print("DOGWALK_SENSOR robot drives away t=", snappedf(clock,.01))
	if drove_away_at >= 0. and clock - drove_away_at < DRIVE_AWAY_SECONDS:
		var beam: Array = rover.latest_world.rover_scan[2]
		if beam[0] == null or float(beam[0]) > DRIVE_AWAY_CLEARANCE_M:
			robot_throttle = .48

func next_collectible() -> void:
	if slot >= COLLECT.size():
		var snowman := get_item("snowman")
		var point: Vector3 = snowman.animation_start_spot.origin
		checkpoint(point + Vector3(.9,0,1.), point + Vector3(1.65,0,2.4))
		change("decorate snowman")
		return
	var target: Vector3 = get_item(COLLECT[slot]).global_position
	if COLLECT[slot] == "traffic_cone":
		checkpoint(target + Vector3(.14,0,.09), target + Vector3(.85,0,-3.2))
	else:
		checkpoint(target + Vector3(-.8,0,.7), target + Vector3(-1.9,0,1.7))
	change("collect " + COLLECT[slot])

func _process(delta: float) -> void:
	clock += delta
	age += delta
	if stage == "credits" and complete_credits:
		var sequence = ctx.sequence_credits
		if is_instance_valid(sequence):
			credit_video_s = maxf(credit_video_s, sequence.video_player.stream_position)
			credit_slide_count = sequence.slide_stack.get_tab_count()
			if is_instance_valid(sequence.slide_stack.current_slide):
				credit_slides[sequence.slide_stack.current_slide.get_index()] = true
		var scene := get_tree().current_scene
		if status.current_game_state == status.game_states.MAIN_MENU and is_instance_valid(scene) and scene.get_instance_id() != credit_scene_id:
			if credit_slide_count < 1 or credit_slides.size() != credit_slide_count or credit_video_s < 1.:
				fail("The end credits returned before all released slides and video had played")
				return
			change("returned to title")
			finish()
		elif age > maxf(220., credit_slide_count * 12. + 30.):
			fail("The original end credits did not return to the title screen")
		return
	if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	if not released and clock - press_time >= .15:
		driver.button(JOY_BUTTON_X, false)
		released = true
	sample()
	drive_gate()
	var direction := Vector3.ZERO
	if ctx.pinda.current_animation_state == "Petting Loops" or ctx.chocomel.current_animation_state == "Petting Loops":
		direction = ctx.chocomel.global_position - ctx.pinda.global_position
	if stage == "collect traffic_cone" and ctx.pinda.current_interaction_type == ctx.pinda.interaction_types.GRAB_TRAFFIC_CONE:
		var along_ice: float = ctx.chocomel.global_position.z - get_item("traffic_cone").global_position.z
		if along_ice * ice_pull_direction > 5.7 and clock - last_pull_turn > 1.2:
			ice_pull_direction = -ice_pull_direction
			last_pull_turn = clock
		direction = Vector3(0,0,ice_pull_direction)
	steer_dog(direction)
	if int(clock / 10.) != last_debug:
		last_debug = int(clock/10.)
		print("DOGWALK_QUEST progress ", stage, " ", status.game_states.keys()[status.current_game_state],
			" child=", ctx.pinda.current_animation_state, "@",ctx.pinda.global_position,
			" dog=",ctx.chocomel.global_position," goal_m=",ctx.pinda.goal_point_distance," leash_m=",ctx.pinda.leash_length,
			" state=",ctx.pinda.character_states.keys()[ctx.pinda.current_character_state]," poi=",ctx.pinda.current_point_of_interest,
			" sees=",ctx.pinda.item_detector.get_overlapping_areas(), " items=", status.items_status)
		if rover and not rover.latest_world.is_empty():
			print("DOGWALK_SENSOR range ",rover.latest_world.rover_gate_offset_m," ",rover.latest_world.gate_rays," ",rover.latest_world.rover_scan[2])
	if age > 100.:
		fail("Timed out with item states " + str(item_history))
		return
	if stage == "finish intro":
		if status.current_game_state == status.game_states.GAMEPLAY:
			var gate: Node = ctx.gate
			var normal: Vector3 = (gate.gate_inspection_spot.global_position - gate.global_position).normalized()
			checkpoint(gate.gate_inspection_spot.global_position + normal * .6,
				gate.fence_inspection_spot.global_position + normal * 2.1)
			change("gate puzzle")
		elif is_instance_valid(ctx.sequence_intro) and ctx.sequence_intro.sequence_state == ctx.sequence_intro.sequence_states.WAIT:
			bark()
	elif stage == "gate puzzle":
		if rover and not range_closed.is_empty() and age > 2. and not ctx.gate.closed_gate_collision.disabled:
			capture_sensor("closed")
		if is_instance_valid(ctx.sequence_gate):
			var sequence: Node = ctx.sequence_gate
			var current: int = sequence.current_sequence_state
			if current != gate_step:
				gate_step = current
				gate_step_time = clock
				print("DOGWALK_QUEST gate ", sequence.sequence_states.keys()[current], " t=", snappedf(clock,.01))
				if current == sequence.sequence_states.GET_TO_GATE:
					var gate: Node = ctx.gate
					var outside: Vector3 = (gate.gate_inspection_spot.global_position - gate.global_position).normalized()
					ctx.chocomel.global_position = gate.plank_inspection_spot.global_position + outside * .42 + Vector3.UP * .05
					ctx.chocomel.velocity = Vector3.ZERO
					ctx.leash.reset()
			var step_name: String = sequence.sequence_states.keys()[current]
			if step_name.begins_with("GET_TO_") and clock - gate_step_time > 5. and current not in gate_walk_checkpoints:
				var point: Vector3 = ctx.pinda.point_of_interest_location
				point.y = ctx.pinda.global_position.y
				ctx.pinda.global_position = point
				ctx.pinda.velocity = Vector3.ZERO
				gate_walk_checkpoints.append(current)
		if age > 1. and is_instance_valid(ctx.sequence_gate) and not ctx.sequence_gate.active_sequence:
			if not ctx.pinda.current_point_of_interest:
				ctx.pinda.item_detector.reset_intersection()
		if status.gate_opened:
			change("gate opened")
	elif stage == "gate opened":
		var robot_done := robot_crossed or (blocking and drove_away_at >= 0.)
		if (not rover and age > 1.) or (robot_done and age > 4.):
			next_collectible()
	elif stage.begins_with("collect "):
		var name: String = COLLECT[slot]
		if get_item(name).item_state == 1:
			change("carrying " + name)
	elif stage.begins_with("carrying "):
		if age > 3. and ctx.pinda.current_character_state != ctx.pinda.character_states.INTERACTION:
			slot += 1
			next_collectible()
	elif stage == "decorate snowman":
		if age > 1. and not ctx.pinda.current_point_of_interest:
			ctx.pinda.item_detector.reset_intersection()
		if status.current_game_state == status.game_states.ENDING:
			change("ending")
	elif stage == "ending" and status.current_game_state == status.game_states.CREDITS:
		credit_scene_id = get_tree().current_scene.get_instance_id()
		change("credits")
		if not complete_credits:
			finish()

func finish() -> void:
	for name in item_history:
		if item_history[name] != [0,1,2]:
			fail("Missing an original quest transition for " + name)
			return
	if rover:
		print("DOGWALK_SENSOR item histories ",rover.world_history)
		for name in item_history:
			if rover.world_history.get(name) != [0,1,2]:
				fail("Isaac item history for " + name + " was " + str(rover.world_history.get(name)))
				return
		var robot_part: bool = (rover.gate_hold_count > 0 and not rover.gate_hold and drove_away_at >= 0.) if blocking else robot_crossed
		if range_closed.is_empty() or range_open.is_empty() or not robot_part or max_error > .03:
			fail("The gate crossing or physical object tracking check failed")
			return
	var result := {"events":events, "game_items":item_history, "credits_reached":true,
		"credits_returned_to_title":stage == "returned to title", "credit_slides_played":credit_slides.size(),
		"credit_slides_in_release":credit_slide_count, "credits_video_seconds":credit_video_s,
		"checkpoint_locations":["gate", "dog at loose fence plank", "tennis ball", "shovel", "traffic cone", "snowman"],
		"assisted_gate_walks":gate_walk_checkpoints,
		"isaac_items":rover.world_history if rover else {}, "physical_mesh_centers_m":centers,
		"closed_gate":range_closed, "open_gate":range_open, "rover_camera":sensor_images, "rover_crossed":robot_crossed,
		"rover_past_gate_m":crossed_at, "departure_sensor":departure, "max_object_position_error_m":max_error,
		"gate_hold":{"blocking_run":blocking, "holds":rover.gate_hold_count if rover else 0,
			"held_seconds":snappedf(held_seconds,.01), "released":rover != null and rover.gate_hold_count > 0 and not rover.gate_hold,
			"drove_away_at_s":snappedf(drove_away_at,.01)}}
	var args := OS.get_cmdline_user_args()
	var file := FileAccess.open(args[args.find("--quest-report")+1], FileAccess.WRITE)
	file.store_string(JSON.stringify(result, "  "))
	file.close()
	print("DOGWALK_QUEST_PASS ", events)
	set_process(false)
	get_tree().quit()
