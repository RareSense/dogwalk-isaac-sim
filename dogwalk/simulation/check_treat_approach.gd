extends Node

var approaching := false

func _ready() -> void:
	process_priority=1010

func _process(_delta:float) -> void:
	var ctx:=get_node("/root/Context")
	if not is_instance_valid(ctx.chocomel) or not is_instance_valid(ctx.pinda):return
	var child:Node=ctx.pinda
	var dog:Node=ctx.chocomel
	var walk:=get_node("/root/WalkingTest")
	if not approaching and (child.queued_reward or child.remember_reward_timer>0.):
		approaching=true
		walk.set_process(false)
	if not approaching:return
	if Engine.get_physics_frames()%180==0:
		print("TREAT_APPROACH ",Engine.get_physics_frames()," ",str(child.current_animation_state)," ",str(dog.current_animation_state)," ",dog.pinda_distance," ",child.remember_reward_timer)
	if Engine.get_physics_frames()>13000:
		walk.terminal(false,"No reward pose after the ordinary approach")
		return
	var towards:Vector2=walk.flat(child.global_position-dog.global_position)
	if str(dog.current_animation_state)=="Reward" or towards.length()<dog.pinda_interaction_distance*.80:
		walk.steer(Vector2.ZERO)
	else:
		walk.steer(towards.normalized()*.67)
