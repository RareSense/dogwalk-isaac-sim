extends Node
## Reference measurement: how the released leash pulls Pinda.
##
## Attach with `--measure` (release_boot.gd) together with `--walking-test`. The walking test
## plays the opening with ordinary inputs. Once it reaches free control, this script takes the
## stick and plays a fixed input protocol, logging one row per physics tick to
## `<walk-output>/leash.jsonl`. Nothing here moves a character or changes game state directly:
## the release's own controllers decide everything, as in the walking test.
##
## The first line is a header with the release's leash constants. Every later line is a sample.
## `leash_reference.py` launches the game and summarises the trace.

## Default run direction (world x, z stick axes): the walking test's west leg, which runs clear
## for 18 m from the free-control start. Override with `--leash-axes x,z`.
const DEFAULT_AXES := Vector2(-1.0, -0.25)
## [label, stick-axis multiplier of the run direction, physics ticks]. "walk back" is a slow walk
## (0.70 deflection; the release's stick dead zone is 0.5) along the opposite direction.
const PROTOCOL := [
	["settle", 0.0, 90],
	["run away", 1.0, 240],
	["hold still", 0.0, 180],
	["walk back", -0.70, 180],
	["rest", 0.0, 120],
]

var walk: Node
var ctx: Node
var constants: Node
var trace: FileAccess
var axes := DEFAULT_AXES
var phase_index := 0
var phase_tick := 0
var started := false


func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var folder: String = args[args.find("--walk-output") + 1]
	var at := args.find("--leash-axes")
	if at >= 0:
		var parts: PackedStringArray = args[at + 1].split(",")
		axes = Vector2(float(parts[0]), float(parts[1]))
	axes = axes.normalized()
	trace = FileAccess.open(folder.path_join("leash.jsonl"), FileAccess.WRITE)
	# Sample after the characters, leash and camera have run for this tick.
	process_physics_priority = 1010


func _physics_process(_delta: float) -> void:
	if not started:
		walk = get_node_or_null("/root/WalkingTest")
		if walk == null or walk.stage != "free control":
			return
		walk.set_process(false)  # this script owns the stick from here on
		ctx = get_node("/root/Context")
		constants = get_node("/root/Constants")
		started = true
		trace.store_line(JSON.stringify({"header": header()}))
	var phase: Array = PROTOCOL[phase_index]
	if phase_tick == 0:
		walk.steer(axes * float(phase[1]))
	trace.store_line(JSON.stringify(sample(phase[0])))
	phase_tick += 1
	if phase_tick < phase[2]:
		return
	phase_tick = 0
	phase_index += 1
	if phase_index == PROTOCOL.size():
		trace.close()
		walk.terminal(true, "Leash reference protocol finished")


## The release's leash constants, read from the running game rather than copied from source.
func header() -> Dictionary:
	var pinda: Node = ctx.pinda
	var player: Node = ctx.player
	return {
		"maximum_leash_length_m": player.maxmimum_leash_length,
		"leash_locking_threshold_m": player.leash_locking_threshold,
		"dragging_distance_m": pinda.dragging_distance,
		"catching_up_distance_m": player.catching_up_distance,
		"ground_pull_thresholds": pinda.ground_pull_thresholds,
		"physics_ticks_per_second": Engine.physics_ticks_per_second,
		"engine": Engine.get_version_info().string,
		"run_axes": [axes.x, axes.y],
		"protocol": PROTOCOL.map(func(p): return [p[0], [axes.x * p[1], axes.y * p[1]], p[2]]),
	}


func sample(phase: String) -> Dictionary:
	var dog: Node = ctx.chocomel
	var pinda: Node = ctx.pinda
	return {
		"tick": Engine.get_physics_frames(),
		"phase": phase,
		"phase_tick": phase_tick,
		"dog": {
			"position": vec(dog.global_position),
			"velocity": vec(dog.velocity),
			"state": dog.character_states.keys()[dog.current_character_state],
			"movement": dog.movement_types.keys()[dog.current_movement_type],
		},
		"pinda": {
			"position": vec(pinda.global_position),
			"velocity": vec(pinda.velocity),
			"state": pinda.character_states.keys()[pinda.current_character_state],
			"movement": pinda.movement_types.keys()[pinda.current_movement_type],
			"terrain": constants.terrain_states.keys()[pinda.terrain_detector.current_terrain_state],
			"stamina": pinda.stamina,
		},
		"leash": {
			"length_m": pinda.leash_length,
			"change_m": pinda.leash_length_change,
			"pull_factor": pinda.pull_factor,
			"pull_threshold": pinda.pull_threshold,
			"limit_reached": pinda.leash_limit_reached,
			"held": pinda.holding_leash,
		},
	}


func vec(v: Vector3) -> Array:
	return [snappedf(v.x, 0.0001), snappedf(v.y, 0.0001), snappedf(v.z, 0.0001)]
