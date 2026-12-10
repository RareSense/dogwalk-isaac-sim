extends Node
## Reference measurement: every collision shape the release's running game uses, as Godot built it.
##
## Attach with `--measure` (release_boot.gd) together with `--walking-test`. At free control (the whole level is
## loaded), this script walks the scene tree and writes one line per CollisionShape3D to
## `<walk-output>/collisions.jsonl`: its node path, its body's path, class, collision layer and mask, whether it is
## disabled, its global transform, and its shape: the class and the shape's own data (a convex hull's points as the
## importer computed them, a concave mesh's face count, a box's size, a cylinder's or capsule's radius and height,
## a sphere's radius). Then it ends the walking test. Nothing in the game is changed.
##
## MAP-03 (checklist limit M2, collision roles exact): the native stage must collide with these shapes. Convex hulls in
## particular are simplified by Godot's importer (create_convex_collision(true, true)), so the stage needs these
## points, not a hull PhysX computes from the source mesh.

var walk: Node
var trace: FileAccess
var done := false


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var folder: String = args[args.find("--walk-output") + 1]
	trace = FileAccess.open(folder.path_join("collisions.jsonl"), FileAccess.WRITE)
	process_physics_priority = 1010


func _physics_process(_delta: float) -> void:
	if done:
		return
	walk = get_node_or_null("/root/WalkingTest")
	if walk == null or walk.stage != "free control":
		return
	done = true
	var count := 0
	for node in get_tree().root.find_children("*", "CollisionShape3D", true, false):
		trace.store_line(JSON.stringify(describe(node)))
		count += 1
	trace.close()
	walk.terminal(true, "Collision reference: %d shapes" % count)


func flat(t: Transform3D) -> Array:
	return [t.basis.x.x, t.basis.y.x, t.basis.z.x, t.origin.x,
		t.basis.x.y, t.basis.y.y, t.basis.z.y, t.origin.y,
		t.basis.x.z, t.basis.y.z, t.basis.z.z, t.origin.z]


func describe(node: CollisionShape3D) -> Dictionary:
	var body = node.get_parent()
	var row := {"path": str(node.get_path()), "body": str(body.get_path()) if body else "",
		"body_class": body.get_class() if body else "", "disabled": node.disabled,
		"transform": flat(node.global_transform)}
	if body is CollisionObject3D:
		row["layer"] = body.collision_layer
		row["mask"] = body.collision_mask
	var shape: Shape3D = node.shape
	if shape == null:
		row["shape"] = ""
		return row
	row["shape"] = shape.get_class()
	if shape is ConvexPolygonShape3D:
		var points := []
		for p in shape.points:
			points.append([p.x, p.y, p.z])
		row["points"] = points
	elif shape is ConcavePolygonShape3D:
		row["faces"] = shape.get_faces().size() / 3
		row["backface_collision"] = shape.backface_collision
	elif shape is BoxShape3D:
		row["size"] = [shape.size.x, shape.size.y, shape.size.z]
	elif shape is CylinderShape3D:
		row["radius"] = shape.radius
		row["height"] = shape.height
	elif shape is CapsuleShape3D:
		row["radius"] = shape.radius
		row["height"] = shape.height
	elif shape is SphereShape3D:
		row["radius"] = shape.radius
	return row
