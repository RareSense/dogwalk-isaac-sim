# The release sky's cloud cover made by Godot itself, to check simulation/godot_noise.py against (LOOK-02).
#
#   <godot 4.4> --headless --script godot_cloud_reference.gd -- <output folder>
#
# Mirrors NoiseTexture2D._generate_texture for source/levels/world.tscn's sky_cover: a FastNoiseLite at the
# release's frequency (every other setting Godot's default), its seamless 512 x 512 image (inverted, skirt
# 0.073, not normalised), then the colour ramp read at each pixel's luminance. Writes clouds-grey.png (before
# the ramp) and clouds.png (after it).
extends SceneTree


func _init() -> void:
	var out: String = OS.get_cmdline_user_args()[0]
	var noise := FastNoiseLite.new()
	noise.frequency = 0.0047
	var grey: Image = noise.get_seamless_image(512, 512, true, false, 0.073, false)
	grey.save_png(out.path_join("clouds-grey.png"))
	var ramp := Gradient.new()
	ramp.offsets = PackedFloat32Array([0.34773, 0.602436, 0.614618])
	ramp.colors = PackedColorArray([Color(0, 0, 0, 1), Color(0.0765307, 0.0765307, 0.0765307, 1), Color(1, 1, 1, 1)])
	var clouds := Image.create_empty(512, 512, false, Image.FORMAT_RGBA8)
	for y in 512:
		for x in 512:
			clouds.set_pixel(x, y, ramp.sample(grey.get_pixel(x, y).get_luminance()))
	clouds.save_png(out.path_join("clouds.png"))
	print("GODOT_CLOUDS ", out)
	quit()
