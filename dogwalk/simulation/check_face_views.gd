extends Node

var folder: String
var view: SubViewport
var camera: Camera3D
var seen := {}
var current := ""
var duration := 0
var angle_frame := -1
var angles := ["front","side","back"]
var view_center := Vector3.ZERO
var front := Vector3.FORWARD
var detail := {}
var shot_name := ""
var dog_trial := ""
var originals := {}
var classes := ["eyes","nose","mouth","ears","legs","collar","paper"]
var mask_step := 0
var walk_was_running := false
var driver_was_running := false

func _ready() -> void:
	var args := OS.get_cmdline_user_args()
	folder = args[args.find("--walk-output")+1]
	if args.has("--dog-view-trial"):dog_trial=args[args.find("--dog-view-trial")+1]
	view = SubViewport.new()
	view.size = Vector2i(512,384)
	view.world_3d = get_viewport().world_3d
	view.render_target_update_mode = SubViewport.UPDATE_DISABLED
	add_child(view)
	camera = Camera3D.new()
	view.add_child(camera)
	camera.fov = 11.
	camera.far = 45.
	camera.make_current()
	get_window().set_flag(Window.FLAG_NO_FOCUS,true)
	process_priority = 1012

func _process(_dt: float) -> void:
	if angle_frame>=0:
		photograph_frozen_views()
		return
	var ctx := get_node("/root/Context")
	if not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.pinda):return
	var child: Node = ctx.pinda
	var dog: Node = ctx.chocomel
	var driver := get_node("/root/FrameCheck")
	var action := str(child.current_animation_state)
	if dog_trial!="":
		action=dog_action(driver,dog,child)
	if action!=current:
		current=action
		duration=0
	duration+=1
	if seen.has(action):return
	if dog_trial=="":
		if duration!=18 or action not in ["Licking Pinda","Petting Loops","Superlick","Snuggle","Crying"]:return
	elif action=="" or duration < (1 if action=="barking" else 4):return
	var status := get_node("/root/GameStatus")
	if status.current_game_state!=status.game_states.GAMEPLAY and not (dog_trial=="reward" and status.current_game_state==status.game_states.INTRO):return
	var objects := get_node("/root/GameObjects")
	var visuals := get_node("/root/CharacterVisuals")
	objects.previous.clear()
	visuals.previous.clear()
	var frame: Dictionary = get_node("/root/NativeState").sample_world()
	var noses := []
	for key in ["Dog/GEO_chocomel_nose","Child/GEO_pinda_nose"]:
		var mesh: MeshInstance3D=visuals.pieces[key]
		noses.append(mesh.global_transform * mesh.get_aabb().get_center())
	var center: Vector3=(noses[0]+noses[1])*.5
	var ahead: Vector3 = noses[0]-dog.global_position
	ahead.y=0.
	if ahead.length()<.01:ahead=Vector3.FORWARD
	ahead=ahead.normalized()
	var label:=action.to_lower().replace(" ","-")
	var pose_path:=folder.path_join(label+"-pose.json")
	FileAccess.open(pose_path,FileAccess.WRITE).store_string(JSON.stringify(frame))
	view.world_3d = dog.get_world_3d()
	view_center = dog.global_position+Vector3.UP*.47 if dog_trial!="" else center
	front = ahead
	shot_name = label
	detail = {"tick":frame.tick,"size":[512,384],"dog_animation":str(dog.current_animation_state),"child_animation":action,"cameras":{}}
	seen[action]=true
	driver_was_running=driver.is_processing()
	walk_was_running=get_node("/root/WalkingTest").is_processing()
	driver.set_process(false)
	if dog_trial!="":get_node("/root/WalkingTest").set_process(false)
	get_tree().paused=true
	view.render_target_update_mode=SubViewport.UPDATE_ALWAYS
	angle_frame=0

func dog_action(driver: Node,dog: Node,child: Node) -> String:
	if dog_trial=="gait" and driver.started and driver.index<driver.PHASES.size():
		var name_:String=driver.PHASES[driver.index][0]
		if driver.phase_frame>=12 and name_ in ["walk","trot","run","left turn","reverse","brake"]:return name_
	if dog_trial=="bark" and driver.free_step>=180 and dog.animation_tree.get("parameters/Bark Adding/add_amount")>.22:return "barking"
	if dog_trial=="dig" and str(dog.current_animation_state)=="Digging":return "digging"
	if dog_trial=="reward" and str(child.current_animation_state)=="Reward" and str(dog.current_animation_state)=="Reward":return "receiving treat"
	return ""

func dog_part_class(label:String) -> String:
	if "eyes" in label:return "eyes"
	if "nose" in label:return "nose"
	if "mouth" in label or "jaw" in label or "tongue" in label:return "mouth"
	if "ears" in label:return "ears"
	if "leg_" in label:return "legs"
	if "collar" in label:return "collar"
	return "paper"

func hide_dog_class(label:String) -> void:
	var visuals:=get_node("/root/CharacterVisuals")
	for key in visuals.pieces:
		if not str(key).begins_with("Dog/"):continue
		var part:MeshInstance3D=visuals.pieces[key]
		if not originals.has(key):originals[key]=part.visible
		part.visible=originals[key] and dog_part_class(key)!=label

func photograph_frozen_views() -> void:
	var stride:=8 if dog_trial=="" else 8*(classes.size()+2)
	var angle: String = angles[angle_frame/stride]
	if angle_frame%stride==0:
		var heading: Vector3 = front if angle=="front" else front.rotated(Vector3.UP,PI*.5) if angle=="side" else -front
		camera.global_position = view_center + heading*(5.0 if dog_trial!="" else 8.6) + Vector3.UP*(.6 if dog_trial!="" else 1.6)
		camera.look_at(view_center,Vector3.UP)
		camera.make_current()
		camera.force_update_transform()
		RenderingServer.camera_set_transform(camera.get_camera_rid(),camera.global_transform)
	if dog_trial!="" and angle_frame%8==0:
		mask_step=(angle_frame%stride)/8
		hide_dog_class(classes[mask_step-2] if mask_step>=2 else "")
	RenderingServer.force_draw(false,1./60.)
	if angle_frame%8==7:
		var picture:=view.get_texture().get_image()
		var suffix: String = "" if dog_trial=="" or mask_step==0 else "-repeat" if mask_step==1 else "-hide-"+str(classes[mask_step-2])
		if picture==null or picture.save_png(folder.path_join(shot_name+"-"+angle+suffix+".png"))!=OK:
			push_error("Could not save the original face view for "+shot_name+" "+angle)
			get_tree().quit(2)
			return
		detail.cameras[angle]={"m":get_node("/root/GameObjects").affine(camera.global_transform),"fov_y":camera.fov,"near":camera.near,"far":camera.far}
	angle_frame+=1
	if angle_frame==angles.size()*stride:
		FileAccess.open(folder.path_join(shot_name+"-views.json"),FileAccess.WRITE).store_string(JSON.stringify(detail))
		view.render_target_update_mode=SubViewport.UPDATE_DISABLED
		angle_frame=-1
		if dog_trial!="":
			hide_dog_class("")
			originals.clear()
			get_node("/root/WalkingTest").set_process(walk_was_running)
		get_tree().paused=false
		get_node("/root/FrameCheck").set_process(driver_was_running)
		if dog_trial in ["dig","reward"] and seen.size()>=1:
			get_node("/root/WalkingTest").terminal(true,"Captured "+shot_name+" through the released interaction")
