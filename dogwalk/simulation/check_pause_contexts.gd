extends Node

var out:FileAccess
var poses:FileAccess
var used := {}
var active := ""
var opening_tick := -1
var awaiting_close := false
var baseline_pose := false

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var base := str(args[args.find("--walk-output") + 1])
	out = FileAccess.open(base.path_join("pause.jsonl"), FileAccess.WRITE)
	poses = FileAccess.open(base.path_join("pause-poses.jsonl"), FileAccess.WRITE)
	process_priority = 1020

func record(moment: String, walk: Node, ctx: Node, phase: String) -> void:
	var obj := get_node("/root/GameObjects")
	var coords := []
	for xyz:Vector3 in ctx.leash.line_3d.points:
		coords.append(obj.xyz(xyz))
	var child:Node = ctx.pinda
	var slide := -1
	if phase == "CREDITS" and is_instance_valid(ctx.sequence_credits.slide_stack.current_slide):
		slide = ctx.sequence_credits.slide_stack.current_slide.get_index()
	var gate := ""
	if is_instance_valid(ctx.sequence_gate) and ctx.sequence_gate.active_sequence:
		gate = str(ctx.sequence_gate.current_sequence_state)
	var items := {}
	for k in ["branch", "tennis_ball", "shovel", "traffic_cone"]:
		items[k]=walk.item(k).item_state
	var bus := AudioServer.get_bus_index("Music")
	if bus < 0: bus = AudioServer.get_bus_index("MUSIC")
	var filter:AudioEffectLowPassFilter = AudioServer.get_bus_effect(bus,0)
	var row := {"tick":Engine.get_physics_frames(), "context":active, "moment":moment, "phase":phase,
		"menu_open":ctx.menu_ui.pause_menu.is_visible_in_tree(),"tree_paused":get_tree().paused, "dog":obj.xyz(ctx.chocomel.global_position),
		"child":obj.xyz(ctx.pinda.global_position), "rope":coords,"items":items,"slide":slide,"gate_step":gate,
		"animation":child.current_animation_state,"animation_position":child.current_animation_position,
		"reward_clock":child.remember_reward_timer,"music_filter_on":AudioServer.is_bus_effect_enabled(bus,0),"cutoff_hz":filter.cutoff_hz}
	out.store_line(JSON.stringify(row))
	out.flush()
	var native: Dictionary=get_node("/root/NativeState").sample_world()
	if not native.is_empty():
		poses.store_line(JSON.stringify(native))
		poses.flush()

func _process(_delta:float) -> void:
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.pinda) or not is_instance_valid(ctx.menu_ui) or not is_instance_valid(ctx.leash):
		return
	var walk:=get_node("/root/WalkingTest")
	var status:=get_node("/root/GameStatus")
	var phase:String=status.game_states.keys()[status.current_game_state]
	var tick:=Engine.get_physics_frames()
	var opened:bool=ctx.menu_ui.pause_menu.is_visible_in_tree()
	if not baseline_pose and tick > 30:
		record("initial",walk,ctx,phase)
		baseline_pose=true
	if active != "":
		if opened and opening_tick < 0:
			opening_tick = tick
			record("open",walk,ctx,phase)
		elif opened and opening_tick >= 0:
			var age := tick-opening_tick
			if age in [12,28]:record("held"+str(age),walk,ctx,phase)
			if active != "opening" and age >= 70 and not awaiting_close:
				record("before_resume",walk,ctx,phase)
				walk.pause_key()
				awaiting_close=true
		elif opening_tick >= 0:
			record("resumed",walk,ctx,phase)
			if active != "opening":walk.set_process(true)
			used[active]=true
			active=""
			opening_tick=-1
			awaiting_close=false
		return
	if phase == "INTRO" and opened and not used.has("opening"):
		active="opening"
		opening_tick=tick
		record("open",walk,ctx,phase)
		return
	if opened or phase in ["MAIN_MENU","LOADING","INTRO"]:return
	var label := ""
	if phase=="ENDING":label="ending"
	elif phase=="CREDITS":
		if is_instance_valid(ctx.sequence_credits.slide_stack.current_slide) and ctx.sequence_credits.slide_stack.current_slide.get_index()==2:
			label="credits"
	elif phase=="GAMEPLAY":
		if is_instance_valid(ctx.sequence_gate) and ctx.sequence_gate.active_sequence:
			label="gate"
		elif str(ctx.pinda.current_animation_state)=="Pick Up":label="pickup"
		elif str(ctx.pinda.current_animation_state)=="Decorating Snowman":label="decorating"
		elif str(ctx.pinda.current_animation_state)=="Ice Movement":label="ice"
		elif walk.stage == "free control" and walk.age > 1.:label="walking"
	if label=="" or used.has(label):return
	active=label
	walk.set_process(false)
	record("before",walk,ctx,phase)
	walk.pause_key()
