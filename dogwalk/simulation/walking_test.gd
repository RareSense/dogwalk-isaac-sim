extends Node

# An input-only test player. It reads scene state to steer and never positions
# a character, opens the gate, changes an item state or skips a story sequence.
#
# The "gate-encounter" route walks the dog through the gate scene for a robot (run_native_gameplay
# --encounter): it presses the title's Continue, which loads the gate checkpoint (a save the release
# itself wrote, see --walk-save-at), resumes the story route's gate trail from where the dog stands, and
# goes on to the tennis ball. Whenever the release returns to its title (the encounter's reset uses the
# pause menu's Main Menu), it presses Continue again. It has no time limit: a person may keep the robot
# in the gate's way as long as they like.
var ctx: Node
var status: Node
var controls: Node
var route := "east"
var out_dir := ""
var sample_file: FileAccess
var event_file: FileAccess
var elapsed := 0.0
var last_sample := -1.
var last_debug := -12.
var events := []
var last_phase := ""
var last_items := {}
var stage := ""
var age := 0.
var last_bark := -3.
var action_down := false
var accept_down := false
var pause_at := -1.
var pause_done := false
var free_origin := Vector3.ZERO
var roam_distance := 0.
var bark_count := 0
var wildlife_keys := []
var index := 0
var targets := ["gate","tennis_ball","shovel","traffic_cone","snowman"]
var route_points := PackedVector2Array()
var current_target := Vector2.INF
var bridge_step := 0
var fence_pass := 0
var ball_leg := 0
var ice_pull := 1.
var last_pull_turn := -5.
var ice_anchor := Vector2.INF
var stopped_on_ice := 0
var alternate_west_approach := false
var shovel_trail: Array[Vector2]=[]
var retraced_shovel := false
var bank_step := 0
const SHOVEL_BANK := [Vector2(-60.,41.),Vector2(-61.,44.1),Vector2(-62.6,46.8),Vector2(-63.,49.1),
	Vector2(-60.,49.2),Vector2(-58.,50.5),Vector2(-56.,52.),Vector2(-55.6,55.4)]
var digging_frames := 0
const BALL_TRAIL := [Vector2(46.5,28.),Vector2(51.,31.5),Vector2(56.,32.),
	Vector2(57.5,26.5),Vector2(53.5,23.5),Vector2(50.5,19.5),Vector2(50.5,13.)]
const GATE_APPROACH := [Vector2(0.,15.),Vector2(2.,21.),Vector2(4.5,26.5),Vector2(4.,33.5),
	Vector2(13.,34.),Vector2(17.,38.),Vector2(25.,38.),Vector2(33.,38.),Vector2(39.5,36.5)]
# --walk-save-at N (story route): once the dog reaches gate trail point N, save the game as the release
# saves it (SaveManager.save_game, the file Continue loads) and stop. This writes the gate checkpoint.
var save_at := -1
var nav: AStarGrid2D
var last_pos := Vector2.INF
var stalled := 0.
var ending_scene := 0
var credit_slides := {}
var credit_order := []
var credits_finished := false
var next_game_started := false
var next_game_gate := {}
var largest_video_position := 0.
var expected_slides := 0
var pause_position := Vector3.ZERO
var pause_observed := false
var render_probe := false
var saved_views := {}

func _ready() -> void:
	ctx = get_node("/root/Context")
	status = get_node("/root/GameStatus")
	controls = get_node("/root/InputController")
	var args := OS.get_cmdline_user_args()
	out_dir = args[args.find("--walk-output")+1]
	route = args[args.find("--walk-route")+1]
	render_probe = args.has("--overlay-proof")
	if render_probe:
		get_window().mode=Window.MODE_WINDOWED
		get_window().set_flag(Window.FLAG_NO_FOCUS,true)
		get_window().size=Vector2i(960,540)
	if route == "alternate":
		targets = ["gate","tennis_ball","traffic_cone","shovel","snowman"]
	elif route == "gate-encounter":
		targets = ["gate","tennis_ball"]
	if args.has("--walk-save-at"):
		save_at = int(args[args.find("--walk-save-at")+1])
	event_file = FileAccess.open(out_dir.path_join("inputs.jsonl"),FileAccess.WRITE)
	if args.has("--sample-file"):
		sample_file = FileAccess.open(out_dir.path_join("samples.jsonl"),FileAccess.WRITE)
	get_node("/root/Settings").auto_save = false
	ctx.chocomel.has_barked.connect(func(): bark_count += 1)
	ctx.chocomel.has_been_digging.connect(func(): digging_frames += 1)
	change("title")

func change(next: String) -> void:
	stage = next
	age = 0.
	events.append([snappedf(elapsed,.001),next])
	print("WALKING_TEST ",route," ",next," ",snappedf(elapsed,.01))

func send(event: InputEvent, command: Array) -> void:
	event_file.store_line(JSON.stringify([Engine.get_physics_frames(),command]))
	Input.parse_input_event(event)

