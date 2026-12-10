extends Node

var output: FileAccess
var scene_id := 0
var epoch := -1
var phase := ""
var age := 0
var previous_voices := {}
var active_voices := {}

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	output = FileAccess.open(args[args.find("--restart-trace")+1], FileAccess.WRITE)
	process_priority = 850

func continuous(stream: AudioStream) -> bool:
	if not stream:return false
	if stream is AudioStreamWAV:return stream.loop_mode != AudioStreamWAV.LOOP_DISABLED
	if stream is AudioStreamOggVorbis or stream is AudioStreamMP3:return stream.loop
	return stream is AudioStreamSynchronized or stream is AudioStreamInteractive or stream is AudioStreamPlaylist

func _process(_dt: float) -> void:
	var ctx := get_node("/root/Context")
	var scene := get_tree().current_scene
	if not scene or not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.menu_ui):return
	var state := get_node("/root/GameStatus")
	var fresh_scene := scene.get_instance_id() != scene_id
	if fresh_scene:
		previous_voices = active_voices.duplicate()
		active_voices.clear()
		scene_id = scene.get_instance_id()
		epoch += 1
	var now: String = state.game_states.keys()[state.current_game_state]
	if fresh_scene or now != phase:
		age = 0
		phase = now
	age += 1
	if age not in [2, 20, 40, 150]:return
	var loops := []
	var players := scene.find_children("*", "AudioStreamPlayer", true, false)
	players.append_array(scene.find_children("*", "AudioStreamPlayer2D", true, false))
	players.append_array(scene.find_children("*", "AudioStreamPlayer3D", true, false))
	for player in players:
		active_voices[player.get_instance_id()] = true
		if player.playing and continuous(player.stream):
			loops.append([str(scene.get_path_to(player)), str(player.bus), player.stream.resource_path])
	var leaked := []
	for key in previous_voices:
		var old = instance_from_id(key)
		if is_instance_valid(old) and old.playing and continuous(old.stream):leaked.append(str(old.name))
	var objects := get_node("/root/GameObjects")
	objects.refresh()
	var props := {}
	for key in objects.meshes:
		props[key] = objects.meshes[key].is_visible_in_tree()
	var inventory := {}
	for key in ctx.interactable_nodes:
		var prop = ctx.interactable_nodes[key]
		if is_instance_valid(prop) and "item_state" in prop:inventory[str(key)]=prop.item_state
	var menu: Node = ctx.menu_ui.main_menu
	output.store_line(JSON.stringify({"phase":phase,"age":age,"epoch":epoch,"props":props,
		"item_states":inventory,"playing_loops":loops,"retired_scene_loops":leaked,
		"audio_players":active_voices.size(),"continue_enabled":not menu.continue_button.disabled,
		"save_present":FileAccess.file_exists("user://savegame_0.save")}))
	output.flush()
