extends Node
# Exercise the release's real menus in a disposable Windows profile.
var ctx: Node
var mode: String
var out_dir: String
var step := "title"
var age := 0.
var elapsed := 0.
var events := []
var expected := {}
var saved_hash := ""
var button_up := false
var blocked_gate_seen := false
var load_spawn_offset := -1.
var before_gate := false
var restored_details := {}
var previous_save_timer := -1.
var eligible_ticks := 0
var crossed_interval := false
var observed_intervals := []
var restricted_observations := {"intro":0,"gate":0,"interaction":0}
const SAVE := "user://savegame_0.save"

func _ready() -> void:
	var args:=OS.get_cmdline_user_args()
	mode=args[args.find("--profile-phase")+1]
	before_gate=args.has("--profile-before-gate")
	out_dir=args[args.find("--profile-reports")+1]
	ctx=get_node("/root/Context")
	process_priority=900
	saved_hash=FileAccess.get_sha256(SAVE) if FileAccess.file_exists(SAVE) else ""
	if mode!="write":
		var file:=FileAccess.open(SAVE,FileAccess.READ)
		if not file:finish(false,"missing previous save");return
		while file.get_position()<file.get_length():
			var row: Dictionary=JSON.parse_string(file.get_line())
			expected[str(row.node).get_file()]=row

func next(name: String) -> void:
	step=name
	age=0.
	events.append([snappedf(elapsed,.001),name])

func finish(ok: bool, why: String) -> void:
	set_process(false)
	var report:={"mode":mode,"success":ok,"detail":why,"events":events,"initial_hash":saved_hash,
		"final_hash":FileAccess.get_sha256(SAVE) if FileAccess.file_exists(SAVE) else "",
		"profile":OS.get_user_data_dir(),"restricted_gate_observed":blocked_gate_seen,
		"restored_details":restored_details,"eligible_intervals_s":observed_intervals,"restricted_ticks":restricted_observations}
	var file:=FileAccess.open(out_dir.path_join(mode+".json"),FileAccess.WRITE)
	file.store_string(JSON.stringify(report,"  "))
	file.close()
	print("PROFILE_RESULT ",mode," ",ok," ",why)
	if not ok:get_tree().quit(3)

func button(key: int, down: bool) -> void:
	var ev:=InputEventJoypadButton.new()
	ev.button_index=key
	ev.pressed=down
	Input.parse_input_event(ev)

func choose(control: Control) -> bool:
	if not control or not control.is_visible_in_tree():return false
	control.grab_focus()
	button(JOY_BUTTON_A,true)
	button_up=true
	return true

func escape() -> void:
	for down in [true,false]:
		var ev:=InputEventKey.new()
		ev.keycode=KEY_ESCAPE
		ev.physical_keycode=KEY_ESCAPE
		ev.pressed=down
		Input.parse_input_event(ev)

func visible_props() -> Dictionary:
	var objects:=get_node("/root/GameObjects")
	objects.refresh()
	var observations:={}
	for name in objects.meshes:
		if name.begins_with("gate/"):continue
		observations[name]=objects.meshes[name].is_visible_in_tree()
	return observations

