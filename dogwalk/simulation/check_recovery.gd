extends Node

var mode: String
var evidence: FileAccess
var seeded := -1
var ended := -1
var last_state := ""
var dig_count := 0
var connected_dog: Node
var pose_log:FileAccess
var snapshot_meta:FileAccess
var first_pose := false
var prev_dog_motion := ""
var last_push_tick := -1000

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	mode = args[args.find("--terrain-trial")+1]
	var folder := str(args[args.find("--walk-output")+1])
	evidence = FileAccess.open(folder.path_join("recovery.jsonl"), FileAccess.WRITE)
	pose_log = FileAccess.open(folder.path_join("recovery-poses.jsonl"), FileAccess.WRITE)
	snapshot_meta = FileAccess.open(folder.path_join("pose-times.jsonl"), FileAccess.WRITE)
	process_priority = 1006

func _dug() -> void:
	dig_count += 1

func _process(_delta:float) -> void:
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.pinda) or not is_instance_valid(ctx.chocomel):return
	var child: Node = ctx.pinda
	var dog: Node = ctx.chocomel
	if connected_dog != dog:
		connected_dog=dog
		dog.has_been_digging.connect(_dug)
	var status := get_node("/root/GameStatus")
	var tick:=Engine.get_physics_frames()
	var dog_motion:=str(dog.current_animation_state)
	var pushing:=dog_motion=="Pushing Pinda"
	if pushing:last_push_tick=tick
	var record_pose:bool=(not first_pose and tick>32) or (pushing or tick-last_push_tick<40) and (tick%6==0 or dog_motion!=prev_dog_motion)
	if seeded >= 0 and tick <= (ended+120 if ended>=0 else seeded+4500):
		record_pose = record_pose or tick%6==0 or str(child.character_states.keys()[child.current_character_state])!=last_state
	if record_pose:
		var frame:Dictionary=get_node("/root/NativeState").sample_world()
		if not frame.is_empty():
			pose_log.store_line(JSON.stringify(frame))
			var meta:={"tick":tick,"dog_motion":dog_motion,"child_motion":str(child.current_animation_state),"pushing":pushing,
				"touching_child":dog.touching_pinda,"interaction_allowed":dog.interaction_conditions_met,"dog_to_child_m":dog.pinda_distance}
			snapshot_meta.store_line(JSON.stringify(meta))
			first_pose=true
	prev_dog_motion=dog_motion
	if status.current_game_state != status.game_states.GAMEPLAY:return
	var terrain:String=get_node("/root/Constants").terrain_states.keys()[child.terrain_detector.current_terrain_state]
	var state:String=child.character_states.keys()[child.current_character_state]
	if seeded < 0:
		var suitable:bool=terrain=="ICE" and state=="SLIDING" if mode=="ice" else terrain=="SNOW" and child.pull_factor>.88
		if not suitable: return
		# Set only the initial stamina of the fixture. The released game
		# controls falling, digging, snow, recovery, and every pose thereafter.
		seeded=tick
		child.stamina=0.
		print("RECOVERY_SEED ",mode," ",tick," ",terrain," ",state)
	if ended >= 0 and tick > ended + 150: return
	if tick-seeded > 5000: return
	var recovered:bool=last_state=="GETTING_UP" and state!="GETTING_UP"
	if recovered:ended=tick
	if tick%3==0 or last_state!=state or tick==seeded:
		var o:=get_node("/root/GameObjects")
		var filter_bus:=AudioServer.get_bus_index("MUSIC")
		if filter_bus<0:filter_bus=AudioServer.get_bus_index("Music")
		var low:AudioEffectLowPassFilter=AudioServer.get_bus_effect(filter_bus,0)
		var hud := ""
		if is_instance_valid(child.emote_bubbles):
			var bubble:Node=child.emote_bubbles
			hud=str(bubble.emote_states.keys()[bubble.current_anim_emote_state])
		var strength:=Input.get_joy_vibration_strength(0)
		var er:=get_node("/root/NativeEffects")
		var emission:={}
		for key in er.emitters:
			var fx:GPUParticles3D=er.emitters[key]
			emission[key]=fx.amount_ratio if fx.emitting else 0.
		var row:={"tick":tick,"state":state,"dog_motion":str(dog.current_animation_state),"child_motion":str(child.current_animation_state),
			"dog":o.xyz(dog.global_position),"child":o.xyz(child.global_position),"terrain":terrain,"stamina":child.stamina,"mood":child.mood,
			"dig_signals":dig_count,"help_requested":dog.pinda_needs_help,"prompt":hud,"vibration":[strength.x,strength.y],
			"music_filter_on":AudioServer.is_bus_effect_enabled(filter_bus,0),"music_hz":low.cutoff_hz,"emitters":emission,
			"initial_stamina_tick":seeded,"get_up_completed_tick":ended}
		evidence.store_line(JSON.stringify(row))
		if tick%60==0 or last_state!=state:evidence.flush()
	last_state=state