var prev_axes := Vector2(10,10)
func steer(axes: Vector2) -> void:
	var v := axes.limit_length(1.)
	if route=="mouse":
		var target:=Vector2.ZERO if v.is_zero_approx() else v.normalized()*lerpf(controls.inner_mouse_deadzone,controls.outer_mouse_deadzone,v.length())
		var relative:Vector2=(target-controls.mouse_vector)*Vector2(1920.,1080.)/(2.*controls.mouse_sensitivity)
		if relative.length_squared()<.01:return
		var motion:=InputEventMouseMotion.new()
		motion.relative=relative
		motion.screen_relative=relative
		send(motion,["mouse motion",relative.x,relative.y])
		return
	if v.distance_to(prev_axes)<.008 and controls.current_input_mode==controls.input_modes.CONTROLLER:
		return
	prev_axes=v
	for axis in [0,1]:
		var event := InputEventJoypadMotion.new()
		event.axis=axis
		event.axis_value=v[axis]
		send(event,["axis",axis,v[axis]])

func button(id: int, down: bool) -> void:
	if route=="mouse":
		if id==JOY_BUTTON_A:
			var enter:=InputEventKey.new()
			enter.keycode=KEY_ENTER
			enter.physical_keycode=KEY_ENTER
			enter.pressed=down
			send(enter,["key","Enter",down])
		elif id==JOY_BUTTON_X:
			var click:=InputEventMouseButton.new()
			click.button_index=MOUSE_BUTTON_LEFT
			click.button_mask=MOUSE_BUTTON_MASK_LEFT if down else 0
			click.pressed=down
			send(click,["mouse left",down])
		return
	var event := InputEventJoypadButton.new()
	event.button_index=id
	event.pressed=down
	send(event,["button",id,down])

func bark(interval:=1.45) -> void:
	if not action_down and elapsed-last_bark>interval:
		button(JOY_BUTTON_X,true)
		last_bark=elapsed
		action_down=true

func pause_key() -> void:
	for down in [true,false]:
		var ev:=InputEventKey.new()
		ev.keycode=KEY_ESCAPE
		ev.physical_keycode=KEY_ESCAPE
		ev.pressed=down
		send(ev,["key","Escape",down])

func flat(v: Vector3) -> Vector2:
	return Vector2(v.x,v.z)

func terminal(ok: bool, why: String) -> void:
	set_process(false)
	steer(Vector2.ZERO)
	var report={"route":route,"success":ok,"reason":why,"events":events,"elapsed_game_s":elapsed,
		"branch_barks":bark_count,"digging_frames":digging_frames,"max_distance_from_free_start_m":roam_distance,"pause_held":pause_observed,
		"final_item_states":last_items,"credit_slides_seen":credit_slides.size(),"credit_slides_in_release":expected_slides,
		"credit_slide_order":credit_order,"last_video_position_s":largest_video_position,
		"returned_to_title":credits_finished,"next_new_game_started":next_game_started,
		"next_game_gate":next_game_gate,"camera_pan_response":pan_response,"mouse_curve":curve,"focus_loss":focus_result,
		"magnet_zone":str(magnet_zone.get_path()) if magnet_zone else "","magnet_zone_entered":zone_entered,"magnet_zone_left":zone_left,
		"input_source":"Relative mouse motion, left click, Enter and Escape." if route=="mouse" else "Joypad axes and button events plus Escape, and the WASD pan keys on the camera route. Original release controllers govern movement and story.",
		"checkpoints":0,"renderer":RenderingServer.get_current_rendering_method(),"engine":Engine.get_version_info().string}
	var output:=FileAccess.open(out_dir.path_join("walking.json"),FileAccess.WRITE)
	output.store_string(JSON.stringify(report,"  "))
	output.close()
	event_file.close()
	if sample_file: sample_file.close()
	print("WALKING_TEST_RESULT ",ok," ",why)
	get_tree().quit(0 if ok else 3)

func save_checkpoint() -> bool:
	# --walk-save-at: true once the run has ended (saved, or the dog went past the point unsaved).
	if save_at<0 or bridge_step<save_at: return false
	var saver: Node=get_node("/root/SaveManager")
	if bridge_step==save_at and saver.can_save:
		saver.save_game()
		terminal(saver.save_exists(),"Saved the gate checkpoint at gate trail %d" % save_at)
	elif bridge_step>save_at:
		terminal(false,"The release could not save before gate trail %d" % (save_at+1))
	else:
		return false
	return true

func resume_gate_trail() -> void:
	# gate-encounter: Continue put the dog where the checkpoint was saved, on the gate trail. Carry on from the
	# trail point after the nearest one, with every later leg of the route still to walk.
	var dog:=flat(ctx.chocomel.global_position)
	var nearest:=0
	for i in GATE_APPROACH.size():
		if dog.distance_to(GATE_APPROACH[i])<dog.distance_to(GATE_APPROACH[nearest]): nearest=i
	index=0
	bridge_step=mini(nearest+1,GATE_APPROACH.size())
	fence_pass=0
	ball_leg=0
	nav=null
	route_points.clear()
	current_target=Vector2.INF
	stalled=0.
	last_pos=Vector2.INF
	change("gate trail "+str(bridge_step))

