extends Node

# Choose the walking harness's destinations. The released game retains control
# of every character, item, collision, reward, ending and save.
var labels := {"ball":"tennis_ball","cone":"traffic_cone","shovel":"shovel","return":"snowman"}
var chosen := []
var last_state := {}
var file:FileAccess
var configured := false
var guide := PackedVector2Array()
var guided := {}
var guide_time := 0.
var guide_step := 0
var held_on_return := []
var return_index := -1

# Footpaths observed on the ordinary walks. The driver still uses only stick
# inputs, including when taking a previously travelled passage backwards.
const FROM_BALL := [Vector2(52.,17.7), Vector2(53.6,20.6), Vector2(56.1,23.1),
	Vector2(57.5,25.9), Vector2(56.7,30.), Vector2(53.2,32.), Vector2(48.8,32.),
	Vector2(44.5,31.7), Vector2(42.3,27.8), Vector2(40.45,29.33), Vector2(38.7,30.8),
	Vector2(39.5,36.5), Vector2(33.,38.), Vector2(25.,38.), Vector2(17.,38.),
	Vector2(13.,34.), Vector2(4.,33.5), Vector2(4.5,26.5), Vector2(2.,21.), Vector2(0.,15.)]
const GATE_TO_POND := [Vector2(38.,32.1), Vector2(33.7,32.5), Vector2(29.3,32.6),
	Vector2(25.9,35.3), Vector2(21.9,36.7), Vector2(18.7,39.8), Vector2(15.5,43.1),
	Vector2(11.,47.5), Vector2(6.5,52.1), Vector2(.9,54.4), Vector2(-4.3,57.8),
	Vector2(-8.8,62.5), Vector2(-12.7,63.8), Vector2(-20.8,64.6), Vector2(-23.,65.5)]

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	for word in args[args.find("--item-order")+1].split(","):
		if not labels.has(word):
			push_error("Unknown item " + word)
			get_tree().quit(2)
			return
		chosen.append(labels[word])
	var folder := str(args[args.find("--walk-output")+1])
	file=FileAccess.open(folder.path_join("order-states.jsonl"),FileAccess.WRITE)

func guide_travel(walk: Node, delta: float) -> void:
	if walk.index < 1 or walk.index >= walk.targets.size():
		return
	var current: String = walk.targets[walk.index]
	var label := ""
	if current == "snowman" and walk.targets[walk.index-1] == "tennis_ball":
		label = "return through gate"
	elif current == "tennis_ball" and walk.targets[walk.index-1] == "snowman":
		label = "return from clearing to gate"
	elif current == "traffic_cone" and walk.index == 1:
		label = "gate to pond"
	if label == "" or guided.has(label):
		return
	if guide.is_empty():
		if not walk.is_processing():
			return
		match label:
			"return through gate": guide = PackedVector2Array(FROM_BALL)
			"return from clearing to gate": guide = PackedVector2Array(walk.GATE_APPROACH)
			"gate to pond": guide = PackedVector2Array(GATE_TO_POND)
		guide_time = 0.
		guide_step = 0
		walk.set_process(false)
		walk.current_target = Vector2.INF
		file.store_line(JSON.stringify({"guide":label, "tick":Engine.get_physics_frames()}))
	guide_time += delta
	walk.elapsed += delta
	var dog: Vector2 = walk.flat(walk.ctx.chocomel.global_position)
	var companion: Vector2 = walk.flat(walk.ctx.pinda.global_position)
	if walk.action_down and walk.elapsed - walk.last_bark > .13:
		walk.button(JOY_BUTTON_X, false)
		walk.action_down = false
	if dog.distance_to(guide[guide_step]) < .8:
		guide_step += 1
		walk.current_target = Vector2.INF
	if guide_step == guide.size() or guide_time > 170.:
		guided[label] = true
		if label == "gate to pond" and guide_step == guide.size():
			walk.alternate_west_approach = true
		file.store_line(JSON.stringify({"guide":label, "waypoints_reached":guide_step, "total":guide.size()}))
		guide.clear()
		walk.set_process(true)
		walk.current_target = Vector2.INF
		return
	var child: Node = walk.ctx.pinda
	if child.current_character_state == child.character_states.STUCK:
		if dog.distance_to(companion) > 2.1:
			walk.follow_leash_back(dog,companion)
		else:
			walk.steer((companion-dog).normalized()*.6)
			walk.bark(.35)
	elif child.current_character_state == child.character_states.GETTING_UP:
		walk.steer(Vector2.ZERO)
	else:
		walk.walk_to(guide[guide_step], .5)

func _process(delta:float) -> void:
	var walk:=get_node_or_null("/root/WalkingTest")
	if not is_instance_valid(walk):return
	if not configured:
		walk.targets=["gate"]+chosen+["snowman"]
		configured=true
		file.store_line(JSON.stringify({"desired_order":chosen}))
	var ctx:=get_node("/root/Context")
	if not is_instance_valid(ctx.chocomel):return
	var status:=get_node("/root/GameStatus")
	if status.current_game_state == status.game_states.GAMEPLAY:
		guide_travel(walk, delta)
		if walk.index < walk.targets.size()-1 and walk.targets[walk.index] == "snowman":
			if return_index != walk.index:
				return_index = walk.index
				held_on_return.clear()
				for label in ["tennis_ball", "shovel", "traffic_cone"]:
					if walk.item(label).item_state == 1:
						held_on_return.append(label)
			if not held_on_return.is_empty() and held_on_return.all(func(label): return walk.item(label).item_state == 2):
				if ctx.pinda.current_character_state != ctx.pinda.character_states.INTERACTION:
					file.store_line(JSON.stringify({"early_return":held_on_return, "tick":Engine.get_physics_frames(),
						"phase":status.game_states.keys()[status.current_game_state]}))
					walk.index += 1
					walk.current_target = Vector2.INF
					walk.change("early decorations placed")
	var state:={}
	for label in ["branch","shovel","traffic_cone","tennis_ball"]:
		state[label]=int(walk.item(label).item_state)
	var phase:String=status.game_states.keys()[status.current_game_state]
	var next:={"phase":phase,"items":state}
	if next==last_state:return
	file.store_line(JSON.stringify({"tick":Engine.get_physics_frames(),"phase":phase,"items":state,"active_walk_target":walk.targets[mini(walk.index,walk.targets.size()-1)]}))
	file.flush()
	last_state=next
