extends Node

# Observe the actual title credits and the game settings dialog in two clean processes.
var mode := ""
var output := ""
var stage := "title"
var age := 0.
var elapsed := 0.
var release_button := false
var slides := []
var first_scene := 0
var observed := {}
var credit_movie := ""

func _ready() -> void:
	var args:=OS.get_cmdline_user_args()
	mode=args[args.find("--profile-phase")+1]
	output=args[args.find("--profile-reports")+1]
	process_priority=900

func advance(name: String) -> void:
	stage=name
	age=0.

func input_button(pressed: bool) -> void:
	var event:=InputEventJoypadButton.new()
	event.button_index=JOY_BUTTON_A
	event.pressed=pressed
	Input.parse_input_event(event)

func choose(control: BaseButton) -> bool:
	if not control or not control.is_visible_in_tree() or control.disabled:return false
	control.grab_focus()
	input_button(true)
	release_button=true
	return true

func finish(success: bool,reason: String) -> void:
	set_process(false)
	var file:=FileAccess.open(output.path_join(mode+".json"),FileAccess.WRITE)
	var report:={"success":success,"detail":reason,"phase":stage,"menu_values":observed,"ordered_credit_slides":slides,
		"making_of_media":credit_movie,"profile":OS.get_user_data_dir(),"seconds":elapsed}
	file.store_string(JSON.stringify(report,"  "))
	file.close()
	print("MENU_TEST ",mode," ",success," ",reason)
	get_tree().quit(0 if success else 3)

func sound_snapshot() -> Dictionary:
	var manager=get_node("/root/Context").audio_manager
	var settings=get_node("/root/Settings")
	var values:={}
	for bus_name in ["MASTER","MUSIC","AMBIENCE","SFX","UI"]:
		var idx: int=manager.BUS[bus_name]
		values[bus_name]=snappedf(db_to_linear(AudioServer.get_bus_volume_db(idx)),.0001)
	values.bass_cut=AudioServer.is_bus_effect_enabled(manager.BUS.MUSIC,2)
	values.mono=AudioServer.is_bus_effect_enabled(manager.BUS.MASTER,1)
	values.bass_hz=AudioServer.get_bus_effect(manager.BUS.MUSIC,2).cutoff_hz
	values.sensitivity=get_node("/root/InputController").mouse_sensitivity
	values.auto_save=settings.auto_save
	values.dof=settings.dof
	values.aa=settings.ss_aa
	return values

func _process(delta: float) -> void:
	elapsed+=delta
	age+=delta
	if release_button:input_button(false);release_button=false
	if elapsed>190.:finish(false,"Timeout in "+stage);return
	var ctx:=get_node("/root/Context")
	if not is_instance_valid(ctx.menu_ui):return
	var menu:Node=ctx.menu_ui.main_menu
	var status:=get_node("/root/GameStatus")
	var phase:String=status.game_states.keys()[status.current_game_state]
	match stage:
		"title":
			if elapsed<8. or get_tree().current_scene.has_node("LaunchLogos") or not menu.visible:return
			if not menu.continue_button.disabled:finish(false,"Fresh profile unexpectedly has Continue");return
			first_scene=get_tree().current_scene.get_instance_id()
			if choose(menu.settings_button):advance("settings")
		"settings":
			if age<.5 or not is_instance_valid(menu.settings_menu):return
			var dialog:Node=menu.settings_menu
			var controls:Dictionary=dialog.settings_nodes
			if mode=="reopen":
				var previous:=FileAccess.open(output.path_join("menu.json"),FileAccess.READ)
				var wanted: Dictionary=JSON.parse_string(previous.get_as_text()).menu_values
				observed=sound_snapshot()
				for key in wanted:
					if typeof(wanted[key])==TYPE_BOOL:
						if observed[key]!=wanted[key]:finish(false,"Relaunch changed "+key);return
					elif not is_equal_approx(float(observed[key]),float(wanted[key])):
						finish(false,"Relaunch changed "+key);return
				finish(true,"All changed buses, filters, mouse sensitivity and game flags survived restart")
				return
			# Programmatically operate the released controls and their normal
			# signals. The audio readback below comes from the engine mixer.
			for key in ["master_volume","music_volume","ambience_volume","sfx_volume","ui_volume"]:
				controls[key].value=.5
			for key in ["bass_cut","audio_mono","dof","ss_aa","auto_save"]:
				controls[key].button_pressed=not controls[key].button_pressed
			controls["bass_freq"].value=100
			controls["mouse_sensitivity"].value=1.5
			advance("verify controls")
		"verify controls":
			if age<.3:return
			observed=sound_snapshot()
			for key in ["MASTER","MUSIC","AMBIENCE","SFX","UI"]:
				if not is_equal_approx(observed[key],.5):finish(false,"Mixer gain mismatch for "+key);return
			if not observed.bass_cut or not observed.mono or observed.dof or observed.aa or observed.auto_save or absf(observed.bass_hz-100)>.1 or absf(observed.sensitivity-1.5)>.01:
				finish(false,"A released control did not reach the expected runtime state");return
			var escape:=InputEventKey.new()
			escape.keycode=KEY_ESCAPE
			escape.pressed=true
			Input.parse_input_event(escape)
			var up:=escape.duplicate() as InputEventKey
			up.pressed=false
			Input.parse_input_event(up)
			advance("open credits")
		"open credits":
			if age>.7 and menu.state==menu.menu_states.MAIN and choose(menu.find_child("CreditsButton",true,false)):advance("credits")
		"credits":
			if phase=="CREDITS" and is_instance_valid(ctx.sequence_credits):
				var sequence:Node=ctx.sequence_credits
				if is_instance_valid(sequence.video_player):credit_movie=sequence.video_player.stream.resource_path
				var slide=sequence.slide_stack.current_slide
				if is_instance_valid(slide) and (slides.is_empty() or slides[-1]!=slide.get_index()):slides.append(slide.get_index())
			if phase=="MAIN_MENU" and get_tree().current_scene.get_instance_id()!=first_scene:
				if slides!=range(25) or not credit_movie.ends_with("credits_making_of.ogv"):finish(false,"Title credits differed");return
				advance("new game")
		"new game":
			if age>1. and choose(menu.new_game_button):advance("opening")
		"opening":
			if phase=="INTRO" and age>1.:finish(true,"Title credits reached all 25 slides in order and the next New Game opened")