func make_nav() -> void:
	nav=AStarGrid2D.new()
	nav.region=Rect2i(-180,-170,380,360)
	nav.cell_size=Vector2(.5,.5)
	nav.diagonal_mode=AStarGrid2D.DIAGONAL_MODE_ONLY_IF_NO_OBSTACLES
	nav.update()
	var shape:=CylinderShape3D.new()
	shape.height=.45
	shape.radius=.45 if status.gate_opened else .92
	var probe:=PhysicsShapeQueryParameters3D.new()
	probe.shape=shape
	probe.collision_mask=1|2|32|64
	var terrain_probe:=PhysicsRayQueryParameters3D.new()
	terrain_probe.collision_mask=16
	terrain_probe.collide_with_areas=true
	terrain_probe.collide_with_bodies=false
	var space=ctx.chocomel.get_world_3d().direct_space_state
	var image:=Image.create(nav.region.size.x,nav.region.size.y,false,Image.FORMAT_RGB8)
	image.fill(Color.WHITE)
	for x in range(nav.region.position.x,nav.region.end.x):
		for y in range(nav.region.position.y,nav.region.end.y):
			probe.transform=Transform3D(Basis.IDENTITY,Vector3(x*.5,.75,y*.5))
			if not space.intersect_shape(probe,1).is_empty():
				nav.set_point_solid(Vector2i(x,y))
				image.set_pixel(x-nav.region.position.x,y-nav.region.position.y,Color.BLACK)
			else:
				terrain_probe.from=Vector3(x*.5,3.,y*.5)
				terrain_probe.to=terrain_probe.from-Vector3.UP*5.
				var hit: Dictionary=space.intersect_ray(terrain_probe)
				if not hit.is_empty() and hit.collider.is_in_group("TerrainSnow"):
					nav.set_point_weight_scale(Vector2i(x,y),3.)
					image.set_pixel(x-nav.region.position.x,y-nav.region.position.y,Color.SKY_BLUE)
	image.save_png(out_dir.path_join("walking-map.png"))

func walk_to(goal: Vector2, tolerance:=.65) -> void:
	var at:=flat(ctx.chocomel.global_position)
	if at.distance_to(goal)<=tolerance:
		steer(Vector2.ZERO)
		return
	if nav==null: make_nav()
	if current_target.distance_to(goal)>.45 or stalled>1.8:
		current_target=goal
		var end:=Vector2i((goal*2.).round())
		var start:=Vector2i((at*2.).round())
		if not nav.is_in_boundsv(start) or not nav.is_in_boundsv(end):
			steer((goal-at).normalized())
			return
		nav.set_point_solid(start,false)
		var options: Array[Vector2i]=[]
		for dx in range(-5,6):
			for dy in range(-5,6):
				var alt:=end+Vector2i(dx,dy)
				if nav.is_in_boundsv(alt) and not nav.is_point_solid(alt):
					options.append(alt)
		options.sort_custom(func(a: Vector2i,b: Vector2i): return (Vector2(a)*.5).distance_squared_to(goal)<(Vector2(b)*.5).distance_squared_to(goal))
		route_points.clear()
		for option in options:
			route_points=nav.get_point_path(start,option,false)
			if not route_points.is_empty(): break
		if route_points.size()>1: route_points.remove_at(0)
		stalled=0.
	while not route_points.is_empty() and at.distance_to(route_points[0])<.68:
		route_points.remove_at(0)
	var next:=route_points[0] if not route_points.is_empty() else goal
	var terrain=ctx.pinda.terrain_detector.current_terrain_state
	# The released stick dead zone is .5. A .70 deflection gives a slow walk.
	var speed:=.80 if terrain==get_node("/root/Constants").terrain_states.ICE else .70
	if ctx.pinda.leash_length>4. and ctx.pinda.current_character_state==ctx.pinda.character_states.CATCHING_UP:
		speed=.64
	steer((next-at).normalized()*speed)

## Route "camera" (checklist LOOK-03): free control with the release's camera inputs. Walk away, pan
## the camera with each released pan key (WASD; the right stick does the same), walk back the other way,
## then walk into the nearest camera magnet zone and out again. The native player compares its camera
## with the release's camera on every frame meanwhile (simulation/camera_follow.py).
const PAN_KEYS := [["Pan Right", KEY_D], ["Pan Left", KEY_A], ["Pan Up", KEY_W], ["Pan Down", KEY_S]]
const PAN_HOLD_S := 1.2
const PAN_SETTLE_S := 0.8
var pan_index := 0
var pan_response := {}
var pan_released := {}
var magnet_zone: Node3D
var zone_entered := false
var zone_left := false

func press_key(code: int, down: bool) -> void:
	var ev := InputEventKey.new()
	ev.keycode = code as Key
	ev.physical_keycode = code as Key
	ev.pressed = down
	send(ev, ["key", OS.get_keycode_string(code as Key), down])

func nearest_magnet_zone(from: Vector3) -> Node3D:
	var best: Node3D = null
	for node in get_tree().current_scene.find_children("*", "Area3D", true, false):
		var script: Script = node.get_script()
		if script and script.get_global_name() == &"CameraMagnetZone" and not node.disabled:
			if best == null or node.global_position.distance_to(from) < best.global_position.distance_to(from):
				best = node
	return best

