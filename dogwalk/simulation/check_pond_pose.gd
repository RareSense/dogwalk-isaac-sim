extends Node

var folder: String

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	folder = args[args.find("--walk-output")+1]
	process_priority=1010

func _process(_delta:float)->void:
	var tick:=Engine.get_physics_frames()
	if tick!=4164:return
	var mode=get_node("/root/Constants").terrain_states
	var child:Node=get_node("/root/Context").pinda
	assert(child.terrain_detector.current_terrain_state==mode.ICE)
	get_node("/root/GameObjects").previous.clear()
	get_node("/root/CharacterVisuals").previous.clear()
	var pose:Dictionary=get_node("/root/NativeState").sample_world()
	var f:=FileAccess.open(folder.path_join("pond-pose.json"),FileAccess.WRITE)
	f.store_string(JSON.stringify(pose));f.close()
	get_tree().quit()
