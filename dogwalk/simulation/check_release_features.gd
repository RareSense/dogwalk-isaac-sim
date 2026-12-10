extends Node

# Catalog the exported game itself, including resources declared in the pack
# and the distinct players and prompts that an ordinary complete walk used.
var file_name: String
var declared := {}
var players := {}
var bubbles := {}
var sounds := {}
var seen_prompts := {}
var paired_interactions := {}

func list_resources(root_path: String, paths: Array) -> void:
	for entry in ResourceLoader.list_directory(root_path):
		var path := root_path.path_join(entry)
		if entry.ends_with("/"):
			list_resources(path, paths)
		else:
			paths.append(path)

func register(node: Node) -> void:
	if node is AudioStreamPlayer or node is AudioStreamPlayer2D or node is AudioStreamPlayer3D:
		players[node.get_instance_id()] = weakref(node)
	elif node.get("emote_bones") != null and node.get("emote_states") != null:
		bubbles[node.get_instance_id()] = weakref(node)

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	file_name = args[args.find("--walk-output")+1].path_join("features.json")
	var files: Array = []
	for root_path in ["res://assets/music", "res://assets/sfx", "res://source/audio", "res://assets/props/emote_bubble/animations", "res://assets/props/snowman_emotes/animations"]:
		list_resources(root_path, files)
	files.sort()
	var clips: Array = []
	var variants := {}
	var prompts: Array = []
	for path in files:
		if path.get_extension() in ["ogg", "wav", "mp3"]:
			clips.append(path)
		elif "/animations/" in path and path.ends_with(".tres"):
			prompts.append(path)
		elif path.ends_with(".tres") and path.begins_with("res://source/audio/"):
			var bank := load(path) as AudioStreamRandomizer
			if bank:
				var members := []
				for i in bank.streams_count:
					var stream := bank.get_stream(i)
					members.append([stream.resource_path if stream else "",bank.get_stream_probability_weight(i)])
				variants[path] = {"streams":members, "random_pitch":bank.random_pitch, "volume_range_db":bank.random_volume_offset_db}
	var bindings := {}
	for name in InputMap.get_actions():
		if name.begins_with("ui_"):continue
		var events := []
		for event in InputMap.action_get_events(name): events.append(event.get_class())
		bindings[name] = events
	declared = {"audio_files":clips,"randomizers":variants,"prompt_resources":prompts,"input_bindings":bindings,
		"settings":get_node("/root/Settings").settings_dict}
	for node in get_tree().root.find_children("*","",true,false): register(node)
	get_tree().node_added.connect(register)
	process_priority = 1010

func _process(_delta: float) -> void:
	var tick := Engine.get_physics_frames()
	if tick % 6 != 0:return
	var ctx := get_node("/root/Context")
	if is_instance_valid(ctx.chocomel) and is_instance_valid(ctx.pinda):
		if not declared.has("pinda_interactions"):
			declared.pinda_interactions = ctx.pinda.interaction_types.keys()
			declared.dog_interactions = ctx.chocomel.interaction_types.keys()
			declared.pinda_states = ctx.pinda.character_states.keys()
			declared.dog_states = ctx.chocomel.character_states.keys()
			declared.emote_states = ctx.pinda.emote_bubbles.emote_states.keys()
		if ctx.pinda.current_character_state == ctx.pinda.character_states.INTERACTION:
			var interaction: String = ctx.pinda.interaction_types.keys()[ctx.pinda.current_interaction_type]
			paired_interactions[interaction] = true
	for id in players.keys():
		var node: Node = players[id].get_ref()
		if not is_instance_valid(node):
			players.erase(id)
			continue
		if not node.stream:continue
		var name: String = node.stream.resource_path
		if name.is_empty(): name = "[" + node.stream.get_class() + "]"
		var key := name + " | " + str(node.bus)
		if not sounds.has(key): sounds[key] = {"first_seen_tick":tick,"first_playing_tick":null,"node":str(node.get_path())}
		if node.playing and sounds[key].first_playing_tick == null: sounds[key].first_playing_tick = tick
	for id in bubbles.keys():
		var node: Node = bubbles[id].get_ref()
		if not is_instance_valid(node):
			bubbles.erase(id)
			continue
		var shown: String = node.emote_states.keys()[node.current_anim_emote_state]
		if not seen_prompts.has(shown): seen_prompts[shown] = tick
	if tick % 300 == 0:
		var snapshots := {"through_tick":tick,"declared":declared,"players":sounds,"observed_emotes":seen_prompts,"observed_interactions":paired_interactions.keys()}
		FileAccess.open(file_name,FileAccess.WRITE).store_string(JSON.stringify(snapshots))
