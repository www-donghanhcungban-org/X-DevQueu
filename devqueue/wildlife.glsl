// Wings, flukes and limbs are constructed in local 3-D coordinates.
// x points forward, y points up and z points toward the viewer.
uniform int kind, occlude;
uniform sampler2D front;
uniform vec2 size, anchor, angles, motion, level, appearance;
uniform float mirror;
const float PI=3.14159265;
mat2 turn(float a){return mat2(cos(a),sin(a),-sin(a),cos(a));}

#ifdef VERTEX
out vec2 uv;
out vec3 point;
flat out int part;
vec3 oval(vec3 center,vec3 radius,float angle){
    float a=(uv.y-.5)*PI, b=uv.x*2.*PI;
    vec3 p=vec3(cos(a)*cos(b),sin(a),cos(a)*sin(b))*radius;
    p.xy=turn(angle)*p.xy;
    return center+p;
}

vec3 bird(float side,float beat,float flap){
    bool gull=kind==0;
    if(part==0) return oval(vec3(-.02,0.,0.),vec3(.35,.103,.102),.05);
    if(part==1) return oval(vec3(.277,.05,0.),vec3(.107,.087,.083),.1);
    if(part==2) return oval(vec3(.408,.036,0.),vec3(.102,.026,.024),-.12);
    if(part==3){
        float u=uv.x, span=mix(.055,.177,u);
        return vec3(-.18-.37*u+.036*abs(2.*uv.y-1.),-.01+.052*u,(2.*uv.y-1.)*span);
    }
    if(part>=6 && part<8)
        return oval(vec3(.323,.071,side*.072),vec3(.014),0.);
    if(part>=8) return oval(vec3(-.112,-.058,side*.063),vec3(.143,.037,.025),.12);
    // The outer wing is hinged at the wrist and trails the downstroke.
    float s=uv.x, chord=uv.y;
    float bend=.18+.72*flap*sin(beat)+.065*sin(beat*.31);
    float wrist=.15+.87*flap*sin(beat-.92)-.25*(1.-flap);
    float arm=min(.53,s), hand=max(s-.53,0.);
    float z=.043+arm*cos(bend)+hand*cos(wrist);
    float y=.02+arm*sin(bend)+hand*sin(wrist)+.037*sin(s*PI);
    float sweep=(gull?.4:.22)*smoothstep(.5,1.,s);
    float front=.123+.095*sin(3.8*s)-sweep;
    float w=(gull?.255:.337)*(1.-.22*s)*(1.-.96*pow(s,gull?4.:8.));
    float finger=smoothstep(.68,1.,s)*smoothstep(.53,1.,chord);
    float notch=pow(abs(sin(22.*s+chord*16.)),10.);
    w*=1.-finger*.42*notch;
    return vec3(front-chord*w,y+.024*sin(PI*chord)-.052*chord*flap*cos(beat),side*z);
}

vec3 butterfly(float side,float beat){
    if(part==0) return oval(vec3(-.055,0.,0.),vec3(.29,.036,.039),.08);
    if(part==1) return oval(vec3(.187,.018,0.),vec3(.064,.054,.05),0.);
    if(part==2 || part==3){
        float s=uv.x;
        return vec3(.22+.18*s,.029+.11*s*s+.006*(uv.y-.5),side*(.013+.087*s));
    }
    if(part>=8) return oval(vec3(.40,.138,side*.1),vec3(.012),0.);
    float a=uv.x*PI*2., s=uv.y, outer=part<=5?1.:0.;
    float w=.92+.07*cos(3.*a)+.022*sin(8.*a);
    float x=mix(-.19+.24*cos(a),.15+.247*cos(a)+.056*sin(a),outer)*s;
    float z=mix(.222+.23*sin(a),.35+.365*sin(a),outer)*w*s;
    float beta=.47+.87*sin(beat-.27*s-.16*(1.-outer));
    return vec3(x,z*sin(beta)+.045*s*s,side*(.018+z*cos(beta)));
}

