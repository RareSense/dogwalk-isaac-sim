extends Node3D

var trace: Array
var brake_time: float
var elapsed := 0.0
var index := 0
var rover := Node3D.new()
var camera: Camera3D
var context: Node
var input_controller: Node
var caption: Label
var frame_path := ""
var recording := false
var rendered := false
var started := false
var alongside := false
var last_phase := ""
var paper: ShaderMaterial
var report_path := ""
var solver_name := ""
var embedded := false
var host_keys := {}
var host_mouse := Vector2.ZERO
var sensor_view: SubViewport
var sensor_camera: Camera3D
var scene_counts := {}
var loudest_db := -200.
var master_muted := false
var live_port := 0
var live_check := false
var socket: StreamPeerTCP
var incoming := ""
var send_clock := 0.
var sent := 0
var received := 0
var live_time := 0.
var live_brake_y := 0.
var live_braked := false
var live_still := 0
var live_hits := {}
var last_reply_msec := 0
var pace_deadline_usec := 0
var actor_contacts := {}
var max_actor_pose_error := 0.
var latest_world := {}
var world_history := {}
var gate_history: Array = []
var robot_view: SubViewport
var robot_camera: Camera3D
var robot_monitor: TextureRect

func argument(key: String) -> String:
	var args := OS.get_cmdline_user_args()
	var at := args.find(key)
	return args[at + 1] if at >= 0 and at + 1 < args.size() else ""

func _ready() -> void:
	if OS.get_cmdline_user_args().has("--pace-to-clock"):
		pace_deadline_usec = Time.get_ticks_usec()
	call_deferred("start_replay")

func start_replay() -> void:
	embedded = OS.get_cmdline_user_args().has("--isaac-embedded")
	if embedded:
		alongside = true
		get_window().content_scale_size = Vector2i(1280,720)
		context = get_node("/root/Context")
		input_controller = get_node("/root/InputController")
		if not OS.get_cmdline_user_args().has("--native-gameplay"):
			initialize_rover()
			rover.hide()
		else:
			rover.free()
		started = true
		return
	var filename := argument("--trace")
	var file := FileAccess.open(filename, FileAccess.READ)
	if file == null:
		push_error("Could not open the rover recording " + filename)
		get_tree().quit(2)
		return
	var data: Dictionary = JSON.parse_string(file.get_as_text())
	solver_name = data.get("simulator", "")
	live_port = int(argument("--live-port"))
	live_check = OS.get_cmdline_user_args().has("--live-check")
	live_brake_y = float(data.cone_xyz[1]) + 8.0
	var run: Dictionary = data.runs.ice
	trace = data.approach.duplicate()
	trace.append(data.brake)
	trace.append_array(run.trajectory)
	trace.append(run.end)
	brake_time = data.brake.t
	frame_path = argument("--capture")
	recording = OS.get_cmdline_user_args().has("--once")
	alongside = OS.get_cmdline_user_args().has("--alongside")
	report_path = argument("--report")
	context = get_node("/root/Context")
	input_controller = get_node("/root/InputController")
	if not alongside:
		get_node("/root/Settings").auto_save = false
	if not frame_path.is_empty() and DisplayServer.get_name() != "headless":
		var window := get_window()
		window.mode = Window.MODE_WINDOWED
		window.set_flag(Window.FLAG_NO_FOCUS, true)
		window.content_scale_size = Vector2i(1280, 720)
		window.size = Vector2i(1280, 720)
		for player in get_tree().root.find_children("*", "AnimationPlayer", true, false):
			player.movie_quit_on_finish = false
	# Verify the alignment against the live level, including the original parent transforms.
	# CollectableItem moves the authored placement from its wrapper to the live Area3D at startup.
	var cone: Node3D = get_tree().current_scene.get_node("World/Items/PR-traffic_cone/PR-traffic_cone-IMPORT")
	var difference := cone.global_position.distance_to(game_point(data.cone_xyz))
	if difference > 0.002:
		push_error("Traffic cone coordinate mismatch in metres: " + str(difference))
		get_tree().quit(3)
		return
	print("DOGWALK_REPLAY alignment_m=", difference, " samples=", trace.size())
	initialize_rover()
	elapsed = float(trace[0].t)
	if not alongside:
		await start_at_pond(game_point(trace[0].xyz))
	camera = context.camera.camera3D
	if OS.get_cmdline_user_args().has("--telemetry"):
		add_telemetry()
	if live_port:
		rover.hide()
	else:
		update_pose()
	if live_port:
		socket = StreamPeerTCP.new()
		if socket.connect_to_host("127.0.0.1", live_port) != OK:
			push_error("Could not connect to the local Isaac relay.")
			get_tree().quit(6)
			return
	started = true

