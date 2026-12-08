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
 float phone=texture(phone_tex,uv).r*(1.0-protect);
 if(shot_id>2.5&&shot_id<3.5&&t>=12.5&&t<=15.05){
   float tau=t-12.5;float e=smooth01(tau/.1)*(1.0-smooth01((tau-2.25)/.3));
   uv.x+=phone*0.0012*sin(tau*75.4)*e;
 }
 vec3 c=texture(clean_tex,uv).rgb;
 // Source-conditioned FLUX derivative adds variation only in environmental regions.
 // Preserve native source resolution: constrain color/texture difference, never replace subject.
 vec3 edit=texture(variant_tex,uv).rgb;
 float vmask=(1.0-protect)*(hero<1.5?1.0:clamp(max(pane,texture(lamp_tex,u).r*.6),0.0,1.0));
 if(hero>4.5&&hero<5.5){vmask*=smoothstep(.43,.52,uv.y);}
 c+=clamp(edit-c,vec3(-.18),vec3(.18))*vmask*variant_weight*(.78+.22*sin(t*.46));
 // Original lightning ink only at the scripted flash.
 if(hero>4.5&&hero<5.5){
   float flash=exp(-abs(t-58.35)*(t<58.35?22.0:3.7));
   c=mix(c,texture(source_tex,uv).rgb,clamp(texture(bolt_tex,uv).r*flash*1.5,0.0,1.0));
   c+=vec3(.26,.31,.38)*flash*env;
   c+=vec3(.08,.075,.064)*flash*(1.0-protect)*texture(lamp_tex,u).r;
 }
 float far=rain(uv,t,vec2(100.0,27.0),6.2,11.0,.03,.36);
 float near=rain(uv,t,vec2(43.0,12.0),10.1,53.0,.024,.58);
 float glass=rain(uv,t,vec2(27.0,6.0),.9,81.0,.017,.48);
 float rain_alpha=rain_strength*env*(far*.14+near*.29+glass*(hero<1.5?.015:.15));
 c=mix(c,vec3(.66,.78,.9),clamp(rain_alpha,0.0,.42));
 float haze=(.52+.48*sin(uv.x*11.0+uv.y*6.0-t*.28))*(1.0-dep);
 c=mix(c,vec3(.37,.46,.57),env*haze*haze_strength*.16);
 float luma=dot(c,vec3(.299,.587,.114));
 float shine=pow(.5+.5*sin(uv.y*115.0-t*5.4+uv.x*36.0),10.0)*pow(.5+.5*cos(uv.x*79.0+t*.92),6.0);
 c+=vec3(.13,.15,.18)*shine*env*reflection_strength*smoothstep(.22,.72,luma);
 float road=pow(.5+.5*sin(uv.y*88.0-t*3.2),14.0)*pow(.5+.5*cos(uv.x*63.0+t*.35),16.0);
 c+=vec3(.16,.09,.036)*road*env*reflection_strength*smoothstep(.44,.82,uv.y)*smoothstep(.22,.63,luma);
 float practical=texture(lamp_tex,u).r*(1.0-protect);
 c*=1.0+practical*practical_strength*(.065*sin(t*1.7)+.02*sin(t*4.6));
 if(shot_id>2.5&&shot_id<3.5&&t>=12.5&&t<=15.05)c+=vec3(.055,.09,.13)*phone*(.5+.5*sin(t*12.0));
 if(shot_id>10.5&&shot_id<12.5)c+=vec3(.025,.027,.03)*env*smooth01((t-66.0)/11.5);
 if(shot_id>11.5)c*=clamp((79.958333-t)/2.458333,0.0,1.0);
 COLOR=vec4(clamp(c,vec3(0.0),vec3(1.0)),1.0);
}
