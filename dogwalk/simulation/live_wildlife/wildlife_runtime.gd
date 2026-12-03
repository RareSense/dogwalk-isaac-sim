extends Node3D

# Observe the original controllers in the shipped pack. A test visitor supplies
# the position these controllers normally read from Chocomel.
var visitor := Vector3.ZERO
var has_visitor := false
var actors := {}
var rigs := {}
var observed_scene_id := 0

func _ready() -> void:
	if name == &"PondReplay":
		get_node("/root/Settings").auto_save = false
	process_physics_priority = -1000

func catalog(_payload: String) -> String:
	var world = get_node_or_null("/root/Game/World")
	if not world or not get_node("/root/Context").chocomel: return ""
	if observed_scene_id != world.get_instance_id():
		actors.clear()
		rigs.clear()
		observed_scene_id = world.get_instance_id()
	if actors.is_empty():
		for group in ["birds","PondFish"]:
			var root = world.get_node_or_null(group)
			if not root:return ""
			for actor in root.get_children():
				var skeletons = actor.find_children("*","Skeleton3D",true,false)
				if skeletons.size()!=1:continue
				var key = str(actor.name)
				actors[key]=actor
				rigs[key]=skeletons[0]
	var out := {}
	for key in actors:
		var v: Vector3 = actors[key].global_position
		out[key]=[v.x,-v.z,v.y]
	return JSON.stringify(out)

func set_visitor(payload: String) -> String:
	var p = JSON.parse_string(payload)
	visitor=Vector3(p[0],p[2],-p[1])
	has_visitor=true
	return "{}"

func _physics_process(_dt: float) -> void:
	if not has_visitor:return
	var dog=get_node("/root/Context").chocomel
	if dog:
		dog.set_physics_process(false)
		dog.global_position=visitor

func sample(payload: String) -> String:
	var selected = JSON.parse_string(payload)
	return JSON.stringify(sample_actors(selected))

func sample_actors(selected: Array) -> Dictionary:
	var out := {}
	for key in selected:
		var actor=actors[key]
		var rig: Skeleton3D = rigs[key]
		var visible_now: bool=actor.is_visible_in_tree()
		var state: String = ["NONE","IDLE","FLYING","WAITING"][actor.current_character_state] if actor.get("current_character_state") != null else "SWIMMING"
		var packed := PackedFloat32Array()
		if visible_now:
			for i in range(rig.get_bone_count()):
				var m: Transform3D = rig.global_transform * rig.get_bone_global_pose(i)
				packed.append_array(PackedFloat32Array([m.basis.x.x,m.basis.y.x,m.basis.z.x,m.origin.x,m.basis.x.y,m.basis.y.y,m.basis.z.y,m.origin.y,m.basis.x.z,m.basis.y.z,m.basis.z.z,m.origin.z]))
		var bones := Marshalls.raw_to_base64(packed.to_byte_array()) if not packed.is_empty() else ""
		out[key]={"state":state,"visible":visible_now,"bones":bones}
	return out

func reset_wildlife(_payload: String) -> String:
	has_visitor = false
	actors.clear()
	rigs.clear()
	get_tree().reload_current_scene()
	return "{}"