func camera_route() -> void:
	var camera: Node = ctx.camera
	if stage == "free control":
		steer(Vector2(1., -.25) if age < 3. else Vector2.ZERO)
		if age >= 3.5:
			change("pan")
	elif stage == "pan":
		var action: String = PAN_KEYS[pan_index][0]
		if age < PAN_HOLD_S:
			if not pan_response.has(action):
				press_key(PAN_KEYS[pan_index][1], true)
				pan_response[action] = 0.
			pan_response[action] = maxf(pan_response[action], camera.camera_pan_input.length())
		elif not pan_released.has(action):
			press_key(PAN_KEYS[pan_index][1], false)
			pan_released[action] = true
		elif age >= PAN_HOLD_S + PAN_SETTLE_S:
			pan_index += 1
			age = 0.
			if pan_index >= PAN_KEYS.size():
				change("reverse")
	elif stage == "reverse":
		steer(Vector2(-1., .25) if age < 3. else Vector2.ZERO)
		if age >= 3.5:
			magnet_zone = nearest_magnet_zone(ctx.chocomel.global_position)
			if magnet_zone == null:
				terminal(false, "No enabled camera magnet zone in the scene")
				return
			change("into magnet zone")
	elif stage == "into magnet zone":
		walk_to(flat(magnet_zone.global_position), .5)
		if camera.inside_camera_interst_zone:
			zone_entered = true
			change("out of magnet zone")
	elif stage == "out of magnet zone":
		walk_to(flat(free_origin))
		if not camera.inside_camera_interst_zone:
			zone_left = true
			var panned: bool = PAN_KEYS.all(func(entry): return pan_response.get(entry[0], 0.) > .2)
			terminal(panned and zone_entered and zone_left, "Camera pans, a reversal and a magnet zone crossed both ways")
			return
	if age > 60.:
		terminal(false, "Timed out in " + stage)

## Route "mouse-curve" (checklist UI-03): the steering response to mouse moves from small to large, as
## the Isaac game panel sends them (pond_replay.gd host_input "relative"), at two panel sizes. The
## release steers by screen pixels: each move adds pixels / 1920 x 2 x sensitivity to its mouse vector
## (input_controller.gd), whatever the window size, so the response must not depend on the panel size.
const MOUSE_STEPS_PX := [1., 2., 4., 8., 16., 32., 64., 128., 256.]
const PANEL_WIDTHS_PX := [1000., 1920.]
const CURVE_SETTLE_FRAMES := 3  # the move is applied on the next frame; wait a little longer
var curve := []
var curve_step := 0
var curve_wait := -1

func mouse_curve() -> void:
	if age < 1.:
		return
	if Input.mouse_mode != Input.MOUSE_MODE_CAPTURED:
		terminal(false, "The release did not capture the mouse in gameplay")
		return
	var steps := MOUSE_STEPS_PX.size()
	if curve_step >= PANEL_WIDTHS_PX.size() * steps:
		focus_loss()
		return
	var width: float = PANEL_WIDTHS_PX[curve_step / steps]
	var px: float = MOUSE_STEPS_PX[curve_step % steps]
	if curve_wait < 0:
		controls.mouse_vector = Vector2.ZERO
		get_node("/root/PondReplay").host_input(JSON.stringify(
			{"kind":"relative", "dx":px / width, "dy":0., "screen_dx":px, "screen_dy":0.}))
		curve_wait = CURVE_SETTLE_FRAMES
	elif curve_wait > 0:
		curve_wait -= 1
	else:
		curve.append({"panel_width_px":width, "move_px":px, "response":controls.mouse_vector.x,
			"release":px / 1920. * 2. * controls.mouse_sensitivity})
		curve_wait = -1
		curve_step += 1

## Route "contacts" (checklist MAP-03): where the released characters are blocked, map-wide. On a grid
## over the map, each character's collider (as spheres, contact_body) stands on the first surface below
## the cell, lifted CONTACT_LIFT_M, and the release's physics reports which solid bodies (with the
## character's collision mask) and which pass-through areas it touches. The native player then asks
## Isaac's PhysX the same about the same spheres (simulation/contact_grid.py).
const CONTACT_CELL_M := .5
const CONTACT_REGION := Rect2(-90., -85., 190., 180.)   # x and z in metres, as make_nav
const CONTACT_LIFT_M := .1
const CONTACT_ROWS_PER_FRAME := 6
## Hits asked for per sphere query. A query that returns this many may have more: the cell is flagged
## ("capped_solid", "capped_areas") and the Isaac side only checks that the listed ones are there too.
const CONTACT_MAX_HITS := 32
var contact_file: FileAccess
var contact_row := 0
var contact_actors := {}

func contact_body(collider: CollisionShape3D) -> Dictionary:
	# The character's collider as spheres: its radius and the sphere centres' heights above the character's
	# origin. Chocomel collides as one sphere; Pinda's upright capsule becomes centres spaced at most half a
	# radius apart (the stack lies within about 3% of a radius of the capsule's surface).
	var centre := collider.position.y
	if collider.shape is SphereShape3D:
		var sphere: SphereShape3D = collider.shape
		return {"radius": sphere.radius, "heights": [centre], "shape": "sphere"}
	var capsule: CapsuleShape3D = collider.shape
	var first := centre - capsule.height / 2. + capsule.radius
	var last := centre + capsule.height / 2. - capsule.radius
	var count := maxi(1, ceili((last - first) / (capsule.radius / 2.)) + 1)
	var heights := []
	for i in count:
		heights.append(first if count == 1 else lerpf(first, last, float(i) / (count - 1)))
	return {"radius": capsule.radius, "heights": heights, "shape": "capsule", "height": capsule.height}

