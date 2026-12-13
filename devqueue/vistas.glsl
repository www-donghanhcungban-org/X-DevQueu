// All image coordinates have their origin at the top of the desktop.
uniform sampler2D picture, prior, live;
uniform int posed, media;
uniform sampler2D lumaPlane, uvPlane;
uniform vec2 filmOrigin, filmSpan;
uniform vec2 sharkOffset;
uniform vec2 size, origin, span, source;
uniform int style;
uniform float time, fadeIn;

const float TAU=6.2831853;
float sat(float x){return clamp(x,0.,1.);}
float hash(vec2 p){
    vec3 a=fract(vec3(p.xyx)*vec3(.1031,.103,.0973));
    a+=dot(a,a.yzx+33.33);
    return fract((a.x+a.y)*a.z);
}
float noise(vec2 p){
    vec2 i=floor(p), f=fract(p);
    f=f*f*(3.-2.*f);
    return mix(mix(hash(i), hash(i+vec2(1,0)), f.x),
               mix(hash(i+vec2(0,1)), hash(i+1.), f.x), f.y);
}
float cloud(vec2 p){
    mat2 m=mat2(1.73,1.,-1.,1.73);
    return noise(p)*.57+noise(m*p)*.29+noise(m*m*p)*.14;
}
float glow(vec2 d, float k){return exp2(-k*dot(d,d));}
mat2 rot(float a){float c=cos(a),s=sin(a); return mat2(c,s,-s,c);}
float luminance(vec3 c){return dot(c,vec3(.23,.66,.11));}

// Independent wind fields at three distances. Each projected particle has its own
// spin, drift and depth of field. Seeds remain fixed when the frame rate changes.
vec4 drift(vec2 p,float z,int mode){
    bool flake=mode==4;
    bool petal=mode==8;
    bool ember=mode==12;
    float t=time;
    float count=mix(flake?29.:18.,petal?5.:8.,z);
    vec2 wind=vec2(petal?.022:.008,flake?.037:petal?.05:-.008);
    vec2 grid=(p-t*wind*(.48+z))*count+z*117.;
    vec2 cell=floor(grid);
    float h=hash(cell), k=hash(cell+75.7);
    vec2 delta=fract(grid)-.5;
    float phase=h*TAU+t*(.42+k*.77);
    delta-=vec2(.23*(k-.5)+.19*sin(phase),.4*(h-.5)+.09*cos(phase*.79));
    float depth=mix(.003,.012,z*z);
    vec3 color=flake?vec3(.9,.96,1.):vec3(1.,.81,.43);
    float opacity;
    if(petal){
        vec2 v=rot(phase)*delta;
        v.x/=max(.17,abs(cos(phase*1.29)));
        v.y+=v.x*v.x*3.;
        v/=mix(.018,.052,k);
        float d=length(v*vec2(.88,1.38))+.22*smoothstep(0.,.8,v.x)*exp(-45.*v.y*v.y);
        opacity=(1.-smoothstep(.45,1.25,d))*(.4+.43*k);
        color=mix(vec3(1.,.49,.64),vec3(1.,.95,.95),.45+.43*cos(phase));
    }else{
        float r=depth*(.6+k);
        float d=dot(delta,delta)/(r*r);
        float pulse=pow(.5+.5*cos(phase*1.9),3.);
        opacity=(exp2(-.85*d)+.08*exp2(-.045*d))*(.22+.55*k);
        if(ember) opacity=(.8*exp2(-.35*d)+.2*exp2(-.013*d))*pulse;
        if(flake) opacity+=.19*exp2(-d*.09);
    }
    return vec4(color,sat(opacity)*smoothstep(.14,.45,h));
}

