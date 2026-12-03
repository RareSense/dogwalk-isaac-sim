extends Node

# Read the released scene tree independently of the USD exporter. Later-spawned
# nodes are observed as well, including the items introduced by the ending.
var directory: String
var census: FileAccess
var poses: FileAccess
var seen := {}
var new_nodes: Array = []
var geometry := {}
var extras := {}
var meshes := {}
var ticks := 0
var started := false
var observing_story := false
var census_only := false

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	directory = args[args.find("--inventory-out") + 1]
	observing_story = args.has("--check-quests")
	census_only = args.has("--census-only")
	census = FileAccess.open(directory.path_join("release-nodes.jsonl"), FileAccess.WRITE)
	poses = FileAccess.open(directory.path_join("release-poses.jsonl"), FileAccess.WRITE)
	get_node("/root/Settings").auto_save = false
	get_tree().node_added.connect(track_new_node)
	if census_only: start_census.call_deferred()

func start_census() -> void:
	for node in get_tree().root.find_children("*","",true,false): record(node,true)
	started = true

func track_new_node(node: Node) -> void:
	if started: new_nodes.append(weakref(node))

func vec(v: Vector3) -> Array:
	return [v.x,v.y,v.z]

func mat(t: Transform3D) -> Array:
	return [t.basis.x.x,t.basis.y.x,t.basis.z.x,t.origin.x,t.basis.x.y,t.basis.y.y,t.basis.z.y,t.origin.y,t.basis.x.z,t.basis.y.z,t.basis.z.z,t.origin.z]

func record(node: Node, initial: bool) -> void:
	if not is_instance_valid(node) or not node.is_inside_tree():
		return
	var path := str(node.get_path())
	if seen.has(path) or not (path.begins_with("/root/Game/") or path.begins_with("/root/Sequence") or "/PR-pinda_camera" in path or "/PR-treat" in path):
		return
	seen[path] = true
	var row := {"path":path,"type":node.get_class(),"initial":initial}
	if node.scene_file_path:
		row.scene = node.scene_file_path
	if node is Node3D:
		row.visible = node.is_visible_in_tree()
	if node is MeshInstance3D and node.mesh:
		row.mesh = node.mesh.resource_path
		row.surfaces = node.mesh.get_surface_count()
		var bounds: AABB = node.global_transform * node.get_aabb()
		row.bounds_game = vec(bounds.position) + vec(bounds.end)
	if node is CollisionShape3D and node.shape:
		row.shape = node.shape.get_class()
		row.disabled = node.disabled
	census.store_line(JSON.stringify(row))
	if census_only or not initial or not node is MeshInstance3D or not node.mesh is ArrayMesh:
		return
	var group := ""
	if "/birds/" in path:
		group = "birds/" + path.split("/birds/")[1].get_slice("/",0)
	elif "/PondFish/" in path:
		group = "fish/" + path.split("/PondFish/")[1].get_slice("/",0)
	elif "/Player/Leash/PR-leash_handle/" in path:
		group = "accessories/LeashHandle"
	if group.is_empty():
		return
	var surface_source: String = node.mesh.resource_path
	var spec := {"resource":surface_source,"name":str(node.name),"group":group}
	var skeleton := node.get_node_or_null(node.skeleton) as Skeleton3D
	if node.skin and skeleton:
		var indices: Array[int] = []
		for i in range(node.skin.get_bind_count()):
			var bone: int = node.skin.get_bind_bone(i)
			if bone < 0: bone = skeleton.find_bone(node.skin.get_bind_name(i))
			indices.append(bone)
		spec.bones = indices
		spec.skin = []
		for i in range(node.skin.get_bind_count()):
			spec.skin.append(mat(node.skin.get_bind_pose(i)))
		meshes[path] = [node, skeleton]
	else:
		meshes[path] = [node,null]
	extras[path] = spec
	if geometry.has(surface_source):
		return
	var surfaces := []
	for i in range(node.mesh.get_surface_count()):
		var arr: Array = node.mesh.surface_get_arrays(i)
		var surf := {"points":[],"normals":[],"uv":[],"faces":Array(arr[Mesh.ARRAY_INDEX])}
		for v in arr[Mesh.ARRAY_VERTEX]: surf.points.append(vec(v))
		for v in arr[Mesh.ARRAY_NORMAL]: surf.normals.append(vec(v))
		if arr[Mesh.ARRAY_TEX_UV] != null:
			for v in arr[Mesh.ARRAY_TEX_UV]: surf.uv.append([v.x,v.y])
		if arr[Mesh.ARRAY_BONES] != null:
			surf.joints = Array(arr[Mesh.ARRAY_BONES])
			surf.weights = Array(arr[Mesh.ARRAY_WEIGHTS])
		surfaces.append(surf)
	geometry[surface_source] = surfaces

func frame() -> void:
	var skeletons := {}
	var transforms := {}
	for path in meshes:
		var node: MeshInstance3D = meshes[path][0]
		var skel: Skeleton3D = meshes[path][1]
		if not is_instance_valid(node): continue
		if skel:
			var skey := str(skel.get_path())
			if not skeletons.has(skey):
				var bones := []
				for i in range(skel.get_bone_count()): bones.append(mat(skel.global_transform * skel.get_bone_global_pose(i)))
				skeletons[skey] = bones
			extras[path].skeleton = skey
		else:
			transforms[path] = mat(node.global_transform)
	poses.store_line(JSON.stringify({"tick":(ticks-840)*4,"skeletons":skeletons,"transforms":transforms}))

func _physics_process(_dt: float) -> void:
	ticks += 1
	if ticks == 840 and not started: start_census()
	if started and not new_nodes.is_empty():
		for ref in new_nodes:
			var node = ref.get_ref()
			if node: record(node,false)
		new_nodes.clear()
	if not census_only and ticks >= 840 and ticks <= 1320 and (ticks-840)%4==0:
		frame()
	if not census_only and ticks == 1320:
		poses.close()
		FileAccess.open(directory.path_join("release-extra-meshes.json"), FileAccess.WRITE).store_string(JSON.stringify({"parts":extras,"geometry":geometry}))
		print("DOGWALK INVENTORY ",seen.size()," paths and ",extras.size()," additional wildlife/accessory parts")
		if not observing_story: get_tree().quit()
	if ticks%120==0: census.flush()
