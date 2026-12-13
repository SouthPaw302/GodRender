shader_type canvas_item;
render_mode unshaded;
uniform sampler2D source_tex : source_color, filter_linear, repeat_disable;
uniform sampler2D depth_tex : filter_linear, repeat_disable;
uniform sampler2D subject_tex : filter_linear, repeat_disable;
uniform sampler2D window_tex : filter_linear, repeat_disable;
uniform sampler2D lamp_tex : filter_linear, repeat_disable;
uniform sampler2D foreground_tex : filter_linear, repeat_disable;
uniform bool has_depth=false;
uniform bool has_window=false;
uniform bool has_foreground=false;
uniform float frame_clock=0.0;
uniform float fps=24.0;
uniform float duration=6.0;
uniform float start=0.0;
uniform float zoom_from=1.02;
uniform float zoom_to=1.04;
uniform float pan_x=0.0;
uniform float pan_y=0.0;
uniform float depth_shift=0.0;
uniform float rain_strength=0.0;
uniform float haze_strength=0.0;
uniform float practical_strength=0.0;
uniform float reflection_strength=0.0;
uniform float fade_out=0.0;
uniform float coastal_cloud_strength=0.0;
uniform float coastal_moon_strength=0.0;
float hash2(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float rain(vec2 u,float t,vec2 cells,float speed,float seed,float width){
	vec2 v=vec2(u.x+u.y*0.13,u.y)*cells;
	v.y-=t*speed;
	vec2 id=floor(v); vec2 f=fract(v);
	float x=0.14+0.72*hash2(id+vec2(seed,17.0));
	float streak=1.0-smoothstep(width,width+0.045,abs(f.x-x));
	return streak*smoothstep(0.04,0.20,f.y)*(1.0-smoothstep(0.56,0.82,f.y))*smoothstep(0.26,0.78,hash2(id+vec2(seed*2.3,seed)));
}
void fragment(){
	float local=frame_clock;float t=start+local;
	float q=clamp(local/max(0.01,duration-1.0/fps),0.0,1.0);
	q=q*q*(3.0-2.0*q);
	float z=mix(zoom_from,zoom_to,q);
	vec2 u=clamp((UV-vec2(0.5))/z+vec2(0.5)+vec2(pan_x,pan_y)*(q-0.5),vec2(0.002),vec2(0.998));
	float protect=smoothstep(0.05,0.8,texture(subject_tex,u).r);
	float depth=has_depth?texture(depth_tex,u).r:0.5;
	float fg=has_foreground?texture(foreground_tex,u).r:0.0;
	float pane=has_window?texture(window_tex,u).r:1.0;
	float environment=(1.0-protect)*pane;
	vec2 shift=vec2((q-0.5)*depth_shift,0.05*depth_shift*sin(t*0.7))*(depth-0.5)*(0.25+0.75*max(fg,pane))*(1.0-protect);
	vec2 uv=clamp(u+shift,vec2(0.001),vec2(0.999));
	vec3 c=texture(source_tex,uv).rgb;
	// Coastal adaptation of the American Empire multiplane system: original cloud
	// texture moves independently of camera and protected geometry.
	vec2 drift=vec2(0.004+0.014*q,0.002*sin(t*0.38));
	vec2 sky_uv=clamp(u-drift,vec2(.002),vec2(.998));
	float sky_weight=environment*texture(window_tex,sky_uv).r*(1.0-smoothstep(.05,.8,texture(subject_tex,sky_uv).r));
	vec3 advected=texture(source_tex,sky_uv).rgb;
	c=mix(c,advected,clamp(coastal_cloud_strength*sky_weight,0.0,.92));
	// Moving atmospheric veil stays behind the protected subject.
	float cloud_wave=0.5+0.5*sin(u.x*19.0+u.y*12.0-t*0.48);
	c=mix(c,c*vec3(.86,.91,1.04),sky_weight*coastal_cloud_strength*cloud_wave*.24);
	// Keep the existing moon disk stationary. Vary only surrounding illumination.
	float moon=texture(lamp_tex,u).r*(1.0-protect);
	c+=vec3(.045,.065,.105)*moon*coastal_moon_strength*(.65+.35*sin(t*.52));
	float far=rain(uv,t,vec2(92.0,24.0),6.4,13.0,0.035);
	float near=rain(uv,t,vec2(48.0,12.0),9.4,53.0,0.024);
	c=mix(c,vec3(0.67,0.77,0.88),clamp(rain_strength*environment*(far*0.12+near*0.22),0.0,0.38));
	float haze=(0.5+0.5*sin(uv.x*14.0+uv.y*7.0-t*0.3))*(1.0-depth);
	c=mix(c,vec3(0.36,0.44,0.53),environment*haze*haze_strength*0.15);
	float lamp=texture(lamp_tex,u).r*(1.0-protect);
	c*=1.0+lamp*practical_strength*0.08*sin(t*1.7);
	float lum=dot(c,vec3(0.299,0.587,0.114));
	float shine=pow(0.5+0.5*sin(uv.y*112.0-t*4.9+uv.x*37.0),12.0)*pow(0.5+0.5*cos(uv.x*83.0+t*0.8),6.0);
	c+=vec3(0.10,0.12,0.15)*shine*environment*reflection_strength*smoothstep(0.28,0.74,lum);
	if(fade_out>0.0)c*=clamp((duration-1.0/fps-local)/fade_out,0.0,1.0);
	COLOR=vec4(clamp(c,vec3(0.0),vec3(1.0)),1.0);
}