float rain(vec2 p,float depth){
    vec2 grid=vec2(p.x-.13*p.y,p.y-time*(.44+depth*.52))*vec2(98.,6.)/depth;
    vec2 cell=floor(grid);
    float a=hash(cell);
    vec2 d=fract(grid)-vec2(.15+.70*hash(cell+23.),.5);
    return smoothstep(.62,1.,a)*exp2(-dot(d*d,vec2(1100.,46.)))*(.1+.24*a);
}

vec3 starlight(vec2 p,float t){
    vec2 g=p*vec2(73.,73.);
    float s=hash(floor(g));
    vec2 d=fract(g)-vec2(.12+.76*s,.12+.76*hash(floor(g)+4.));
    float f=(.54+.44*sin(t*(.56+2.*s)+s*113.))*smoothstep(.83,1.,s);
    float l=f*(glow(d,3300.)+.12*glow(d,88.));
    float cycle=floor(t/21.);
    float age=mod(t,21.)-2.;
    vec2 head=vec2(.4+.8*hash(vec2(cycle,8)),.09+.15*hash(vec2(21,cycle)));
    vec2 pos=rot(.42)*(p-head)-vec2(-.51*age,0.);
    float tail=exp2(-max(0.,pos.x)*29.)*smoothstep(-.002,.001,pos.x);
    l+=(tail*exp2(-pos.y*pos.y*1900000.)+.7*glow(pos,98000.))*
       smoothstep(0.,.18,age)*(1.-smoothstep(.55,.93,age));
    return vec3(.79,.9,1.)*l;
}

vec3 water(vec2 uv,vec3 color, float shore,bool ocean){
    float t=time;
    if(shore>=1.) return color;
    float depth=sat((uv.y-shore)/(1.-shore));
    float edge=shore;
    if(style==0 && source.y<.56){
        // The foreground boat and the tree line remain solid.
        edge+=.038*smoothstep(.58,.88,uv.x);
        if(length((uv-vec2(.35,.748))*vec2(1.,2.1))<.11) return color;
    }
    if(style==0 && source.y>.7 && uv.x>.44) return color;
    if(style==0 && source.y>.56 && source.y<.7)
        edge+=.1*smoothstep(.04,.5,abs(uv.x-.5));
    float mask=smoothstep(edge,edge+.037,uv.y);
    if(ocean) mask*=1.-smoothstep(.57+.32*uv.x,.70+.32*uv.x,uv.y);
    if(mask<.001) return color;
    vec2 q=vec2(uv.x*87.,120./(depth+.62));
    float a=noise(q*vec2(.28,1.2)+vec2(.47*t,-.93*t));
    float b=noise(q*vec2(.56,2.7)-vec2(.28*t,1.27*t));
    float wave=(a-.5)*.75+(b-.5)*.42;
    vec2 delta=vec2(.002*(b-.5),.012*wave)*(.34+depth);
    vec3 reflection=texture(picture,uv+delta).rgb;
    float spec=pow(sat((a*.68+b*.32-.54)*2.45),5.);
    float beam=exp2(-18.*pow(abs(uv.x-source.x),2.));
    reflection+=vec3(.89,.96,1.)*(wave*.047+spec*(.07+.32*beam));
    return mix(color,reflection,mask);
}

