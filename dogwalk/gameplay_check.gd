extends Node

# Exercise the shipping opening with controller events. The same driver runs
# against the release alone and with the robotics connection attached.
var ctx: Node
var status: Node
var controls: Node
var branch: Node3D
var elapsed := 0.0
var began := false
var menu_released := false
var barks := 0
var last_press := -5.0
var release_at := -1.0
var paused_at := -1.0
var pause_done := false
var before_pause := Vector3.ZERO
var dog_start := Vector3.ZERO
var child_start := Vector3.ZERO
var steps: Array[String] = []
var branch_states: Array[int] = []
var report_path := ""
var ending_at := -1.0

func _ready() -> void:
	ctx = get_node("/root/Context")
	status = get_node("/root/GameStatus")
	controls = get_node("/root/InputController")
	var args := OS.get_cmdline_user_args()
	report_path = args[args.find("--gameplay-report") + 1]
	if args.has("--opening-movie"):
		var window := get_window()
		window.mode = Window.MODE_WINDOWED
		window.set_flag(Window.FLAG_NO_FOCUS, true)
		window.content_scale_size = Vector2i(1280, 720)
		window.size = Vector2i(1280, 720)
	branch = ctx.interactable_nodes[get_node("/root/Constants").interactable_ids.BRANCH]
	ctx.chocomel.has_barked.connect(func(): barks += 1)
	for player in get_tree().current_scene.find_children("*", "AnimationPlayer", true, false):
		player.movie_quit_on_finish = false

func mark(label: String) -> void:
	if label not in steps:
		steps.append(label)
		print("DOGWALK_OPENING ", label, " t=", snappedf(elapsed, .01))

func stick(axis: int, value: float) -> void:
	var event := InputEventJoypadMotion.new()
	event.axis = axis
	event.axis_value = clampf(value, -1., 1.)
	Input.parse_input_event(event)

func button(index: int, pressed: bool) -> void:
	var event := InputEventJoypadButton.new()
	event.button_index = index
	event.pressed = pressed
	Input.parse_input_event(event)

func pause_key(pressed: bool) -> void:
	var event := InputEventKey.new()
	event.keycode = KEY_ESCAPE
	event.physical_keycode = KEY_ESCAPE
	event.pressed = pressed
	Input.parse_input_event(event)

func stop_with_error(message: String) -> void:
	push_error(message)
	set_process(false)
	get_tree().quit(8)

func _process(delta: float) -> void:
	elapsed += delta
	if elapsed > 75.:
		stop_with_error("Opening timed out. Steps %s, branch states %s, barks %s, dog %s, branch %s" % [
			steps, branch_states, barks, ctx.chocomel.global_position, branch.global_position])
		return
	if not began:
		if elapsed < 9.5 or get_tree().current_scene.has_node("LaunchLogos") or not ctx.menu_ui.main_menu.visible:
			return
		if controls.bypass_controls or ctx.debug.skip_wake_up or ctx.debug.skip_intro:
			stop_with_error("The opening or controls were overridden")
			return
		mark("title menu")
		dog_start = ctx.chocomel.global_position
		child_start = ctx.pinda.global_position
		print("DOGWALK_OPENING start dog=", dog_start, " child=", child_start, " branch=", branch.global_position)
		ctx.menu_ui.main_menu.new_game_button.grab_focus()
		button(JOY_BUTTON_A, true)
		began = true
		return
	if not menu_released:
		button(JOY_BUTTON_A, false)
		menu_released = true
	if status.current_game_state != status.game_states.INTRO:
		return
	mark("intro")
	if release_at >= 0.0 and elapsed >= release_at:
		button(JOY_BUTTON_X, false)
		release_at = -1.0
	if not pause_done and elapsed >= 13.:
		if paused_at < 0.:
			before_pause = ctx.chocomel.global_position
			pause_key(true)
			pause_key(false)
			paused_at = elapsed
			return
		if elapsed - paused_at < .6:
			if get_tree().paused:
				mark("paused")
			return
		if not get_tree().paused or before_pause.distance_to(ctx.chocomel.global_position) > .12:
			stop_with_error("Pause did not hold the original character in place")
			return
		pause_key(true)
		pause_key(false)
		pause_done = true
		return
	if get_tree().paused:
		return
	if pause_done:
		mark("resumed")
	var gap: Vector3 = branch.global_position - ctx.chocomel.global_position
	var distance := Vector2(gap.x, gap.z).length()
	var direction := Vector2(gap.x, gap.z).normalized() if distance > 1.15 and branch.item_state == 0 else Vector2.ZERO
	stick(JOY_AXIS_LEFT_X, direction.x)
	stick(JOY_AXIS_LEFT_Y, direction.y)
	if ctx.chocomel.current_animation_state == "Wake Up":
		mark("woke up")
	if ctx.chocomel.global_position.distance_to(dog_start) > 1.:
		mark("walked")
	if distance < 2.1 and branch.item_state == 0 and elapsed - last_press > 1.4:
		button(JOY_BUTTON_X, true)
		release_at = elapsed + .12
		last_press = elapsed
	if barks:
		mark("barked")
	var held: int = branch.item_state
	if branch_states.is_empty() or held != branch_states.back():
		branch_states.append(held)
	if held == 1:
		mark("child picked up branch")
	if held == 2:
		mark("branch on snowman")
	if "branch on snowman" not in steps:
		return
	if ending_at < 0.0:
		ending_at = elapsed
	if elapsed - ending_at < 2.0:
		return
	var required := ["title menu", "intro", "paused", "resumed", "woke up", "walked", "barked", "child picked up branch"]
	for label in required:
		if label not in steps:
			stop_with_error("Missing opening event " + label)
			return
	var active_camera := get_viewport().get_camera_3d()
	if active_camera != ctx.camera.camera3D or controls.bypass_controls:
		stop_with_error("Player controls or camera changed during the opening")
		return
	var rover = get_node_or_null("/root/PondReplay")
	if rover != null and (rover.received < 40 or rover.max_actor_pose_error > .025):
		stop_with_error("Live character or rover tracking failed")
		return
	var result := {"steps": steps, "branch_states": branch_states, "barks": barks,
		"dog_travel_from_start_m": ctx.chocomel.global_position.distance_to(dog_start),
		"camera": str(active_camera.get_path()), "version": ProjectSettings.get_setting("application/config/version"),
		"leash": ctx.leash.leash_handle_states.keys()[ctx.leash.current_leash_handle_state],
		"autoplay_controls": controls.bypass_controls, "rover_attached": rover != null,
		"live_poses": rover.received if rover != null else 0,
		"rover_contacts": rover.actor_contacts.keys() if rover != null else [],
		"max_character_position_error_m": rover.max_actor_pose_error if rover != null else 0.,
		"game_auto_save": get_node("/root/Settings").auto_save}
	var file := FileAccess.open(report_path, FileAccess.WRITE)
	if not file:
		stop_with_error("Could not write the opening check report")
		return
	file.store_string(JSON.stringify(result, "  "))
	file.close()
	print("DOGWALK_OPENING_PASS ", JSON.stringify(result))
	set_process(false)
	var quests := get_node_or_null("/root/QuestCheck")
	if quests:
		quests.begin()
	else:
		get_tree().quit()
