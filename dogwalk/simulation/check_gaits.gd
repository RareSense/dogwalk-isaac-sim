extends Node

# Begin in free control after playing the retail intro. All motion, including
# the reversal and final deceleration, is the game's ordinary stick input.
const PHASES := [
	["settle", Vector2.ZERO, 60],
	["walk", Vector2(-.12, .60), 96],
	["trot", Vector2(-.16, .80), 92],
	["run", Vector2(-.20, .98), 80],
	["left turn", Vector2(-.98, -.20), 36],
	["reverse", Vector2(.98, .20), 60],
	["brake", Vector2.ZERO, 120],
]
var folder: String
var trace: FileAccess
var poses: FileAccess
var step := 0
var phase_frame := 0
var index := 0
var started := false

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	folder = args[args.find("--walk-output") + 1]
	trace = FileAccess.open(folder.path_join("gaits.jsonl"), FileAccess.WRITE)
	poses = FileAccess.open(folder.path_join("gait-poses.jsonl"), FileAccess.WRITE)
	process_priority = 1010

func _process(_delta: float) -> void:
	var walk := get_node("/root/WalkingTest")
	if not started:
		if walk.stage != "free control":
			return
		walk.set_process(false)
		started = true
	var ctx := get_node("/root/Context")
	var dog: Node = ctx.chocomel
	var objects := get_node("/root/GameObjects")
	var phase: Array = PHASES[index]
	if phase_frame == 0:
		walk.steer(phase[1])
	var state: String = dog.character_states.keys()[dog.current_character_state]
	var foot: Node = dog.footstep_fx
	var ground: String = get_node("/root/Constants").terrain_states.keys()[dog.terrain_detector.current_terrain_state]
	var shape: CollisionShape3D = dog.get_node("CollisionShape")
	var row := {"step":step, "tick":Engine.get_physics_frames(), "phase":phase[0], "phase_frame":phase_frame,
		"position":objects.xyz(dog.global_position), "shape":objects.xyz(shape.global_position), "velocity":objects.xyz(dog.velocity),
		"direction":objects.xyz(dog.current_direction), "gait":dog.movement_types.keys()[dog.current_movement_type],
		"state":state, "animation":str(dog.current_animation_state), "terrain":ground, "foot_counter":foot.swizzle_index}
	trace.store_line(JSON.stringify(row))
	if step % 24 == 0 or phase_frame == phase[2] - 1:
		if step == 0: objects.previous.clear()
		var snapshot: Dictionary = get_node("/root/NativeState").sample_world()
		poses.store_line(JSON.stringify({"step":step, "frame":snapshot}))
	step += 1
	phase_frame += 1
	if phase_frame < phase[2]:
		return
	phase_frame = 0
	index += 1
	if index == PHASES.size():
		trace.close()
		poses.close()
		walk.terminal(true, "Finished gait and braking inputs")
