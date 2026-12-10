extends Node
## Reference measurement: how much the release's own picture changes when a player switches one of
## its shipped graphics options away from the default, at the same moment.
##
## The release's options are shadow quality (DEFAULT or LOW), depth of field (near blur on/off) and
## screen-space anti-aliasing (FXAA on/off). A player who changes any one of them is still playing
## DOGWALK as shipped, so these differences define "looks like the game".
##
## Attach with `--measure` (release_boot.gd) together with `--walking-test`. Separate runs drift
## apart (audio-driven timing), so every moment is captured inside one run: at each requested tick
## the scene tree is paused and the scene is captured once per variant in VARIANTS. Each variant
## differs from the defaults in exactly one option; the final default repeat measures the noise
## floor from shader animation and anti-aliasing that keep running while the game is paused.
##
## Do not freeze with Engine.time_scale = 0: the release divides by the frame time (Pinda's leash
## speed in pinda.gd), so a zero time step turns positions into NaN while the leash is stretching.
##
## The game sizes its window to the screen, which on a remote session can be a small virtual
## display. Captures therefore come from an offscreen viewport of a fixed size that shares the
## game's 3D world and copies, every frame, the active game camera and the main viewport's own
## quality settings. Only the 3D world is captured; 2D menus and overlays are not.
##
## User args: --capture-ticks t1,t2,...  --walk-output <folder>  [--capture-size 1280x720]
## Ticks are game ticks: frozen frames are not counted. Writes <folder>/frames/<tick>-<variant>.png
## and <folder>/frames.jsonl.

## Per-viewport rendering settings copied from the game's main viewport to the capture viewport.
const VIEWPORT_SETTINGS := ["msaa_3d", "screen_space_aa", "use_taa", "use_debanding", "scaling_3d_mode",
	"scaling_3d_scale", "mesh_lod_threshold", "positional_shadow_atlas_size", "positional_shadow_atlas_16_bits",
	"use_occlusion_culling"]
## Camera settings copied from the game's active camera every frame.
const CAMERA_SETTINGS := ["global_transform", "projection", "fov", "size", "keep_aspect", "near", "far",
	"h_offset", "v_offset", "cull_mask", "environment", "attributes", "frustum_offset"]
## Capture order at each tick: [file suffix, shadow quality, depth of field, anti-aliasing].
## The release's defaults are DEFAULT shadows, depth of field on and anti-aliasing on.
const VARIANTS := [
	["default", "DEFAULT", true, true],
	["low", "LOW", true, true],
	["dof-off", "DEFAULT", false, true],
	["aa-off", "DEFAULT", true, false],
	["default-repeat", "DEFAULT", true, true],
]
## Frames rendered after a settings change before capturing, so temporal effects settle.
const SETTLE_FRAMES := 4

var ticks: Array[int] = []
var folder := ""
var capture_size := Vector2i(1280, 720)
var log_file: FileAccess
var viewport: SubViewport
var camera: Camera3D
var frozen_frames := 0
var busy := false


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	folder = args[args.find("--walk-output") + 1].path_join("frames")
	DirAccess.make_dir_recursive_absolute(folder)
	for part in args[args.find("--capture-ticks") + 1].split(","):
		ticks.append(int(part))
	ticks.sort()
	var at := args.find("--capture-size")
	if at >= 0:
		var size := args[at + 1].split("x")
		capture_size = Vector2i(int(size[0]), int(size[1]))
	log_file = FileAccess.open(folder.path_join("../frames.jsonl"), FileAccess.WRITE)
	viewport = SubViewport.new()
	viewport.size = capture_size
	viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	camera = Camera3D.new()
	viewport.add_child(camera)
	add_child(viewport)


## Game ticks elapsed, excluding the frames spent frozen for captures.
func game_tick() -> int:
	return Engine.get_physics_frames() - frozen_frames


func _physics_process(_delta: float) -> void:
	if busy:
		frozen_frames += 1


func _process(_delta: float) -> void:
	follow_game_view()
	if busy or ticks.is_empty() or game_tick() < ticks[0]:
		return
	capture_moment(ticks.pop_front())


## Keep the capture viewport looking through the game's active camera with the game's settings.
func follow_game_view() -> void:
	var main := get_tree().root
	var source := main.get_camera_3d()
	if source == null:
		return
	viewport.world_3d = main.world_3d
	for setting in VIEWPORT_SETTINGS:
		viewport.set(setting, main.get(setting))
	for setting in CAMERA_SETTINGS:
		camera.set(setting, source.get(setting))
	camera.current = true


## Set all three options through the release's own Settings functions, exactly as its settings
## menu does. Returns false while the main scene (and its sun) is not loaded.
func apply_options(shadows: String, depth_of_field: bool, anti_aliasing: bool) -> bool:
	var scene := get_tree().current_scene
	if scene == null or scene.find_child("Sun") == null:
		return false
	var settings := get_node("/root/Settings")
	settings.shadow_quality_apply(shadows)
	settings.dof_apply(depth_of_field)
	settings.ss_aa_apply(anti_aliasing)
	return true


func settle() -> void:
	for i in SETTLE_FRAMES:
		await RenderingServer.frame_post_draw
		follow_game_view()


func capture_moment(target: int) -> void:
	busy = true
	var tick := game_tick()
	# Keep the game's own pause state (its pause menu may be open) and restore it afterwards.
	var was_paused := get_tree().paused
	get_tree().paused = true
	var status := get_node("/root/GameStatus")
	var row := {"tick": target, "captured_tick": tick, "phase": status.game_states.keys()[status.current_game_state],
		"files": {}, "atlas": {}}
	for variant in VARIANTS:
		if not apply_options(variant[1], variant[2], variant[3]):
			row["skipped"] = "no sun in the current scene"
			break
		await settle()
		var image := viewport.get_texture().get_image()
		var file_name := "%06d-%s.png" % [target, variant[0]]
		image.save_png(folder.path_join(file_name))
		row["files"][variant[0]] = file_name
		row["atlas"][variant[0]] = viewport.positional_shadow_atlas_size
	apply_options("DEFAULT", true, true)
	await settle()
	get_tree().paused = was_paused
	log_file.store_line(JSON.stringify(row))
	log_file.flush()
	busy = false
