import{d as e,g as t,h as n,n as r,o as i,p as a,t as o,u as s}from"./three.module-DmEE103n.js";var c=e=>Math.max(0,Math.min(1,e)),l=e=>e.length?e.reduce((e,t)=>e+t,0)/e.length:0;function u(e){return c(Math.log2(e/70)/Math.log2(350/70))}function d(e,t){let n=e.map(e=>Number.isFinite(e)?c(e):0);if(!n.length)return{low:0,mid:0,high:0,tone:.35};let r=Math.max(1,Math.ceil(n.length/3)),i=l(n.slice(0,r)),a=l(n.slice(r,r*2)),o=l(n.slice(r*2)),s=n.reduce((e,t)=>e+t,0),d=n.reduce((e,t,r)=>e+t*(n.length>1?r/(n.length-1):.5),0),f=s>1e-4?d/s:.35;return{low:i,mid:a,high:o,tone:typeof t==`number`&&Number.isFinite(t)&&t>0?u(t):f}}var f=.35,p=e=>Number.isFinite(e)?Math.min(1,Math.max(0,e)):0;function m(e){return{amp:e.state===`idle`?0:p(e.rms),tone:typeof e.pitch==`number`&&Number.isFinite(e.pitch)&&e.pitch>0?p((e.pitch-90)/190):f}}var h=`
vec3 mod289(vec3 x){return x-floor(x*(1./289.))*289.;}
vec4 mod289(vec4 x){return x-floor(x*(1./289.))*289.;}
vec4 permute(vec4 x){return mod289(((x*34.)+1.)*x);}
vec4 taylorInvSqrt(vec4 r){return 1.79284291400159-0.85373472095314*r;}
float snoise(vec3 v){const vec2 C=vec2(1./6.,1./3.);const vec4 D=vec4(0.,.5,1.,2.);
vec3 i=floor(v+dot(v,C.yyy));vec3 x0=v-i+dot(i,C.xxx);vec3 g=step(x0.yzx,x0.xyz);vec3 l=1.-g;
vec3 i1=min(g.xyz,l.zxy);vec3 i2=max(g.xyz,l.zxy);vec3 x1=x0-i1+C.xxx;vec3 x2=x0-i2+C.yyy;vec3 x3=x0-D.yyy;
i=mod289(i);vec4 p=permute(permute(permute(i.z+vec4(0.,i1.z,i2.z,1.))+i.y+vec4(0.,i1.y,i2.y,1.))+i.x+vec4(0.,i1.x,i2.x,1.));
float n_=.142857142857;vec3 ns=n_*D.wyz-D.xzx;vec4 j=p-49.*floor(p*ns.z*ns.z);vec4 x_=floor(j*ns.z);vec4 y_=floor(j-7.*x_);
vec4 x=x_*ns.x+ns.yyyy;vec4 y=y_*ns.x+ns.yyyy;vec4 h=1.-abs(x)-abs(y);vec4 b0=vec4(x.xy,y.xy);vec4 b1=vec4(x.zw,y.zw);
vec4 s0=floor(b0)*2.+1.;vec4 s1=floor(b1)*2.+1.;vec4 sh=-step(h,vec4(0.));vec4 a0=b0.xzyw+s0.xzyw*sh.xxyy;vec4 a1=b1.xzyw+s1.xzyw*sh.zzww;
vec3 p0=vec3(a0.xy,h.x);vec3 p1=vec3(a0.zw,h.y);vec3 p2=vec3(a1.xy,h.z);vec3 p3=vec3(a1.zw,h.w);
vec4 norm=taylorInvSqrt(vec4(dot(p0,p0),dot(p1,p1),dot(p2,p2),dot(p3,p3)));p0*=norm.x;p1*=norm.y;p2*=norm.z;p3*=norm.w;
vec4 m=max(.6-vec4(dot(x0,x0),dot(x1,x1),dot(x2,x2),dot(x3,x3)),0.);m=m*m;
return 42.*dot(m*m,vec4(dot(p0,x0),dot(p1,x1),dot(p2,x2),dot(p3,x3)));}`,g=`
vec3 voicePalette(float tone){
  vec3 grave=vec3(1.0,0.32,0.06);
  vec3 medio=vec3(0.58,0.16,1.0);
  vec3 agudo=vec3(0.12,0.85,1.0);
  return tone<0.5
    ? mix(grave,medio,smoothstep(0.0,0.5,tone))
    : mix(medio,agudo,smoothstep(0.5,1.0,tone));
}`;function _(c,l){let u=new o({canvas:c,antialias:!0,alpha:!0});u.setPixelRatio(Math.min(window.devicePixelRatio,2));let f=new n,p=new e(45,1,.1,100);p.position.z=4.2;let _={uTime:{value:0},uAmp:{value:0},uLow:{value:0},uHigh:{value:0},uTone:{value:.35}},v=`${h}
  uniform float uTime,uAmp,uLow,uHigh; varying float vD; varying vec3 vN;
  void main(){
    vec3 p=position; float t=uTime*0.35;
    float n=snoise(p*1.4+t)*(0.08+uLow*0.55)+snoise(p*4.0-t*2.)*(0.02+uHigh*0.25);
    p+=normal*n*(1.0+uAmp*1.5); vD=n; vN=normalize(normalMatrix*normal);
    vec4 mv=modelViewMatrix*vec4(p,1.); gl_PointSize=(1.6+uAmp*2.5)*(4.0/-mv.z); gl_Position=projectionMatrix*mv;
  }`,y=`${g}
  uniform float uAmp,uTone; varying float vD; varying vec3 vN;
  void main(){
    float d=length(gl_PointCoord-.5); if(d>.5) discard;
    float k=clamp(vD*2.+.5,0.,1.);
    vec3 c=voicePalette(clamp(uTone+(k-.5)*.3,0.,1.));
    float rim=pow(1.-abs(vN.z),1.5);
    float a=(0.35+rim*0.65)*(1.-d*2.)*(0.7+uAmp*0.8);
    gl_FragColor=vec4(c*(1.0+uAmp),a);
  }`,b=new i(1,64),x=new t({uniforms:_,vertexShader:v,fragmentShader:y,transparent:!0,depthWrite:!1,blending:2}),S=new a(b,x),C=new t({uniforms:_,vertexShader:v,fragmentShader:`${g}
      uniform float uAmp,uTone;
      void main(){gl_FragColor=vec4(voicePalette(uTone),0.04+uAmp*0.08);}`,wireframe:!0,transparent:!0,depthWrite:!1,blending:2}),w=new s(b,C);f.add(S,w);let T=()=>{let e=c.clientWidth,t=c.clientHeight;u.setSize(e,t,!1),p.aspect=e/t,p.updateProjectionMatrix()};T(),window.addEventListener(`resize`,T);let E=new r,D=0,O={amp:0,low:0,high:0,tone:.35},k=()=>{let e=E.getDelta(),t=l(),n=d(t.bands,t.pitch),r=(e,t,n)=>e+(t-e)*n,i=m(t);O.amp=r(O.amp,i.amp,.2),O.low=r(O.low,n.low,.2),O.high=r(O.high,n.high,.2),O.tone=r(O.tone,t.state===`listening`?1:n.tone,.08);let a=t.state===`thinking`?3:1+O.amp*3;_.uTime.value+=e*a,_.uAmp.value=O.amp,_.uLow.value=O.low,_.uHigh.value=O.high,_.uTone.value=O.tone;let o=1+Math.sin(E.elapsedTime*1.2)*.015+O.amp*.12;S.scale.setScalar(o),w.scale.setScalar(o),S.rotation.y+=e*(.08+O.amp*.4),w.rotation.y=S.rotation.y,u.render(f,p),D=requestAnimationFrame(k)};return k(),()=>{cancelAnimationFrame(D),window.removeEventListener(`resize`,T),u.dispose(),b.dispose(),x.dispose(),C.dispose()}}export{_ as createOrb};