func contact_area_layers() -> Dictionary:
	# Every pass-through area's collision layer. A sphere query reports an area only when its layer shares a
	# bit with the query's mask, so the Isaac side needs these to apply each character's mask to its triggers.
	var layers := {}
	for node in get_tree().root.find_children("*", "Area3D", true, false):
		layers[str(node.get_path())] = (node as Area3D).collision_layer
	return layers

func contact_route() -> void:
	if age < 1.:
		return
	var space: PhysicsDirectSpaceState3D = ctx.chocomel.get_world_3d().direct_space_state
	var exclude: Array[RID] = [ctx.chocomel.get_rid(), ctx.pinda.get_rid()]
	if contact_file == null:
		for label in ["Dog", "Child"]:
			var actor: CollisionObject3D = ctx.chocomel if label == "Dog" else ctx.pinda
			var body := contact_body(actor.get_node("CollisionShape"))
			body.mask = actor.collision_mask
			contact_actors[label] = body
		contact_file = FileAccess.open(out_dir.path_join("contacts-release.jsonl"), FileAccess.WRITE)
		contact_file.store_line(JSON.stringify({"cell_m": CONTACT_CELL_M, "lift_m": CONTACT_LIFT_M,
			"region": [CONTACT_REGION.position.x, CONTACT_REGION.position.y, CONTACT_REGION.size.x, CONTACT_REGION.size.y],
			"actors": contact_actors, "max_hits": CONTACT_MAX_HITS, "area_layers": contact_area_layers()}))
	var columns := int(CONTACT_REGION.size.x / CONTACT_CELL_M)
	var rows := int(CONTACT_REGION.size.y / CONTACT_CELL_M)
	var ray := PhysicsRayQueryParameters3D.new()
	ray.exclude = exclude
	var probe := PhysicsShapeQueryParameters3D.new()
	probe.exclude = exclude
	for _r in CONTACT_ROWS_PER_FRAME:
		if contact_row >= rows:
			contact_file.close()
			terminal(true, "Contact grid written for %d x %d cells" % [columns, rows])
			return
		var z := CONTACT_REGION.position.y + (contact_row + .5) * CONTACT_CELL_M
		for c in columns:
			var x := CONTACT_REGION.position.x + (c + .5) * CONTACT_CELL_M
			var cell := {"x": snappedf(x, .001), "z": snappedf(z, .001)}
			for label in contact_actors:
				var actor: Dictionary = contact_actors[label]
				ray.collision_mask = actor.mask
				ray.from = Vector3(x, 30., z)
				ray.to = Vector3(x, -30., z)
				var ground := space.intersect_ray(ray)
				if ground.is_empty():
					continue
				var origin: float = ground.position.y + CONTACT_LIFT_M
				var solid := {}
				var areas := {}
				var capped_solid := false
				var capped_areas := false
				var sphere := SphereShape3D.new()
				sphere.radius = actor.radius
				probe.shape = sphere
				for h in actor.heights:
					probe.transform = Transform3D(Basis.IDENTITY, Vector3(x, origin + h, z))
					probe.collision_mask = actor.mask
					probe.collide_with_bodies = true
					probe.collide_with_areas = false
					var solid_hits := space.intersect_shape(probe, CONTACT_MAX_HITS)
					capped_solid = capped_solid or solid_hits.size() >= CONTACT_MAX_HITS
					for hit in solid_hits:
						solid[str(hit.collider.get_path())] = true
					probe.collide_with_bodies = false
					probe.collide_with_areas = true
					var area_hits := space.intersect_shape(probe, CONTACT_MAX_HITS)
					capped_areas = capped_areas or area_hits.size() >= CONTACT_MAX_HITS
					for hit in area_hits:
						areas[str(hit.collider.get_path())] = true
				var entry := {"origin_y": snappedf(origin, .001), "solid": solid.keys(), "areas": areas.keys()}
				if capped_solid:
					entry.capped_solid = true
				if capped_areas:
					entry.capped_areas = true
				cell[label] = entry
			if cell.size() > 2:
				contact_file.store_line(JSON.stringify(cell))
		contact_row += 1

## After the curve: a key held through the panel is let go when the panel loses focus (GamePanel.focus_changed
## sends {"kind": "release"}), so the dog does not keep walking or the camera keep panning on its own.
var focus_step := 0
var focus_result := {}

func focus_loss() -> void:
	var bridge := get_node("/root/PondReplay")
	if curve_wait > 0:
		curve_wait -= 1
		return
	match focus_step:
		0:
			bridge.host_input(JSON.stringify({"kind":"key", "name":"W", "pressed":true}))
		1:
			focus_result["held_before"] = Input.is_action_pressed("Pan Up")
			bridge.host_input(JSON.stringify({"kind":"release"}))
		2:
			focus_result["held_after_focus_loss"] = Input.is_action_pressed("Pan Up")
			var worst := 0.
			for row in curve:
				worst = maxf(worst, absf(row.response - row.release))
			var released: bool = focus_result.held_before and not focus_result.held_after_focus_loss
			terminal(worst < 1e-6 and released, "Mouse steering per screen pixel matches the release at every move "
				+ "size and panel size; a held key is let go when the panel loses focus")
			return
	focus_step += 1
	curve_wait = CURVE_SETTLE_FRAMES

