extends Node2D
var cfg: Dictionary
var mat: ShaderMaterial
var parent: Node2D
var train_follow: PathFollow2D
var train_start_scale: float = 1.0
var tick: int = 0
var total: int
var fps: float
var loaded: Dictionary = {}
func tex(role: String) -> ImageTexture:
	var spec: Dictionary = cfg["textures"][role]
	var p: String = spec["path"]
	if FileAccess.get_sha256(p) != spec["sha256"]:
		push_error("Texture hash mismatch: " + role)
		get_tree().quit(2)
		return null
	var im: Image = Image.load_from_file(p)
	if im == null or im.is_empty():
		get_tree().quit(2)
		return null
	loaded[role] = spec["sha256"]
	return ImageTexture.create_from_image(im)
func sprite_for(role: String, dest: Node) -> Sprite2D:
	var sp := Sprite2D.new()
	sp.texture = tex(role)
	dest.add_child(sp)
	return sp
func _ready() -> void:
	var input: Variant = JSON.parse_string(FileAccess.get_file_as_string(OS.get_environment("GODRENDER_SCENE_CONFIG")))
	if not input is Dictionary:
		get_tree().quit(2)
		return
	cfg = input
	fps = float(cfg["fps"])
	total = int(cfg["frames"])
	parent = Node2D.new()
	add_child(parent)
	var stage := ColorRect.new()
	stage.size = Vector2(1280,720)
	stage.mouse_filter = Control.MOUSE_FILTER_IGNORE
	parent.add_child(stage)
	mat = ShaderMaterial.new()
	mat.shader = load("res://stage.gdshader")
	stage.material = mat
	for role: String in ["source","depth","subject","window","lamp","foreground","sky"]:
		mat.set_shader_parameter(role+"_tex",tex(role))
	for k: String in cfg["parameters"]:
		mat.set_shader_parameter(k,cfg["parameters"][k])
	if cfg.has("train"):
		var train: Dictionary = cfg["train"]
		var start := Vector2(float(train["center"][0]),float(train["center"][1]))
		var end := start+Vector2(float(train["travel"][0]),float(train["travel"][1]))
		var track := Path2D.new()
		var curve := Curve2D.new()
		curve.add_point(start)
		curve.add_point(end)
		track.curve = curve
		parent.add_child(track)
		train_follow = PathFollow2D.new()
		train_follow.loop = false
		train_follow.rotates = false
		track.add_child(train_follow)
		sprite_for("train",train_follow)
		var subject := sprite_for("occluder",parent)
		subject.centered = false
	var receipt := FileAccess.open(OS.get_environment("GODRENDER_SCENE_RECEIPT"),FileAccess.WRITE)
	if receipt == null:
		get_tree().quit(2)
		return
	receipt.store_string(JSON.stringify({"loaded_textures":loaded,"frames_requested":total,"fps":fps,"object_path":cfg.has("train"),"renderer":RenderingServer.get_video_adapter_name(),"rendering_method":RenderingServer.get_current_rendering_method()}))
	receipt.close()
	update_world(0.0)
func update_world(t: float) -> void:
	var p: float = clampf(t/maxf(1.0/fps,float(total-1)/fps),0.0,1.0)
	mat.set_shader_parameter("frame_clock",t)
	if train_follow != null:
		train_follow.progress_ratio = p
		var z: float = lerpf(1.0,float(cfg["train"]["scale_end"]),p)
		train_follow.scale = Vector2(z,z)
	# All layers move together under a deliberately restrained camera; object travel is separate.
	var zoom: float = lerpf(1.035,1.06,p)
	parent.scale = Vector2(zoom,zoom)
	parent.position = Vector2(640,360)*(1.0-zoom)
func _process(_delta: float) -> void:
	update_world(float(tick)/fps)
	tick += 1
