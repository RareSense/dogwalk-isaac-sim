extends Node3D

var scene_id := 0
var original_transforms := {}
var previous_reactions := {}
var reaction_meshes := {}
var light_nodes := []
var light_state := {}
var trails := {}
var emitters := {}
var trail_counts := {}
var end_parts := {}
var ending_id := 0
var sent_end_shapes := false
var title_meshes := []
var sent_title_shapes := false
var emote_bubbles := []

func refresh(scene: Node,ctx: Node) -> void:
	if scene_id==scene.get_instance_id(): return
	scene_id=scene.get_instance_id()
	original_transforms.clear()
	previous_reactions.clear()
	reaction_meshes.clear()
	light_nodes.clear()
	light_state.clear()
	trails.clear()
	emitters.clear()
	trail_counts.clear()
	end_parts.clear()
	ending_id=0
	sent_end_shapes=false
	title_meshes.clear()
	emote_bubbles.clear()
	sent_title_shapes=false
	var title:=scene.get_node_or_null("World/PR-logo")
	if title: title_meshes=title.find_children("*","MeshInstance3D",true,false)
	for node in scene.find_children("*Emote*", "Node3D", true, false):
		if node.has_method("get_emote_bone"):
			emote_bubbles.append(node)
	for node in scene.find_children("*","CollisionObject3D",true,false):
		if node.has_method("animate_wiggle") or node.has_method("procedural_topple_anim"):
			original_transforms[node.get_instance_id()]=node.global_transform
	var env:=scene.get_node_or_null("World/WorldEnvironment")
	if env: light_nodes=env.find_children("*","Light3D",true,false)
	for actor in ["Dog","Child"]:
		var body: Node3D=ctx.chocomel if actor=="Dog" else ctx.pinda
		for trail in body.find_children("*","MultiMeshInstance3D",true,false):
			if not trail.get("single_piece") is MeshInstance3D: continue
			var attachment: String=str(trail.main_interaction.name)
			var emitter_key: String=actor+("_"+attachment.get_slice("-",1) if "-" in attachment else "")
			var key: String=emitter_key+("_inner" if "Inner" in str(trail.name) else "_outer")
			trails[key]=trail
			trail_counts[key]=[0,0]
			emitters[emitter_key]=trail.main_interaction.particles

func reactions(objects: Node) -> Dictionary:
	var current: Dictionary=get_node("/root/WiggleManager").wiggle_entities.duplicate()
	current.merge(get_node("/root/ToppleManager").toppled_entities)
	var visit:=previous_reactions.duplicate()
	visit.merge(current)
	var result:={}
	for owner_node in visit:
		if not is_instance_valid(owner_node): continue
		var id: int=owner_node.get_instance_id()
		if not original_transforms.has(id): continue
		var includes: Array=[]
		if not reaction_meshes.has(id):
			for mesh in owner_node.find_children("*","MeshInstance3D",true,false):
				includes.append(str(mesh.get_path()))
			reaction_meshes[id]=true
		var delta: Transform3D=owner_node.global_transform * original_transforms[id].affine_inverse()
		result[str(owner_node.get_path())]={"m":objects.affine(delta),"meshes":includes}
	previous_reactions=current
	return result

func surfaces(objects: Node) -> Dictionary:
	var result:={}
	for key in trails:
		var node: MultiMeshInstance3D=trails[key]
		var mm:=node.multimesh
		var current: int=node.last_index
		var visible:=maxi(0,mm.visible_instance_count)
		var first: int=trail_counts[key][0]
		var old_visible: int=trail_counts[key][1]
		if current==first and visible==old_visible: continue
		var changes:=[]
		var i:=first
		while i!=current:
			if i<visible:
				var tr:=node.global_transform*mm.get_instance_transform(i)
				var color:=mm.get_instance_color(i)
				changes.append([i,objects.affine(tr),color.r,color.a])
			i=(i+1)%mm.instance_count
		var size: Vector2=mm.mesh.size
		result[key]={"visible":visible,"size":[size.x,size.y],"changes":changes}
		trail_counts[key]=[current,visible]
	return result

func lighting(objects: Node) -> Array:
	var rows:=[]
	for light in light_nodes:
		var row:={"key":str(light.get_path()),"name":str(light.name),"type":light.get_class(),
			"energy":light.light_energy if light.is_visible_in_tree() else 0.,
			"negative":light.light_negative,"shadow":light.shadow_enabled,
			"rgb":[light.light_color.r,light.light_color.g,light.light_color.b],"m":objects.affine(light.global_transform)}
		if light is SpotLight3D:
			row.angle=light.spot_angle
			row.range_m=light.spot_range
		if light is OmniLight3D:row.range_m=light.omni_range
		if light_state.get(row.key)!=row:
			light_state[row.key]=row
			rows.append(row)
	return rows

