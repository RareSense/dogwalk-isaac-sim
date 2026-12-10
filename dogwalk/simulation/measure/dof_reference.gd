extends Node
## Reference measurement: the release's depth of field, as its running game sets it.
##
## Attach with `--measure` (release_boot.gd) together with `--walking-test`. The walking test plays the
## opening with ordinary inputs. At free control this script takes the stick (as leash_reference.gd does),
## writes a header with Godot's depth-of-field project settings (bokeh shape, quality, jitter), the 3D render
## scale, the viewport size and the active camera's CameraAttributes, then walks the dog out and back while it
## logs, every physics tick, the near-blur distance the camera script sets (camera.gd set_dof_blur) next to
## the camera's and the characters' positions, to `<walk-output>/dof.jsonl`. Then it ends the walking test.
##
## The native player reproduces this blur in its picture (LOOK-02); these are the values it must use.

## [stick direction (world x, z), physics ticks]: the pair separates and comes back, so the camera's distance
## to them, and with it the near-blur distance, sweeps its range.
const PROTOCOL := [
	[Vector2.ZERO, 60],
	[Vector2(-1.0, -0.25), 240],
	[Vector2.ZERO, 150],
	[Vector2(0.7, 0.175), 240],
	[Vector2.ZERO, 120],
]

var walk: Node
var ctx: Node
var trace: FileAccess
var phase_index := 0
var phase_tick := 0
var started := false


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var folder: String = args[args.find("--walk-output") + 1]
	trace = FileAccess.open(folder.path_join("dof.jsonl"), FileAccess.WRITE)
	# Sample after the camera has run for this tick.
	process_physics_priority = 1010


func _physics_process(_delta: float) -> void:
	if not started:
		walk = get_node_or_null("/root/WalkingTest")
		if walk == null or walk.stage != "free control":
			return
		walk.set_process(false)  # this script owns the stick from here on
		ctx = get_node("/root/Context")
		started = true
		trace.store_line(JSON.stringify({"header": header()}))
	var phase: Array = PROTOCOL[phase_index]
	if phase_tick == 0:
		walk.steer(phase[0])
	trace.store_line(JSON.stringify(sample()))
	phase_tick += 1
	if phase_tick < phase[1]:
		return
	phase_tick = 0
	phase_index += 1
	if phase_index == PROTOCOL.size():
		trace.close()
		walk.terminal(true, "Depth-of-field reference finished")


func camera_node() -> Camera3D:
	return ctx.camera.camera3D


func attributes() -> Dictionary:
	var camera: Camera3D = camera_node()
	var own = camera.attributes
	var world = get_viewport().world_3d
	var environment_attributes = world.camera_attributes if world else null
	var used = own if own != null else environment_attributes
	var values := {"camera_has_own": own != null, "class": used.get_class() if used != null else ""}
	if used != null and used is CameraAttributesPractical:
		for name in ["dof_blur_far_enabled", "dof_blur_far_distance", "dof_blur_far_transition",
				"dof_blur_near_enabled", "dof_blur_near_distance", "dof_blur_near_transition", "dof_blur_amount"]:
			values[name] = used.get(name)
	return values


func header() -> Dictionary:
	var viewport := get_viewport()
	var settings := {}
	for key in ["rendering/camera/depth_of_field/depth_of_field_bokeh_shape",
			"rendering/camera/depth_of_field/depth_of_field_bokeh_quality",
			"rendering/camera/depth_of_field/depth_of_field_use_jitter",
			"rendering/scaling_3d/mode", "rendering/scaling_3d/scale"]:
		settings[key] = ProjectSettings.get_setting(key)
	var player_settings = get_node_or_null("/root/Settings")
	return {
		"project_settings": settings,
		"viewport_size": [viewport.size.x, viewport.size.y],
		"viewport_scaling_3d_scale": viewport.scaling_3d_scale,
		"settings_dof": player_settings.get("dof") if player_settings != null else null,
		"attributes": attributes(),
		"camera_near": camera_node().near,
		"camera_far": camera_node().far,
	}


func sample() -> Dictionary:
	var camera: Camera3D = camera_node()
	var pinda: Vector3 = ctx.pinda.global_position
	var dog: Vector3 = ctx.chocomel.global_position
	var position: Vector3 = camera.global_position
	var used = camera.attributes
	return {
		"tick": Engine.get_physics_frames(),
		"near_distance": used.get("dof_blur_near_distance") if used != null else null,
		"camera": [position.x, position.y, position.z],
		"pinda": [pinda.x, pinda.y, pinda.z],
		"dog": [dog.x, dog.y, dog.z],
		"distance_to_pair": (position - (pinda + dog) * 0.5).length(),
	}