func initialize_rover() -> void:
	add_child(rover)
	rover.name = "PondRover"
	paper = load("res://assets/props/traffic_cone/traffic_cone.tres")
	build_rover()

func game_point(xyz: Array) -> Vector3:
	return Vector3(xyz[0], xyz[2], -xyz[1])

func part(mesh: PrimitiveMesh, color: Color, position_local: Vector3) -> MeshInstance3D:
	var piece := MeshInstance3D.new()
	var material: ShaderMaterial = paper.duplicate()
	material.set_shader_parameter("albedo_texture", null)
	material.set_shader_parameter("albedo_color", color)
	material.set_shader_parameter("paper_color", color)
	mesh.material = material
	piece.mesh = mesh
	rover.add_child(piece)
	piece.position = position_local
	return piece

func build_rover() -> void:
	var body := BoxMesh.new()
	body.size = Vector3(0.49, 0.11, 0.286)
	part(body, Color("#c6713e"), Vector3(0, 0.075, 0))
	var top := BoxMesh.new()
	top.size = Vector3(0.27, 0.065, 0.218)
	part(top, Color("#efc178"), Vector3(-0.022, 0.162, 0))
	var sensor := BoxMesh.new()
	sensor.size = Vector3(0.078, 0.049, 0.105)
	part(sensor, Color("#475163"), Vector3(0.152, 0.152, 0))
	for axle in [-0.17, 0.17]:
		for side in [-0.166, 0.166]:
			var tire := CylinderMesh.new()
			tire.top_radius = 0.105
			tire.bottom_radius = 0.105
			tire.height = 0.066
			tire.radial_segments = 14
			var wheel := part(tire, Color("#434048"), Vector3(axle, 0, side))
			wheel.rotation.x = PI / 2

func start_at_pond(origin: Vector3) -> void:
	# Enter the normal gameplay state and place the actors once at the trial start.
	# Their animations, leash, movement and follow camera run the shipped game code.
	context.debug.skip_launch_logos = true
	context.debug.skip_wake_up = true
	await get_tree().process_frame
	await get_tree().process_frame
	while not context.music_manager.playing:
		await get_tree().physics_frame
	var menu: Node = context.menu_ui.main_menu
	menu.continue_game()
	var offset := Vector3(4.5, 0.04, 2.0) if live_check else Vector3(1.65, 0.04, .35)
	context.chocomel.global_position = origin + offset
	context.pinda.global_position = origin + offset + Vector3(1., 0., -1.05)
	context.leash.reset()
	context.camera.global_position = context.chocomel.global_position
	context.camera.camera3D.make_current()
	input_controller.bypass_controls = live_port == 0 or live_check
	if input_controller.bypass_controls:
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE
	for i in range(40):
		await get_tree().physics_frame

func add_telemetry() -> void:
	var layer := CanvasLayer.new()
	layer.layer = 90
	add_child(layer)
	caption = Label.new()
	layer.add_child(caption)
	caption.position = Vector2(28, 22)
	caption.add_theme_font_size_override("font_size", 31)
	caption.add_theme_constant_override("outline_size", 6)
	caption.add_theme_color_override("font_outline_color", Color("#222835"))

func prepare_robot_camera() -> void:
	if robot_view:
		return
	robot_view = SubViewport.new()
	robot_view.name = "RobotSensorViewport"
	robot_view.size = Vector2i(640,360)
	robot_view.world_3d = get_viewport().world_3d
	robot_view.render_target_update_mode = SubViewport.UPDATE_DISABLED
	add_child(robot_view)
	robot_camera = Camera3D.new()
	robot_camera.near = .035
	robot_camera.far = 160.
	robot_camera.fov = 68.
	robot_view.add_child(robot_camera)
	robot_camera.make_current()
	var layer := CanvasLayer.new()
	layer.layer = 20
	add_child(layer)
	robot_monitor = TextureRect.new()
	layer.add_child(robot_monitor)
	robot_monitor.texture = robot_view.get_texture()
	robot_monitor.expand_mode = TextureRect.EXPAND_IGNORE_SIZE
	robot_monitor.set_anchors_and_offsets_preset(Control.PRESET_TOP_RIGHT)
	robot_monitor.offset_left = -412
	robot_monitor.offset_right = -28
	robot_monitor.offset_top = 22
	robot_monitor.offset_bottom = 238
	robot_monitor.mouse_filter = Control.MOUSE_FILTER_IGNORE
	robot_monitor.hide()
	align_robot_camera()

