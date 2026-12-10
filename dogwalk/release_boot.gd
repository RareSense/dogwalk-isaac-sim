extends SceneTree

# The published pack supplies the main scene and all gameplay assets. Attach
# the requested observers alongside it so original save paths stay valid.
#
# Each flag below takes a script path and attaches it under a fixed node name.
# `--measure` attaches a reference measurement from simulation/measure/, which
# reads the release's own state and never changes it except through ordinary
# player input.
func _initialize() -> void:
	call_deferred("attach_observer")

func attach_observer() -> void:
	if current_scene == null:
		var error := change_scene_to_file("res://game.tscn")
		if error != OK:
			push_error("Could not open the original DOGWALK main scene")
			quit(2)
			return
		while current_scene == null:
			await process_frame
	var args := OS.get_cmdline_user_args()
	var scripts := {"--game-objects":"GameObjects", "--observer":"PondReplay",
		"--character-visuals":"CharacterVisuals", "--world-inventory":"SceneInventory",
		"--check-gameplay":"GameplayCheck", "--check-quests":"QuestCheck", "--frame-check":"FrameCheck",
		"--native-effects":"NativeEffects", "--native-state":"NativeState", "--wildlife-poses":"WildlifePoses", "--walking-test":"WalkingTest",
		"--measure":"Measurement"}
	for flag in scripts:
		var at := args.find(flag)
		if at >= 0 and at + 1 < args.size():
			attach_script(args[at + 1], scripts[flag])

func attach_script(path: String, node_name: String) -> void:
	var observer := GDScript.new()
	observer.source_code = FileAccess.get_file_as_string(path)
	if observer.reload() != OK:
		quit(2)
		return
	var node := Node3D.new()
	node.name = node_name
	node.process_mode = Node.PROCESS_MODE_ALWAYS
	node.set_script(observer)
	# Keep the connection when the original pause menu reloads the game scene.
	root.add_child(node)
