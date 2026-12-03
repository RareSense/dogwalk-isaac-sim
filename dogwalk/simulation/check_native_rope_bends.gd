extends Node
# Record the actual obstacle pivots selected by the released rope solver.
var output:FileAccess
var last_paths:Array=[]
var previous_phase:=""
var prior_tick:=-1
func _ready()->void:
	var args:=OS.get_cmdline_user_args()
	output=FileAccess.open(args[args.find("--walk-output")+1].path_join("bends.jsonl"),FileAccess.WRITE)
	process_priority=1002
func vec(p:Vector3)->Array:return [p.x,p.y,p.z]
func _process(_dt:float)->void:
	var c:=get_node("/root/Context")
	if not is_instance_valid(c.leash) or not is_instance_valid(c.chocomel):return
	var l:Node=c.leash
	var info:=get_node("/root/GameStatus")
	var phase:String=info.game_states.keys()[info.current_game_state]
	var pivots:=[]
	for i in l.SNAPPED:
		if i>=0 and i<l.PIVOTS.size():pivots.append(str(l.PIVOTS[i].get_path()))
	var tick:=Engine.get_physics_frames()
	if pivots==last_paths and phase==previous_phase and tick-prior_tick<120:return
	var chain:=[]
	for v in l.line_3d.points:chain.append(vec(v))
	var visual:=[]
	for v in l.visual_leash_line.points:visual.append(vec(v))
	output.store_line(JSON.stringify({"tick":tick,"phase":phase,"pivots":pivots,"mechanical_points":chain,"visual_points":visual,"dog":vec(c.chocomel.global_position),"child":vec(c.pinda.global_position)}))
	output.flush()
	previous_phase=phase
	last_paths=pivots
	prior_tick=tick