uniform vec2 sprayA, sprayB, shadeA, shadeB, jumpPath;
float splash(vec2 uv,vec2 info,float offset){
    if(info.x<-.04 || info.x>1.55) return 0.;
    float landing=step(.96,info.x);
    float age=info.x-landing+.04;
    if(age>.58) return 0.;
    float scale=jumpPath.y;
    vec2 loc=vec2(jumpPath.x+offset+(landing-.5)*scale,info.y);
    vec2 d=(uv-loc)*vec2(1.6,1.)/scale;
    if(abs(d.x)>.56 || abs(d.y)>.43) return 0.;
    float r=length(d*vec2(1.,3.7));
    float wave=sin(116.*r-50.*age);
    float light=exp2(-185.*pow(abs(r-age*.79),2.))*(.24*wave+.13);
    for(int i=0;i<18;++i){
        float a=hash(vec2(i,13)), b=hash(vec2(i,6));
        vec2 start=vec2((a-.5)*.12,0.);
        vec2 speed=vec2((a-.45)*1.49,-.6-1.36*b);
        vec2 drop=start+age*speed+vec2(0.,4.2*age*age);
        if(drop.y<.02) light+=glow(d-drop,5700.+a*22000.)*.76;
    }
    return light*(1.-smoothstep(.17,.58,age));
}
vec3 sea(vec2 p,vec2 d,float t){
    float a=d.x/(.66+d.y);
    float ribbon=noise(vec2(56.*a+.7*sin(a*11.+t*.5),.18*t));
    float beam=noise(vec2(19.*a-.3*t,.091*t));
    float veil=(.053+.24*beam)*ribbon*exp2(-1.6*d.y);
    vec2 q=p*vec2(22.,31.);
    float ripple=sin(q.x+.51*t+sin(1.43*q.y))+cos(q.y-.59*t+sin(.94*q.x+t*.39));
    float flux=.041*exp2(-48.*ripple*ripple);
    float bubbles=.0;
    for(int i=0;i<2;i++){
        float z=float(i);
        vec2 g=(p+vec2(.009*sin(t*.43+p.y*9.),(.034+.021*z)*t))*(9.+6.*z);
        vec2 cell=floor(g);
        float h=hash(cell);
        if(h<.86) continue;
        vec2 v=fract(g)-vec2(.24+.51*hash(cell+39.),.5);
        v-=vec2(.136*sin(t*.71+h*56.),.22*sin(t*.41+h*44.));
        float r=length(v)*38.;
        bubbles+=exp2(-46.*pow(abs(r-.78),2.))*(.28-.14*v.y*39.)+.72*glow(v+.011,22600.);
    }
    return vec3(.44,.90,1.)*(veil+flux+bubbles);
}

