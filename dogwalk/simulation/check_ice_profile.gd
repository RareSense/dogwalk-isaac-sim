extends Node

var output_dir:String

func _ready()->void:
	var args:=OS.get_cmdline_user_args()
	output_dir=args[args.find("--walk-output")+1]
	process_priority=1020

func _process(_delta:float)->void:
	var live:=get_node("/root/NativeState")
	var ctx:=get_node("/root/Context")
	if not is_instance_valid(ctx.pinda) or not is_instance_valid(ctx.chocomel):return
	if ctx.pinda.terrain_detector.current_terrain_state!=get_node("/root/Constants").terrain_states.ICE:return
	live.refresh(get_tree().current_scene,ctx)
	var measured:=[]
	for node in live.ice_nodes:
		var line:Node=node.line_3d
		if line.points.size()<24 or line.mesh.get_surface_count()==0:continue
		var arrays:Array=line.mesh.surface_get_arrays(0)
		var colors:PackedColorArray=arrays[Mesh.ARRAY_COLOR]
		var uvs:PackedVector2Array=arrays[Mesh.ARRAY_TEX_UV]
		var normals:PackedVector3Array=arrays[Mesh.ARRAY_NORMAL]
		var coords:PackedVector3Array=arrays[Mesh.ARRAY_VERTEX]
		var rows:=[]
		for i:int in line.points.size():
			var j:int=i*3
			var c:Color=colors[j]
			rows.append({"point":get_node("/root/GameObjects").xyz(line.points[i]),"ratio":uvs[j].x,"width_m":absf(uvs[j+2].y-uvs[j].y),
				"colour":[c.r,c.g,c.b,c.a],"shader_tangent":get_node("/root/GameObjects").xyz(normals[j]),
				"center_vertex":get_node("/root/GameObjects").xyz(line.global_transform*coords[j+1])})
		measured.append({"node":str(line.get_path()),"width":line.width,"billboard_mode":line.billboard_mode,
			"surface_material":str(line.mesh.surface_get_material(0).shader.resource_path),"points":rows})
	if measured.is_empty():return
	var source:=get_node("/root/GameObjects")
	source.previous.clear()
	get_node("/root/CharacterVisuals").previous.clear()
	var pose:Dictionary=live.sample_world()
	var file:=FileAccess.open(output_dir.path_join("line-material.json"),FileAccess.WRITE)
	file.store_string(JSON.stringify({"tick":Engine.get_physics_frames(),"lines":measured,"camera":{}}))
	file.close()
	file=FileAccess.open(output_dir.path_join("line-pose.json"),FileAccess.WRITE)
	file.store_string(JSON.stringify(pose))
	file.close()
	set_process(false)
	get_tree().quit()
