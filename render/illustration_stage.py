"""Bounded configuration for the reusable native source-illustration scene."""
import math
SCENE="worlds/illustration-stage/godot/stage.tscn"
ROLES={"source","depth","subject","analysis","window","lamp","foreground"}
LIMITS={"zoom_from":(1.0,1.25),"zoom_to":(1.0,1.25),"pan_x":(-.08,.08),"pan_y":(-.08,.08),"depth_shift":(0,.05),"rain_strength":(0,1.5),"haze_strength":(0,1.0),"practical_strength":(0,1.0),"reflection_strength":(0,1.0),"fade_out":(0,5.0)}
DEFAULTS={"zoom_from":1.02,"zoom_to":1.04,**{k:0.0 for k in LIMITS if k not in {"zoom_from","zoom_to"}}}
def parameters(values,*,fps,duration,start,roles):
    if not isinstance(values,dict) or set(values)-set(LIMITS):raise ValueError("unknown native illustration parameter")
    if not set(roles)<=ROLES or "source" not in roles:raise ValueError("unsupported illustration texture role")
    p=DEFAULTS|values
    for k,(lo,hi) in LIMITS.items():
        if type(p[k]) not in {int,float} or not math.isfinite(p[k]) or not lo<=p[k]<=hi:raise ValueError("unbounded illustration parameter: "+k)
    if p["depth_shift"] and "depth" not in roles:raise ValueError("depth movement requires real depth evidence")
    if p["practical_strength"] and "lamp" not in roles:raise ValueError("practical lighting needs an authored mask")
    if p["fade_out"]>duration:raise ValueError("fade cannot exceed shot duration")
    return {"fps":fps,"duration":duration,"start":start,**p}
