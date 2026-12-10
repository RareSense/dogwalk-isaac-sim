extends Node

func dependency_path(value:String) -> String:
	var parts:=value.split("::",true)
	for i in range(parts.size()-1,-1,-1):
		if parts[i].begins_with("res://"):return parts[i]
	if parts[0].begins_with("uid://"):
		var id:=ResourceUID.text_to_id(parts[0])
		if ResourceUID.has_id(id):return ResourceUID.get_id_path(id)
	return ""

func _ready() -> void:
	capture.call_deferred()

func capture() -> void:
	var args:=OS.get_cmdline_user_args()
	var file:=str(args[args.find("--dependency-output")+1])
	var entries: Array[String]=["res://game.tscn"]
	for p in ProjectSettings.get_property_list():
		if str(p.name).begins_with("autoload/"):
			var path:=str(ProjectSettings.get_setting(p.name)).trim_prefix("*")
			if path.begins_with("res://"):entries.append(path)
	var parent:Dictionary={}
	var pending:Array[String]=[]
	var unresolved:Array=[]
	for path in entries:
		parent[path]=""
		pending.append(path)
	var head:=0
	while head<pending.size():
		var path:=pending[head]
		head+=1
		for spec in ResourceLoader.get_dependencies(path):
			var target:=dependency_path(spec)
			if target=="":
				unresolved.append([path,spec])
			elif not parent.has(target):
				parent[target]=path
				pending.append(target)
	var output:=FileAccess.open(file,FileAccess.WRITE)
	output.store_string(JSON.stringify({"roots":entries,"parent":parent,"unresolved":unresolved}))
	output.close()
	print("RELEASE_GRAPH ",entries.size()," roots ",parent.size()," resources ",unresolved.size()," unresolved")
	get_tree().quit(0)