func align_robot_camera() -> void:
	if robot_camera:
		var lens := rover.to_global(Vector3(.30,.12,0.))
		robot_camera.global_transform = Transform3D(Basis.IDENTITY, lens).looking_at(lens + rover.global_basis.x,rover.global_basis.y)

func capture_robot_camera(path: String) -> bool:
	prepare_robot_camera()
	align_robot_camera()
	if not robot_monitor.visible:
		robot_view.render_target_update_mode = SubViewport.UPDATE_ONCE
	await RenderingServer.frame_post_draw
	var picture := robot_view.get_texture().get_image()
	return picture != null and not picture.is_empty() and picture.save_png(path) == OK

func surface_label(instant: Dictionary) -> String:
	if elapsed >= brake_time:
		return "Braking on the pond"
	return "Crossing the ice" if instant.contact.has("ice") else "Approaching from the snow"

func update_pose() -> void:
	while index + 1 < trace.size() - 1 and float(trace[index + 1].t) <= elapsed:
		index += 1
	var a: Dictionary = trace[index]
	var b: Dictionary = trace[index + 1]
	var u := clampf((elapsed - float(a.t)) / maxf(0.000001, float(b.t) - float(a.t)), 0.0, 1.0)
	rover.position = game_point(a.xyz).lerp(game_point(b.xyz), u)
	var q1 := Quaternion(a.wxyz[1], a.wxyz[3], -a.wxyz[2], a.wxyz[0])
	var q2 := Quaternion(b.wxyz[1], b.wxyz[3], -b.wxyz[2], b.wxyz[0])
	rover.quaternion = q1.normalized().slerp(q2.normalized(), u)
	var phase := surface_label(a)
	if phase != last_phase:
		print("DOGWALK_REPLAY ", phase, " t=", snappedf(elapsed, 0.01))
		last_phase = phase
	if not alongside and not live_port:
		var goal := rover.position + Vector3(1.65, 0, .35)
		var delta_to_rover: Vector3 = goal - context.chocomel.global_position
		input_controller.movement_vector = Vector2(delta_to_rover.x, delta_to_rover.z).limit_length(1.)
	if caption:
		caption.text = "%s   %.2f m/s" % [phase, lerpf(a.speed, b.speed, u)]

func capture_pair() -> void:
	if camera != get_viewport().get_camera_3d():
		push_error("A camera other than the native gameplay camera is active.")
		get_tree().quit(4)
		return
	# Draw twice before advancing gameplay or physics. The only scene property
	# toggled between these two images is the visibility of the additional rover.
	RenderingServer.force_draw(false, 0.0)
	var view := get_viewport().get_texture()
	var with_rover := view.get_image()
	rover.hide()
	RenderingServer.force_draw(false, 0.0)
	var original := view.get_image()
	rover.show()
	RenderingServer.force_draw(false, 0.0)
	if with_rover.save_png(frame_path) != OK or original.save_png(frame_path.get_basename() + "-game.png") != OK:
		push_error("Could not save the pair from the gameplay camera")
		get_tree().quit(4)
		return
	var pose := camera.unproject_position(rover.global_position)
	var report := {"camera": str(camera.get_path()), "fov": camera.fov, "near": camera.near,
		"far": camera.far, "cull_mask": camera.cull_mask, "rover_screen_xy": [pose.x, pose.y],
		"viewport_size": [with_rover.get_width(), with_rover.get_height()],
		"project_version": ProjectSettings.get_setting("application/config/version", ""),
		"dog_in_view": camera.is_position_in_frustum(context.chocomel.global_position),
		"child_in_view": camera.is_position_in_frustum(context.pinda.global_position),
		"rover_in_view": camera.is_position_in_frustum(rover.global_position),
		"simulation_t": elapsed, "solver": solver_name}
	if not report_path.is_empty():
		FileAccess.open(report_path, FileAccess.WRITE).store_string(JSON.stringify(report, "  "))
	print("DOGWALK_GAMEPLAY_CAMERA ", JSON.stringify(report))

