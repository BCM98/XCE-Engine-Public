'use strict';
const id=new URL(location.href).searchParams.get('job');
const $=id=>document.getElementById(id);
let previewState=0, previewPaused=false;
const builtinClips=new Map([['Idle','clipIdle'],['Bow','clipBow'],['Walk','clipWalk'],['Look','clipLook']]);
const displayClips=[];
function labels(){
 const t=(key,vi)=>window.xceT?.('viewer.'+key)||vi;
 document.title=t('title','XCE · Xem mô hình GLB');
 $('status').textContent=previewState===1?t('ready','Mô hình 3D và chuyển động'):
 previewState===2?t('unavailable','Không mở được bản xem 3D. Vẫn có thể tải GLB.'):
 t('loading','Đang mở…');
 $('pause').textContent=previewPaused?t('play','Phát'):t('pause','Dừng');
 for(const [option, name] of displayClips){
   const key=builtinClips.get(name);
   option.textContent=key?t(key,name):name;
 }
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
  let skinned=false;
  root.traverse(o=>{if(o.isSkinnedMesh)skinned=true});
  if(!skinned || !gltf.animations.length)throw Error('No animated 3D geometry');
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
  gltf.animations.forEach((clip,i)=>{
    const name=clip.name||String(i+1), option=new Option(name,i);
    animation.add(option);displayClips.push([option,name]);
  });
  const seek=$('seek');
  let active, dirty=true, prev=performance.now(), paused=false;
  function clip(){
    mixer.stopAllAction();mixer.setTime(0);
    active=mixer.clipAction(gltf.animations[+animation.value]);
    active.reset().play();mixer.update(0);
    seek.max=active.getClip().duration;seek.value=0;dirty=true;
  }
  function state(stop){
    paused=previewPaused=stop;labels();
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
    state(true);mixer.setTime(Number(seek.value));dirty=true;
  };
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
  $('pause').onclick=()=>state(!paused);
  renderer.setAnimationLoop(now=>{
    if(!paused){mixer.update(Math.min(.05,(now-prev)/1000));seek.value=active.time;dirty=true;}
    prev=now;if(dirty)paint();
  });
  renderer.domElement.addEventListener('webglcontextlost',()=>{
    observer.disconnect();renderer.setAnimationLoop(null);renderer.domElement.hidden=true;
    $('fallback').hidden=false;previewState=2;labels();
  });
  previewState=1;labels();
}
setup().catch(error=>{
  console.error("XCE Preview:",error);
  previewState=2;labels();
});
