// Camera faces +Z. The neutral projection reproduces the source texels exactly.
uniform vec2 size, origin, span;
uniform vec2 divisions;
uniform vec4 box;
uniform int passId, flock, owner, jointCount, eyeCount, schooling;
uniform float phase;
uniform sampler2D picture, visibility, reveal, clearSet;
const vec2 design=vec2(720.,450.);
#ifdef VERTEX
// Weight ellipsoid, joint origin and rest depth, translation/roll/stretch,
// pitch/yaw. A fixed anatomical point can be driven by several joints.
uniform vec4 joints[4*56];
out vec2 coord;
out float depth, shade;
mat2 rotate(float a){float s=sin(a),c=cos(a);return mat2(c,s,-s,c);}
void main(){
    depth=0.;shade=0.;
    if(passId!=1){
        gl_Position=gl_Vertex;
        coord=passId==2?.5+.5*gl_Vertex.xy:origin+span*(.5+.5*gl_Vertex.xy);
        return;
    }
    const vec2 stepCorner[6]=vec2[6](vec2(0,0),vec2(1,0),vec2(0,1),vec2(0,1),vec2(1,0),vec2(1,1));
    int index=gl_VertexID/6;
    vec2 q=(vec2(index%int(divisions.x),index/int(divisions.x))+stepCorner[gl_VertexID%6])/divisions;
    vec2 p=mix(box.xy,box.zw,q);
    coord=p/design;
    vec3 delta=vec3(0.);
    if(schooling==1){
        // Deeper individuals have a smaller projected stroke. Pin the frame.
        float k=smoothstep(0.,21.,min(min(p.x,p.y),min(720.-p.x,450.-p.y)));
        float wave=p.x*.031+p.y*.047+phase*1.23;
        delta=k*vec3(1.25*sin(phase*.72+.023*p.y)+.48*cos(wave),
                     .93*cos(phase*.88+.022*p.x)+.38*sin(wave),1.3*sin(wave));
    }
    for(int i=0;i<jointCount;i++){
        vec4 area=joints[i*4];
        vec2 u=(p-area.xy)/area.zw;
        float d=dot(u,u);
        if(d>=1.)continue;
        vec4 hinge=joints[i*4+1], flex=joints[i*4+2], swivel=joints[i*4+3];
        float w=1.-smoothstep(hinge.w,1.,d);
        if(flock==1 && owner==5 && (i==1 || i==2))w*=smoothstep(380.,422.,p.x);
        float h=hinge.z*sqrt(1.-d);
        vec3 rest=vec3(p-hinge.xy,h);
        vec3 local=rest;
        local.yz=rotate(swivel.x)*local.yz;
        local.xz=rotate(swivel.y)*local.xz;
        local.xy=rotate(flex.z)*local.xy*(1.+flex.w);
        delta+=(local-rest+vec3(flex.xy,0.))*w;
        depth+=h*w;
        shade+=w*(.078*(local.z-rest.z)/max(hinge.z,16.)+.022*swivel.x);
    }
    // Preserve registration at rest. Project rotations out of the photo plane.
    float perspective=1./(1.-delta.z/2200.);
    vec2 centre=(box.xy+box.zw)*.5;
    vec2 pixel=centre+(p+delta.xy-centre)*perspective;
    depth+=delta.z;
    vec2 margin=min(p,design-p);
    pixel=mix(p,pixel,smoothstep(vec2(0.),vec2(21.),margin));
    vec2 screen=(pixel/design-origin)/span;
    float behind=(flock==1 && owner==5)?.42:0.;
    gl_Position=vec4(screen*2.-1.,clamp(behind-.002*depth,-.98,.98),1.);
}
#else
in vec2 coord;
in float depth,shade;
uniform vec4 eyes[16];
float coverage(float label){
    return flock==1?mod(floor(label*255.+.5),32.)/31.:label;
}
vec3 background(vec2 uv){
    vec3 original=texture(picture,uv).rgb;
    vec2 stepPx=texture(reveal,uv).rg*255.-128.;
    float radius=length(stepPx);
    if(radius<.05)return original;
    // Pull from visible sky, water or ground on progressively coarser levels.
    // Every sample is premultiplied by the visibility of the static background.
    float lod=clamp(log2(radius+1.)+.78,1.,8.);
    vec4 a=textureLod(clearSet,uv,lod);
    vec4 b=textureLod(clearSet,uv,min(lod+1.45,9.));
    vec4 light=a+.34*b;
    vec3 set=light.rgb/max(light.a,.0001);
    return mix(original,set,smoothstep(.05,1.47,radius));
}
// Reconstruct subpixel fur and scales from the 4K texture, once per frame.
// On a smaller surface use an area footprint instead of a point sample.
vec3 detail(vec2 uv){
    const vec2 texel=1./vec2(3840.,2400.);
    vec2 footprint=span/size;
    if(footprint.y>texel.y*1.28){
        vec2 a=.25*footprint, b=a*vec2(1.,-1.);
        return .25*(texture(picture,uv+a).rgb+texture(picture,uv-a).rgb+
                    texture(picture,uv+b).rgb+texture(picture,uv-b).rgb);
    }
    vec2 f=fract(uv/texel-.5);
    vec2 strength=.47*f*(1.-f);
    vec3 mid=texture(picture,uv).rgb;
    vec3 dx=texture(picture,uv+vec2(texel.x,0)).rgb+texture(picture,uv-vec2(texel.x,0)).rgb;
    vec3 dy=texture(picture,uv+vec2(0,texel.y)).rgb+texture(picture,uv-vec2(0,texel.y)).rgb;
    return mid+clamp(strength.x*(2.*mid-dx)+strength.y*(2.*mid-dy),-.051,.051);
}

