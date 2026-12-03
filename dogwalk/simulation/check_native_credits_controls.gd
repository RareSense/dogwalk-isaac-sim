extends Node

var out := ""
var elapsed := 0.
var age := 0.
var step := "title"
var release_accept := false
var slides := []
var seen := {}
var pause_tick := -1
var unpause_tick := -1
var values := {}
var active_phase := "unknown"

func _ready() -> void:
	var args:=OS.get_cmdline_user_args()
	out=args[args.find("--walk-output")+1]
	get_node("/root/Settings").auto_save=false
func go(s:String) -> void:
	step=s
	age=0.
func enter(button:Button) -> void:
	button.grab_focus()
	var a:=InputEventJoypadButton.new()
	a.button_index=JOY_BUTTON_A
	a.pressed=true
	Input.parse_input_event(a)
	release_accept=true
func escape() -> void:
	for down in [true,false]:
		var k:=InputEventKey.new()
		k.keycode=KEY_ESCAPE
		k.physical_keycode=KEY_ESCAPE
		k.pressed=down
		Input.parse_input_event(k)
func evidence(ok:bool,why:String) -> void:
	var f:=FileAccess.open(out.path_join("credits-control.json"),FileAccess.WRITE)
	f.store_string(JSON.stringify({"success":ok,"reason":why,"phase":active_phase,"ordered_slides":slides,"pause_observed_tick":pause_tick,"resume_observed_tick":unpause_tick,"observations":values},"  "))
	f.close()
func finish(ok:bool,why:String) -> void:
	evidence(ok,why)
	get_tree().quit(0 if ok else 2)
func _process(delta:float) -> void:
	elapsed+=delta
	age+=delta
	if release_accept:
		var a:=InputEventJoypadButton.new()
		a.button_index=JOY_BUTTON_A
		a.pressed=false
		Input.parse_input_event(a)
		release_accept=false
	var c:=get_node("/root/Context")
	if not is_instance_valid(c.menu_ui):return
	var menu:Node=c.menu_ui.main_menu
	var status:=get_node("/root/GameStatus")
	active_phase=status.game_states.keys()[status.current_game_state]
	if elapsed>205.:finish(false,"Timeout during "+step);return
	if step=="title" and elapsed>8. and not get_tree().current_scene.has_node("LaunchLogos") and menu.visible:
		enter(menu.find_child("CreditsButton",true,false))
		go("watch")
	if active_phase=="CREDITS" and is_instance_valid(c.sequence_credits):
		var seq:Node=c.sequence_credits
		var slide=seq.slide_stack.current_slide
		if is_instance_valid(slide):
			var n:int=slide.get_index()
			if slides.is_empty() or slides.back()!=n:
				slides.append(n)
				evidence(false,"Credits still playing during "+step)
			if n==24 and step=="remaining":
				finish(slides==range(25) and unpause_tick>pause_tick and values.pause_panel_visible and values.panel_hidden_after_resume,"Original pause, resume and all slides in order")
				return
		var pause_ui:Node=c.menu_ui.pause_menu
		if step=="watch" and slides.size()>=3:
			values["before_pause_slider"]=slides.back()
			escape()
			go("pause")
		elif step=="pause" and pause_ui.paused:
			pause_tick=Engine.get_physics_frames()
			values["paused_slide"]=slides.back()
			go("hold")
			evidence(false,"Paused in the original credits")
		elif step=="hold" and age>=1.:
			values["paused_slide_after_one_second"]=slides.back()
			values["pause_panel_visible"]=pause_ui.visible
			escape()
			go("resume")
		elif step=="resume" and not pause_ui.paused:
			unpause_tick=Engine.get_physics_frames()
			values["panel_hidden_after_resume"]=not pause_ui.visible
			go("remaining")
			evidence(false,"Resumed in the original credits")
	elif step=="remaining" and active_phase=="MAIN_MENU":
		finish(false,"Credits ended before the last expected slide")
