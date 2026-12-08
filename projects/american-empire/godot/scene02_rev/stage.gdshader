shader_type canvas_item;
render_mode unshaded;
uniform sampler2D source_tex : source_color,filter_linear,repeat_disable;
uniform sampler2D variant_tex : source_color,filter_linear,repeat_disable;
uniform sampler2D clean_tex : source_color,filter_linear,repeat_disable;
uniform sampler2D depth_tex : filter_linear,repeat_disable;
uniform sampler2D subject_tex : filter_linear,repeat_disable;
uniform sampler2D window_tex : filter_linear,repeat_disable;
uniform sampler2D lamp_tex : filter_linear,repeat_disable;
uniform sampler2D foreground_tex : filter_linear,repeat_disable;
uniform sampler2D bolt_tex : filter_linear,repeat_disable;
uniform sampler2D phone_tex : filter_linear,repeat_disable;
uniform bool has_depth=true;
uniform bool has_window=true;
uniform bool has_foreground=true;
uniform float fps=24.0;
uniform float frame_clock=0.0;
uniform float duration=6.0;
uniform float start=0.0;
uniform float hero=1.0;
uniform float shot_id=1.0;
uniform float zoom_from=1.02;
uniform float zoom_to=1.04;
uniform float cx0=0.5;
uniform float cy0=0.5;
uniform float cx1=0.5;
uniform float cy1=0.5;
uniform float rain_strength=1.0;
uniform float haze_strength=0.8;
uniform float depth_shift=0.04;
uniform float variant_weight=0.32;
uniform float practical_strength=0.65;
uniform float reflection_strength=0.8;
uniform float move_begin=0.0;
uniform float move_end=1.0;
uniform float system_mode=0.0;
float hash2(vec2 p){return fract(sin(dot(p,vec2(127.1,311.7)))*43758.5453);}
float smooth01(float x){x=clamp(x,0.0,1.0);return x*x*(3.0-2.0*x);}
float rain(vec2 u,float t,vec2 cells,float speed,float seed,float width,float length){
 vec2 v=vec2(u.x+u.y*0.12,u.y)*cells;v.y-=t*speed;
 vec2 id=floor(v);vec2 f=fract(v);
 float x=0.12+0.76*hash2(id+vec2(seed,17.0));
 float streak=1.0-smoothstep(width,width+0.055,abs(f.x-x));
 return streak*smoothstep(0.02,0.18,f.y)*(1.0-smoothstep(length,min(0.99,length+0.18),f.y))*smoothstep(0.25,0.85,hash2(id+vec2(seed*2.3,seed)));
}
void fragment(){
 float local=frame_clock;float t=start+local;float q=smooth01((local/duration-move_begin)/max(.01,move_end-move_begin));
 float z=mix(zoom_from,zoom_to,q);
 vec2 center=clamp(mix(vec2(cx0,cy0),vec2(cx1,cy1),q),vec2(0.5/z),vec2(1.0-0.5/z));
 vec2 u=clamp((UV-vec2(0.5))/z+center,vec2(.001),vec2(.999));
 float protect=smoothstep(.025,.7,texture(subject_tex,u).r);
 float dep=texture(depth_tex,u).r;float fg=texture(foreground_tex,u).r;float pane=texture(window_tex,u).r;
 float env=(1.0-protect)*pane;
 // Differential planes, with no displacement of the protected figure.
 vec2 shift=vec2((q-.5)*depth_shift,.05*depth_shift*sin(t*.65))*(dep-.44)*(0.18+0.82*max(fg,pane))*(1.0-protect);
 vec2 uv=clamp(u+shift,vec2(.001),vec2(.999));
 vec3 devices=texture(phone_tex,u).rgb*(1.0-protect);
 vec3 c=texture(clean_tex,uv).rgb;
 // Original art remains the full-resolution base; reviewed candidates can vary only the environment.
 vec3 edit=texture(variant_tex,uv).rgb;
 float vmask=(1.0-protect)*clamp(max(pane,texture(lamp_tex,u).r*.45),0.0,1.0);
 c+=clamp(edit-c,vec3(-.11),vec3(.11))*vmask*variant_weight*(.84+.16*sin(t*.42));
 // Local physical device changes, not a global cyan pulse.
 float d1=smooth01((t-(start+1.0))/1.4);
 float d2=smooth01((t-(start+2.6))/1.5);
 float d3=smooth01((t-(start+4.0))/1.7);
 if(system_mode>0.5&&system_mode<2.5){
   float d=devices.r*d1+devices.g*d2+devices.b*d3;
   c+=vec3(.018,.22,.28)*d*(.85+.15*sin(t*1.15));
   // Local reflected light falloff from existing physical indicator masks.
   float spill=0.0;
   for(int k=0;k<8;k++){
     float a=float(k)*0.785398;
     vec3 sm=texture(phone_tex,clamp(u+vec2(cos(a),sin(a))*.018,vec2(.001),vec2(.999))).rgb;
     spill+=(sm.r*d1+sm.g*d2+sm.b*d3)*.125;
   }
   c+=vec3(.012,.075,.10)*spill*(1.0-protect);
 }
 // Organized, one-directional building-light bands beneath the storm.
 if(system_mode>2.5){
   float band=smooth01((local/duration-uv.x*.58)/.34);
   float lit=smoothstep(.25,.65,dot(c,vec3(.299,.587,.114)));
   float warm=smoothstep(.025,.14,c.r-c.b);
   c+=vec3(.23,.17,.065)*env*lit*warm*band;
 }
 // One restrained distant lightning event, isolated to the glass/exterior.
 float flash=max(exp(-abs(t-48.8)*(t<48.8?24.0:3.1)),0.55*exp(-abs(t-53.4)*(t<53.4?22.0:4.2)));
 c+=vec3(.24,.28,.34)*env*flash;
 float far=rain(uv,t,vec2(100.0,27.0),6.2,11.0,.03,.36);
 float near=rain(uv,t,vec2(43.0,12.0),10.1,53.0,.024,.58);
 float glass=rain(uv,t,vec2(27.0,6.0),.9,81.0,.017,.48);
 float gust=.98+.21*sin(t*.38)+.09*sin(t*1.17);
 float rain_alpha=rain_strength*gust*env*(far*.19+near*.34+glass*.20);
 c=mix(c,vec3(.66,.78,.9),clamp(rain_alpha,0.0,.52));
 float haze=(.52+.48*sin(uv.x*11.0+uv.y*6.0-t*.28))*(1.0-dep);
 c=mix(c,vec3(.37,.46,.57),env*haze*haze_strength*.24);
 float luma=dot(c,vec3(.299,.587,.114));
 float shine=pow(.5+.5*sin(uv.y*115.0-t*5.4+uv.x*36.0),10.0)*pow(.5+.5*cos(uv.x*79.0+t*.92),6.0);
 c+=vec3(.19,.22,.26)*shine*env*reflection_strength*smoothstep(.22,.72,luma);
 float road=pow(.5+.5*sin(uv.y*88.0-t*3.2),14.0)*pow(.5+.5*cos(uv.x*63.0+t*.35),16.0);
 c+=vec3(.22,.13,.055)*road*env*reflection_strength*smoothstep(.44,.82,uv.y)*smoothstep(.22,.63,luma);
 float practical=texture(lamp_tex,u).r*(1.0-protect);
 c*=1.0+practical*practical_strength*(.065*sin(t*1.7)+.02*sin(t*4.6));
 // No fade to black: Scene 02 ends on forward action into Scene 03.
 COLOR=vec4(clamp(c,vec3(0.0),vec3(1.0)),1.0);
}