func item(label: String) -> Node:
	var ids: Dictionary=get_node("/root/Constants").interactable_ids
	return ctx.interactable_nodes[ids[label.to_upper()]]

func record_view(label: String) -> void:
	if saved_views.has(label): return
	saved_views[label]=true
	await RenderingServer.frame_post_draw
	var image:=get_viewport().get_texture().get_image()
	if image!=null and not image.is_empty():
		image.save_png(out_dir.path_join("overlay-"+label+".png"))

func follow_leash_back(dog: Vector2,companion: Vector2) -> void:
	var points: Array=Array(ctx.chocomel.leash_points)
	for i in range(points.size()-2,0,-1):
		var bend:=flat(points[i])
		if dog.distance_to(bend)>.7:
			steer((bend-dog).normalized()*.76)
			return
	steer((companion-dog).normalized()*.72)

func full_route() -> void:
	if index>=targets.size():
		steer(Vector2.ZERO)
		return
	var dest: String=targets[index]
	var child: Node=ctx.pinda
	var dog:=flat(ctx.chocomel.global_position)
	var companion:=flat(child.global_position)
	var want:=flat(item(dest).global_position)
	if dest=="shovel" and dog.x < -22. and (shovel_trail.is_empty() or shovel_trail.back().distance_to(dog)>2.):
		shovel_trail.append(dog)
	if child.current_animation_state=="Petting Loops" or ctx.chocomel.current_animation_state=="Petting Loops":
		steer((dog-companion).normalized())
		return
	if child.current_character_state==child.character_states.GETTING_UP:
		steer(Vector2.ZERO)
		return
	if child.current_character_state==child.character_states.BREAK_DOWN:
		if dog.distance_to(companion)>2.:
			walk_to(companion,.5)
		else:
			steer((companion-dog).normalized()*.68)
			bark(.65)
		return
	if child.current_character_state==child.character_states.STUCK and not (dest=="traffic_cone" and dog.distance_to(want)<8.):
		if dog.distance_to(companion)>2.1:
			follow_leash_back(dog,companion)
		elif child.terrain_detector.current_terrain_state==get_node("/root/Constants").terrain_states.SNOW:
			steer((companion-dog).normalized()*.6)
			bark(.35)
		else:
			steer(Vector2.ZERO)
		return
	if dest=="gate":
		var gate: Node=ctx.gate
		if save_checkpoint(): return
		if bridge_step<GATE_APPROACH.size():
			var crossing: Vector2=GATE_APPROACH[bridge_step]
			if dog.distance_to(crossing)<1.0:
				bridge_step+=1
				change("gate trail "+str(bridge_step))
			else:
				walk_to(crossing,.55)
			return
		if status.gate_opened:
			index+=1
			nav=null
			change("opened gate")
			return
		var seq: Node=ctx.sequence_gate
		if is_instance_valid(seq) and seq.active_sequence:
			want=flat(gate.plank_inspection_spot.global_position)
			var outside:=flat(gate.gate_inspection_spot.global_position-gate.global_position).normalized()
			walk_to(want+outside*.55,1.15)
		else:
			var approach:=flat(gate.gate_inspection_spot.global_position)
			var pole:=flat(gate.fence_inspection_spot.global_position)
			var outward:=flat(gate.gate_inspection_spot.global_position-gate.global_position).normalized()
			walk_to(pole+outward*1.7 if companion.distance_to(approach)<3.3 else approach,.5)
		return
	if status.gate_opened and fence_pass<3 and dest=="tennis_ball":
		var passage: Array[Vector2]=[Vector2(38.7,30.8),Vector2(40.45,29.33),Vector2(42.3,27.8)]
		var target: Vector2=passage[fence_pass]
		if dog.distance_to(target)<.46:
			fence_pass+=1
			current_target=Vector2.INF
			change("through gate "+str(fence_pass))
		elif fence_pass>0:
			steer((target-dog).normalized()*.73)
		else:
			walk_to(target,.38)
		return
	if dest=="tennis_ball" and ball_leg<BALL_TRAIL.size() and item(dest).item_state==0:
		var next: Vector2=BALL_TRAIL[ball_leg]
		if dog.distance_to(next)<1.05:
			ball_leg+=1
			change("ball trail "+str(ball_leg))
		else: walk_to(next,.65)
		return
	if route=="alternate" and dest=="traffic_cone" and not alternate_west_approach:
		var clearing:=Vector2(-23.,65.5)
		if dog.distance_to(clearing)<1.:
			alternate_west_approach=true
			current_target=Vector2.INF
			change("return to pond")
		else:walk_to(clearing,.65)
		return
	if dest in ["traffic_cone","snowman"] and not retraced_shovel and not shovel_trail.is_empty():
		if bank_step<SHOVEL_BANK.size():
			var bank: Vector2=SHOVEL_BANK[bank_step]
			if dog.distance_to(bank)<.43:
				steer(Vector2.ZERO)
				if companion.distance_to(bank)<3.15:
					bank_step+=1
					current_target=Vector2.INF
					change("back up the bank "+str(bank_step))
			else:walk_to(bank,.35)
			return
		while not shovel_trail.is_empty() and shovel_trail.back().y<55.5:shovel_trail.pop_back()
		if shovel_trail.is_empty():
			retraced_shovel=true
			return
		var back: Vector2=shovel_trail.back()
		if dog.distance_to(back)<.85:
			shovel_trail.pop_back()
			if shovel_trail.is_empty():retraced_shovel=true
		else:walk_to(back,.55)
		return
	if dest!="snowman" and item(dest).item_state>0:
		if child.current_character_state!=child.character_states.INTERACTION:
			index+=1
			change("carrying "+dest)
		steer(Vector2.ZERO)
		return
	if child.current_character_state==child.character_states.STUCK:
		walk_to(companion,.8)
		if dog.distance_to(companion)<2.8: bark()
		return
	if dest=="traffic_cone" and child.current_interaction_type==child.interaction_types.GRAB_TRAFFIC_CONE:
		if (dog.y-want.y)*ice_pull>5.7 and elapsed-last_pull_turn>1.2:
			ice_pull=-ice_pull
			last_pull_turn=elapsed
		steer(Vector2(0,ice_pull))
		return
	if dest=="traffic_cone" and companion.distance_to(want)<14.:
		# Let Pinda coast through the cone at the end of the leash. Standing
		# directly on the cone makes her skate in a circle around it.
		if not ice_anchor.is_finite():ice_anchor=want+Vector2(0.,5.45)
		if dog.distance_to(ice_anchor)<.4 and flat(child.velocity).length()<.22:
			stopped_on_ice+=1
		else:stopped_on_ice=0
		if stopped_on_ice>=100:
			var direction:=(want-companion).normalized()
			ice_anchor=want+direction*5.55
			if dog.distance_to(ice_anchor)<1.:ice_anchor=want+direction.rotated(PI/2.)*5.45
			stopped_on_ice=0
		var desired:=(ice_anchor-dog)*.85-flat(ctx.chocomel.velocity)*.8
		if desired.length()<.12:steer(Vector2.ZERO)
		else:steer(desired.normalized()*clampf(.54+desired.length()*.065,.58,.82))
		return
	if dest=="tennis_ball":
		var pickup:=want+Vector2(1.35,-.15)
		if dog.distance_to(pickup)>.5:
			walk_to(pickup,.4)
		else:
			steer(Vector2.ZERO)
			if companion.distance_to(want)>2.5:bark(2.)
		return
	if dest=="shovel" and dog.distance_to(want)<9.:
		var stand:=want+Vector2(-1.9,1.7)
		if dog.distance_to(stand)>.38:walk_to(stand,.3)
		else:steer(Vector2.ZERO)
		return
	if companion.distance_to(want)<2. and dest!="traffic_cone":
		steer(Vector2.ZERO)
	else:
		var pull:=want if companion.distance_to(want)>6. else want+(want-companion).normalized()*2.6
		walk_to(pull, .5)
	if dest=="snowman" and dog.distance_to(want)<4.:
		bark()

