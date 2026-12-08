extends ColorRect
var stage: ShaderMaterial
var frame_index: int = 0
var fps: float = 24.0
func _ready() -> void:
	var config_path: String = OS.get_environment("GODRENDER_SCENE_CONFIG")
	var receipt_path: String = OS.get_environment("GODRENDER_SCENE_RECEIPT")
	if config_path.is_empty() or receipt_path.is_empty():
		get_tree().quit(2)
		return
	var cfg: Variant = JSON.parse_string(FileAccess.get_file_as_string(config_path))
	if not cfg is Dictionary:
		get_tree().quit(2)
		return
	stage = ShaderMaterial.new()
	stage.shader = load("res://stage.gdshader")
	material = stage
	var blank: Image = Image.create(2,2,false,Image.FORMAT_RGBA8)
	blank.fill(Color.BLACK)
	var empty: ImageTexture = ImageTexture.create_from_image(blank)
	var loaded: Dictionary = {}
	for role: String in ["source","depth","subject","window","lamp","foreground","variant","clean","bolt","phone"]:
		var tex: ImageTexture = empty
		if cfg["paths"].has(role):
			var path: String = cfg["paths"][role]
			var img: Image = Image.load_from_file(path)
			var hash: String = FileAccess.get_sha256(path)
			if img == null or img.is_empty() or hash != cfg["hashes"][role]:
				get_tree().quit(2)
				return
			tex = ImageTexture.create_from_image(img)
			loaded[role] = hash
		stage.set_shader_parameter(role+"_tex",tex)
	if not loaded.has("source") or not loaded.has("depth") or not loaded.has("variant") or not loaded.has("clean"):
		get_tree().quit(2)
		return
	for key: String in cfg["parameters"]:
		stage.set_shader_parameter(key,cfg["parameters"][key])
	fps = float(cfg["parameters"]["fps"])
	stage.set_shader_parameter("has_depth",loaded.has("depth"))
	stage.set_shader_parameter("has_window",loaded.has("window"))
	stage.set_shader_parameter("has_foreground",loaded.has("foreground"))
	stage.set_shader_parameter("frame_clock",0.0)
	var receipt: FileAccess = FileAccess.open(receipt_path,FileAccess.WRITE)
	if receipt == null:
		get_tree().quit(2)
		return
	receipt.store_string(JSON.stringify({"loaded_textures":loaded,"parameters":cfg["parameters"]}))
	receipt.close()
func _process(_delta: float) -> void:
	if stage != null:
		stage.set_shader_parameter("frame_clock",float(frame_index)/fps)
		frame_index += 1