func _process(delta: float) -> void:
	if pace_deadline_usec:
		var now := Time.get_ticks_usec()
		pace_deadline_usec = maxi(now, pace_deadline_usec + roundi(delta * 1000000.))
		if pace_deadline_usec > now:
			OS.delay_usec(pace_deadline_usec - now)
	if not started or embedded:
		return
	if live_port:
		update_live(delta)
		return
	if alongside and not gameplay_running():
		return
	elapsed += delta
	update_pose()
	if not frame_path.is_empty() and not rendered and elapsed > brake_time + 0.25:
		rendered = true
		call_deferred("capture_pair")
	if elapsed >= float(trace.back().t) + 1.25:
		if recording:
			print("DOGWALK_REPLAY completed")
			get_tree().quit()
		else:
			index = 0
			elapsed = float(trace[0].t)
			if not alongside:
				var origin := game_point(trace[0].xyz)
				context.chocomel.global_position = origin + Vector3(1.65, 0.04, .35)
				context.pinda.global_position = origin + Vector3(2.65, 0.04, -.7)
				context.leash.reset()

func gameplay_running() -> bool:
	if get_tree().paused or not is_instance_valid(get_tree().current_scene):
		return false
	var status := get_node("/root/GameStatus")
	return status.current_game_state in [status.game_states.INTRO, status.game_states.GAMEPLAY, status.game_states.ENDING]

func _input(event: InputEvent) -> void:
	if OS.get_cmdline_user_args().has("--native-gameplay"):
		return
	# The extra robot controls leave the game's mouse/gamepad prompts in place.
	if (live_port or embedded) and event is InputEventKey and event.physical_keycode in [KEY_I, KEY_J, KEY_K, KEY_L, KEY_V]:
		if gameplay_running():
			get_viewport().set_input_as_handled()
			if event.physical_keycode == KEY_V and event.pressed and not event.echo:
				prepare_robot_camera()
				robot_monitor.visible = not robot_monitor.visible
				robot_view.render_target_update_mode = SubViewport.UPDATE_ALWAYS if robot_monitor.visible else SubViewport.UPDATE_DISABLED

func character_pose(character: Node3D, include_shape: bool) -> Dictionary:
	var collider: CollisionShape3D = character.get_node("CollisionShape")
	var transform := collider.global_transform
	var xyz := transform.origin
	var q := transform.basis.orthonormalized().get_rotation_quaternion()
	var result := {"pose": [xyz.x, -xyz.z, xyz.y, q.x, -q.z, q.y, q.w]}
	if include_shape:
		var scale3 := transform.basis.get_scale().abs()
		var shape = collider.shape
		result.radius = shape.radius * maxf(scale3.x, scale3.z)
		result.kind = "sphere" if shape is SphereShape3D else "capsule"
		if shape is CapsuleShape3D:
			result.height = shape.height * scale3.y
	return result

func lost_live_connection(message: String) -> void:
	started = false
	rover.hide()
	if alongside and not OS.get_cmdline_user_args().has("--check-gameplay"):
		push_warning(message + " DOGWALK will continue.")
	else:
		push_error(message)
		get_tree().quit(6)