vec3 swimmer(float side,float beat){
    bool fish=kind==5;
    float bend=-.23-.16*sin(beat-.74);
    vec3 p;
    if(part==0){
        float u=uv.x;
        float r=pow(max(0.,1.-pow(abs(2.*u-1.),2.)),.55)*(.43+.87*u);
        p=vec3(mix(-.56,.421,u),r*(fish?.173:.116)*sin(uv.y*2.*PI),r*.106*cos(uv.y*2.*PI));
    }else if(part==1){
        p=oval(vec3(.376,.027,0.),vec3(.101,.088,.082),0.);
    }else if(part==2){
        p=oval(vec3(.476,-.006,0.),vec3(fish?.047:.115,.025,.036),-.02);
    }else if(part==3){
        float v=uv.y;
        p=vec3(.026-.19*v-.193*uv.x*(1.-v),.083+.163*v,.0);
    }else if(part<6){
        float s=uv.x;
        p=vec3(.233-.255*s-.104*uv.y*(1.-s),-.021-.139*s,side*(.068+.154*s));
    }else if(part<8){
        float s=uv.x;
        p=vec3(-.459-.198*s-.118*uv.y*(1.-s),0.,side*.189*s);
        if(fish) p.yz=p.zy;
    }else if(part<10){
        p=oval(vec3(.369,.017,side*.083),vec3(.012),0.);
    }else{
        p=oval(vec3(.469,-.011,0.),vec3(.087,.003,.035),0.);
    }
    p.y+=bend*p.x*p.x;
    if(p.x<-.32) p.y+=.22*sin(beat-.8)*(-.32-p.x);
    return p;
}

vec3 rabbit(float side,float beat,float lift){
    if(part==0) return oval(vec3(-.054,.008,0.),vec3(.32+.066*lift,.181,.151),.06);
    if(part==1) return oval(vec3(.235,.151,0.),vec3(.158,.141,.116),-.14);
    if(part==2) return oval(vec3(.347,.116,0.),vec3(.099,.07,.08),-.1);
    if(part==3) return oval(vec3(-.39,.074,0.),vec3(.092,.082,.08),.26);
    if(part<6){
        float tilt=1.93+.64*lift+side*.125+.11*sin(beat+.41);
        return oval(vec3(.2+.16*cos(tilt),.214+.16*sin(tilt),.047*side),vec3(.212,.056,.032),tilt);
    }
    if(part<8) return oval(vec3(.306,.19,.097*side),vec3(.026),0.);
    if(part<10) return oval(vec3(-.218,-.055,.09*side),vec3(.172,.132,.092),.57+.34*lift);
    if(part<12) return oval(vec3(-.27-.12*lift,-.192,.10*side),vec3(.19,.049,.044),.52-.23*lift);
    if(part<14) return oval(vec3(-.278-.257*lift,-.281+.062*lift,.11*side),vec3(.14,.039,.041),-.12+.37*lift);
    float a=-1.2+.94*lift+.08*side+.3*cos(beat);
    vec3 elbow=vec3(.139,-.08,.086*side);
    if(part<16) return oval(elbow+vec3(.102*cos(a),.11*sin(a),0.),vec3(.154,.052,.043),a);
    return oval(elbow+vec3(.235*cos(a)+.042,.214*sin(a),.0),vec3(.106,.037,.034),.42*a);
}

