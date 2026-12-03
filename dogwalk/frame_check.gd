extends Node

# Capture both renderers at matching simulation times from the original camera.
const SAMPLES := {"menu":9.25, "wake":11.5, "walk":17.5}
var directory := ""
var age := 0.
var captured := {}

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	directory = args[args.find("--comparison-dir")+1]
	if not args.has("--isaac-embedded"):
		var window := get_window()
		window.mode = Window.MODE_WINDOWED
		window.set_flag(Window.FLAG_NO_FOCUS, true)
		window.content_scale_size = Vector2i(1280, 720)
		window.size = Vector2i(1280, 720)
	if args.has("--reference-only"):
		get_node("/root/Settings").auto_save = false

func _process(delta: float) -> void:
	age += delta
	for label in SAMPLES:
		if label in captured or age < SAMPLES[label]:
			continue
		captured[label] = true
		var camera := get_viewport().get_camera_3d()
		var status := get_node("/root/GameStatus")
		var state := {"game_time":age,"camera":str(camera.get_path()) if camera else "",
			"phase":status.game_states.keys()[status.current_game_state]}
		if camera:
			var pos := camera.global_position
			state.eye = [pos.x,pos.y,pos.z]
		await RenderingServer.frame_post_draw
		var picture := get_viewport().get_texture().get_image()
		if picture == null:
			push_error("Missing comparison image at " + label)
			return
		var file_name: String = directory.path_join("compare-" + label)
		if picture.save_png(file_name + ".png") != OK:
			push_error("Could not write comparison image " + label)
			return
		FileAccess.open(file_name + ".json", FileAccess.WRITE).store_string(JSON.stringify(state))
		if captured.size() == SAMPLES.size() and OS.get_cmdline_user_args().has("--reference-only"):
			get_tree().quit()
