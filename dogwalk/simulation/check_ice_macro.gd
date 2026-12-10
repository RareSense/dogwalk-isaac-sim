extends Node

# Replay measured world-space vertices through the game's own line mesh and
# shader. Actors are away from the patch so only the material changes between
# the paired exposures.
var folder: String
var record: Dictionary
var view: SubViewport
var lines: Array[Node3D] = []
var frame := 0

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	folder = args[args.find("--walk-output") + 1]
	record = JSON.parse_string(FileAccess.get_file_as_string(folder.path_join("line-material.json")))
	get_node("/root/Settings").auto_save = false
	get_window().set_flag(Window.FLAG_NO_FOCUS, true)

func _process(_delta: float) -> void:
	if not get_viewport().get_camera_3d():
		return
	frame += 1
	if frame == 40:
		get_tree().paused = true
		for measured: Dictionary in record.lines:
			var original = get_node(measured.node)
			original.get_parent().set_process(false)
			var points := PackedVector3Array()
			for row: Dictionary in measured.points:
				points.append(Vector3(row.point[0], row.point[1], row.point[2]))
			original.points = points
			original.rebuild()
			original.visible = true
			var geometry: Array = original.mesh.surface_get_arrays(0)
			var vertices: PackedVector3Array = geometry[Mesh.ARRAY_VERTEX]
			var uv: PackedVector2Array = geometry[Mesh.ARRAY_TEX_UV]
			var colours: PackedColorArray = geometry[Mesh.ARRAY_COLOR]
			for i in points.size():
				var j := i * 3
				assert((original.global_transform * vertices[j + 1]).distance_to(points[i]) < 0.00001)
				assert(absf(absf(uv[j + 2].y - uv[j].y) - measured.points[i].width_m) < 0.00001)
				assert(absf(colours[j].a - measured.points[i].colour[3]) < 0.00001)
			lines.append(original)
		view = SubViewport.new()
		view.size = Vector2i(640, 360)
		view.world_3d = get_viewport().world_3d
		view.render_target_update_mode = SubViewport.UPDATE_ALWAYS
		add_child(view)
		var cam := Camera3D.new()
		view.add_child(cam)
		var samples: Array = record.lines[0].points
		var p: Array = samples[samples.size() / 2].point
		var target := Vector3(p[0], p[1], p[2])
		cam.global_position = target + Vector3(.02, .72, -.17)
		cam.look_at(target, Vector3.FORWARD)
		cam.fov = 63.
		if record.has("requested_camera"):
			var requested: Dictionary = record.requested_camera
			var m: Array = requested.m
			var basis := Basis(Vector3(m[0],m[4],m[8]), Vector3(m[1],m[5],m[9]), Vector3(m[2],m[6],m[10]))
			cam.global_transform = Transform3D(basis, Vector3(m[3],m[7],m[11]))
			cam.fov = requested.fov_y
			cam.near = requested.near
		cam.make_current()
		record.camera = {"m":get_node("/root/GameObjects").affine(cam.global_transform), "fov_y":cam.fov}
		record["optical_fixture"] = "Frozen replay of original recorded ribbon. Original line mesh and shader. Actors away from pond."
		var file := FileAccess.open(folder.path_join("line-material.json"), FileAccess.WRITE)
		file.store_string(JSON.stringify(record))
		file.close()
	if frame < 40:
		return
	RenderingServer.force_draw(false, 1. / 60.)
	var names := {48:"with", 56:"repeat", 64:"without", 72:"without-repeat"}
	if names.has(frame):
		var pixels := view.get_texture().get_image()
		if pixels == null or pixels.save_png(folder.path_join(names[frame] + ".png")) != OK:
			get_tree().quit(2)
			return
	if frame == 56:
		for line in lines:
			line.visible = false
	if frame == 72:
		get_tree().quit()