func update_live(delta: float) -> void:
	socket.poll()
	if socket.get_status() == StreamPeerTCP.STATUS_CONNECTING:
		return
	if socket.get_status() != StreamPeerTCP.STATUS_CONNECTED:
		lost_live_connection("The live Isaac connection closed.")
		return
	var running := gameplay_running()
	send_clock = send_clock + delta if running else 0.
	if sent == received:
		last_reply_msec = Time.get_ticks_msec()
	if sent > received and Time.get_ticks_msec() - last_reply_msec > 15000:
		lost_live_connection("No live Isaac pose arrived for 15 seconds.")
		return
	while send_clock >= .05 and sent - received < 24:
		send_clock -= .05
		var cmd := wheel_command()
		socket.put_data((JSON.stringify(cmd)+"\n").to_utf8_buffer())
		sent += 1
	var available := socket.get_available_bytes()
	if available:
		incoming += socket.get_utf8_string(available)
	while incoming.contains("\n"):
		var end := incoming.find("\n")
		var state: Dictionary = JSON.parse_string(incoming.left(end))
		incoming = incoming.substr(end+1)
		receive_pose(state, running)
		if live_check:
			if float(state.xyz[1]) <= live_brake_y:
				live_braked = true
			var on_lane := absf(float(state.xyz[0]) - float(trace[0].xyz[0])) < 0.6
			var on_wheels: bool = rover.basis.y.y > .95 and state.surface == "ice" and on_lane
			live_still = live_still+1 if live_braked and on_wheels and float(state.speed)<.05 else 0
			if live_still >= 4 and live_hits.has("snow") and actor_contacts.is_empty():
				print("DOGWALK_LIVE_PASS physics_t=",live_time," poses=",received," camera=",camera.get_path())
				started = false
				get_tree().quit()
				return
			if live_time > 20.:
				lost_live_connection("Braking failed at %s on %s, upright %.3f, contacts %s" % [
					state.xyz, state.surface, rover.basis.y.y, actor_contacts.keys()])
				return

func wheel_command() -> Dictionary:
	var throttle := float(Input.is_physical_key_pressed(KEY_I)) - float(Input.is_physical_key_pressed(KEY_K))
	var steer := float(Input.is_physical_key_pressed(KEY_L)) - float(Input.is_physical_key_pressed(KEY_J))
	if embedded:
		throttle = float(host_keys.get("I", false)) - float(host_keys.get("K", false))
		steer = float(host_keys.get("L", false)) - float(host_keys.get("J", false))
	var quest := get_node_or_null("/root/QuestCheck")
	if quest:
		throttle = quest.robot_throttle
		steer = 0.
	if live_check:
		throttle = 1. if live_time >= .5 and not live_braked else 0.
		steer = 0.
	# Wheel rates are in radians/s. The chassis X axis points forward.
	var cmd := {"left": 21.0*throttle + 8.0*steer, "right": 21.0*throttle - 8.0*steer}
	cmd.actors = {"Dog": character_pose(context.chocomel, sent == 0),
		"Child": character_pose(context.pinda, sent == 0)}
	var observer := get_node_or_null("/root/GameObjects")
	if observer:
		cmd.world = observer.sample()
		cmd.sequence = sent
		cmd.game_physics_frame = Engine.get_physics_frames()
	if sent == 0 and alongside:
		cmd.start = ("gate_blocking" if quest.blocking else "gate") if quest else "clearing"
	return cmd

func receive_pose(state: Dictionary, running: bool) -> void:
	received += 1
	last_reply_msec = Time.get_ticks_msec()
	live_time = state.t
	for actor in state.get("actor_contacts", []):
		actor_contacts[actor] = true
	max_actor_pose_error = maxf(max_actor_pose_error, state.get("actor_error_m", 0.))
	if state.has("world"):
		latest_world = state.world
		for name in latest_world.items:
			if not world_history.has(name):
				world_history[name] = []
			var phases: Array = world_history[name]
			var item_phase := int(latest_world.items[name])
			if item_phase >= 0 and (phases.is_empty() or phases.back() != item_phase):
				phases.append(item_phase)
		if gate_history.is_empty() or gate_history.back() != latest_world.gate_blocked:
			gate_history.append(latest_world.gate_blocked)
		if latest_world.has("gate_physical"):
			hold_gate_for_robot(latest_world.gate_physical)
	if running:
		rover.show()
		rover.position = game_point(state.xyz)
		var q: Array = state.wxyz
		rover.quaternion = Quaternion(q[1],q[3],-q[2],q[0]).normalized()
		align_robot_camera()
	live_hits[state.surface] = true
	if caption:
		caption.text = "Isaac Sim   %.2f m/s" % float(state.speed)

## Physical gate (launch_isaac.py --physical-gate): Isaac swings the real leaf and reports how Pinda
## sees it (gate_rule.py). While she is pushing the gate open in the released sequence and her view is
## BLOCKED (the robot holds the leaf, or stands in the doorway), freeze the gate's and her animations
## so she keeps pushing; the released sequence continues from the same frame once the gate clears.
## The freeze stops the two AnimationTree nodes from processing. Switching a tree off and on instead
## (`active`) restarts it: Godot 4.4 seeks a re-activated tree to 0, which sends the gate's root state
## machine back to Start and its closed "default" pose. The release lets Pinda out of the fence only if
## the gate's state ends with "opened" (sequence_gate.gd teleport_to_south_of_fence), so she was sent
## back for a spot the finished sequence had already freed and waited there (robot-block-2, 12-09).
var gate_hold := false
var gate_hold_count := 0
var held_trees := {}  # AnimationTree -> its process_mode before the hold

