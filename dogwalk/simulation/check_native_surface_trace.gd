extends Node

# Measure the release's actual terrain contacts, footprint lifetime and cue sources.
var out_dir := ""
var age := 0.
var scene_number := 0
var emitters := {}
var tracked := {}
var terrain_counts := {}
var births := {}
var expiries := {}
var outside_shallow := []
var states := {}
var maximum_ice_age_ms := 0
var ice_samples := 0
var pairs: FileAccess
var sounds := []
var voices := {}
var starts := {}
var sounds_by_phase := {}
var next_snapshot := 0
var early_press_tick := -1
var early_release := false
var early_before := -1
var early_after := -1
var early_distance := 0.
var report_tick := -1

func _ready() -> void:
	var args:=OS.get_cmdline_user_args()
	out_dir=args[args.find("--walk-output")+1]
	pairs=FileAccess.open(out_dir.path_join("native-marks.jsonl"),FileAccess.WRITE)
	process_priority=1002

func keypress(down: bool) -> void:
	var event:=InputEventJoypadButton.new()
	event.button_index=JOY_BUTTON_X
	event.pressed=down
	Input.parse_input_event(event)

func begin_scene(scene: Node,ctx: Node) -> void:
	scene_number=scene.get_instance_id()
	emitters.clear()
	tracked.clear()
	voices.clear()
	sounds.clear()
	for name in ["Dog","Child"]:
		var actor:Node=ctx.chocomel if name=="Dog" else ctx.pinda
		var foot:Node=actor.footstep_fx
		emitters[name]={"actor":actor,"foot":foot,"index":foot.swizzle_index}
		tracked[name]={}
		if not births.has(name):
			births[name]=0
			expiries[name]=[]
			terrain_counts[name]={}
			states[name]={}
	for kind in ["AudioStreamPlayer","AudioStreamPlayer3D","AudioStreamPlayer2D"]:
		sounds.append_array(scene.find_children("*",kind,true,false))

func observe_feet(name: String,tick: int,constants: Node) -> void:
	var e:Dictionary=emitters[name]
	var actor:Node=e.actor
	var foot:Node=e.foot
	var mm:MultiMesh=foot.multimesh
	var terrain:String=constants.terrain_states.keys()[actor.terrain_detector.current_terrain_state]
	var animation:String=str(actor.current_animation_state)
	terrain_counts[name][terrain]=int(terrain_counts[name].get(terrain,0))+1
	states[name][animation]=int(states[name].get(animation,0))+1
	var index:int=e.index
	while index!=foot.swizzle_index:
		births[name]+=1
		var transform:=mm.get_instance_transform(index)
		var location:Vector3=(foot.footstep_instances.global_transform*transform).origin
		tracked[name][index]={"tick":tick,"alpha":1.,"first_fade":-1,"xyz":[location.x,location.y,location.z]}
		if terrain!="NONE":outside_shallow.append([name,tick,terrain])
		index=(index+1)%mm.instance_count
	e.index=index
	for id in tracked[name].keys():
		var t:Dictionary=tracked[name][id]
		var lifetime:float=foot.instance_ages[id]
		var alpha:=mm.get_instance_color(id).a
		if alpha<t.alpha-.01 and t.first_fade<0:t.first_fade=tick
		t.alpha=alpha
		if mm.get_instance_transform(id).basis.x.length_squared()<.000001:
			expiries[name].append([tick-int(t.tick),lifetime,int(t.first_fade)-int(t.tick) if t.first_fade>=0 else -1])
			tracked[name].erase(id)

func save_report(tick: int,phase: String) -> void:
	var file:=FileAccess.open(out_dir.path_join("surface-observations.json"),FileAccess.WRITE)
	var result:={"tick":tick,"phase":phase,"renderer":RenderingServer.get_current_rendering_method(),
		"footprints_created":births,"footprints_completed":expiries,"unexpected_terrain_at_creation":outside_shallow,
		"time_in_terrain_ticks":terrain_counts,"actor_states_in_ticks":states,"ice_samples":ice_samples,"maximum_ice_line_age_ms":maximum_ice_age_ms,
		"early_bark":{"tick":early_press_tick,"original_distance_m":early_distance,"branch_before":early_before,"branch_after":early_after},
		"audio_player_starts_by_path":starts,"audible_player_names_by_phase":sounds_by_phase}
	file.store_string(JSON.stringify(result))
	file.close()
	report_tick=tick

func _process(delta: float) -> void:
	age+=delta
	var scene:=get_tree().current_scene
	var ctx:=get_node("/root/Context")
	if not is_instance_valid(scene) or not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.pinda):return
	if scene_number!=scene.get_instance_id():begin_scene(scene,ctx)
	var tick:=Engine.get_physics_frames()
	var status:=get_node("/root/GameStatus")
	var constants:=get_node("/root/Constants")
	var phase:String=status.game_states.keys()[status.current_game_state]
	if early_release:keypress(false);early_release=false
	var branch:Node=ctx.interactable_nodes[constants.interactable_ids.BRANCH]
	var intro:Node=ctx.sequence_intro
	if phase=="INTRO" and early_press_tick<0 and is_instance_valid(intro) and intro.sequence_state==intro.sequence_states.PEBBLE and not get_tree().paused and branch.item_state==0:
		var distance:float=ctx.chocomel.global_position.distance_to(branch.global_position)
		if distance>3.:
			early_before=branch.item_state
			early_distance=distance
			early_press_tick=tick
			keypress(true)
			early_release=true
	if early_press_tick>=0 and early_after<0 and tick>=early_press_tick+24:early_after=branch.item_state
	for name in emitters:observe_feet(name,tick,constants)
	var state:=get_node("/root/NativeState")
	if tick>=next_snapshot:
		state.refresh(scene,ctx)
		var marks:Dictionary=state.sample_marks(get_node("/root/GameObjects"))
		pairs.store_line(JSON.stringify({"tick":tick,"marks":marks,"phase":phase}))
		next_snapshot=tick+60
		for node in state.ice_nodes:
			if node.point_birth.size():
				ice_samples+=1
				maximum_ice_age_ms=maxi(maximum_ice_age_ms,Time.get_ticks_msec()-int(node.point_birth[-1]))
	if tick%6==0:
		if not sounds_by_phase.has(phase):sounds_by_phase[phase]={}
		for player in sounds:
			if not is_instance_valid(player) or not player.stream:continue
			var id:int=player.get_instance_id()
			if not player.playing:
				voices.erase(id)
				continue
			var position:float=player.get_playback_position()
			var path:=str(scene.get_path_to(player))
			if not voices.has(id) or position<float(voices[id])-.075:
				starts[path]=int(starts.get(path,0))+1
				sounds_by_phase[phase][path]=true
			voices[id]=position
	if tick-report_tick>=240 or phase=="ENDING" and tick-report_tick>=60:
		pairs.flush()
		save_report(tick,phase)
