extends Node

# Retain the released collision ownership and authored sensor geometry independently of the USD exporter.
var frames := 0

func _ready() -> void:
	get_node('/root/Settings').auto_save = false

func vec(v: Vector3) -> Array:
	return [v.x,v.y,v.z]

func _physics_process(_delta: float) -> void:
	frames += 1
	if frames != 180: return
	var args := OS.get_cmdline_user_args()
	var file := FileAccess.open(args[args.find('--regions-out')+1],FileAccess.WRITE)
	for obj in get_tree().root.find_children('*','CollisionShape3D',true,false):
		var node := obj as CollisionShape3D
		var p := str(node.get_path())
		if not p.begins_with('/root/Game/World/') or not node.shape: continue
		var shape := node.shape
		var owner_node := node.get_parent()
		var t := node.global_transform
		var row := {'path':p,'owner_type':owner_node.get_class(),'disabled':node.disabled,'shape':shape.get_class(),
			'm':[t.basis.x.x,t.basis.y.x,t.basis.z.x,t.origin.x,t.basis.x.y,t.basis.y.y,t.basis.z.y,t.origin.y,t.basis.x.z,t.basis.y.z,t.basis.z.z,t.origin.z]}
		if shape is BoxShape3D: row.size = vec(shape.size)
		if shape is CylinderShape3D or shape is CapsuleShape3D or shape is SphereShape3D: row.radius = shape.radius
		if shape is CylinderShape3D or shape is CapsuleShape3D: row.height = shape.height
		if owner_node is Area3D and (shape is ConvexPolygonShape3D or shape is ConcavePolygonShape3D):
			var points = shape.points if shape is ConvexPolygonShape3D else shape.get_faces()
			row.points = []
			for point in points: row.points.append(vec(point))
		file.store_line(JSON.stringify(row))
	file.close()
	get_tree().quit()
