extends Node
# Evaluate the shipped ending predicate in isolation. Each input is a stored
# inventory state. The pickup animation and navigation have separate tests.
func _ready() -> void:
	call_deferred("measure")
func measure() -> void:
	var args:=OS.get_cmdline_user_args()
	var folder:String=args[args.find("--walk-output")+1]
	var s:=get_node("/root/GameStatus")
	var ids:Dictionary=get_node("/root/Constants").interactable_ids
	var original:Dictionary=s.items_status.duplicate()
	var results:=[]
	var passed:=true
	for a in ["TENNIS_BALL","SHOVEL","TRAFFIC_CONE"]:
		for b in ["TENNIS_BALL","SHOVEL","TRAFFIC_CONE"]:
			if b==a:continue
			for c in ["TENNIS_BALL","SHOVEL","TRAFFIC_CONE"]:
				if c==b or c==a:continue
				for return_mask in range(8):
					var order:=[a,b,c]
					var states:=[]
					for id in s.items_status:s.items_status[id]=s.item_states.NONE
					s.items_status[ids.BRANCH]=s.item_states.PLACED
					for i in range(3):
						s.items_status[ids[order[i]]]=s.item_states.HELD
						passed=passed and not s.ready_for_ending and s.all_items_found==(i==2)
						if return_mask&(1<<i):
							for id in s.items_status:
								if s.items_status[id]==s.item_states.HELD:s.items_status[id]=s.item_states.PLACED
						states.append({"after":order[i],"found":s.all_items_found,"ready":s.ready_for_ending,"placed":s.items_status.values().count(s.item_states.PLACED)})
						passed=passed and s.ready_for_ending==(s.items_status.values().count(s.item_states.PLACED)==4)
					for id in s.items_status:s.items_status[id]=s.item_states.PLACED
					passed=passed and s.ready_for_ending
					results.append({"order":order,"early_returns":return_mask,"states":states})
	s.items_status.assign(original)
	var f:=FileAccess.open(folder.path_join("predicate.json"),FileAccess.WRITE)
	f.store_string(JSON.stringify({"source":"Released 1.0.4 GameStatus evaluated with temporary in-memory inventories; ordinary walking and placement use separate fixtures.","passed":passed,"trials":results},"  "))
	f.close()
	get_tree().quit(0 if passed else 2)