func _process(delta: float) -> void:
	elapsed+=delta
	age+=delta
	if accept_down:
		button(JOY_BUTTON_A,false)
		accept_down=false
	if action_down and elapsed-last_bark>.13:
		button(JOY_BUTTON_X,false)
		action_down=false
	var scene:=get_tree().current_scene
	if not scene or not is_instance_valid(ctx.chocomel): return
	var phase: String=status.game_states.keys()[status.current_game_state]
	var world_items: Dictionary={}
	for label in ["branch","tennis_ball","shovel","traffic_cone"]:
		if is_instance_valid(item(label)): world_items[label]=item(label).item_state
	var changed:=phase!=last_phase or world_items!=last_items
	if render_probe:
		if phase=="MAIN_MENU" and elapsed>9.:
			record_view("title")
		if get_tree().paused: record_view("paused")
		if phase=="GAMEPLAY" and age>2.: record_view("walking")
	if changed:
		events.append([snappedf(elapsed,.001),phase,world_items.duplicate()])
		last_phase=phase
		last_items=world_items
	if sample_file and (changed or elapsed-last_sample>=1.):
		var sample: Dictionary=get_node("/root/NativeState").sample_world()
		if not sample.is_empty():
			sample_file.store_line(JSON.stringify(sample))
			last_sample=elapsed
	# The encounter's reset took the release back to its title (also while Continue was still loading): Continue again.
	if route=="gate-encounter" and phase=="MAIN_MENU" and (stage not in ["title","opening"] or (stage=="opening" and age>3.)):
		change("title")
	if stage=="title after credits":
		if phase=="MAIN_MENU" and age>1.5 and ctx.menu_ui.main_menu.visible:
			ctx.menu_ui.main_menu.new_game_button.grab_focus()
			button(JOY_BUTTON_A,true)
			accept_down=true
			change("new game after credits")
	elif stage=="new game after credits":
		if phase=="INTRO" and age>.8:
			next_game_started=true
			var gate:=item("gate")
			next_game_gate={"closed_collision":not gate.closed_gate_collision.disabled,
				"open_collision":not gate.open_gate_collision.disabled,"stored_open_flag":status.gate_opened}
			# The released game resets the physical gate but retains its global
			# progress flag across scene reloads. Record both observations.
			var clean: bool=next_game_gate.closed_collision and not next_game_gate.open_collision and world_items.values().all(func(value):return value==0)
			terminal(clean and credits_finished and credit_order==range(expected_slides),"Returned to title and started another game")
			return
	elif stage=="title":
		var menu: Node=ctx.menu_ui.main_menu
		var encounter:=route=="gate-encounter"
		if age>(1.5 if encounter else 9.5) and not scene.has_node("LaunchLogos") and menu.visible \
				and not (encounter and menu.continue_button.disabled):
			if ctx.debug.skip_wake_up or ctx.debug.skip_intro or controls.bypass_controls:
				terminal(false,"Original controls or opening disabled")
				return
			(menu.continue_button if encounter else menu.new_game_button).grab_focus()
			button(JOY_BUTTON_A,true)
			accept_down=true
			change("opening")
	elif phase=="INTRO":
		if age>3. and not pause_done:
			if pause_at<0.:
				pause_position=ctx.chocomel.global_position
				pause_at=elapsed
				pause_key()
			elif elapsed-pause_at>.6:
				pause_observed=get_tree().paused and pause_position.distance_to(ctx.chocomel.global_position)<.12
				pause_done=true
				pause_key()
			return
		var branch: Node=item("branch")
		var to_branch:=flat(branch.global_position-ctx.chocomel.global_position)
		var intro: Node=ctx.sequence_intro
		if is_instance_valid(intro) and intro.sequence_state==intro.sequence_states.PICK_UP:
			var clear_step:=to_branch+Vector2(1.25,-2.1)
			steer(clear_step.normalized()*.65 if clear_step.length()>.55 else Vector2.ZERO)
		else:
			steer(to_branch.normalized() if branch.item_state==0 and to_branch.length()>1.1 else Vector2.ZERO)
		if is_instance_valid(intro):
			if intro.sequence_state==intro.sequence_states.PEBBLE and branch.item_state==0 and to_branch.length()<2.1: bark()
			if intro.sequence_state==intro.sequence_states.WAIT: bark()
	elif phase=="GAMEPLAY":
		if stage=="opening":
			free_origin=ctx.chocomel.global_position
			if route=="gate-encounter": resume_gate_trail()
			else: change("free control")
		roam_distance=maxf(roam_distance,free_origin.distance_to(ctx.chocomel.global_position))
		if route=="camera":
			camera_route()
		elif route=="mouse-curve":
			mouse_curve()
		elif route=="contacts":
			contact_route()
		elif route in ["east","west","mouse"]:
			var sign_x:=-1. if route=="west" else 1.
			steer(Vector2(sign_x,-.25) if age<4. else Vector2(-.4*sign_x,.8) if age<9. else Vector2.ZERO)
			if age>=11.:
				terminal(roam_distance>1.5 and pause_observed and bark_count>0 and item("branch").item_state==2,"Free walk after original branch quest")
				return
		else:
			var pos:=flat(ctx.chocomel.global_position)
			stalled=stalled+delta if pos.distance_to(last_pos)<.01 else 0.
			last_pos=pos
			full_route()
	elif phase=="ENDING" and stage!="ending": change("ending")
	elif phase=="CREDITS":
		if stage!="credits":
			ending_scene=scene.get_instance_id()
			change("credits")
		var sequence: Node=ctx.sequence_credits
		if is_instance_valid(sequence):
			expected_slides=sequence.slide_stack.get_tab_count()
			if is_instance_valid(sequence.video_player):
				largest_video_position=maxf(largest_video_position,sequence.video_player.stream_position)
			if is_instance_valid(sequence.slide_stack.current_slide):
				var slide_index: int=sequence.slide_stack.current_slide.get_index()
				if credit_order.is_empty() or credit_order[-1]!=slide_index:credit_order.append(slide_index)
				credit_slides[slide_index]=true
	elif phase=="MAIN_MENU" and stage=="credits" and scene.get_instance_id()!=ending_scene:
		credits_finished=credit_slides.size()==expected_slides and expected_slides>0
		change("title after credits")
		return
	if elapsed-last_debug>=15.:
		last_debug=elapsed
		print("WALK_PROGRESS ",roundi(elapsed)," ",stage," ",phase," ",targets[mini(index,4)]," ",ctx.chocomel.global_position," ",ctx.pinda.global_position," ",ctx.pinda.current_animation_state)
		if phase=="GAMEPLAY" and route in ["story","alternate"]:
			var contact:=ctx.chocomel.get_last_slide_collision() as KinematicCollision3D
			print("WALK_GUIDANCE goal=",current_target," first=",route_points.slice(0,2)," poi=",ctx.pinda.current_point_of_interest," wall=",contact.get_collider().name if contact else ""," leash=",ctx.pinda.leash_length)
	if (stage=="title" and age>25.) or (stage=="opening" and age>105.) or (age>300. and route!="gate-encounter"):
		terminal(false,"Timed out in "+stage)