func hold_gate_for_robot(gate_physical: Dictionary) -> void:
	var ctx := get_node("/root/Context")
	var sequence = ctx.sequence_gate
	var opening: bool = is_instance_valid(sequence) and sequence.active_sequence \
		and sequence.current_sequence_state == sequence.sequence_states.OPEN_GATE
	var hold: bool = opening and str(gate_physical.get("story", "")) == "BLOCKED"
	if hold == gate_hold:
		return
	gate_hold = hold
	if hold:
		gate_hold_count += 1
		var trees: Array = [ctx.pinda.animation_tree]
		if is_instance_valid(sequence.gate):
			trees.append(sequence.gate.animation_tree)
		for tree in trees:
			held_trees[tree] = tree.process_mode
			tree.process_mode = Node.PROCESS_MODE_DISABLED
	else:
		release_gate_hold()
	print("DOGWALK_GATE_HOLD ", hold, " angle=", gate_physical.get("angle_deg"), " story=", gate_physical.get("story"))

func release_gate_hold() -> void:
	gate_hold = false
	for tree in held_trees:
		if is_instance_valid(tree):
			tree.process_mode = held_trees[tree]
	held_trees.clear()

## Native player: write release textures as PNG files, {"files": {png path: res:// path}}. The player's title logo
## art comes from the copy of the game it runs (the release's art licence leaves its logos out of what we share).
func host_export_textures(payload: String) -> String:
	var written := []
	var failed := {}
	var files: Dictionary = JSON.parse_string(payload).files
	for path in files:
		var texture := load(files[path]) as Texture2D
		if texture == null:
			failed[path] = "not in the game file"
			continue
		var image := texture.get_image()
		if image.is_compressed():
			image.decompress()
		var error := image.save_png(path)
		if error == OK:
			written.append(path)
		else:
			failed[path] = error_string(error)
	return JSON.stringify({"written": written, "failed": failed})

## Native player (run_native_gameplay --encounter): back to the gate checkpoint the way a player gets there. Let go
## of any hold, then press the pause menu's Main Menu (pause.gd: the story state is reset, the level reloads and the
## title shows). The walking test presses Continue there, which loads the checkpoint the host has put in place.
func host_encounter_reset(_request: String) -> String:
	release_gate_hold()
	context.menu_ui.pause_menu.main_menu_button.pressed.emit()
	return "{}"

## Profiling (run_native_gameplay --profile): how long Godot took to draw its own viewport last frame, on the GPU and
## the CPU, in milliseconds. In native play it still runs its frame (the camera only sees the interface layer) on the
## GPU Isaac renders with; 12-09 two runs lost the GPU to a driver timeout (nvlddmkm 153).
var render_time_measured := false

func host_render_time(_request: String) -> String:
	var viewport_rid := get_viewport().get_viewport_rid()
	if not render_time_measured:
		RenderingServer.viewport_set_measure_render_time(viewport_rid, true)
		render_time_measured = true
	return JSON.stringify({"gpu_ms": RenderingServer.viewport_get_measured_render_time_gpu(viewport_rid),
		"cpu_ms": RenderingServer.viewport_get_measured_render_time_cpu(viewport_rid)})

## Native player (run_native_gameplay --physical-gate with a robot): Isaac's measured gate, sent every step
## (the co-sim brings the same report in with the robot's pose). Answers whether the release holds Pinda.
func host_gate(payload: String) -> String:
	var gate_physical = JSON.parse_string(payload)
	if gate_physical is Dictionary:
		hold_gate_for_robot(gate_physical)
	return JSON.stringify({"hold": gate_hold})

