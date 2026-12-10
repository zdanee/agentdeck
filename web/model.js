// 3D viewer for the context panel: STL, OBJ, GLB/GLTF, PLY, 3MF (others: f3d snapshot)
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { STLLoader } from "three/addons/loaders/STLLoader.js";
import { OBJLoader } from "three/addons/loaders/OBJLoader.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { PLYLoader } from "three/addons/loaders/PLYLoader.js";
import { ThreeMFLoader } from "three/addons/loaders/3MFLoader.js";

export const SUPPORTED = ["stl", "obj", "glb", "gltf", "ply", "3mf"];

let current = null;   // { renderer, stop }

export function dispose() {
  if (current) { current.stop(); current = null; }
}

function material() {
  return new THREE.MeshStandardMaterial({ color: 0xb8c4d0, metalness: 0.1, roughness: 0.55, side: THREE.DoubleSide });
}

async function load(url, ext) {
  const buf = await (await fetch(url)).arrayBuffer();
  if (ext === "stl") {
    // many exporters write zero normals: recompute (STL is unindexed, so this gives flat faces)
    const g = new STLLoader().parse(buf); g.computeVertexNormals();
    return new THREE.Mesh(g, material());
  }
  if (ext === "ply") {
    const g = new PLYLoader().parse(buf); g.computeVertexNormals();
    const m = material(); if (g.hasAttribute("color")) m.vertexColors = true;
    return new THREE.Mesh(g, m);
  }
  if (ext === "obj") {
    const o = new OBJLoader().parse(new TextDecoder().decode(buf));
    o.traverse(c => { if (c.isMesh && (!c.material || !c.material.map)) c.material = material(); });
    return o;
  }
  if (ext === "3mf") return new ThreeMFLoader().parse(buf);
  return await new Promise((ok, err) => new GLTFLoader().parse(buf, "", g => ok(g.scene), err));
}

export async function show(el, url, ext, info) {
  dispose();
  el.innerHTML = "";
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  renderer.setPixelRatio(window.devicePixelRatio);
  el.appendChild(renderer.domElement);
  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x0f1720);
  const camera = new THREE.PerspectiveCamera(40, 1, 0.01, 1e7);
  scene.add(new THREE.HemisphereLight(0xffffff, 0x334455, 1.6));
  const sun = new THREE.DirectionalLight(0xffffff, 1.8); sun.position.set(1, 2, 3); camera.add(sun); scene.add(camera);
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;

  let obj;
  try { obj = await load(url, ext); }
  catch (e) { el.innerHTML = `<div class="empty">Could not load this model: ${e}</div>`; renderer.dispose(); return; }
  const holder = new THREE.Group(); holder.add(obj); scene.add(holder);

  // z-up for CAD formats (STL/3MF/PLY usually come from CAD or slicers)
  let zup = ["stl", "3mf", "ply"].includes(ext);
  let grid = null, wire = false;
  function frame() {
    holder.rotation.set(zup ? -Math.PI / 2 : 0, 0, 0);
    holder.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(holder);
    const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3());
    const r = Math.max(size.x, size.y, size.z) || 1;
    holder.position.sub(new THREE.Vector3(center.x, box.min.y, center.z));
    holder.updateMatrixWorld(true);
    if (grid) scene.remove(grid);
    grid = new THREE.GridHelper(r * 2, 20, 0x35506a, 0x1f2d3b); scene.add(grid);
    // fit the bounding sphere into the narrower field of view (the panel is often portrait)
    const rad = size.length() / 2 || 1, aspect = camera.aspect || 1;
    const vf = THREE.MathUtils.degToRad(camera.fov), hf = 2 * Math.atan(Math.tan(vf / 2) * aspect);
    const dist = rad / Math.sin(Math.min(vf, hf) / 2) * 1.05;
    camera.position.copy(new THREE.Vector3(1.3, 1.0, 1.5).normalize().multiplyScalar(dist)).add(new THREE.Vector3(0, size.y / 2, 0));
    controls.target.set(0, size.y / 2, 0);
    camera.near = r / 1000; camera.far = r * 100; camera.updateProjectionMatrix();
    controls.update();
    info.textContent = `${size.x.toFixed(1)} × ${(zup ? size.z : size.y).toFixed(1)} × ${(zup ? size.y : size.z).toFixed(1)}`;
  }
  resize();
  frame();

  const bar = document.createElement("div"); bar.className = "m3d-bar";
  const b = (label, title, fn) => { const x = document.createElement("button"); x.textContent = label; x.title = title; x.onclick = fn; bar.appendChild(x); };
  b("⟲", "reset the view", frame);
  b("Z↑/Y↑", "toggle which axis is up", () => { zup = !zup; holder.position.set(0, 0, 0); frame(); });
  b("wire", "wireframe", () => { wire = !wire; holder.traverse(c => { if (c.isMesh) [].concat(c.material).forEach(m => m.wireframe = wire); }); });
  el.appendChild(bar); el.appendChild(info);

  let alive = true;
  function resize() {
    const w = el.clientWidth, h = el.clientHeight;
    if (w && h) { renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix(); }
  }
  const ro = new ResizeObserver(resize); ro.observe(el); resize();
  (function loop() { if (!alive) return; controls.update(); renderer.render(scene, camera); requestAnimationFrame(loop); })();
  current = { stop() { alive = false; ro.disconnect(); controls.dispose(); renderer.dispose(); } };
}
