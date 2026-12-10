extends Node

var output: FileAccess
var scenario: String
var target_step: String
var stage := "approach"
var started := 0
var prior := []
var pivot := Vector2.ZERO
var outward := Vector2.ZERO
var interrupted := false
var events := []
var grids := {}
var reverse_leg := 0
var return_points := [Vector2(40.45,29.33),Vector2(38.7,30.8),Vector2(40.45,29.33),Vector2(42.3,27.8)]
var active_ticks := 0

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var folder: String = args[args.find("--walk-output")+1]
	scenario = args[args.find("--gate-scenario")+1]
	target_step = "INSPECT_GATE" if scenario=="early" else "INSPECT_POLE"
	output = FileAccess.open(folder.path_join("gate-events.jsonl"), FileAccess.WRITE)
	process_priority = 850

# Cast across the released collision volume at dog and child heights, from both sides.
func sample_passage(gate: Node, state_name: String) -> void:
	if grids.has(state_name):return
	var box: CollisionShape3D = gate.closed_gate_collision
	var t := box.global_transform
	var size_: Vector3 = box.shape.size
	var axes: Array[Vector3]=[t.basis.x*size_.x,t.basis.y*size_.y,t.basis.z*size_.z]
	axes.sort_custom(func(a:Vector3,b:Vector3):return absf(a.normalized().y)>absf(b.normalized().y))
	var upright: Vector3=axes.pop_front()
	axes.sort_custom(func(a:Vector3,b:Vector3):return a.length()<b.length())
	var normal:=axes[0].normalized()
	var across:=axes[1].normalized()
	var space:=box.get_world_3d().direct_space_state
	var data: Array=[]
	var objects:=get_node("/root/GameObjects")
	for sign_ in [-1.,1.]:
		for level in [.12,.35,.65,.90,1.15]:
			for index in range(-6,7):
				var middle: Vector3=t.origin+across*index*.16+Vector3.UP*(level-absf(upright.y)/2.)
				var direction: Vector3=normal*sign_
				var origin: Vector3=middle-direction*.70
				var ray:=PhysicsRayQueryParameters3D.create(origin,middle+direction*.70,gate.collision_layer)
				var ignored: Array[RID]=[]
				var item: Dictionary={"from":objects.xyz(origin),"dir":objects.xyz(direction),"shape":"","distance":null}
				for _skip in range(16):
					ray.exclude=ignored
					var hit:=space.intersect_ray(ray)
					if hit.is_empty():break
					if hit.collider==gate:
						var owner_id: int=gate.shape_find_owner(hit.shape)
						item.shape=str(gate.shape_owner_get_owner(owner_id).name)
						item.distance=origin.distance_to(hit.position)
						break
					ignored.append(hit.rid)
				data.append(item)
	grids[state_name]=data

func _process(_dt: float) -> void:
	var ctx := get_node("/root/Context")
	var walk := get_node("/root/WalkingTest")
	if not is_instance_valid(ctx.pinda) or not is_instance_valid(ctx.gate):return
	var gate: Node = ctx.gate
	var seq: Node = ctx.sequence_gate if is_instance_valid(ctx.sequence_gate) else null
	var status := get_node("/root/GameStatus")
	if status.current_game_state != status.game_states.GAMEPLAY:return
	var tick:=Engine.get_physics_frames()
	var active: bool = is_instance_valid(seq) and seq.active_sequence
	var name_: String = str(seq.sequence_states.keys()[seq.current_sequence_state]) if is_instance_valid(seq) else "gone"
	var opened: bool = status.gate_opened
	var dog: Vector2 = walk.flat(ctx.chocomel.global_position)
	var child: Vector2 = walk.flat(ctx.pinda.global_position)
	var gate_pos: Vector2 = walk.flat(gate.global_position)
	if stage=="approach" and active:sample_passage(gate,"closed")
	if stage=="return" and opened and walk.fence_pass>=1:sample_passage(gate,"open")
	var state := [stage,active,name_,opened,gate.closed_gate_collision.disabled,gate.open_gate_collision.disabled]
	if state!=prior:
		prior=state.duplicate()
		var audio := []
		for actor in [ctx.pinda,ctx.chocomel,gate]:
			for player in actor.find_children("*","AudioStreamPlayer3D",true,false):
				if player.playing and player.stream:audio.append([str(actor.get_path_to(player)),player.stream.resource_path])
		var hints := []
		if not opened:
			for spot in gate.interest_points:
				if is_instance_valid(spot) and spot.monitorable:hints.append(str(spot.name))
		output.store_line(JSON.stringify({"tick":tick,"event":state,"dog":[dog.x,dog.y],"pinda":[child.x,child.y],"child_animation":str(ctx.pinda.current_animation_state),"active_spots":hints,"playing_sounds":audio}))
		output.flush()
	if stage=="approach":
		if not active or name_!=target_step:
			active_ticks=0
			return
		active_ticks+=1
		if active_ticks<3:return
		walk.set_process(false)
		started=tick
		outward=(walk.flat(gate.gate_inspection_spot.global_position)-gate_pos).normalized()
		pivot=walk.flat(gate.gate_inspection_spot.global_position)+outward*8.
		stage="walk away"
	elif stage=="walk away":
		walk.walk_to(pivot,.5)
		if not active and not opened:interrupted=true
		if tick-started>=390:
			walk.steer(Vector2.ZERO)
			walk.set_process(true)
			stage="return"
	elif stage=="return":
		if opened and walk.fence_pass>=3:
			walk.set_process(false)
			stage="revisit"
		elif tick-started>14000:
			walk.terminal(false,"No completed return to the interrupted gate")
	elif stage=="revisit":
		if not opened or active:
			walk.terminal(false,"Completed gate sequence restarted during revisit")
			return
		var target:Vector2=return_points[reverse_leg]
		if dog.distance_to(target)>.42:
			walk.steer((target-dog).normalized()*.74)
		else:
			reverse_leg+=1
			if reverse_leg==return_points.size():
				walk.steer(Vector2.ZERO)
				var ok:bool=interrupted and gate.closed_gate_collision.disabled and not gate.open_gate_collision.disabled and grids.size()==2
				var result:={"success":ok,"scenario":scenario,"interrupted":interrupted,"completed_crossings":walk.fence_pass,
					"revisit_waypoints":reverse_leg,"closed_shape_disabled":gate.closed_gate_collision.disabled,"open_shape_enabled":not gate.open_gate_collision.disabled}
				FileAccess.open(walk.out_dir.path_join("gate-recovery.json"),FileAccess.WRITE).store_string(JSON.stringify(result))
				FileAccess.open(walk.out_dir.path_join("gate-grids.json"),FileAccess.WRITE).store_string(JSON.stringify(grids))
				output.close()
				set_process(false)
				walk.terminal(ok,"Interrupted both approaches, crossed back and returned through the opened gate")
		if tick-started>14000:walk.terminal(false,"Timed out during open gate revisit")