func ending(objects: Node,ctx: Node) -> Dictionary:
	var sequence: Node=ctx.sequence_ending
	if not is_instance_valid(sequence) or not is_instance_valid(sequence.pinda_camera_prop):
		end_parts.clear()
		ending_id=0
		sent_end_shapes=false
		return {}
	var output:={}
	if ending_id!=sequence.get_instance_id():
		ending_id=sequence.get_instance_id()
		end_parts.clear()
		sent_end_shapes=false
		var groups={"pinda_camera":sequence.pinda_camera_prop,"treat":sequence.treat_prop,"leash_handle":sequence.leash_handle_prop}
		for label in groups:
			var model: Node3D=groups[label]
			if not is_instance_valid(model): continue
			for mesh in model.find_children("GEO-*","MeshInstance3D",true,false):
				if not mesh.mesh is ArrayMesh: continue
				var name_key: String=str(mesh.name).replace("-","_").replace(".","_")
				end_parts[label+"/"+name_key]=mesh
	for key in end_parts:
		var mesh: MeshInstance3D=end_parts[key]
		var frame:={"m":objects.affine(mesh.global_transform),"visible":mesh.is_visible_in_tree()}
		if mesh.skin:
			var rig:=mesh.get_node_or_null(mesh.skeleton) as Skeleton3D
			if rig:
				frame.m=objects.affine(rig.global_transform)
				var bones:=[]
				for i in mesh.skin.get_bind_count():
					var index:=mesh.skin.get_bind_bone(i)
					if index<0:index=rig.find_bone(mesh.skin.get_bind_name(i))
					bones.append(objects.affine(rig.get_bone_global_pose(index)*mesh.skin.get_bind_pose(i)))
				frame.bones=bones
		if not sent_end_shapes:frame.surfaces=objects.mesh_geometry(mesh)
		output[key]=frame
	sent_end_shapes=true
	return output

func title_state(objects: Node) -> Dictionary:
	var parts:={}
	for mesh in title_meshes:
		if not is_instance_valid(mesh):continue
		var entry:={"m":objects.affine(mesh.global_transform),"visible":mesh.is_visible_in_tree()}
		if mesh.skin:
			var rig:=mesh.get_node(mesh.skeleton) as Skeleton3D
			entry.m=objects.affine(rig.global_transform)
			var bones:=[]
			for i in mesh.skin.get_bind_count():
				var bone: int=mesh.skin.get_bind_bone(i)
				if bone<0:bone=rig.find_bone(mesh.skin.get_bind_name(i))
				bones.append(objects.affine(rig.get_bone_global_pose(bone)*mesh.skin.get_bind_pose(i)))
			entry.bones=bones
		if not sent_title_shapes:
			entry.surfaces=objects.mesh_geometry(mesh)
			for i in entry.surfaces.size():
				var mat: Material=mesh.get_active_material(i)
				entry.surfaces[i].material=mat.resource_path.get_file().get_basename()
		parts[str(mesh.name)]=entry
	if not parts.is_empty():sent_title_shapes=true
	return parts

func visible_emotes(scene: Node, objects: Node) -> Dictionary:
	var result := {}
	for bubble in emote_bubbles:
		if not is_instance_valid(bubble) or not bubble.is_visible_in_tree():continue
		var bone: BoneAttachment3D=bubble.get_emote_bone(bubble.current_anim_emote_state)
		if not is_instance_valid(bone) or not bone.is_visible_in_tree():continue
		var mesh := bone.get_child(0) as MeshInstance3D
		if not mesh or not mesh.is_visible_in_tree():continue
		var material := mesh.get_active_material(0) as ShaderMaterial
		if not material:continue
		var texture := material.get_shader_parameter("albedo_texture") as Texture2D
		if not texture:continue
		var path:=texture.resource_path.trim_prefix("res://assets/props/")
		# Each cue is a four-vertex paper card. The release selects its animation
		# frame, bone attachment and facing on every game tick.
		var key:=str(scene.get_path_to(mesh))
		result[key]={"m":objects.affine(mesh.global_transform),"surface":objects.mesh_geometry(mesh)[0],"texture":path}
	return result

func sample(scene: Node,ctx: Node,objects: Node) -> Dictionary:
	refresh(scene,ctx)
	var spray:={}
	for key in emitters:
		var gpu: GPUParticles3D=emitters[key]
		spray[key]={"m":objects.affine(gpu.global_transform),"rate":gpu.amount_ratio if gpu.emitting else 0.,
			"amount":gpu.amount,"lifetime":gpu.lifetime,"size":gpu.draw_pass_1.size.x}
	return {"reactions":reactions(objects),"lights":lighting(objects),"trails":surfaces(objects),
		"spray":spray,"ending":ending(objects,ctx),"title":title_state(objects),"emotes":visible_emotes(scene,objects)}

