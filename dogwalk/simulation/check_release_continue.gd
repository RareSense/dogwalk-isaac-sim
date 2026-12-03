extends Node

# Independently observe the retail game's Continue button and restored objects.
var output_dir := ""
var started := false
var loading_seen := false
var button_down := false
var start_tick := 0
var restored := {}
var spawn := Vector3.ZERO

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	output_dir = args[args.find("--walk-output") + 1]
	var lines := FileAccess.open("user://savegame_0.save", FileAccess.READ)
	assert(lines != null)
	while lines.get_position() < lines.get_length():
		var row: Dictionary = JSON.parse_string(lines.get_line())
		if row.node.ends_with("/Player"):
			spawn = Vector3(row.pinda_pos_x, row.pinda_pos_y, row.pinda_pos_z)
	start_tick = Engine.get_physics_frames()
	get_node("/root/Settings").auto_save = false
	process_priority = 1003

func _process(_delta: float) -> void:
	var tick := Engine.get_physics_frames() - start_tick
	if tick > 1500:
		get_tree().quit(2)
		return
	if button_down:
		var up := InputEventJoypadButton.new()
		up.button_index = JOY_BUTTON_A
		up.pressed = false
		Input.parse_input_event(up)
		button_down = false
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.menu_ui):
		return
	if not started:
		var menu: Node = ctx.menu_ui.main_menu
		if tick < 480 or not menu.is_visible_in_tree() or menu.continue_button.disabled:
			return
		menu.continue_button.grab_focus()
		var down := InputEventJoypadButton.new()
		down.button_index = JOY_BUTTON_A
		down.pressed = true
		Input.parse_input_event(down)
		started = true
		button_down = true
		return
	var manager := get_node("/root/SaveManager")
	if manager.loading and not loading_seen:
		loading_seen = true
		restored.dog_offset_m = ctx.chocomel.position.distance_to(spawn)
		restored.child_offset_m = ctx.pinda.position.distance_to(spawn)
		restored.leash_points = ctx.leash.line_3d.points.size()
		restored.leash_relations = ctx.leash.RELATIONS.size()
		restored.leash_snaps = ctx.leash.SNAPPED.duplicate()
		restored.child = {}
		for key in ["mood", "stamina", "current_character_state", "pompom_scale_down_factor"]:
			restored.child[key] = ctx.pinda.get(key)
	var state := get_node("/root/GameStatus")
	if not loading_seen or manager.loading or state.current_game_state != state.game_states.GAMEPLAY:
		return
	var objects := get_node("/root/GameObjects")
	# Obtain a complete world sample even if a different observer sampled earlier.
	objects.previous.clear()
	restored.world = objects.sample()
	restored.save_sha256 = FileAccess.get_sha256("user://savegame_0.save")
	restored.release = Engine.get_version_info().string
	restored.tick_after_continue = tick
	var file := FileAccess.open(output_dir.path_join("original-continue.json"), FileAccess.WRITE)
	file.store_string(JSON.stringify(restored))
	file.close()
	get_tree().quit()
