extends Node

# Watch the original game's material each tick for a fixed-rate comparison.
var material:StandardMaterial3D
var changes := []
var previous := -1.0
var start_tick := -1
var nodes := []
var out_dir := ""

func _ready() -> void:
	var args:=OS.get_cmdline_user_args()
	out_dir=args[args.find("--walk-output")+1]
	get_node("/root/Settings").auto_save=false
	material=load("res://assets/sets/world/creek_water_surface.tres")
	process_priority=1003

func _process(_dt:float) -> void:
	var tick:=Engine.get_physics_frames()
	if not is_instance_valid(get_tree().current_scene):return
	if start_tick<0:
		start_tick=tick
		for n in get_tree().current_scene.find_children("*","MeshInstance3D",true,false):
			if "creek" in n.name.to_lower() and "water" in n.name.to_lower() and is_instance_valid(n.mesh):
				var bound:=false
				for i in n.mesh.get_surface_count():
					if n.get_active_material(i)==material:bound=true
				nodes.append({"path":str(n.get_path()),"bound_to_live_material":bound})
	var value:=material.get_uv1_offset().y
	if value!=previous:
		changes.append([tick-start_tick,value])
		previous=value
	if tick-start_tick<600:return
	var file:=FileAccess.open(out_dir.path_join("water-reference.json"),FileAccess.WRITE)
	file.store_string(JSON.stringify({"frames":tick-start_tick,"ticks_hz":Engine.physics_ticks_per_second,"meshes":nodes,
		"material":material.resource_path,"refraction":material.refraction_enabled,"refraction_scale":material.refraction_scale,
		"alpha":material.albedo_color.a,"metallic":material.metallic,"uv_changes":changes},"  "))
	get_tree().quit()
