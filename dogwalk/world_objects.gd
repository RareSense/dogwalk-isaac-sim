extends Node

# Read the displayed meshes after DOGWALK has animated them. A character's hand
# and the snowman's attachment points can both move relative to the item root.
const GROUPS := ["branch", "tennis_ball", "traffic_cone", "shovel", "gate", "snowman"]
const ITEMS := ["branch", "tennis_ball", "traffic_cone", "shovel"]
var scene: Node
var objects := {}
var meshes := {}
var bind_indices := {}
var previous := {}

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var at := args.find("--export-object-geometry")
	if at >= 0:
		export_geometry.call_deferred(args[at + 1])

func refresh() -> void:
	if scene == get_tree().current_scene and is_instance_valid(scene):
		return
	scene = get_tree().current_scene
	objects.clear()
	meshes.clear()
	bind_indices.clear()
	previous.clear()
	var context := get_node("/root/Context")
	var ids: Dictionary = get_node("/root/Constants").interactable_ids
	for group in GROUPS:
		var object: Node3D = context.interactable_nodes[ids[group.to_upper()]]
		objects[group] = object
		var skeleton: Skeleton3D = object.skeleton
		var visible_parts := skeleton.find_children("GEO-*", "MeshInstance3D", true, false)
		visible_parts.append_array(object.find_children("GEO-*", "MeshInstance3D", false, false))
		for mesh in visible_parts:
			var key: String = group + "/" + str(mesh.name).replace("-", "_").replace(".", "_")
			meshes[key] = mesh
			if mesh.skin:
				var indices: Array[int] = []
				for i in range(mesh.skin.get_bind_count()):
					var bone: int = mesh.skin.get_bind_bone(i)
					if bone < 0:
						bone = skeleton.find_bone(mesh.skin.get_bind_name(i))
					assert(bone >= 0)
					indices.append(bone)
				bind_indices[key] = indices

func affine(t: Transform3D) -> Array:
	return [t.basis.x.x,t.basis.y.x,t.basis.z.x,t.origin.x,
		t.basis.x.y,t.basis.y.y,t.basis.z.y,t.origin.y,
		t.basis.x.z,t.basis.y.z,t.basis.z.z,t.origin.z]

func xyz(v: Vector3) -> Array:
	return [v.x, v.y, v.z]

func mesh_geometry(mesh: MeshInstance3D) -> Array:
	var surfaces := []
	for i in range(mesh.mesh.get_surface_count()):
		var arrays := mesh.mesh.surface_get_arrays(i)
		var data := {"points": [], "normals": [], "uv": [], "faces": Array(arrays[Mesh.ARRAY_INDEX])}
		for p in arrays[Mesh.ARRAY_VERTEX]:
			data.points.append(xyz(p))
		for n in arrays[Mesh.ARRAY_NORMAL]:
			data.normals.append(xyz(n))
		for uv in arrays[Mesh.ARRAY_TEX_UV]:
			data.uv.append([uv.x, uv.y])
		if mesh.skin and arrays[Mesh.ARRAY_BONES] != null:
			data.joints = Array(arrays[Mesh.ARRAY_BONES])
			data.weights = Array(arrays[Mesh.ARRAY_WEIGHTS])
		surfaces.append(data)
	return surfaces

func export_geometry(path: String) -> void:
	await get_tree().physics_frame
	refresh()
	var parts := {}
	for key in meshes:
		parts[key] = mesh_geometry(meshes[key])
	var file := FileAccess.open(path, FileAccess.WRITE)
	if not file:
		get_tree().quit(5)
		return
	file.store_string(JSON.stringify({"version":ProjectSettings.get_setting("application/config/version"),
		"parts":parts, "initial":sample()}))
	file.close()
	print("DOGWALK_OBJECT_MESHES ", parts.size())
	get_tree().quit()

func sample() -> Dictionary:
	refresh()
	var frame := {"parts":{}, "items":{}, "phase":""}
	var status := get_node("/root/GameStatus")
	frame.phase = status.game_states.keys()[status.current_game_state]
	for name in ITEMS:
		frame.items[name] = objects[name].item_state
	var gate: Node = objects.gate
	frame.gate = [not gate.closed_gate_collision.disabled, not gate.open_gate_collision.disabled, status.gate_opened]
	# The released gate sequence's step while it runs (sequence_gate.gd sequence_states), else "".
	var sequence = get_node("/root/Context").sequence_gate
	frame.gate_beat = sequence.sequence_states.keys()[sequence.current_sequence_state] \
		if is_instance_valid(sequence) and sequence.active_sequence else ""
	if previous.is_empty():
		var box: CollisionShape3D = gate.closed_gate_collision
		var t := box.global_transform
		var dim: Vector3 = box.shape.size
		var edges: Array[Vector3] = [t.basis.x * dim.x, t.basis.y * dim.y, t.basis.z * dim.z]
		edges.sort_custom(func(a: Vector3,b: Vector3): return absf(a.normalized().y) > absf(b.normalized().y))
		var upright: Vector3 = edges.pop_front()
		edges.sort_custom(func(a: Vector3,b: Vector3): return a.length() < b.length())
		var normal := edges[0].normalized()
		var across := edges[1].normalized()
		var rays := []
		for offset in [-.23, 0., .23]:
			var center: Vector3 = t.origin + across * offset - Vector3.UP * (absf(upright.y) / 2. - .17)
			rays.append([xyz(center - .45 * normal), xyz(normal)])
		frame.gate_rays = rays
	for key in meshes:
		var mesh: MeshInstance3D = meshes[key]
		var t := mesh.global_transform
		var bones: Array = []
		if key in bind_indices:
			var skeleton: Skeleton3D = objects[key.get_slice("/",0)].skeleton
			t = skeleton.global_transform
			var indices: Array = bind_indices[key]
			for i in range(indices.size()):
				bones.append(affine(skeleton.get_bone_global_pose(indices[i]) * mesh.skin.get_bind_pose(i)))
		var entry := {"m": affine(t), "visible": mesh.is_visible_in_tree()}
		if not bones.is_empty():
			entry.bones = bones
		if previous.get(key) != entry:
			frame.parts[key] = entry
			previous[key] = entry
	return frame
