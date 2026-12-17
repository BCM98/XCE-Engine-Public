/** Check actual XCE GLB clip controls under the pinned Three runtime.
 *  Node decodes animation/mesh data but stubs embedded image decoding; no WebGL claim.
 *  Usage: node verify_animation_playback.mjs PRODUCT/master.glb PATH/TO/three
 */
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [asset, existingThree] = process.argv.slice(2);
assert(asset && existingThree, "pass a generated master.glb and the installed Three r187 package path");
const three = resolve(existingThree);
const T = await import(pathToFileURL(resolve(three, "build/three.module.js")));
const { GLTFLoader } = await import(pathToFileURL(resolve(three, "examples/jsm/loaders/GLTFLoader.js")));
assert.equal(T.REVISION, "187", "test the Three version pinned by XCE");

const bytes = readFileSync(asset);
assert(bytes.byteLength >= 20 && bytes.byteLength <= 96 * 1024 * 1024, "invalid GLB size");
assert.equal(bytes.toString("ascii", 0, 4), "glTF");
assert.equal(bytes.readUInt32LE(8), bytes.byteLength);
const jsonSize = bytes.readUInt32LE(12);
assert(jsonSize > 0 && jsonSize <= bytes.byteLength - 20);
assert.equal(bytes.toString("ascii", 16, 20), "JSON");
const embedded = JSON.parse(bytes.toString("utf8", 20, 20 + jsonSize));
assert(embedded.buffers.every(row => !row.uri) && embedded.images.every(row => !row.uri),
       "test the embedded XCE export only");
const originalFetch = globalThis.fetch;
globalThis.fetch = (url, ...args) => {
  const input = typeof url === "string" ? url : url instanceof URL ? url.href : url.url;
  assert(input.startsWith("blob:"), "test prohibits external GLB resources");
  return originalFetch(url, ...args);
};
globalThis.self = globalThis;
globalThis.createImageBitmap = async () => ({ width: 1, height: 1, close() {} });
const gltf = await new GLTFLoader().parseAsync(
  bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), ""
);
const bones = [];
let skinned = 0;
gltf.scene.traverse(obj => {
  if (obj.isBone) bones.push(obj);
  if (obj.isSkinnedMesh) skinned++;
});
assert(bones.length > 0 && skinned > 0, "model is not animated 3D");
assert.deepEqual(gltf.animations.map(c => c.name).sort(), ["Bow", "Idle", "Look", "Walk"]);
const mixer = new T.AnimationMixer(gltf.scene);
const snapshot = () => bones.map(b => [b.position.clone(), b.quaternion.clone(), b.scale.clone()]);
function movement(left, right) {
  return Math.max(...left.map(([p, q, s], i) => Math.max(
    p.distanceTo(right[i][0]), q.clone().normalize().angleTo(right[i][1].clone().normalize()),
    s.distanceTo(right[i][2])
  )));
}
function start(clip, loop) {
  mixer.stopAllAction();
  mixer.setTime(0);
  const action = mixer.clipAction(clip).reset();
  action.setLoop(loop, loop === T.LoopOnce ? 1 : Infinity);
  action.clampWhenFinished = loop === T.LoopOnce;
  action.play();
  mixer.update(0);
  return action;
}
const clips = [];
for (const clip of gltf.animations) {
  let action = start(clip, T.LoopRepeat);
  assert.equal(action.time, 0, clip.name + " did not switch to the beginning");
  const first = snapshot();
  const quarter = clip.duration * 0.25;
  mixer.setTime(quarter);
  assert(Math.abs(action.time - quarter) < 1e-6);
  assert(movement(first, snapshot()) > 1e-4, clip.name + " is static");
  action.paused = true;
  mixer.update(clip.duration * 0.1);
  assert(Math.abs(action.time - quarter) < 1e-6, clip.name + " did not pause");
  action.paused = false;
  action.setEffectiveTimeScale(0.5);
  mixer.update(clip.duration * 0.1);
  assert(Math.abs(action.time - clip.duration * 0.3) < 1e-6, clip.name + " time scale differs");
  // Mirror the current viewer's exact-end seek. LoopRepeat reports zero at the boundary.
  action.setEffectiveTimeScale(1);
  mixer.setTime(clip.duration);
  const loopingEnd = action.time;

  action = start(clip, T.LoopOnce);
  mixer.setTime(clip.duration);
  const seam = movement(first, snapshot());
  assert(Math.abs(action.time - clip.duration) < 1e-6 && seam <= 1e-5,
         clip.name + " terminal pose doesn't close the loop");
  clips.push({ name: clip.name, seconds: clip.duration, seek: "PASS", pause: "PASS",
               halfSpeed: "PASS", loopingEnd, loopOnceSeam: seam });
}
console.log(JSON.stringify({
  three: T.REVISION, bones: bones.length, skinnedMeshes: skinned, clips,
  sample: "actual GLTFLoader + AnimationMixer; no browser/WebGL, image decoding stubbed"
}, null, 2));