vec3 sealife(float side, float beat){
    float u=uv.x, v=uv.y;
    if(kind==10){
        if(part==0) return oval(vec3(-.038,.012,0.),vec3(.345,.161,.267),.06);
        if(part==1) return oval(vec3(.344,.043,0.),vec3(.154,.096,.091),.19);
        if(part<=3){
            float s=sin(beat-1.25*u);
            return vec3(.202-.21*u*u+.18*(v-.5)*sin(PI*pow(u,.7)),
                        .244*s*u-.12*u*u,side*(.126+.49*u));
        }
        if(part<=5) return oval(vec3(-.283,-.04,side*.156),vec3(.144,.039,.064),-.03+.31*sin(beat));
        if(part<=7) return oval(vec3(.41,.088,side*.071),vec3(.017),0.);
        if(part==8) return oval(vec3(.01,-.059,0.),vec3(.31,.087,.236),.0);
        return oval(vec3(-.378,0.,0.),vec3(.087,.021,.032),.06);
    }
    if(kind==9){
        float a=2.*PI*u;
        float pulse=.5+.5*sin(beat);
        if(part==0){
            float r=sin(v*1.73)*(.318+.064*pulse)*(.97+.03*cos(a*14.));
            return vec3(cos(a)*r,.13+cos(v*1.73)*(.264-.08*pulse)+.016*sin(a*13.)*v,r*sin(a));
        }
        float angle=float(part)*2.4;
        float x=.21*cos(angle)+v*.08*sin(beat-v*5.+angle)+.018*(u-.5);
        return vec3(x,.108-v*(.44+.23*sin(angle*2.))+.045*sin(beat-2.*v),.206*sin(angle));
    }
    if(kind==8){
        if(part==0) return oval(vec3(.082,0.,0.),vec3(.37,.074,.23),0.);
        if(part==1 || part==2)
            return oval(vec3(.412,.01,side*.155),vec3(.132,.028,.051),-.22);
        if(part==3)
            return vec3(-.22-.68*u,-.084*u+.034*sin(beat-u*2.)+.037*(v-.5)*(1.-u),.1*u*cos(beat-3.*u));
        if(part==4 || part==5){
            float h=.398*sin(beat-u*1.47)*u*u;
            return vec3(.344-.575*u-v*.7*(1.-u),h+.043*sin(v*PI)*(1.-u),side*(.05+.91*u));
        }
        return oval(vec3(.337,.056,side*.146),vec3(.034,.019,.027),0.);
    }
    if(part==0){
        float r=sin(PI*pow(u,1.21));
        return vec3(mix(-.416,.44,u),r*.247*sin(v*2.*PI),
                    r*.115*cos(v*2.*PI)+.14*(1.-u)*(1.-u)*sin(beat+4.*u));
    }
    if(part==1) return vec3(-.36-.285*u+.085*u*sin(v*PI),(.48*v-.24)*u,.14*sin(beat-u*.7));
    if(part<4) return oval(vec3(.28,.06,side*.086),vec3(.038,.038,.021),0.);
    if(part<6)
        return vec3(.10-.30*u,.064-.21*v*u,side*(.1+.032*u*sin(beat*1.6)));
    return vec3(.235-.51*u,side*(.178*sin(PI*u)+.13*v*sqrt(u)),.044*sin(beat)*u);
}