# Kit calls these methods on the same thread as the embedded game engine.
func host_frame(_request: String) -> String:
	if not started or not is_instance_valid(get_tree().current_scene) or not is_instance_valid(context.chocomel):
		return ""
	var native_state := get_node_or_null("/root/NativeState")
	if native_state:
		return JSON.stringify(native_state.sample_world())
	var active := gameplay_running()
	var command := {"running": active, "paused": get_tree().paused}
	var scene_camera := get_viewport().get_camera_3d()
	if scene_camera:
		var observer := get_node("/root/GameObjects")
		command.camera = {"transform": observer.affine(scene_camera.global_transform), "fov": scene_camera.fov,
			"near": scene_camera.near, "far": scene_camera.far, "path":str(scene_camera.get_path())}
	if sent == 0 or active:
		command.merge(wheel_command())
		var visuals := get_node_or_null("/root/CharacterVisuals")
		if visuals:
			command.characters = visuals.sample()
		sent += 1
	return JSON.stringify(command)

func host_reference_frame(payload: String) -> String:
	var state:=get_node_or_null("/root/NativeState")
	if state==null:return ""
	var data: Dictionary=JSON.parse_string(payload)
	return JSON.stringify({"saved":state.capture_reference(data.path),"tick":Engine.get_physics_frames()})

func host_reference_view(payload: String) -> String:
	var state:=get_node_or_null("/root/NativeState")
	if state==null:return ""
	var data: Dictionary=JSON.parse_string(payload)
	return JSON.stringify({"ready":state.reference_view(data.enabled),"tick":Engine.get_physics_frames()})

var mix_recorder: AudioEffectRecord

func host_record_mix(payload: String) -> String:
	var data: Dictionary=JSON.parse_string(payload)
	if not data.has("path"):
		mix_recorder=AudioEffectRecord.new()
		mix_recorder.format=AudioStreamWAV.FORMAT_16_BITS
		AudioServer.add_bus_effect(0,mix_recorder)
		mix_recorder.set_recording_active(true)
		return JSON.stringify({"driver":AudioServer.get_driver_name(),"rate":AudioServer.get_mix_rate()})
	if mix_recorder==null:return ""
	mix_recorder.set_recording_active(false)
	var recording:=mix_recorder.get_recording()
	var result: Dictionary={"saved":false}
	if recording!=null:
		result={"saved":recording.save_to_wav(data.path)==OK,"seconds":recording.get_length(),"rate":recording.mix_rate}
	for i in AudioServer.get_bus_effect_count(0):
		if AudioServer.get_bus_effect(0,i)==mix_recorder:
			AudioServer.remove_bus_effect(0,i)
			break
	mix_recorder=null
	return JSON.stringify(result)

func host_pose(payload: String) -> String:
	var state: Dictionary = JSON.parse_string(payload)
	receive_pose(state, gameplay_running())
	return "{}"

func host_input(payload: String) -> String:
	var data: Dictionary = JSON.parse_string(payload)
	var event: InputEvent
	match data.kind:
		"key":
			var key: Key = OS.find_keycode_from_string(data.name)
			if key == KEY_NONE:
				return "{}"
			host_keys[data.name] = data.pressed
			var key_event := InputEventKey.new()
			key_event.keycode = key
			key_event.physical_keycode = key
			key_event.pressed = data.pressed
			key_event.echo = data.get("repeat", false)
			event = key_event
		"release":
			for key_name in host_keys.keys():
				if host_keys[key_name]:
					host_input(JSON.stringify({"kind":"key","name":key_name,"pressed":false}))
			host_keys.clear()
			return "{}"
		"motion", "button":
			var pos: Vector2 = Vector2(data.x, data.y) * get_viewport().get_visible_rect().size
			if data.kind == "motion":
				var motion := InputEventMouseMotion.new()
				motion.relative = pos - host_mouse
				motion.screen_relative = motion.relative
				event = motion
			else:
				var button_event := InputEventMouseButton.new()
				button_event.button_index = data.button
				button_event.pressed = data.pressed
				event = button_event
			event.position = pos
			event.global_position = pos
			host_mouse = pos
		"relative":
			var motion := InputEventMouseMotion.new()
			motion.relative = Vector2(data.dx, data.dy) * get_viewport().get_visible_rect().size
			# The release steers by screen pixels (input_controller.gd), as a desktop window would report
			# them; hosts that send only the picture fraction fall back to viewport units.
			motion.screen_relative = Vector2(data.screen_dx, data.screen_dy) if data.has("screen_dx") else motion.relative
			motion.position = get_viewport().get_visible_rect().size / 2.
			event = motion
		"axis":
			var joy := InputEventJoypadMotion.new()
			joy.axis = int(data.axis) as JoyAxis
			joy.axis_value = clampf(data.value, -1., 1.)
			event = joy
		"joy":
			var joy := InputEventJoypadButton.new()
			joy.button_index = int(data.button) as JoyButton
			joy.pressed = data.pressed
			event = joy
		_:
			return "{}"
	Input.parse_input_event(event)
	Input.flush_buffered_events()
	return "{}"

