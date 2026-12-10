extends Node

# Seek Pinda, use the action button, stay with her, and walk away after petting.
var trace: FileAccess
var pose_file: FileAccess
var phase := "approach"
var start := -1
var phase_start := 0
var pressed := -100
var last_pose := -100
var last_state := []
var saw_lick := false
var saw_pet := false
var noted_loop := -1
var case_name := "natural"
var initialized := -1

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var folder := args[args.find("--walk-output")+1]
	if args.has("--affection-case"): case_name=args[args.find("--affection-case")+1]
	trace = FileAccess.open(folder.path_join("affection.jsonl"),FileAccess.WRITE)
	pose_file = FileAccess.open(folder.path_join("affection-poses.jsonl"),FileAccess.WRITE)
	process_priority = 1011

func change_phase(name: String, tick: int) -> void:
	phase = name
	phase_start = tick

func _process(_delta: float) -> void:
	var walk := get_node("/root/WalkingTest")
	if walk.stage != "free control":return
	var tick := Engine.get_physics_frames()
	var ctx := get_node("/root/Context")
	var dog: Node = ctx.chocomel
	var child: Node = ctx.pinda
	var c_state: String = child.character_states.keys()[child.current_character_state]
	var d_state: String = dog.character_states.keys()[dog.current_character_state]
	var c_action: String = child.interaction_types.keys()[child.current_interaction_type] if c_state == "INTERACTION" else ""
	var d_action: String = dog.interaction_types.keys()[dog.current_interaction_type] if d_state == "INTERACTION" else ""
	if start < 0:
		start = tick
		phase_start = tick
		walk.set_process(false)
		walk.button(JOY_BUTTON_X,false)
		get_node("/root/GameObjects").previous.clear()
		get_node("/root/CharacterVisuals").previous.clear()
	if tick == pressed + 1: walk.button(JOY_BUTTON_X,false)
	var towards: Vector2 = walk.flat(child.global_position - dog.global_position)
	var terrain: String = get_node("/root/Constants").terrain_states.keys()[child.terrain_detector.current_terrain_state]
	if phase == "approach":
		if tick-start < 75:
			walk.steer(Vector2(-.18,.82))
		else:
			walk.steer(towards.normalized()*.63)
			if case_name != "natural" and initialized<0 and dog.interaction_conditions_met and c_state=="CATCHING_UP" and terrain=="NONE":
				# Only these fixture starting values are supplied. Both characters' subsequent
				# state changes, poses, recovery and sounds use their normal release logic.
				if case_name in ["snuggle","breakdown"]: child.mood=4.0 if case_name=="snuggle" else 1.0
				if case_name in ["superlick","breakdown"]: child.stamina=0.
				initialized=tick
			var expected := c_state=="GETTING_UP" if case_name=="superlick" else c_state=="BREAK_DOWN" if case_name=="breakdown" else c_state=="CATCHING_UP"
			if (case_name=="natural" or (initialized>=0 and tick>initialized)) and dog.interaction_conditions_met and expected and tick-pressed > 12:
				walk.button(JOY_BUTTON_X,true)
				pressed=tick
		var target := {"natural":["LICK","CHOCOMEL_LICK"],"snuggle":["SNUGGLE","SNUGGLE"],"superlick":["SUPERLICK","CHOCOMEL_SUPERLICK"],"breakdown":["PETTING","PETTING"]}
		if [d_action,c_action]==target[case_name]:
			saw_lick=true
			walk.steer(Vector2.ZERO)
			change_phase("remain with Pinda" if case_name in ["natural","breakdown"] else "finish gesture",tick)
	elif phase == "remain with Pinda":
		walk.steer(Vector2.ZERO)
		if c_action=="PETTING" and d_action=="PETTING": saw_pet=true
		if saw_pet and str(child.current_animation_state)=="Petting Loops" and noted_loop<0:
			noted_loop=tick
		if noted_loop>=0 and tick-noted_loop>=1300:change_phase("walk away",tick)
	elif phase=="finish gesture":
		walk.steer(Vector2.ZERO)
		if tick-phase_start>35 and d_state!="INTERACTION" and c_state!="INTERACTION":change_phase("walk away",tick)
	else:
		walk.steer(Vector2(-.2,.95))
	var state := [phase,c_state,d_state,c_action,d_action,str(dog.current_animation_state),str(child.current_animation_state)]
	var cue: String = child.emote_bubbles.emote_states.keys()[child.emote_bubbles.current_anim_emote_state]
	var current_sounds := []
	for audio in child.find_children("*","AudioStreamPlayer3D",true,false) + dog.find_children("*","AudioStreamPlayer3D",true,false):
		if audio.playing and audio.stream:current_sounds.append([str(audio.name),audio.stream.resource_path])
	var obs := get_node("/root/GameObjects")
	trace.store_line(JSON.stringify({"tick":tick,"step":tick-start,"phase":phase,"child_state":c_state,"dog_state":d_state,
		"child_action":c_action,"dog_action":d_action,"child_animation":str(child.current_animation_state),"dog_animation":str(dog.current_animation_state),
		"dog":obs.xyz(dog.global_position),"pinda":obs.xyz(child.global_position),"mood":child.mood,"cue":cue,"sitting_s":dog.sitting_time,
		"music":ctx.audio_manager.music_manager.gameplay_state.current_movement_state,"sounds":current_sounds,"action_pressed":tick==pressed,
		"case":case_name,"fixture_tick":initialized,"terrain":terrain,"stamina":child.stamina}))
	if state!=last_state or tick-last_pose >= 90:
		pose_file.store_line(JSON.stringify(get_node("/root/NativeState").sample_world()))
		last_pose=tick
	last_state=state
	if (phase=="walk away" and tick-phase_start>150) or tick-start>3600:
		trace.close();pose_file.close()
		walk.terminal(saw_lick and (saw_pet or case_name in ["superlick","snuggle"]) and phase=="walk away" and d_state!="INTERACTION" and c_state!="INTERACTION",case_name+" affection and return to free control")
