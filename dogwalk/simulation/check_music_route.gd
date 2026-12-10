extends Node

# Observe the retail mixer while the normal controller plays the whole route.
var trace: FileAccess
var previous: Array = []

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	var folder := args[args.find("--walk-output") + 1]
	trace = FileAccess.open(folder.path_join("music.jsonl"), FileAccess.WRITE)
	process_priority = 1010

func _process(_delta: float) -> void:
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.audio_manager): return
	var music: Node = ctx.audio_manager.music_manager
	if not is_instance_valid(music) or not is_instance_valid(music.gameplay_state): return
	var layers: Node = music.gameplay_state
	var status := get_node("/root/GameStatus")
	var tick := Engine.get_physics_frames()
	var phase: String = status.game_states.keys()[status.current_game_state]
	var zone: String = layers.MUSIC_ZONE.keys()[layers.current_music_zone]
	var movement: String = layers.MOVEMENT_STATE.keys()[layers.current_movement_state]
	var active := 0
	for index in layers.sync_streams_active:
		if layers.sync_streams_active[index]: active |= 1 << index
	var state := [phase, zone, movement, active, music.target_music_clip, get_tree().paused]
	if state == previous and tick % 6 != 0: return
	var levels := PackedFloat32Array()
	var streams := PackedStringArray()
	var sync: AudioStreamSynchronized = layers.gameplay_sync_stream_player
	if not sync: return
	for index in sync.stream_count:
		levels.append(sync.get_sync_stream_volume(index))
		if previous.is_empty():
			var stream: AudioStream = sync.get_sync_stream(index)
			streams.append(stream.resource_path if stream else "")
	var output := {"tick":tick, "phase":phase, "zone":zone, "movement":movement, "active":active,
		"target_clip":music.target_music_clip, "playing":music.playing, "bus":music.bus,
		"music_db":AudioServer.get_bus_volume_db(AudioServer.get_bus_index(music.bus)),
		"paused":get_tree().paused, "levels_db":levels}
	if not streams.is_empty(): output.streams = streams
	if is_instance_valid(ctx.chocomel):
		var position: Vector3 = ctx.chocomel.global_position
		output.dog = [position.x, position.y, position.z]
	trace.store_line(JSON.stringify(output))
	if state != previous: trace.flush()
	previous = state
