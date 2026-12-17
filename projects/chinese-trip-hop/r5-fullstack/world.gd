extends Node2D
var cfg: Dictionary
var world: Node2D
var planes: Array[Sprite2D] = []
var follow: PathFollow2D
var bone: Bone2D
var base_positions: Array[Vector2] = []
var texture_hashes: Dictionary = {}
var tick: int = 0
var frames: int
var light: Sprite2D
var steam: Sprite2D
func load_tex(role: String) -> ImageTexture:
	var rec: Dictionary = cfg["textures"][role]
	var p: String = rec["path"]
	if FileAccess.get_sha256(p) != rec["sha256"]:
		push_error("Texture hash mismatch " + role)
		get_tree().quit(2)
		return null
	var im := Image.load_from_file(p)
	if im == null or im.is_empty():
		get_tree().quit(2)
		return null
	texture_hashes[role] = rec["sha256"]
	return ImageTexture.create_from_image(im)
func sprite(role: String, parent: Node, center: bool = false) -> Sprite2D:
	var s := Sprite2D.new()
	s.texture = load_tex(role)
	s.centered = center
	parent.add_child(s)
	return s
func _ready() -> void:
	var v: Variant = JSON.parse_string(FileAccess.get_file_as_string(OS.get_environment("GODRENDER_SCENE_CONFIG")))
	if not v is Dictionary:
		get_tree().quit(2)
		return
	cfg = v
	frames = int(cfg["frames"])
	world = Node2D.new()
	add_child(world)
	var mode: String = cfg["mode"]
	if mode == "depth":
		for role: String in ["far","middle","near"]:
			planes.append(sprite(role,world))
			base_positions.append(Vector2.ZERO)
	elif mode == "rig":
		sprite("background",world)
		var sk := Skeleton2D.new()
		world.add_child(sk)
		var root := Bone2D.new()
		root.position = Vector2(float(cfg["pivot"][0]),float(cfg["pivot"][1]))
		root.rest = root.transform
		sk.add_child(root)
		bone = Bone2D.new()
		bone.position = Vector2(0,28)
		root.add_child(bone)
		bone.rest = bone.transform
		var cloth := sprite("cloth",bone)
		cloth.position = -root.position-bone.position
	elif mode == "train":
		sprite("background",world)
		var path := Path2D.new()
		var curve := Curve2D.new()
		var start := Vector2(float(cfg["center"][0]),float(cfg["center"][1]))
		curve.add_point(start)
		curve.add_point(start+Vector2(float(cfg["travel"][0]),float(cfg["travel"][1])))
		path.curve = curve
		world.add_child(path)
		follow = PathFollow2D.new()
		follow.loop = false
		follow.rotates = false
		path.add_child(follow)
		sprite("train",follow,true)
		light = sprite("headlight",follow,true)
		steam = sprite("steam",follow,true)
		steam.z_index = 1
		sprite("occluder",world)
	else:
		get_tree().quit(2)
		return
	var f := FileAccess.open(OS.get_environment("GODRENDER_SCENE_RECEIPT"),FileAccess.WRITE)
	if f == null:
		get_tree().quit(2)
		return
	f.store_string(JSON.stringify({"mode":mode,"loaded_textures":texture_hashes,"renderer":RenderingServer.get_video_adapter_name(),"rendering_method":RenderingServer.get_current_rendering_method(),"plane_count":planes.size(),"bone_count":2 if bone != null else 0,"path_object":follow != null,"frames":frames}))
	f.close()
	update_scene(0.0)
func update_scene(t: float) -> void:
	var q: float = clampf(t*24.0/maxf(1.0,float(frames-1)),0.0,1.0)
	var eased: float = q*q*(3.0-2.0*q)
	if planes.size() == 3:
		planes[0].position = Vector2(-2.0,0.0)*(eased-0.5)
		planes[1].position = Vector2(-8.0,1.0)*(eased-0.5)
		planes[2].position = Vector2(-17.0,3.0)*(eased-0.5)
	if bone != null:
		bone.rotation = deg_to_rad(0.65)*sin(t*2.6)+deg_to_rad(0.32)*sin(t*4.4)
	if follow != null:
		follow.progress_ratio = eased
		var z: float = lerpf(1.0,1.10,eased)
		follow.scale = Vector2(z,z)
		light.modulate.a = 0.65+0.19*sin(t*1.7)
		steam.position = Vector2(-12.0-8.0*sin(t*0.7),-14.0-9.0*sin(t*1.3))
		steam.modulate.a = 0.35+0.13*sin(t*1.9)
	var zoom: float = lerpf(1.035,1.055,eased)
	world.scale = Vector2(zoom,zoom)
	world.position = Vector2(640,360)*(1.0-zoom)
func _process(_delta: float) -> void:
	update_scene(float(tick)/24.0)
	tick += 1
