extends Node

# Put the released character on a repeatable fast approach by changing only
# velocity just before reaching the cone. The slow trial observes normal play.
var mode := ""
var log_file: FileAccess
var onset := -1
var until_tick := -1
var tripped := false
var returned_to_bank := false

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var dir := str(args[args.find("--walk-output") + 1])
	mode = args[args.find("--ice-speed") + 1]
	log_file = FileAccess.open(dir.path_join("ice-contact.jsonl"), FileAccess.WRITE)
	process_priority = 1006

func _process(_delta: float) -> void:
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.pinda) or not is_instance_valid(ctx.chocomel):
		return
	var walk := get_node_or_null("/root/WalkingTest")
	if not walk or walk.index >= walk.targets.size() or walk.targets[walk.index] != "traffic_cone" and onset < 0:
		return
	var child: Node = ctx.pinda
	var cone: Node = walk.item("traffic_cone")
	var constants := get_node("/root/Constants")
	var ground: String = constants.terrain_states.keys()[child.terrain_detector.current_terrain_state]
	var direction: Vector3 = cone.global_position - child.global_position
	direction.y = 0.
	var tick := Engine.get_physics_frames()
	if onset < 0:
		if ground != "ICE" or direction.length() > 1.0 or direction.length() < .5 or cone.item_state != 0:
			return
		onset = tick
		until_tick = tick + 6000
		var before: Vector3 = child.velocity
		if mode == "fast":
			child.velocity = direction.normalized() * 5.2
		print("ICE_TRIAL ", mode, " ", tick, " start ", before, " set ", child.velocity)
	if tick > until_tick:
		return
	var active = child.animation_tree.get("parameters/AnimationStates/Ice Movement/Tripping/active")
	var tripping := active != null and bool(active)
	if tripping:
		tripped = true
	if mode == "fast" and tripped and not tripping and not returned_to_bank:
		# Take the walker back to its original west-bank waypoint and let it
		# approach the cone again on the ordinary stick inputs.
		returned_to_bank = true
		walk.alternate_west_approach = false
		walk.ice_anchor = Vector2.INF
		walk.stopped_on_ice = 0
		walk.current_target = Vector2.INF
		print("ICE_RETRY_FROM_BANK ", tick)
	if tick > onset + 600 and tick % 5 != 0:
		return
	var objects := get_node("/root/GameObjects")
	var row := {"tick":tick, "ground":ground, "position":objects.xyz(child.global_position), "dog":objects.xyz(ctx.chocomel.global_position),
		"speed":child.velocity.length(), "cone_distance":direction.length(), "cone":cone.item_state,
		"touching_cone":child.colliding_with_traffic_cone, "trip_active":tripping, "trip_timer":child.next_tripping_timer,
		"stamina":child.stamina, "reward_queued":child.queued_reward, "reward_timer":child.remember_reward_timer,
		"state":str(child.character_states.keys()[child.current_character_state]), "animation":str(child.current_animation_state),
		"mode":mode, "seed_tick":onset, "leash":ctx.leash.line_3d.points.size()}
	log_file.store_line(JSON.stringify(row))
	if tick % 120 == 0:
		log_file.flush()