// NV12, BT.709 limited range. Lấy mẫu ở kích thước nguồn, không qua ảnh thu nhỏ.
vec3 filmColor(vec2 pos){
    vec2 uv=filmOrigin+pos*filmSpan;
    float y=texture(lumaPlane,uv).r;
    vec2 shift=vec2(1.)/vec2(textureSize(lumaPlane,0));
    float neighbors=texture(lumaPlane,uv+vec2(shift.x,0.)).r+
                    texture(lumaPlane,uv-vec2(shift.x,0.)).r+
                    texture(lumaPlane,uv+vec2(0.,shift.y)).r+
                    texture(lumaPlane,uv-vec2(0.,shift.y)).r;
    y+=clamp(.095*(4.*y-neighbors),-.022,.022);
    vec2 cbcr=(texture(uvPlane,uv).rg*255.-128.)/224.;
    return vec3((255.*y-16.)/219.)+vec3(1.5748*cbcr.y,-.187324*cbcr.x-.468124*cbcr.y,1.8556*cbcr.x);
}
void finishFrame(vec3 color,vec2 screen,bool bar){
    if(bar) color=mix(color*vec3(.60,.66,.74),vec3(.019,.043,.096),.31+.16*screen.y);
    if(fadeIn<1.) color=mix(texture(prior,screen).rgb,color,fadeIn);
    gl_FragColor=vec4(clamp(color,0.,1.),1.);
}
void main(){
    vec2 screen=gl_FragCoord.xy/size;
    vec2 uv=origin+span*screen;
    vec2 p=uv*vec2(1.6,1.);
    vec2 delta=(uv-source)*vec2(1.6,1.);
    float t=time;
    bool bar=size.x/size.y>5.;
    if(media!=0){
        finishFrame(media==2?filmColor(screen):texture(picture,uv).rgb,screen,bar);
        return;
    }
    vec3 color=posed==1?texture(live,screen).rgb:texture(picture,uv).rgb;
    if(sharkOffset.x!=0. && uv.y>.69){
        float edge=length((uv-vec2(.56,.835))*vec2(1.84,4.63));
        float shadowWeight=1.-smoothstep(.51, .99, edge);
        color=texture(picture,uv-sharkOffset/vec2(720.,450.)*shadowWeight).rgb;
    }
    float lum=luminance(color);
    if(style==0 || style==3 || style==4){
        color=water(uv,color,source.y,style==3);
    }
    if(style==2){
        // The spectral mask excludes the silhouettes and snow below the aurora.
        float light=sat(4.*max(color.g-color.r,color.b-color.g*.96));
        float mask=light*(1.-smoothstep(.48,.86,uv.y))*smoothstep(.08,.31,lum);
        vec2 r=vec2(uv.x*.91+uv.y*.16,uv.y);
        float fold=noise(vec2(r.x*6.3+t*.093,r.y-t*.13));
        float ray=noise(vec2(r.x*83.+fold*3.+t*.38,uv.y*1.3));
        float w=.5+.5*sin(uv.x*8.+t*.34+uv.y*3.+fold);
        color*=1.+mask*(.14*(ray-.5)+.3*(w-.48));
        color+=mask*vec3(.011,.12,.07)*w*ray;
    }
    if(style==2 || style==6 || style==10){
        float sky=style==10?1.:1.-smoothstep(.34,.58,uv.y);
        color+=starlight(p,t)*sky;
        if(style==10) color*=1.+.078*sin(t*.46+8.*length(delta))*lum;
    }
    if(style==1 || style==5 || style==7 || style==12 || style==3){
        float beam=glow(delta,4.5);
        float cloudiness=cloud(vec2(uv.x*4.-.032*t,uv.y*12.+.018*t));
        if(style==7){
            float mist=cloud(vec2(uv.x*8.+.048*t,uv.y*18.+cloudiness*1.21));
            float air=smoothstep(.27,.87,mist)*(.25+.75*cloudiness);
            color=mix(color,vec3(.81,.89,.92),air*glow(vec2(0.,delta.y),5.)*.35);
        }else{
            float rays=noise(vec2((delta.x/(.54+abs(delta.y)))*28.+.22*sin(.29*t),t*.06));
            float strength=(.24+.76*rays)*(.62+.38*cloudiness)*beam;
            color+=vec3(1.,.74,.43)*strength*(style==1?.2:.087);
        }
    }
    if(style==9 || style==11){
        float a=rain(p,1.)+rain(p,.54);
        color+=a*vec3(.66,.81,1.)*(style==9?.67:.91);
        if(style==9){
            float n=hash(floor(p*vec2(280.,220.)));
            color+=color*pow(n,12.)*smoothstep(.28,.61,lum)*.47*sin(t*1.3+180.*n);
        }
    }
    if(style==1 || style==4 || style==5 || style==8 || style==12){
        for(int i=0;i<3;++i){
            vec4 flake=drift(p,.18+.36*float(i),style);
            float f=style==12?smoothstep(.21,.62,uv.y):1.;
            color=mix(color,flake.rgb,f*flake.a*(style==1 || style==5?.68:1.));
        }
    }
    if(style==13) color+=sea(p,delta,t);
    if(jumpPath.y>0. && !bar)
        color+=vec3(.8,.94,1.)*(splash(uv,sprayA,0.)+splash(uv,sprayB,-.115));
    if(shadeA.x>-.2 || shadeB.x>-.2){
        vec2 k=vec2(59.,221.);
        color*=1.-.39*glow((screen-shadeA)*k,1.)-.33*glow((screen-shadeB)*k,1.);
    }
    // Small contrast falloff under the desktop icons. No camera zoom or crop animation.
    vec2 edge=screen-.5;
    color*=1.-.19*dot(edge,edge);
    color=mix(vec3(luminance(color)),color,1.045);
    if(!bar) color*=1.-.105*(1.-smoothstep(0.,.28,screen.x));
    finishFrame(color,screen,bar);
}