func host_info(_request: String) -> String:
	if not started or not is_instance_valid(get_tree().current_scene):
		return ""
	var status := get_node("/root/GameStatus")
	if scene_counts.is_empty():
		var scene := get_tree().current_scene
		scene_counts = {"meshes":scene.find_children("*","MeshInstance3D",true,false).size(),
			"animation_players":scene.find_children("*","AnimationPlayer",true,false).size(),
			"colliders":scene.find_children("*","CollisionShape3D",true,false).size()}
	loudest_db = maxf(loudest_db, AudioServer.get_bus_peak_volume_left_db(0,0))
	var info := {"game_version":ProjectSettings.get_setting("application/config/version"),
		"engine":Engine.get_version_info().string, "scene":str(get_tree().current_scene.scene_file_path),
		"phase":status.game_states.keys()[status.current_game_state], "paused":get_tree().paused,
		"renderer":RenderingServer.get_current_rendering_method(), "audio":AudioServer.get_driver_name(),
		"audio_peak_db":loudest_db, "nodes":scene_counts,
		"game_time":Engine.get_physics_frames(), "poses":received, "input_mode":input_controller.current_input_mode,
		"mouse_captured":Input.mouse_mode == Input.MOUSE_MODE_CAPTURED}
	if status.current_game_state == status.game_states.MAIN_MENU and not get_tree().current_scene.has_node("LaunchLogos"):
		var button: Button = context.menu_ui.main_menu.new_game_button
		if button.is_visible_in_tree():
			var center := button.get_global_rect().get_center() / get_viewport().get_visible_rect().size
			info.new_game_button = [center.x,center.y]
	return JSON.stringify(info)

func host_sensor(payload: String) -> String:
	var data: Dictionary = JSON.parse_string(payload)
	if not started:
		return ""
	if not sensor_view:
		sensor_view = SubViewport.new()
		sensor_view.name = "MappedSensorViewport"
		sensor_view.world_3d = get_viewport().world_3d
		sensor_view.render_target_update_mode = SubViewport.UPDATE_DISABLED
		add_child(sensor_view)
		sensor_camera = Camera3D.new()
		sensor_view.add_child(sensor_camera)
		sensor_camera.make_current()
	sensor_view.world_3d = get_viewport().world_3d
	sensor_view.size = Vector2i(data.width, data.height)
	var eye := game_point(data.eye)
	sensor_camera.global_transform = Transform3D(Basis.IDENTITY, eye).looking_at(eye+game_point(data.forward),game_point(data.up))
	sensor_camera.fov = data.fov
	sensor_camera.near = data.near
	sensor_camera.far = data.far
	sensor_view.render_target_update_mode = SubViewport.UPDATE_ONCE
	RenderingServer.force_draw(false, 0.)
	return "{}"

func host_park(_request: String) -> String:
	host_input('{"kind":"release"}')
	master_muted = AudioServer.is_bus_mute(0)
	AudioServer.set_bus_mute(0, true)
	get_tree().paused = true
	return "{}"

func host_restart(_request: String) -> String:
	started = false
	get_tree().paused = false
	AudioServer.set_bus_mute(0, master_muted)
	rover.hide()
	host_keys.clear()
	sent = 0
	received = 0
	live_time = 0.
	latest_world.clear()
	world_history.clear()
	gate_history.clear()
	actor_contacts.clear()
	live_hits.clear()
	scene_counts.clear()
	loudest_db = -200.
	max_actor_pose_error = 0.
	if robot_monitor:
		robot_monitor.hide()
		robot_view.render_target_update_mode = SubViewport.UPDATE_DISABLED
	var error := get_tree().change_scene_to_file("res://game.tscn")
	if error != OK:
		return JSON.stringify({"error":error})
	finish_host_restart.call_deferred()
	return "{}"

func finish_host_restart() -> void:
	while not is_instance_valid(get_tree().current_scene):
		await get_tree().process_frame
	if robot_view:
		robot_view.world_3d = get_viewport().world_3d
	started = true
