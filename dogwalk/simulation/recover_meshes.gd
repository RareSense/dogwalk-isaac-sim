extends Node
# Copy source geometry for release placements that differ from the published glTF revision.
func _ready() -> void:
	recover.call_deferred()
func recover() -> void:
	var args := OS.get_cmdline_user_args()
	var dir: String = args[args.find("--inventory-out")+1]
	var records := {}
	for path in JSON.parse_string(FileAccess.get_file_as_string(dir.path_join("recover-paths.json"))):
		var node := get_node(str(path)) as MeshInstance3D
		var trans := node.global_transform
		var values := [trans.basis.x.x,trans.basis.y.x,trans.basis.z.x,trans.origin.x,trans.basis.x.y,trans.basis.y.y,trans.basis.z.y,trans.origin.y,trans.basis.x.z,trans.basis.y.z,trans.basis.z.z,trans.origin.z]
		var surfaces := []
		for i in range(node.mesh.get_surface_count()):
			var arr := node.mesh.surface_get_arrays(i)
			var m := node.get_active_material(i) as ShaderMaterial
			var surface := {"points":[],"normals":[],"uv":[],"faces":Array(arr[Mesh.ARRAY_INDEX]),"material":m.resource_path if m else ""}
			for v in arr[Mesh.ARRAY_VERTEX]: surface.points.append([v.x,v.y,v.z])
			for n in arr[Mesh.ARRAY_NORMAL]: surface.normals.append([n.x,n.y,n.z])
			for uv in arr[Mesh.ARRAY_TEX_UV]: surface.uv.append([uv.x,uv.y])
			if m:
				var tex = m.get_shader_parameter("albedo_texture")
				if tex is Texture2D:
					surface.texture = tex.resource_path
					var im: Image = tex.get_image()
					if im != null and not im.is_empty():
						if im.is_compressed(): im.decompress()
						im.save_png(dir.path_join(tex.resource_path.get_file()))
			surfaces.append(surface)
		records[path] = {"transform":values,"source":node.mesh.resource_path.split("::")[0].trim_prefix("res://"),"surfaces":surfaces}
	FileAccess.open(dir.path_join("release-recovered.json"),FileAccess.WRITE).store_string(JSON.stringify(records))
	get_tree().quit()
