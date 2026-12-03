extends Node
# Diagnostic approach positions sample each side of the released controller's
# actual distance and time thresholds after a normal New Game opening.
var ctx: Node
var live: Node
var out: String
var stream: FileAccess
var birds := []
var fish := []
var rows := []
var fish_stats := {}
var step := "opening"
var age := 0
var tick := 0
var index := 0
var diagnostic_start := 0
var sample_since := 0

func _ready() -> void:
	var args:=OS.get_cmdline_user_args()
	out=args[args.find("--walk-output")+1]
	ctx=get_node("/root/Context")
	stream=FileAccess.open(out.path_join("wildlife-samples.jsonl"),FileAccess.WRITE)
	process_physics_priority=900

func move_dog(p: Vector3) -> void:
	live.set_visitor(JSON.stringify([p.x,-p.z,p.y]))

func approach_first() -> void:
	move_dog(Vector3(400,1,400))
	step="reset"
	age=0

func observe(key: String,label: String) -> void:
	var payload: Dictionary=live.sample_actors([key])[key]
	var dist: float=live.actors[key].global_position.distance_to(ctx.chocomel.global_position)
	rows.append({"actor":key,"event":label,"state":payload.state,"visible":payload.visible,"tick":tick,"distance_m":dist})
	stream.store_line(JSON.stringify({"actor":key,"event":label,"tick":tick,"pose":payload}))

func finish(ok: bool,reason: String) -> void:
	var file:=FileAccess.open(out.path_join("wildlife.json"),FileAccess.WRITE)
	file.store_string(JSON.stringify({"success":ok,"reason":reason,"first_gameplay_tick":diagnostic_start,
		"birds":birds.size(),"fish":fish_stats,"events":rows,"last_step":step,"index":index,
		"visitor":"Controlled positions of the original dog during the diagnostic after ordinary-input opening."},"  "))
	file.close()
	stream.close()
	set_physics_process(false)
	print("WILDLIFE_THRESHOLDS ",ok," ",reason)
	get_tree().quit(0 if ok else 2)

func _physics_process(_dt: float) -> void:
	tick=Engine.get_physics_frames()
	age+=1
	if step=="opening":
		var status:=get_node("/root/GameStatus")
		if not is_instance_valid(ctx.chocomel) or status.current_game_state!=status.game_states.GAMEPLAY or tick<2200:return
		var driver:=get_node("/root/WalkingTest")
		driver.steer(Vector2.ZERO)
		driver.set_process(false)
		live=get_node("/root/WildlifePoses")
		live.catalog("{}")
		for key in live.actors:
			if live.actors[key].get("path_follow")!=null:fish.append(key)
			else:birds.append(key)
		birds.sort()
		if birds.size()!=41 or fish.size()!=2:finish(false,"source catalog mismatch");return
		for key in fish:
			var node: Node=live.actors[key]
			fish_stats[key]={"length_m":node.path_follow.get_parent().curve.get_baked_length(),"wraps":0,"max_delta_error_m":0.,"samples":0,"previous":-1.}
		diagnostic_start=tick
		approach_first()
		return
	for key in fish:
		var follow: PathFollow3D=live.actors[key].path_follow
		var rec: Dictionary=fish_stats[key]
		var progress:=follow.progress
		if rec.previous>=0.:
			var dx: float=rec.previous-progress
			if dx<0.:
				dx+=rec.length_m
				rec.wraps+=1
			rec.max_delta_error_m=maxf(rec.max_delta_error_m,absf(dx-.2/60.))
		rec.previous=progress
		rec.samples+=1
		if (tick-diagnostic_start)%180==0 and (rec.wraps<3 or index>=birds.size()-1):
			stream.store_line(JSON.stringify({"actor":key,"event":"swim","tick":tick,"pose":live.sample_actors([key])[key],"path_m":progress}))
	if index>=birds.size():
		if age==1:move_dog(live.actors[fish[0]].global_position+Vector3(2,0,0))
		if age>=180:finish(true,"All bird probes and both fish paths completed")
		return
	var key: String=birds[index]
	var bird: Node=live.actors[key]
	var loc: Vector3=bird.global_position
	if age>2300:finish(false,"timeout "+key+" "+step);return
	match step:
		"reset":
			if age<75 or bird.current_character_state!=bird.character_states.IDLE:return
			move_dog(loc+Vector3(4.05,0,0))
			step="outside flight"
			age=0
		"outside flight":
			if age<12:return
			observe(key,step)
			if bird.current_character_state!=bird.character_states.IDLE:finish(false,"unexpected outside flight");return
			move_dog(loc+Vector3(3.95,0,0))
			step="inside flight"
			age=0
		"inside flight":
			if bird.current_character_state==bird.character_states.FLYING:
				observe(key,step)
				move_dog(loc+Vector3(14.95,0,0))
				step="hiding"
				age=0
		"hiding":
			if bird.current_character_state==bird.character_states.WAITING:
				observe(key,step)
				step="near after 31 seconds"
				age=0
		"near after 31 seconds":
			if age<1860:return
			observe(key,step)
			if bird.is_visible_in_tree() or bird.waiting_timeout<29.95:finish(false,"nearby dog did not retain hidden state");return
			move_dog(loc+Vector3(15.05,0,0))
			step="before 30 seconds"
			age=0
		"before 30 seconds":
			if age<1790:return
			observe(key,step)
			if bird.is_visible_in_tree():finish(false,"early return");return
			step="return"
		"return":
			if bird.is_visible_in_tree():
				observe(key,step)
				if age<1798 or age>1804:finish(false,"return time outside two physics ticks");return
				index+=1
				approach_first()