// Recessed pupil behind curved upper and lower eyelids. Lids occlude the iris
// independently, with a very short pause at closure and a longer opening.
vec3 face(vec2 uv){
    vec2 pos=uv*design;
    for(int i=0;i<eyeCount;i++){
        vec4 eye=eyes[2*i], action=eyes[2*i+1];
        vec2 d=pos-eye.xy;
        if(dot(d,d)>4.*dot(eye.zw,eye.zw))continue;
        float s=sin(action.x), c=cos(action.x);
        mat2 turn=mat2(c,s,-s,c);
        vec2 q=(transpose(turn)*d)/eye.zw;
        float r=dot(q,q);
        if(r>1.85)continue;
        float arc=sqrt(max(0.,1.-q.x*q.x));
        float shut=action.y;
        float top=arc*(-1.18+1.63*shut);
        float bottom=arc*(1.14-.81*shut);
        float cover=1.-smoothstep(-.1,.07,min(q.y-top,bottom-q.y));
        float feather=1.-smoothstep(.87,1.54,r);
        vec2 gaze=vec2(action.z,.34*action.z)*(1.-smoothstep(.14,.77,r));
        vec3 iris=texture(picture,uv-turn*(gaze*eye.zw)/design).rgb;
        vec2 lid=vec2(q.x,sign(q.y-.39*arc)*(1.25+.33*abs(q.y-.39*arc)));
        vec3 coat=texture(picture,(eye.xy+turn*(lid*eye.zw))/design).rgb;
        float seam=exp(-96.*pow(abs(q.y-.39*arc),2.));
        coat*=1.-.65*seam*shut;
        return mix(iris,coat,feather*cover*smoothstep(.02,.28,shut));
    }
    return detail(uv);
}
void main(){
    if(passId==2){
        float openSky=1.-step(.4,length(texture(reveal,coord).rg*255.-128.));
        gl_FragColor=vec4(texture(picture,coord).rgb,1.)*openSky;
        return;
    }
    if(passId==0){ gl_FragColor=vec4(background(coord),0.);return; }
    vec2 sampleAt=coord;
    float alpha=1.;
    if(schooling==0){
        float label=texture(visibility,coord).r;
        if(flock==1){
            ivec2 ix=clamp(ivec2(coord*vec2(3840,2400)),ivec2(0),ivec2(3839,2399));
            label=texelFetch(visibility,ix,0).r;
            int id=int(label*255.+.5)/32;
            vec2 p=coord*design;
            // The nearer bird hides the fifth goose's tail at rest. Register a
            // second feather patch from the same flock behind the leading wing.
            if(owner==5 && p.x<348.){
                float section=clamp((348.-p.x)/20.,0.,1.);
                float top=194.+30.*section;
                float bottom=247.-13.*section*section;
                if(p.x>=328. && p.y>=top && p.y<bottom){
                    float y=mix(203.,243.,(p.y-top)/(bottom-top));
                    sampleAt=vec2(348.+.68*(348.-p.x),mix(p.y,y,smoothstep(0.,.8,section)))/design;
                    label=191./255.;
                }else{
                    if(p.x>334. || p.y<217.)discard;
                    vec2 other=(p-vec2(374,219))/vec2(.72,.61)+vec2(183,247);
                    sampleAt=other/design;
                    label=texelFetch(visibility,ivec2(sampleAt*vec2(3840,2400)),0).r;
                    if(int(label*255.+.5)/32!=1 || other.y<235.+max(0.,150.-other.x)*.39 || other.x<93.)discard;
                }
            }else if(id!=owner)discard;
            if(owner==1 && (p.x>304. || (p.x>295. && p.y>217.)))discard;
            if(owner==4 && p.y<225. && p.x>331.+(p.y-207.)*.46)discard;
        }
        alpha=coverage(label);
        if(alpha<.006)discard;
    }
    vec3 color=face(sampleAt);
    color*=1.+clamp(shade,-.088,.074);
    gl_FragColor=vec4(color,alpha);
}
#endif
