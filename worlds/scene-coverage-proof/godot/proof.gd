extends Node2D
var tick: int = 0
func _process(_delta: float) -> void:
	tick += 1
	queue_redraw()
func _draw() -> void:
	draw_rect(Rect2(0,0,320,180), Color(0.09,0.12,0.20))
	draw_rect(Rect2(35,30,250,120), Color(0.14,0.22,0.30), false, 2.0)
	draw_circle(Vector2(32.0 + float(tick) * 9.0,90.0), 18.0,Color(0.95,0.70,0.28))