func _process(delta: float) -> void:
	elapsed+=delta
	age+=delta
	if button_up:
		button(JOY_BUTTON_A,false)
		button_up=false
	if elapsed>(750. if mode=="finish" else 240.):finish(false,"timeout at "+step);return
	if not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.menu_ui):return
	var state:=get_node("/root/GameStatus")
	var manager:=get_node("/root/SaveManager")
	var settings:=get_node("/root/Settings")
	var phase: String=state.game_states.keys()[state.current_game_state]
	var menu: Node=ctx.menu_ui.main_menu
	var pause: Node=ctx.menu_ui.find_child("Pause",true,false)
	var exists:=FileAccess.file_exists(SAVE)
	if manager.can_save:eligible_ticks+=1
	if previous_save_timer>=0 and manager.save_timer>previous_save_timer+.1:
		if crossed_interval:observed_intervals.append(eligible_ticks/60.)
		eligible_ticks=0
		crossed_interval=true
	previous_save_timer=manager.save_timer
	var restricted: String="intro" if phase=="INTRO" else ("gate" if is_instance_valid(ctx.sequence_gate) and ctx.sequence_gate.active_sequence else ("interaction" if ctx.pinda.current_character_state==ctx.pinda.character_states.INTERACTION else ""))
	if not restricted.is_empty():
		restricted_observations[restricted]+=1
		if manager.can_save:finish(false,"Save unexpectedly eligible during "+restricted);return
	if mode=="write" and is_instance_valid(ctx.sequence_gate) and ctx.sequence_gate.active_sequence and not manager.can_save:
		blocked_gate_seen=true
	match step:
		"title":
			if elapsed<8. or get_tree().current_scene.has_node("LaunchLogos") or not menu.visible:return
			if menu.continue_button.disabled!=saved_hash.is_empty():finish(false,"wrong Continue availability");return
			if mode=="write":
				if exists:finish(false,"expected a clean profile");return
				next("opening")
			elif mode=="finish":
				get_node("/root/WalkingTest").set_process(false)
				if choose(menu.continue_button):next("resume and finish")
			elif mode=="continue":
				if not settings.dof or not choose(menu.settings_button):finish(false,"default graphics options");return
				next("settings")
			else:
				if settings.dof:finish(false,"depth-of-field setting lost after relaunch");return
				if choose(menu.new_game_button):next("new game")
		"opening":
			if phase=="INTRO" and (exists or manager.can_save):finish(false,"a restricted introduction admitted a save");return
			var checkpoint: bool=not state.gate_opened if before_gate else (state.gate_opened and ctx.interactable_nodes[get_node("/root/Constants").interactable_ids.TENNIS_BALL].item_state>=1)
			if phase=="GAMEPLAY" and checkpoint and manager.can_save:
				if exists:finish(false,"autosave wrote while switched off");return
				var driver:=get_node("/root/WalkingTest")
				driver.set_process(false)
				driver.steer(Vector2.ZERO)
				escape()
				next("save and quit")
		"save and quit":
			if not get_tree().paused or not pause or age<.3:return
			if pause.quit_button.text!="Save & Quit":finish(false,"incorrect eligible quit label");return
			# Write the observation before activating the real Quit button.
			# Button release happens on the following process tick.
			next("write exit")
			choose(pause.quit_button)
		"write exit":
			if FileAccess.file_exists(SAVE):
				restored_details.decorations=visible_props()
				finish(true,"Save & Quit created an eligible pre-gate save" if before_gate else "Save & Quit created a real save with gate and ball progress")
		"resume and finish":
			if phase!="GAMEPLAY" or manager.loading:return
			var driver:=get_node("/root/WalkingTest")
			driver.index=1 if state.gate_opened else 0
			var ids: Dictionary=get_node("/root/Constants").interactable_ids
			for label in ["TENNIS_BALL","SHOVEL","TRAFFIC_CONE"]:
				if ctx.interactable_nodes[ids[label]].item_state>0:driver.index+=1
				else:break
			driver.free_origin=ctx.chocomel.global_position
			driver.change("walking after Continue")
			driver.set_process(true)
			next("resumed walking")
		"resumed walking":
			if phase=="CREDITS":finish(true,"The real saved run reached the ending using ordinary inputs")
		"settings":
			if not is_instance_valid(menu.settings_menu) or age<.3:return
			if choose(menu.settings_menu.dof_button):next("setting changed")
		"setting changed":
			if settings.dof or age<.3:return
			escape()
			next("continue menu")
		"continue menu":
			if menu.state!=menu.menu_states.MAIN or age<.5:return
			if choose(menu.continue_button):next("loading save")
		"loading save":
			var saved: Dictionary=expected["Player"]
			var goal:=Vector3(saved.pinda_pos_x,saved.pinda_pos_y,saved.pinda_pos_z)
			if manager.loading and load_spawn_offset<0.:
				load_spawn_offset=ctx.chocomel.position.distance_to(goal)
				events.append([elapsed,"first loaded dog offset from saved local coordinates, metres",load_spawn_offset])
				var saved_child: Dictionary=expected["Pinda"]
				var child_values:={}
				for key in ["mood","stamina","current_character_state","pompom_scale_down_factor"]:
					child_values[key]=ctx.pinda.get(key)
				restored_details={"stored_child":saved_child,"observed_child":child_values,"child_offset_m":ctx.pinda.position.distance_to(goal),
					"leash_snaps":ctx.leash.SNAPPED.duplicate(),"leash_relations":ctx.leash.RELATIONS.size(),
					"leash_points":ctx.leash.line_3d.points.size()}
			if phase!="GAMEPLAY" or manager.loading:return
			var status_row: Dictionary=expected["GameStatus"]
			if bool(status_row.gate_opened)!=bool(state.gate_opened):finish(false,"gate mismatch");return
			var restored:={}
			for k in status_row.items_status:
				var id:=int(k)
				restored[str(id)]=int(ctx.interactable_nodes[id].item_state)
				if restored[str(id)]!=int(status_row.items_status[k]) or int(state.items_status[id])!=int(status_row.items_status[k]):
					events.append([elapsed,"stored",status_row.items_status,"actual props",restored,"actual status",state.items_status])
					finish(false,"item-state mismatch");return
			events.append([elapsed,"restored items",restored,"gate open",state.gate_opened])
			restored_details.decorations=visible_props()
			var distance: float=ctx.chocomel.position.distance_to(goal)
			events.append([elapsed,"offset after the released two-second reposition, metres",distance])
			events.append([elapsed,"restored mood",ctx.pinda.mood,"stamina",ctx.pinda.stamina])
			if load_spawn_offset<0. or load_spawn_offset>.20:finish(false,"released initial load position differs");return
			next("eligible autosave")
		"eligible autosave":
			if age<8. or FileAccess.get_sha256(SAVE)==saved_hash:return
			escape()
			next("back to title")
		"back to title":
			if pause and get_tree().paused and age>.3 and choose(pause.main_menu_button):next("title after reload")
		"title after reload":
			if phase=="MAIN_MENU" and not menu.continue_button.disabled and age>3.:
				next("title quit")
				choose(menu.quit_button)
		"title quit":
			finish(true,"Continue restored the recorded progress, autosaved, and returned to title")
		"new game":
			if phase=="INTRO" and age>4.:
				if manager.can_save or FileAccess.get_sha256(SAVE)!=saved_hash:finish(false,"new game overwrote the eligible save during intro");return
				escape()
				next("restricted quit")
		"restricted quit":
			if pause and get_tree().paused and age>.3:
				if pause.quit_button.text!="Quit":finish(false,"incorrect restricted quit label");return
				next("restricted exit")
				choose(pause.quit_button)
		"restricted exit":
			finish(true,"Settings survived relaunch and restricted quit preserved the previous save")
