extends Node

var folder: String
var samples: FileAccess
var poses: FileAccess
var dog: Node
var emitted := 0
var whined := 0
var early_sent := false
var release_at := -1
var free_step := -1
var first_frame := true

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	folder = args[args.find("--walk-output")+1]
	samples = FileAccess.open(folder.path_join("bark.jsonl"),FileAccess.WRITE)
	poses = FileAccess.open(folder.path_join("bark-poses.jsonl"),FileAccess.WRITE)
	process_priority = 1010

func _process(_delta: float) -> void:
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.pinda):return
	if not is_instance_valid(dog):
		dog = ctx.chocomel
		dog.has_barked.connect(func(): emitted+=1)
		dog.tried_to_bark.connect(func(): whined+=1)
	var walk := get_node("/root/WalkingTest")
	var phase := str(get_node("/root/GameStatus").game_states.keys()[get_node("/root/GameStatus").current_game_state])
	if phase not in ["INTRO","GAMEPLAY"]:return
	var tick := Engine.get_physics_frames()
	var opening := ""
	var branch: Node = walk.item("branch")
	var distance: float = dog.global_position.distance_to(branch.global_position)
	var request := ""
	if tick==release_at:walk.button(JOY_BUTTON_X,false)
	if is_instance_valid(ctx.sequence_intro):
		opening=str(ctx.sequence_intro.sequence_states.keys()[ctx.sequence_intro.sequence_state])
	if phase=="INTRO" and opening=="PEBBLE" and distance>5. and not early_sent:
		early_sent=true
		request="before branch"
	if phase=="GAMEPLAY" and walk.stage=="free control":
		if free_step==-1:walk.set_process(false)
		free_step+=1
		if free_step==0:walk.steer(Vector2(-.16,.80))
		if free_step==90:walk.steer(Vector2.ZERO)
		if free_step in [180,185,192,238,296]:request="free"
	if request!="":
		walk.button(JOY_BUTTON_X,true)
		release_at=tick+1
	var sound: AudioStreamPlayer3D = dog.get_node("SoundEffects/BarkSound")
	var amount: float = dog.animation_tree.get("parameters/Bark Adding/add_amount")
	var objects:=get_node("/root/GameObjects")
	var row:={"tick":tick,"free_step":free_step,"phase":phase,"opening":opening,"request":request,
		"branch_m":distance,"branch":branch.item_state,"emitted":emitted,"whined":whined,
		"refractory_s":dog.bark_timeout,"bark_pose_blend":amount,"sound_playing":sound.playing,
		"sound_position_s":sound.get_playback_position() if sound.playing else -1.,
		"sound_stream":sound.stream.resource_path if sound.stream else "","sound_bus":sound.bus,
		"pinda_animation":str(ctx.pinda.current_animation_state),"dog_animation":str(dog.current_animation_state),
		"dog":objects.xyz(dog.global_position),"pinda":objects.xyz(ctx.pinda.global_position)}
	samples.store_line(JSON.stringify(row))
	if emitted>0 or (free_step>=0 and (tick%18==0 or request!="")):
		if first_frame:
			objects.previous.clear()
			get_node("/root/CharacterVisuals").previous.clear()
			first_frame=false
		poses.store_line(JSON.stringify(get_node("/root/NativeState").sample_world()))
	emitted=0
	whined=0
	if free_step==380:
		samples.close()
		poses.close()
		walk.terminal(true,"Opening and repeated barks completed by ordinary button inputs")
