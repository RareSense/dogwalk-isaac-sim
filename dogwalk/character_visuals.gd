extends Node

# The physical character capsules and the visible paper cutouts have different shapes.
var scene: Node
var pieces := {}
var joints := {}
var attachments := {}
var previous := {}

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var index := args.find("--export-characters")
	if index >= 0:
		write_geometry.call_deferred(args[index + 1])

func refresh() -> void:
	if scene == get_tree().current_scene and is_instance_valid(scene):
		return
	scene = get_tree().current_scene
	pieces.clear()
	joints.clear()
	attachments.clear()
	previous.clear()
	var ctx := get_node("/root/Context")
	for actor in {"Dog":ctx.chocomel, "Child":ctx.pinda}:
		var entity: Node3D = ctx.chocomel if actor == "Dog" else ctx.pinda
		var skeleton: Skeleton3D = entity.skeleton
		for mesh in skeleton.find_children("*", "MeshInstance3D", true, false):
			if not mesh.mesh is ArrayMesh:
				continue
			var label: String = actor + "/" + str(mesh.name).validate_node_name().replace("-","_").replace(".","_")
			if mesh.get_parent() != skeleton or not mesh.skin:
				var parent := mesh.get_parent()
				while parent != skeleton and not parent is BoneAttachment3D:
					parent = parent.get_parent()
				if not parent is BoneAttachment3D or not mesh.mesh.resource_path.begins_with("res://assets/char/"):
					continue
				attachments[label] = {"skeleton":skeleton,"bone":parent.bone_name}
				pieces[label] = mesh
				continue
			pieces[label] = mesh
			var indices: Array[int] = []
			for i in range(mesh.skin.get_bind_count()):
				var bone: int = mesh.skin.get_bind_bone(i)
				if bone < 0:
					bone = skeleton.find_bone(mesh.skin.get_bind_name(i))
				indices.append(bone)
			joints[label] = indices

func sample() -> Dictionary:
	refresh()
	var observer := get_node("/root/GameObjects")
	var ctx := get_node("/root/Context")
	var packet := {"skeletons":{}, "meshes":{}, "leash":[]}
	for name in ["Dog","Child"]:
		var skeleton: Skeleton3D = ctx.chocomel.skeleton if name == "Dog" else ctx.pinda.skeleton
		var bones := []
		for i in range(skeleton.get_bone_count()):
			bones.append(observer.affine(skeleton.get_bone_global_pose(i)))
		packet.skeletons[name] = {"m":observer.affine(skeleton.global_transform),"bones":bones}
	for label in pieces:
		var mesh: MeshInstance3D = pieces[label]
		var blends := []
		for i in range(mesh.get_blend_shape_count()):
			blends.append(mesh.get_blend_shape_value(i))
		var item := {"blends":blends,"visible":mesh.is_visible_in_tree()}
		if attachments.has(label):
			var skeleton: Skeleton3D = attachments[label].skeleton
			var local := skeleton.global_transform.affine_inverse() * mesh.global_transform
			item.transform = observer.affine(local)
			# The game collapses unused mouth and tear shapes through their bones.
			item.visible = item.visible and maxf(local.basis.x.length(), maxf(local.basis.y.length(), local.basis.z.length())) > 0.00001
		if previous.get(label) != item:
			packet.meshes[label] = item
			previous[label] = item
	if ctx.leash.visual_leash_line.is_visible_in_tree():
		for p in ctx.leash.visual_leash_line.points:
			packet.leash.append(observer.xyz(p))
	return packet

func write_geometry(filename: String) -> void:
	await get_tree().physics_frame
	refresh()
	var observer := get_node("/root/GameObjects")
	var result := {}
	for label in pieces:
		var mesh: MeshInstance3D = pieces[label]
		var surfaces := []
		for i in range(mesh.mesh.get_surface_count()):
			var array := mesh.mesh.surface_get_arrays(i)
			var surface := {"points":[],"normals":[],"uv":[],"faces":Array(array[Mesh.ARRAY_INDEX]),"morphs":[]}
			if not attachments.has(label):
				surface.joints = Array(array[Mesh.ARRAY_BONES])
				surface.weights = Array(array[Mesh.ARRAY_WEIGHTS])
			for p in array[Mesh.ARRAY_VERTEX]:
				surface.points.append(observer.xyz(p))
			for n in array[Mesh.ARRAY_NORMAL]:
				surface.normals.append(observer.xyz(n))
			for uv in array[Mesh.ARRAY_TEX_UV]:
				surface.uv.append([uv.x,uv.y])
			var mat := mesh.get_active_material(i)
			if mat is ShaderMaterial:
				var tex: Texture2D = mat.get_shader_parameter("albedo_texture")
				if tex:
					surface.texture = tex.resource_path
			for morph in mesh.mesh.surface_get_blend_shape_arrays(i):
				var deltas := []
				for v in range(morph[Mesh.ARRAY_VERTEX].size()):
					var offset: Vector3 = morph[Mesh.ARRAY_VERTEX][v]
					if mesh.mesh.blend_shape_mode == Mesh.BLEND_SHAPE_MODE_NORMALIZED:
						offset -= array[Mesh.ARRAY_VERTEX][v]
					if offset.length_squared() > .0000000001:
						deltas.append([v,offset.x,offset.y,offset.z])
				surface.morphs.append(deltas)
			surfaces.append(surface)
		if attachments.has(label):
			result[label] = {"surfaces":surfaces,"attachment":attachments[label].bone}
			continue
		var inverse_bind := []
		for i in range(mesh.skin.get_bind_count()):
			inverse_bind.append(observer.affine(mesh.skin.get_bind_pose(i)))
		result[label] = {"surfaces":surfaces,"indices":joints[label],"inverse_bind":inverse_bind}
	var file := FileAccess.open(filename, FileAccess.WRITE)
	if file == null or result.is_empty():
		get_tree().quit(2)
		return
	file.store_string(JSON.stringify({"parts":result,"initial":sample()}))
	file.close()
	print("DOGWALK_CHARACTER_MESHES ",result.keys())
	get_tree().quit()
