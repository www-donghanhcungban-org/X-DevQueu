// Hồ trên núi. Trục Y hướng lên, Z hướng về phía thung lũng.
// Ba lượt vẽ: tạo địa hình, chiếu tia từ bờ hồ, rồi tính sóng từng khung hình.
uniform vec2 size;
uniform float time;
uniform int season;
uniform sampler2D terrain, lake;
out vec4 pixel;
const mat2 turn = mat2(.80,-.60,.60,.80);
const float H = .405;
const float eye = .48;
const vec2 sun = vec2(.327,.202);
float sat(float x){return clamp(x,0.,1.);}
float hash(vec2 p){
    vec3 a = fract(p.xyx*vec3(.1031,.103,.0973));
    a += dot(a,a.yzx+33.33);
    return fract((a.x+a.y)*a.z);
}
float noise(vec2 p){
    vec2 i=floor(p), t=fract(p); t=t*t*(3.-2.*t);
    return mix(mix(hash(i),hash(i+vec2(1,0)),t.x),mix(hash(i+vec2(0,1)),hash(i+1.),t.x),t.y);
}
float fbm(vec2 p){
    float f=0., a=.5;
    for(int j=0;j<6;j++){f+=a*noise(p); p=turn*p*2.07+8.63; a*=.5;}
    return f;
}
vec2 view(vec2 uv){
    float ar=size.x/size.y;
    return vec2((uv.x-.5)*(ar>5.?8.:ar),uv.y-H);
}
float ridge(vec2 p){
    float h=0., f=.52, w=1.;
    for(int i=0;i<9;i++){
        float n=1.-abs(2.*noise(p)-1.);
        n*=n*w;
        h+=n*f; w=clamp(.24+1.67*n,.1,1.);
        f*=.51; p=turn*p*2.09+5.31;
    }
    return h;
}
#ifdef FIELD
void main(){
    vec2 p=gl_FragCoord.xy/2048.*vec2(22.,12.)-vec2(11.,0.);
    float x=p.x,z=p.y;
    bool wide=size.x>5.*size.y;
    if(wide) x*=2.5;
    float n=ridge(p*1.12+19.1);
    float peaks=max(3.08-length((p-vec2(-1.88,6.7))*vec2(.90,1.13)),
                    2.45-length((p-vec2( .48,7.4))*vec2(.93,1.28)));
    peaks=max(peaks,2.94-length((p-vec2(4.9,7.1))*vec2(.83,1.)));
    peaks=max(peaks,2.79-length((p-vec2(-5.2,7.9))*vec2(.81,1.)));
    float m=max(peaks,.77+.46*sin(x*1.8)-abs(z-8.)*.65) + (n-.35)*1.06 + .37*(fbm(p*2.)-.5);
    if(wide) m=max(m, 1.76+.53*sin(x*1.84)+.42*cos(x*.78)-abs(z-6.)*.86+(n-.33)*1.65);
    float valley=abs(x+.11*sin(z*2.))-.42*z;
    float b=.62*valley+.9*(fbm(p*.98)-.44)+.22*n+.13;
    float hills=min(.78,b)*smoothstep(1.3,3.4,z) - .64*(1.-smoothstep(1.5,3.2,z));
    if(wide) hills=.25+.34*fbm(p*2.)-abs(z-4.3)*.34;
    hills=max(hills,.32+.24*fbm(p*4.)-abs(z-5.1)*.48);
    pixel=vec4(max(hills,m),0,0,1);
}
#endif
#ifdef TERRAIN
float ground(vec2 p){if(size.x>5.*size.y)p.x*=.4;return textureLod(terrain,(p+vec2(11.,0.))/vec2(22.,12.),0.).r;}
vec3 sky(vec2 q){
    float t=smoothstep(.0,.59,q.y);
    vec3 col=mix(vec3(1.,.694,.508),vec3(.115,.266,.482),pow(t,.44));
    float d=length((q-sun)*vec2(size.x>5.*size.y?3.:1.,1.));
    col+=vec3(.54,.285,.095)*exp(-d*4.);
    vec2 u=q*vec2(4.,17.);
    float l=fbm(u+2.7*fbm(q*4.)+21.);
    float clouds=smoothstep(.47,.78,l)*smoothstep(.015,.29,q.y);
    col=mix(col,mix(vec3(1.,.73,.53),vec3(.38,.39,.545),smoothstep(.39,.73,l)*t),clouds*.88);
    col+=vec3(1.,.69,.33)*(.55*exp(-18.*d)+.3*exp(-42.*d));
    return mix(col, vec3(1.,.996,.87),1.-smoothstep(.020,.0215,d));
}
vec3 shadeMountain(vec2 p, float h, vec3 ray){
    vec2 e=vec2(.006,0.);
    vec2 dh=vec2(ground(p+e.xy)-ground(p-e.xy),ground(p+e.yx)-ground(p-e.yx))/.012;
    vec3 n=normalize(vec3(-dh.x,1.,-dh.y));
    vec3 light=normalize(vec3(.9,.43,.38));
    float lit=sat(dot(n,light));
    float occ=0.,shadow=1.;
    for(int i=1;i<=18;i++){
        float d=.012*float(i*i);
        float v=ground(p+light.xz*d)-h;
        shadow=min(shadow,sat(1.1-4.*(v/d-light.y)));
        occ+=min(.045,max(0.,v/d)*.064);
    }
    float rock=fbm(vec2(p.x*82.+h*9.,p.y*18.+h*12.));
    float snow=smoothstep(1.64,2.17,h + (n.y-.63)*.80 + (rock-.5)*.66 + .17*sin(p.x*3.3));
    snow*=smoothstep(.24,.65,n.y+.25*rock);
    vec3 base=mix(vec3(.147,.157,.225)*(.64+.67*rock),vec3(.59,.67,.84),snow);
    vec3 warmth=mix(vec3(.68,.35,.18)*(.66+.66*rock),vec3(1.,.78,.51),snow);
    vec3 c=base*(.36+.35*n.y)*(1.-occ*.7)+warmth*(.22+.81*lit)*shadow*smoothstep(.0,.24,lit);
    float haze=smoothstep(1.6,10.,p.y)*(.24+.49*exp(-h*1.25));
    vec3 mist=mix(vec3(.40,.47,.64),vec3(.99,.66,.43),exp(-abs(ray.x-sun.x)*3.1));
    c*=mix(.31,1.,smoothstep(.4,1.14,h));
    return mix(c,mist,haze);
}
vec3 mountains(vec2 q){
    vec3 ray=vec3(q.x,q.y,1.);
    vec3 c=sky(q);
    float z=1.5;
    for(int i=0;i<158;i++){
        vec2 p=ray.xz*z;
        if(z>11.8 || abs(p.x)>(size.x>5.*size.y?27.45:10.98)) break;
        float delta=eye+z*ray.y-ground(p);
        if(delta<0.){
            float a=z-.082,b=z;
            for(int j=0;j<8;j++){
                float m=(a+b)*.5;
                if(eye+m*q.y<ground(ray.xz*m)) b=m; else a=m;
            }
            z=b;
            c=shadeMountain(ray.xz*z,eye+q.y*z,ray);
            break;
        }
        z+=clamp(delta*.27,.012,.081);
    }
    // Từng hàng cây thông có chiều cao và nhánh riêng theo độ sâu.
    for(int row=0;row<40;row++){
        float depth=5.52-float(row)*.083;
        if(depth>z+.06)continue;
        float cell=.058;
        float col=floor(depth*q.x/cell+float(row)*3.21);
        vec2 id=vec2(col,row);
        float r=hash(id);
        float x=(col+.22+.56*r-float(row)*3.21)*cell;
        float h=ground(vec2(x,depth));
        if(h<.012 || h>1.12 || h<eye+q.y*depth-.47) continue;
        float k=(.088+.28*pow(hash(id+56.),2.)+.045*r)*(size.x>5.*size.y?.46:1.);
        float v=(eye+q.y*depth-h)/k;
        if(v<-.56 || v>1.)continue;
        float dist=abs(q.x*depth-x)/k;
        float twig=hash(vec2(floor((v+dist*.39)*67.),col+floor(dist*52.)*.19));
        float width=(1.-sat(v))*(.068+.084*twig+.053*fract(v*11.+r+dist*2.));
        if(dist>width && dist>.008)continue;
        float a=.032+.045*r+.016*twig;
        vec3 tree=vec3(a*.34,a*1.08,a*1.24);
        tree+=vec3(.107,.129,.17)*smoothstep(2.15,5.7,depth);
        tree+=vec3(.14,.07,.025)*smoothstep(.65,1.,v)*twig;
        c=tree;
    }
    float d=length((q-sun)*vec2(size.x>5.*size.y?3.:1.,1.));
    c+=vec3(1.,.48,.171)*(.22*exp(-3.8*d)+.42*exp(-18.*d));
    c=mix(c,vec3(.052,.084,.112),.69*exp(-q.y*17.)*(1.-smoothstep(.18,.6,abs(q.x+.6))));
    c+=vec3(.38,.23,.17)*exp(-abs(q.y)*34.)*(.3+.6*exp(-abs(q.x-sun.x)*4.));
    return c;
}
void main(){
    vec2 uv=gl_FragCoord.xy/size;
    vec2 q=view(uv); q.y=max(q.y,.0001);
    pixel=vec4(uv.y>H-.012 ? mountains(q):vec3(0.),1.);
}
#endif
#ifdef WATER
vec2 waves(vec2 p,float t){
    vec2 result=vec2(0.);
    float weight=1.;
    for(int i=0;i<7;i++){
        float a=p.x + t + 1.5*sin(p.y*.56+t*.47);
        result+=weight*vec2(cos(a),sin(a+.65))*(.8+.25*sin(p.y*1.35));
        p=turn*p*1.83+1.1*sin(a*.53); t*=1.23; weight*=.67;
    }
    return result;
}
void main(){
    // glReadPixels trả về hàng đầu tiên của DIB trước.
    vec2 uv=vec2(gl_FragCoord.x/size.x,1.-gl_FragCoord.y/size.y);
    vec2 q=view(uv);
    vec3 c;
    if(q.y>=0.){
        c=texture(lake,uv).rgb;
    }else{
        float d=-q.y;
        vec2 p=vec2(q.x,1.)*eye/max(.002,d);
        vec2 n=waves(p*vec2(9.,26.),time*.84);
        vec2 offset=n*vec2(.0024,.009)*min(1.,d*11.);
        vec2 refl=vec2(uv.x+offset.x,H+max(.002,d+offset.y));
        vec3 reflection=texture(lake,refl).rgb;
        vec3 deep=mix(vec3(.047,.155,.186),vec3(.025,.085,.123),min(1.,d*2.35));
        float fresnel=.28+.63*pow(1.-d,3.);
        c=mix(deep,reflection,fresnel)*vec3(1.,.962,.92);
        c+=vec3(.028,.041,.056)*n.y*.48;
        float glint=length((q*vec2(1.,-1.)-sun+offset*vec2(4.,3.))*vec2(3.7,.44));
        c+=vec3(1.,.65,.29)*exp(-glint*24.)*(.13+1.3*smoothstep(.7,1.77,n.x));
    }
    // Sương mỏng trôi phía chân rừng. Vệt phản chiếu dập dềnh theo gió.
    float fog=exp(-abs(q.y-.014)*43.)*(.44+.56*noise(q*vec2(11.,87.)+vec2(time*.05,0.)));
    c+=vec3(.102,.094,.105)*fog;
    // Đàn chim vượt đèo, đổi góc cánh quanh trục thân khi lượn.
    vec2 flock=vec2(mod(time*.029,2.75)-1.5,.297+.045*sin(time*.271));
    if(q.y>.15 && q.y<.47 && abs(q.x-flock.x)<.24){
        for(int i=0;i<7;i++){
            float j=float(i), b=hash(vec2(j,6.));
            vec2 center=flock+vec2(-.023*j+.009*b, (.009*j+.009*b)*(mod(j,2.)*2.-1.));
            vec2 coord=(q-center)/(.010+.007*b);
            float wing=abs(coord.x), beat=sin(7.5*time+14.*b);
            float y=(.83*wing-.55*wing*wing)*(.78+.98*beat)+.09*coord.x;
            float body=1.-smoothstep(.08,.18,length(coord*vec2(1.,2.)));
            float feathers=(1.-smoothstep(.031,.123,abs(coord.y-y)+.074*wing*wing))*(1.-smoothstep(.77,1.,wing));
            c=mix(c,vec3(.043,.047,.068),.84*max(body,feathers));
        }
    }
    if(season==1){
        float l=dot(c,vec3(.31,.58,.11));
        c=mix(c,vec3(.075,.23,.29)+vec3(.64,.79,.82)*l,.32);
        c*=vec3(.93,1.10,1.19);
        c+=vec3(.03,.062,.08)*smoothstep(.09,.36,q.y);
    }
    if(season==2){
        float l=dot(c,vec3(.26,.56,.18));
        c=vec3(.019,.035,.090)+l*vec3(.27,.425,.65)+pow(l,6.)*vec3(.28,.37,.39);
        if(q.y>.18){
            vec2 a=q*245.;
            float star=hash(floor(a));
            float shine=smoothstep(.976,1.,star)*(1.-smoothstep(.01,.30,length(fract(a)-.5)));
            c+=vec3(.68,.84,1.)*shine*smoothstep(.2,.49,q.y)*(.71+.27*sin(1370.*star+time*1.42));
        }
    }
    c*=1.03-.44*dot(uv-.5,uv-.5);
    c=pow(max(vec3(.001),c),vec3(.955,.966,.94));
    pixel=vec4(c,1.);
}
#endif
