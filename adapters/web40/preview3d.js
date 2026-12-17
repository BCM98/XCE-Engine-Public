'use strict';
const id=new URL(location.href).searchParams.get('job');
const $=id=>document.getElementById(id);
let previewState=0, previewPaused=false;
const builtinClips=new Map([['Idle','clipIdle'],['Bow','clipBow'],['Walk','clipWalk'],['Look','clipLook'],['Breath','clipBreath'],['Trot','clipTrot']]);
const displayClips=[];
const playbackControls=['animation','pause','seek','speed','loop'];
const t=(key,vi,values={})=>window.xceT?.('viewer.'+key,values)||
    vi.replace(/\{(\w+)\}/g,(_,name)=>values[name]??'');
const numberFormat=maximumFractionDigits=>new Intl.NumberFormat(document.documentElement.lang||'vi',{maximumFractionDigits});
let updateTime=()=>{};
function labels(){
 document.title=t('title','XCE · Xem mô hình GLB');
 $('status').textContent=previewState===1?t('ready','Mô hình 3D và chuyển động'):
 previewState===2?t('unavailable','Không mở được bản xem 3D. Vẫn có thể tải GLB.'):
 t('loading','Đang mở…');
 $('pause').textContent=previewPaused?t('play','Phát'):t('pause','Dừng');
 for(const [option, name] of displayClips){
   const key=builtinClips.get(name);
   option.textContent=key?t(key,name):name;
 }
 const format=numberFormat(2);
 for(const option of $('speed').options)option.textContent=format.format(Number(option.value))+'×';
 updateTime();
}
window.xceLocaleConnect?.(async(action,data)=>{
 const headers={'X-XCE':'42'};
 if(data)headers['Content-Type']='application/json';
 const r=await fetch('../'+action,{method:'POST',headers,body:data?JSON.stringify(data):undefined});
 if(!r.ok)throw Error('locale not available');
 return r.json();
},labels);
async function setup(){
  if(!/^[a-f0-9]{64}$/.test(id||''))throw Error('Invalid Studio job');
  const dir='../studio-assets/'+id+'/';
  $('fallback').src=dir+'preview.png';
  $('download').href=dir+'master.glb?download';
  const T=await import('three');
  const {GLTFLoader}=await import('./three/examples/jsm/loaders/GLTFLoader.js');
  const res=await fetch(dir+'master.glb');
  if(!res.ok)throw Error('The finished model is unavailable');
  const gltf=await new GLTFLoader().parseAsync(await res.arrayBuffer(),'');
  const root=gltf.scene, scene=new T.Scene();
  const clips=gltf.animations.filter(clip=>Number.isFinite(clip.duration)&&clip.duration>0);
  const travels=new Set(gltf.animations.filter((_,i)=>{
    const moved=gltf.parser.json.animations?.[i]?.extras?.xce_root_motion_m;
    return Number.isFinite(moved)&&moved>0;
  }));
  let skinned=false;
  root.traverse(o=>{if(o.isSkinnedMesh)skinned=true});
  if(!skinned || !clips.length)throw Error('No animated 3D geometry');
  const renderer=new T.WebGLRenderer({alpha:true,antialias:true});
  renderer.outputColorSpace=T.SRGBColorSpace;
  renderer.toneMapping=T.NeutralToneMapping;
  const box=new T.Box3().setFromObject(root);
  const center=box.getCenter(new T.Vector3()), boundary=box.getSize(new T.Vector3());
  const radius=Math.max(boundary.x,boundary.y,boundary.z);
  const camera=new T.PerspectiveCamera(34,1,.01,Math.max(100,radius*12));
  const key=new T.DirectionalLight(0xffece1,2.45);key.position.set(4,6,4.5);
  const fill=new T.DirectionalLight(0xcbdfff,.95);fill.position.set(-4,2,4);
  const rim=new T.DirectionalLight(0xffe3bb,1.1);rim.position.set(1,4,-4);
  const sky=new T.HemisphereLight(0xf2f7ff,0x748082,1.2);
  scene.add(root,key,fill,rim,sky);
  const mixer=new T.AnimationMixer(root), animation=$('animation');
  clips.forEach((clip,i)=>{
    const name=clip.name||String(i+1), option=new Option(name,i);
    animation.add(option);displayClips.push([option,name]);
  });
  const seek=$('seek'), speed=$('speed'), loop=$('loop'), readout=$('playbackTime');
  let active, time=0, duration=0, dirty=true, prev=null, paused=false;
  let previousTravel=false, regularLoop=loop.checked;
  const resetFrame=()=>{prev=null};
  let format, formattedLang;
  updateTime=()=>{
    const lang=document.documentElement.lang;
    if(lang!==formattedLang){formattedLang=lang;format=numberFormat(2)}
    const values={current:format.format(time),duration:format.format(duration)};
    const position=values.current+' / '+values.duration;
    if(readout.textContent!==position)readout.textContent=position;
    const spoken=t('timeStatus','{current} trên {duration} giây',values);
    if(seek.getAttribute('aria-valuetext')!==spoken)seek.setAttribute('aria-valuetext',spoken);
  };
  function poseAt(position){
    time=Math.max(0,Math.min(duration,position));
    // The transport owns time and looping. Evaluating a paused action at zero delta
    // retains the final key instead of letting LoopRepeat wrap the endpoint to zero.
    active.time=time;
    mixer.update(0);
    seek.value=String(time);
    updateTime();
    dirty=true;
  }
  function clip(){
    mixer.stopAllAction();
    const selected=clips[Number(animation.value)], travel=travels.has(selected);
    if(!previousTravel)regularLoop=loop.checked;
    loop.checked=travel?false:regularLoop;
    previousTravel=travel;
    active=mixer.clipAction(selected);
    active.reset().play();
    active.paused=true;
    duration=active.getClip().duration;
    seek.max=String(duration);
    poseAt(0);
    resetFrame();
  }
  function state(stop){
    paused=previewPaused=stop;resetFrame();labels();
  }
  function lighting(){
    const soft=$('lighting').value==='soft';
    key.intensity=soft?2.45:3.25;fill.intensity=soft?.95:.35;
    rim.intensity=soft?1.1:1.45;sky.intensity=soft?1.2:.78;
    renderer.toneMappingExposure=soft?1.04:1;
    dirty=true;
  }
  animation.onchange=clip;clip();
  $('lighting').onchange=lighting;lighting();
  $('framing').onchange=$('orbit').oninput=()=>{dirty=true};
  seek.oninput=()=>{
    const position=Number(seek.value);
    if(!Number.isFinite(position))return;
    // A native range can serialize its maximum a few floating-point units below
    // the clip's duration. Treat that value as the real final frame.
    const atEnd=duration-position<=duration*Number.EPSILON*16;
    state(true);poseAt(atEnd?duration:position);
  };
  speed.onchange=resetFrame;
  document.addEventListener('visibilitychange',resetFrame);
  const stage=$('stage');renderer.setPixelRatio(Math.min(devicePixelRatio,2));
  function resize(){
    camera.aspect=Math.max(.2,stage.clientWidth/Math.max(1,stage.clientHeight));
    camera.updateProjectionMatrix();renderer.setSize(stage.clientWidth,stage.clientHeight);dirty=true;
  }
  function paint(){
    const angle=+$('orbit').value*Math.PI/180;
    const close=$('framing').value==='detail';
    const aimY=center.y+(close?boundary.y*.24:0);
    const distance=radius*(close?1.13:2.3)*Math.max(1,1/camera.aspect);
    camera.position.set(center.x+Math.sin(angle)*distance,aimY+radius*(close?.055:.2),center.z+Math.cos(angle)*distance);
    camera.lookAt(center.x,aimY,center.z);renderer.render(scene,camera);dirty=false;
  }
  $('fallback').hidden=true;stage.append(renderer.domElement);resize();paint();
  const observer=new ResizeObserver(resize);observer.observe(stage);
  $('pause').onclick=()=>{
    if(paused&&time===duration)poseAt(0);
    state(!paused);
  };
  renderer.setAnimationLoop(now=>{
    const elapsed=prev===null?0:Math.max(0,(now-prev)/1000);
    prev=now;
    if(!paused&&elapsed>0){
      const next=time+elapsed*Number(speed.value);
      if(next>=duration&&!loop.checked){poseAt(duration);state(true);}
      else poseAt(next%duration);
    }
    if(dirty)paint();
  });
  renderer.domElement.addEventListener('webglcontextlost',()=>{
    observer.disconnect();document.removeEventListener('visibilitychange',resetFrame);
    renderer.setAnimationLoop(null);renderer.domElement.hidden=true;
    for(const id of playbackControls)$(id).disabled=true;
    $('fallback').hidden=false;previewState=2;labels();
  });
  for(const id of playbackControls)$(id).disabled=false;
  previewState=1;labels();
}
setup().catch(error=>{
  console.error("XCE Preview:",error);
  previewState=2;labels();
});