void main(){
    const int NX=24, NY=12;
    part=gl_VertexID/(NX*NY*6);
    int cell=(gl_VertexID/6)%(NX*NY);
    const vec2 vertices[6]=vec2[6](vec2(0,0),vec2(1,0),vec2(0,1),vec2(1,0),vec2(1,1),vec2(0,1));
    uv=(vec2(cell%NX,cell/NX)+vertices[gl_VertexID%6])/vec2(NX,NY);
    float side=(part%2==0)?-1.:1.;
    if(kind<=1) point=bird(side,motion.x,motion.y);
    else if(kind<=3) point=butterfly(side,motion.x);
    else if(kind<=5) point=swimmer(side,motion.x);
    else if(kind==6) point=rabbit(side,motion.x,motion.y);
    else point=sealife(side,motion.x);
    point.yz=turn(angles.y)*point.yz;
    point.xz=turn(angles.x)*point.xz;
    point.xy=turn(appearance.x)*point.xy;
    float k=level.x/(1.-point.z*.14);
    vec2 pos=anchor+vec2(point.x*size.y/size.x,-point.y)*k;
    if(mirror>0.) pos.y=2.*level.y-pos.y;
    gl_Position=vec4(pos*2.-1.,-point.z*.35,1.);
}
#else
in vec2 uv;
in vec3 point;
flat in int part;
void main(){
    if(occlude==1 && texture(front,gl_FragCoord.xy/size).a>.23) discard;
    float screenY=gl_FragCoord.y/size.y;
    if((mirror>0.)!=(screenY>level.y)) discard;
    vec3 normal=normalize(cross(dFdx(point),dFdy(point)));
    if(normal.z<0.) normal=-normal;
    float light=max(0.,dot(normal,normalize(vec3(-.46,.83,.42))));
    float shine=pow(max(0.,dot(normal,normalize(vec3(-.27,.42,1.)))),28.);
    vec3 ink=vec3(.07,.043,.036);
    vec3 col;
    if(kind<=1){
        col=kind==0?vec3(.88,.91,.95):vec3(.168,.105,.078);
        if(part==1 && kind==1) col=vec3(.32,.226,.147);
        if(part==2) col=vec3(.92,.586,.14);
        if(part==4 || part==5){
            float f=sin(uv.x*69.+uv.y*2.);
            col*=.91+.09*f;
            col=mix(col,ink,smoothstep(.69,.93,uv.x));
            col*=1.-.35*smoothstep(.73,1.,uv.y);
        }
        if(part==6 || part==7) col=vec3(.013);
        col*=.56+.53*light;
        col+=vec3(.12,.085,.04)*pow(1.-abs(normal.z),4.);
    }else if(kind<=3){
        col=vec3(.08,.05,.034);
        if(part>=4 && part<=7){
            float r=uv.y,a=uv.x*6.28318;
            float vein=abs(sin(a*5.+1.2*r+.7*sin(2.*a)));
            float panel=smoothstep(.13,.22,vein)*smoothstep(.10,.38,r)*(1.-smoothstep(.69,.8,r));
            vec3 base=kind==2?vec3(1.,.40,.041):vec3(.059,.56,.955);
            float scale=pow(abs(sin(a*28.+r*41.)),4.);
            col=mix(vec3(.032,.016,.023),base*(.84+.23*r+.09*scale),panel);
            float spot=length(vec2(fract(a*2.86)-.5,(r-.888)*7.));
            col=mix(col,vec3(.994,.906,.76),1.-smoothstep(.13,.22,spot));
            col*=.78+.32*light;
        }
    }else if(kind<=5){
        col=mix(vec3(.74,.87,.86),vec3(.069,.198,.27),smoothstep(-.075,.055,point.y-.18*point.x));
        if(kind==5) col=mix(col,vec3(.65,.36,.224),.27);
        if(part>=3) col=vec3(.07,.16,.21);
        if(part>=8) col=vec3(.01,.023,.03);
        col=col*(.56+.63*light)+shine*.69;
    }else if(kind==6){
        col=mix(vec3(.20,.111,.071),vec3(.68,.455,.25),.48+.18*normal.y+.13*sin(uv.x*81.+uv.y*40.));
        if(part==3 || part==2) col=vec3(.86,.759,.612);
        if(part==4 || part==5) col*=.84;
        if(part==6 || part==7) col=vec3(.03,.014,.006)+shine;
        col*=.61+.56*light;
    }else if(kind==7){
        col=motion.y<.5?vec3(.95,.65,.084):motion.y<1.5?vec3(.084,.41,.76):vec3(.67,.91,.98);
        if(part==0){
            float band=smoothstep(.68,.81,cos(uv.x*24.+point.y*3.));
            col=mix(col,vec3(.02,.13,.19),band*.86);
        }else if(part==2 || part==3) col=vec3(.007,.021,.034);
        else col=mix(col,vec3(.97,.80,.06),.57);
        col=col*(.66+.4*light)+shine*.28;
    }else if(kind==8){
        col=mix(vec3(.054,.142,.197),vec3(.61,.825,.84),smoothstep(-.43,.83,-normal.y));
        if(part==6 || part==7) col=vec3(.006,.016,.028);
        if(part==4 || part==5) col*=.76+.24*uv.y;
        col=col*(.5+.52*light)+.12*shine;
    }else if(kind==9){
        vec3 base=mix(vec3(.1,.73,.94),vec3(.56,.42,.99),motion.y);
        float ribs=pow(.5+.5*sin(uv.x*81.68),5.);
        col=part==0?base+vec3(.27,.33,.29)*(ribs+.7*(1.-normal.z))+shine:
                       mix(base,vec3(.79,.97,1.),.4);
    }else{
        vec2 q=uv*vec2(16.,9.);
        q.x+=.5*mod(floor(q.y),2.);
        float cell=smoothstep(.30,.53,length(fract(q)-.5));
        col=mix(vec3(.17,.20,.078),vec3(.64,.64,.29),cell*.61);
        if(part==0) col=mix(col,vec3(.22,.118,.032),.37);
        if(part==6 || part==7) col=vec3(.02);
        if(part==8) col=vec3(.82,.81,.52);
        col=col*(.66+.42*light)+.19*shine;
    }
    if(kind>=7 && kind!=9) col=mix(col,vec3(.07,.47,.61),.20);
    float opacity=appearance.y;
    if(kind==9) opacity*=part==0?.67+.32*(1.-normal.z):1.-.79*uv.y;
    if(mirror>0.){
        opacity*=.23+.09*sin(screenY*1348.+motion.x);
        col*=vec3(.62,.78,.89);
    }
    gl_FragColor=vec4(col,opacity);
}
#endif
