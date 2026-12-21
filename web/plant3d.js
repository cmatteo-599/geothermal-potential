// 3D sketch of a geothermal plant with the fluid state at every point.
//
// Source of src/geothermal_potential/web/plant3d.bundle.js (see web/README.md).
// The page data (window.PLANT_DATA) come from geothermal_potential.plant3d: the
// layout (components, pipes and the stream each pipe carries) and, for a few cells
// of the field, every stream over the plant life and every component's mass and
// energy balance. Nothing is computed here except colours, text, shapes and motion.
//
// The machines are simple shapes with plausible proportions (not to scale with the
// plant size); the site (gravel yard, roads, trees, hills, control building) is
// scenery. The flow pulses move with the flow, faster where the fluid is faster,
// and change with the phase: short pulses for liquid, bubbles for two-phase flow,
// long waves for vapour and gas. The tower plume follows the heat rejected.

import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { CSS2DRenderer, CSS2DObject } from 'three/examples/jsm/renderers/CSS2DRenderer.js';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';

const D = window.PLANT_DATA;
const ACCENT = new THREE.Color('#257de0');
const RAMPS = {
  T: ['#fbd0b3', '#f7a26f', '#f47230', '#c4521a', '#7a2b0c'],
  p: ['#b5d5fa', '#6aabf1', '#338ced', '#1757ac', '#0e3d7e'],
};
const ROLE_COLORS = { geo: '#f47230', cooling: '#257de0', orc: '#00b894', ncg: '#8c8c8c' };
const ROLE_NAMES = { geo: 'Geothermal fluid', cooling: 'Cooling water and condensate', orc: 'Isobutane', ncg: 'Non-condensable gas' };

const state = { cell: 0, year: 0, color: 'T', flow: true, labels: true, underground: false, tour: false,
  sel: null, hover: null, playing: null, plot: null };

// ---------------------------------------------------------------- formatting
function fmt(v, unit) {
  if (v === null || v === undefined || Number.isNaN(v)) return '–';
  const a = Math.abs(v);
  let s;
  if (unit === '-' || unit === '') s = a >= 100 ? v.toFixed(0) : a >= 1 ? v.toFixed(2) : v.toFixed(3);
  else if (a >= 1000) s = v.toLocaleString('en-US', { maximumFractionDigits: 0 });
  else if (a >= 100) s = v.toFixed(1);
  else if (a >= 10) s = v.toFixed(2);
  else if (a >= 0.01 || a === 0) s = v.toFixed(3);
  else s = v.toExponential(2);
  return unit && unit !== '-' ? `${s} ${unit}` : s;
}
const at = (arr, k) => (arr ? arr[Math.min(k, arr.length - 1)] : null);

function phase(st, k) {
  if (st.fluid === 'ncg') return 'gas (CO₂, H₂S, Hg)';
  const x = at(st.x, k), T = at(st.T, k), Ts = at(st.Tsat, k);
  const vap = st.fluid === 'isobutane' ? 'isobutane vapour' : 'steam';
  const liq = st.fluid === 'isobutane' ? 'liquid isobutane' : 'liquid water';
  if (x === null) return '';
  if (x <= 0) {
    const sub = Ts !== null ? Ts - T : null;
    return sub !== null && sub > 0.05 ? `${liq}, subcooled by ${sub.toFixed(1)} K` : `saturated ${liq}`;
  }
  if (x >= 1) {
    const sup = Ts !== null ? T - Ts : null;
    return sup !== null && sup > 0.05 ? `superheated ${vap}, +${sup.toFixed(1)} K` : `saturated ${vap}`;
  }
  return `two-phase, vapour fraction ${x.toFixed(3)}`;
}

// ---------------------------------------------------------------- random numbers and textures
function rng(seed) {
  let s = seed >>> 0;
  return () => {
    s = (s + 0x6d2b79f5) >>> 0;
    let t = s;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function canvasTexture(size, paint) {
  const cv = document.createElement('canvas');
  cv.width = cv.height = size;
  paint(cv.getContext('2d'), size);
  const t = new THREE.CanvasTexture(cv);
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  return t;
}
// a base colour with random small marks: grass, gravel, asphalt, concrete
function speckle(base, marks, seed) {
  return (ctx, n) => {
    const r = rng(seed);
    ctx.fillStyle = base;
    ctx.fillRect(0, 0, n, n);
    for (const [color, count, size, alpha] of marks) {
      ctx.fillStyle = color;
      ctx.globalAlpha = alpha;
      for (let i = 0; i < count; i++) {
        const s = size * (0.4 + r());
        ctx.fillRect(r() * n, r() * n, s, s * (0.5 + r()));
      }
    }
    ctx.globalAlpha = 1;
  };
}
const TEX = {
  grass: canvasTexture(256, speckle('#7d9659', [['#5f7a43', 2600, 3, 0.5], ['#97b06c', 2600, 3, 0.45],
    ['#6b8a4b', 1500, 5, 0.3], ['#a9b97d', 500, 2, 0.4]], 11)),
  gravel: canvasTexture(256, speckle('#a39d90', [['#878174', 5200, 2, 0.6], ['#b9b4a7', 4200, 2, 0.6],
    ['#6d685e', 1500, 2, 0.5], ['#c8c3b6', 600, 1.5, 0.5]], 7)),
  asphalt: canvasTexture(128, speckle('#5e6163', [['#4b4d4f', 2600, 2, 0.6], ['#787b7d', 1500, 1.5, 0.5]], 5)),
  concrete: canvasTexture(128, speckle('#d1cdc3', [['#bdb8ad', 1400, 2, 0.35], ['#dcd8cf', 1400, 2, 0.35]], 3)),
};
TEX.grass.repeat.set(220, 220);
TEX.chain = canvasTexture(64, (ctx, n) => {  // one diamond of a chain-link fence, transparent around the wire
  ctx.clearRect(0, 0, n, n);
  ctx.strokeStyle = '#9aa1a6';
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(0, 0); ctx.lineTo(n, n);
  ctx.moveTo(n, 0); ctx.lineTo(0, n);
  ctx.stroke();
});

// smooth value noise in [0, 1] on a unit grid, for the meadow and the hills
function noise2(seed) {
  const hash = (i, j) => {
    let h = (Math.imul(i, 374761393) + Math.imul(j, 668265263) + Math.imul(seed, 1442695041)) | 0;
    h = Math.imul(h ^ (h >>> 13), 1274126177);
    return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
  };
  return (x, y) => {
    const i = Math.floor(x), j = Math.floor(y), fx = x - i, fy = y - j;
    const sx = fx * fx * (3 - 2 * fx), sy = fy * fy * (3 - 2 * fy);
    const a = hash(i, j), b = hash(i + 1, j), c = hash(i, j + 1), d = hash(i + 1, j + 1);
    return a + (b - a) * sx + (c - a) * sy + (a - b - c + d) * sx * sy;
  };
}
const smooth = (a, b, x) => { const u = Math.min(1, Math.max(0, (x - a) / (b - a))); return u * u * (3 - 2 * u); };

function puffTexture(alpha = 0.34) {
  const cv = document.createElement('canvas');
  cv.width = cv.height = 128;
  const ctx = cv.getContext('2d');
  const r = rng(99);
  for (let i = 0; i < 16; i++) {
    const x = 64 + (r() - 0.5) * 40, y = 64 + (r() - 0.5) * 40, rad = 18 + r() * 22;
    const g = ctx.createRadialGradient(x, y, 0, x, y, rad);
    g.addColorStop(0, `rgba(255,255,255,${alpha})`);
    g.addColorStop(1, 'rgba(255,255,255,0)');
    ctx.fillStyle = g;
    ctx.beginPath();
    ctx.arc(x, y, rad, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.globalCompositeOperation = 'destination-in';  // round off, nothing at the edges
  const m = ctx.createRadialGradient(64, 64, 30, 64, 64, 63);
  m.addColorStop(0, 'rgba(0,0,0,1)');
  m.addColorStop(1, 'rgba(0,0,0,0)');
  ctx.fillStyle = m;
  ctx.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(cv);
}

// ---------------------------------------------------------------- renderer, scene, light
const view = document.getElementById('view');
const panel = document.getElementById('panel');
const tip = document.getElementById('tip');
const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
renderer.shadowMap.enabled = true;
renderer.shadowMap.type = THREE.PCFSoftShadowMap;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = 1.05;
view.prepend(renderer.domElement);
const labelRenderer = new CSS2DRenderer({ element: document.getElementById('labels') });

const SKY = { top: '#6d9fd3', horizon: '#dfe9f0', ground: '#a3a892', fog: '#dde7ee' };
const scene = new THREE.Scene();
scene.fog = new THREE.Fog(SKY.fog, 450, 1900);
const camera = new THREE.PerspectiveCamera(42, 1, 0.5, 6000);
// home view: from the south-west, high enough to see over the cooling tower; framed
// on the plant by fitHome() once the plant is built
const HOME = { pos: new THREE.Vector3(-58, 72, 118), target: new THREE.Vector3(4, 2, 8) };
const VIEW_DIR = new THREE.Vector3(-0.38, 0.5, 0.76).normalize();
camera.position.copy(HOME.pos);
const controls = new OrbitControls(camera, renderer.domElement);
controls.target.copy(HOME.target);
controls.enableDamping = true;
controls.maxPolarAngle = Math.PI * 0.495;
controls.minDistance = 6;
controls.maxDistance = 650;
controls.autoRotateSpeed = 0.7;
controls.listenToKeyEvents(window);

function skyDome(radius) {
  const material = new THREE.ShaderMaterial({
    side: THREE.BackSide, depthWrite: false, fog: false, toneMapped: false,
    uniforms: { top: { value: new THREE.Color(SKY.top) }, horizon: { value: new THREE.Color(SKY.horizon) },
      bottom: { value: new THREE.Color(SKY.ground) } },
    vertexShader: 'varying vec3 vDir;\nvoid main() {\n  vDir = normalize(position);\n  gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);\n}',
    fragmentShader: `uniform vec3 top;
uniform vec3 horizon;
uniform vec3 bottom;
varying vec3 vDir;
void main() {
  float h = vDir.y;
  vec3 c = h > 0.0 ? mix(horizon, top, pow(min(h * 1.6, 1.0), 0.7)) : mix(horizon, bottom, pow(min(-h * 4.0, 1.0), 0.5));
  gl_FragColor = vec4(c, 1.0);
  #include <colorspace_fragment>
}`,
  });
  const m = new THREE.Mesh(new THREE.SphereGeometry(radius, 40, 20), material);
  m.renderOrder = -1;
  return m;
}
scene.add(skyDome(4000));

// reflections of the sky on metal: an environment map rendered from a small sky
function environment() {
  const pmrem = new THREE.PMREMGenerator(renderer);
  const env = new THREE.Scene();
  env.add(skyDome(50));
  const sunDisc = new THREE.Mesh(new THREE.SphereGeometry(3.5, 16, 8),
    new THREE.MeshBasicMaterial({ color: new THREE.Color(1, 0.95, 0.86).multiplyScalar(28), toneMapped: false }));
  sunDisc.position.set(28, 34, 18);
  env.add(sunDisc);
  const target = pmrem.fromScene(env, 0.02);
  pmrem.dispose();
  return target.texture;
}
scene.environment = environment();
scene.environmentIntensity = 0.75;

scene.add(new THREE.HemisphereLight('#e2edfa', '#8e8b79', 0.55));
const sun = new THREE.DirectionalLight('#fff2de', 2.5);
sun.position.set(85, 140, 65);
sun.castShadow = true;
sun.shadow.mapSize.set(2048, 2048);
sun.shadow.bias = -0.0004;
sun.shadow.normalBias = 0.05;
scene.add(sun);
scene.add(sun.target);

// ---------------------------------------------------------------- shapes and materials
const UP = new THREE.Vector3(0, 1, 0);
const V = (x, y, z) => new THREE.Vector3(x, y, z);
const v3 = (a) => new THREE.Vector3(a[0], a[1], a[2]);
const box = (x, y, z) => new THREE.BoxGeometry(x, y, z);
const cyl = (r1, r2, h, seg = 24, open = false) => new THREE.CylinderGeometry(r1, r2, h, seg, 1, open);
const ball = (r, w = 24, h = 14) => new THREE.SphereGeometry(r, w, h);
const torus = (r, t, seg = 32) => new THREE.TorusGeometry(r, t, 6, seg);
function head(r, sign) {  // 2:1 elliptical head of a vessel, on top (+1) or at the bottom (-1)
  const geo = new THREE.SphereGeometry(r, 32, 10, 0, Math.PI * 2, sign > 0 ? 0 : Math.PI / 2, Math.PI / 2);
  geo.scale(1, 0.5, 1);
  return geo;
}

const PALETTE = {
  steel: { color: '#c3c8cc', metalness: 0.85, roughness: 0.32 },
  clad: { color: '#d3d7da', metalness: 0.65, roughness: 0.36 },        // aluminium cladding of hot equipment
  paint: { color: '#a7b0b7', metalness: 0.3, roughness: 0.52 },
  dark: { color: '#4c555d', metalness: 0.5, roughness: 0.5 },
  motor: { color: '#4b6886', metalness: 0.35, roughness: 0.45 },
  white: { color: '#eceeee', metalness: 0.05, roughness: 0.75 },
  concrete: { color: '#d3cfc5', metalness: 0, roughness: 0.95, map: 'concrete' },
  yellow: { color: '#e3b424', metalness: 0.2, roughness: 0.5 },
  red: { color: '#b23a2d', metalness: 0.3, roughness: 0.45 },
  grating: { color: '#7f8890', metalness: 0.6, roughness: 0.5 },
  louver: { color: '#8f999f', metalness: 0.4, roughness: 0.55 },
  fill: { color: '#3b444b', metalness: 0.1, roughness: 0.9 },
  fanStack: { color: '#d7dcdf', metalness: 0.3, roughness: 0.5, side: 'double' },
  glass: { color: '#dcedf5', metalness: 0, roughness: 0.05, transparent: true, opacity: 0.22, depthWrite: false, side: 'double' },
  glassDark: { color: '#33414c', metalness: 0.3, roughness: 0.12 },
  plant: { color: '#5c8a43', metalness: 0, roughness: 0.9 },
  porcelain: { color: '#8a5a3f', metalness: 0.05, roughness: 0.3 },
};
// one set of materials per machine: its meshes are merged by material, and
// highlighting a machine changes only its own materials
function mats() {
  return new Proxy({}, {
    get(made, key) {
      if (!(key in made)) {
        const p = { ...PALETTE[key] };
        if (p.map) p.map = TEX[p.map];
        if (p.side === 'double') p.side = THREE.DoubleSide;
        made[key] = new THREE.MeshStandardMaterial(p);
      }
      return made[key];
    },
  });
}

function put(g, geo, material, x = 0, y = 0, z = 0, rx = 0, ry = 0, rz = 0) {
  const m = new THREE.Mesh(geo, material);
  m.position.set(x, y, z);
  m.rotation.set(rx, ry, rz);
  m.castShadow = true;
  m.receiveShadow = true;
  g.add(m);
  return m;
}
const AXIS = { x: [0, 0, -Math.PI / 2], y: [0, 0, 0], z: [Math.PI / 2, 0, 0] };  // a cylinder turned onto an axis
function cylAxis(g, axis, r1, r2, len, material, x, y, z, seg = 24, open = false) {
  const [rx, ry, rz] = AXIS[axis];
  return put(g, cyl(r1, r2, len, seg, open), material, x, y, z, rx, ry, rz);
}
function between(g, a, b, r, material, seg = 8) {
  const d = b.clone().sub(a);
  const len = d.length();
  if (len < 1e-6) return null;
  const m = new THREE.Mesh(cyl(r, r, len, seg), material);
  m.position.copy(a).addScaledVector(d, 0.5);
  m.quaternion.setFromUnitVectors(UP, d.normalize());
  m.castShadow = true;
  m.receiveShadow = true;
  g.add(m);
  return m;
}
function railing(g, M, pts, y, closed = false) {  // posts, top rail and knee rail along [x, z] points
  const P = pts.map(([x, z]) => V(x, y, z));
  if (closed) P.push(P[0]);
  for (let i = 1; i < P.length; i++) {
    const a = P[i - 1], b = P[i], n = Math.max(1, Math.round(a.distanceTo(b) / 1.8));
    for (let k = 0; k < n; k++) {
      const p = a.clone().lerp(b, k / n);
      between(g, p, p.clone().setY(y + 1.1), 0.03, M.yellow, 5);
    }
    between(g, a.clone().setY(y + 1.1), b.clone().setY(y + 1.1), 0.03, M.yellow, 5);
    between(g, a.clone().setY(y + 0.55), b.clone().setY(y + 0.55), 0.022, M.yellow, 5);
  }
}
function ladder(g, M, x, z, y0, y1, nx, nz) {  // rails and rungs, standing off the wall along (nx, nz)
  const px = -nz * 0.24, pz = nx * 0.24;
  for (const s of [-1, 1]) between(g, V(x + s * px, y0, z + s * pz), V(x + s * px, y1 + 1.0, z + s * pz), 0.03, M.yellow, 6);
  for (let y = y0 + 0.3; y <= y1 + 0.01; y += 0.3) between(g, V(x - px, y, z - pz), V(x + px, y, z + pz), 0.018, M.yellow, 5);
}
function ringPlatform(g, M, y, rIn, rOut) {
  const profile = [V(rIn, 0, 0), V(rOut, 0, 0), V(rOut, 0.1, 0), V(rIn, 0.1, 0), V(rIn, 0, 0)].map((p) => new THREE.Vector2(p.x, p.y));
  put(g, new THREE.LatheGeometry(profile, 40), M.grating, 0, y, 0);
  const pts = [];
  for (let i = 0; i < 20; i++) pts.push([Math.cos((i / 20) * Math.PI * 2) * rOut, Math.sin((i / 20) * Math.PI * 2) * rOut]);
  railing(g, M, pts, y + 0.1, true);
}
function vesselV(g, M, r, y0, y1, material = M.clad) {  // vertical vessel: shell, heads, seams
  put(g, cyl(r, r, y1 - y0, 40), material, 0, (y0 + y1) / 2, 0);
  put(g, head(r, 1), material, 0, y1, 0);
  put(g, head(r, -1), material, 0, y0, 0);
  for (let y = y0; y <= y1 + 0.01; y += Math.max(1.6, (y1 - y0) / 4)) put(g, torus(r + 0.012, 0.03, 48), M.steel, 0, y, 0, Math.PI / 2);
}
function insulator(g, M, x, y0, z, h) {  // bushing: porcelain with sheds
  put(g, cyl(0.1, 0.13, h, 12), M.porcelain, x, y0 + h / 2, z);
  const n = Math.max(3, Math.round(h / 0.2));
  for (let i = 0; i < n; i++) put(g, cyl(0.2, 0.2, 0.045, 14), M.porcelain, x, y0 + 0.12 + (i * (h - 0.24)) / (n - 1), z);
  put(g, cyl(0.05, 0.05, 0.22, 8), M.steel, x, y0 + h + 0.11, z);
}

const PYLON_H = 18;
function pylon(g, M, px, pz) {  // lattice tower with two cross arms (along x)
  const h = PYLON_H, legs = [[-1.6, -1.6], [1.6, -1.6], [1.6, 1.6], [-1.6, 1.6]];
  const at_ = (c, t) => V(px + c[0] * (1 - 0.72 * t), t * (h - 0.5), pz + c[1] * (1 - 0.72 * t));
  for (const c of legs) {
    between(g, at_(c, 0), at_(c, 1), 0.09, M.dark, 6);
    put(g, box(0.8, 0.5, 0.8), M.concrete, px + c[0], 0.25, pz + c[1]);
  }
  const lv = [0, 0.22, 0.45, 0.66, 0.84, 1];
  for (let f = 0; f < 4; f++) {
    const A = legs[f], B = legs[(f + 1) % 4];
    for (let i = 0; i < lv.length - 1; i++) {
      between(g, at_(A, lv[i]), at_(B, lv[i + 1]), 0.04, M.dark, 5);
      between(g, at_(B, lv[i]), at_(A, lv[i + 1]), 0.04, M.dark, 5);
      between(g, at_(A, lv[i + 1]), at_(B, lv[i + 1]), 0.045, M.dark, 5);
    }
  }
  for (const [y, w] of [[h - 1.5, 4.4], [h - 4.2, 3.4]]) {
    between(g, V(px - w, y, pz), V(px + w, y, pz), 0.08, M.dark, 6);
    for (const s of [-1, 1]) between(g, V(px + s * w, y, pz), V(px + s * 0.55, y + 1.2, pz), 0.05, M.dark, 5);
  }
  between(g, V(px, h - 0.5, pz), V(px, h + 1.2, pz), 0.06, M.dark, 5);  // earth wire peak
  for (const [dx, y] of PYLON_ARMS) {  // insulator strings
    put(g, cyl(0.06, 0.06, 1.2, 8), M.porcelain, px + dx, y - 0.6, pz);
    for (let i = 0; i < 6; i++) put(g, cyl(0.16, 0.16, 0.04, 12), M.porcelain, px + dx, y - 0.15 - i * 0.18, pz);
  }
}
const PYLON_ARMS = [[-4.0, PYLON_H - 1.5], [4.0, PYLON_H - 1.5], [3.0, PYLON_H - 4.2]];
const pylonPoints = (px, pz) => PYLON_ARMS.map(([dx, y]) => V(px + dx, y - 1.25, pz));

// merge the static meshes of a machine by material: a few draw calls each
function mergeStatic(g) {
  g.updateMatrixWorld(true);
  const inv = g.matrixWorld.clone().invert();
  const byMat = new Map(), merged = [];
  g.traverse((o) => {
    if (!o.isMesh) return;
    for (let p = o; p && p !== g; p = p.parent) if (p.userData.keep) return;
    const geo = o.geometry.clone().applyMatrix4(new THREE.Matrix4().multiplyMatrices(inv, o.matrixWorld));
    for (const name of Object.keys(geo.attributes)) if (!['position', 'normal', 'uv'].includes(name)) geo.deleteAttribute(name);
    if (!byMat.has(o.material)) byMat.set(o.material, []);
    byMat.get(o.material).push(geo);
    merged.push(o);
  });
  for (const o of merged) { o.removeFromParent(); o.geometry.dispose(); }
  for (const [material, geos] of byMat) {
    const list = geos.some((x) => !x.index) ? geos.map((x) => (x.index ? x.toNonIndexed() : x)) : geos;
    const mesh = new THREE.Mesh(mergeGeometries(list, false), material);
    mesh.castShadow = !material.transparent;
    mesh.receiveShadow = true;
    g.add(mesh);
  }
}

// ---------------------------------------------------------------- machines
const BUILD = {
  prod_well(g, c, M) { wellhead(g, M, true); },
  inj_well(g, c, M) { wellhead(g, M, false); },
  junction(g, c, M, jr) {
    put(g, ball(jr, 20, 14), M.steel);
  },
  cyclone(g, c, M) {  // wellhead cyclone filter: radial inlet, cone, dust pot, top outlet
    put(g, cyl(1.5, 1.5, 3.6, 40), M.clad, 0, 5.2, 0);
    put(g, head(1.5, 1), M.clad, 0, 7.0, 0);
    put(g, cyl(1.5, 0.32, 2.2, 40), M.clad, 0, 2.3, 0);
    put(g, cyl(0.32, 0.32, 0.55, 16), M.dark, 0, 0.95, 0);
    put(g, box(0.45, 0.3, 0.35), M.paint, 0, 0.5, 0);
    put(g, torus(0.22, 0.03, 20), M.red, 0, 0.5, 0.3);
    cylAxis(g, 'x', 0.52, 0.52, 0.7, M.clad, -1.55, 4.6, 0, 24);
    cylAxis(g, 'x', 0.66, 0.66, 0.1, M.dark, -1.9, 4.6, 0, 24);
    put(g, cyl(0.44, 0.44, 1.1, 20), M.clad, 0, 7.95, 0);
    put(g, torus(1.52, 0.07, 48), M.dark, 0, 3.45, 0, Math.PI / 2);
    for (const [x, z] of [[1.06, 1.06], [-1.06, 1.06], [1.06, -1.06], [-1.06, -1.06]]) {
      between(g, V(x * 1.05, 0, z * 1.05), V(x, 3.5, z), 0.09, M.dark, 8);
      put(g, box(0.5, 0.1, 0.5), M.dark, x * 1.05, 0.05, z * 1.05);
    }
    for (let y = 3.9; y < 7; y += 1.2) put(g, torus(1.512, 0.025, 48), M.steel, 0, y, 0, Math.PI / 2);
  },
  separator(g, c, M) {  // vertical flash separator on a skirt, platform and ladder
    put(g, cyl(2.1, 2.1, 2.4, 40, true), M.paint, 0, 1.2, 0);
    vesselV(g, M, 2.2, 2.6, 12.2);
    cylAxis(g, 'x', 0.62, 0.62, 0.7, M.clad, -2.35, 9.5, 0, 24);
    cylAxis(g, 'x', 0.78, 0.78, 0.12, M.dark, -2.72, 9.5, 0, 24);
    put(g, cyl(0.5, 0.5, 1.5, 20), M.clad, 0, 13.3, 0);
    cylAxis(g, 'z', 0.46, 0.46, 0.7, M.clad, 0, 3.2, -2.35, 20);           // brine outlet
    cylAxis(g, 'z', 0.6, 0.6, 0.12, M.dark, 0, 3.2, -2.72, 24);
    put(g, cyl(0.07, 0.07, 3.6, 8), M.steel, -0.6, 5.2, 2.28);            // level gauge
    for (const y of [3.4, 7.0]) cylAxis(g, 'z', 0.06, 0.06, 0.25, M.steel, -0.6, y, 2.22, 6);
    ringPlatform(g, M, 12.25, 2.25, 3.3);
    ladder(g, M, 2.75, 0, 0, 12.25, 1, 0);
  },
  valve(g, c, M) {  // control valve: globe body, yoke and diaphragm actuator
    put(g, ball(0.55, 24, 16), M.paint, 0, 0, 0);
    cylAxis(g, 'x', 0.32, 0.32, 2.0, M.paint, 0, 0, 0, 20);
    for (const s of [-1, 1]) cylAxis(g, 'x', 0.55, 0.55, 0.14, M.dark, s * 1.02, 0, 0, 24);
    put(g, cyl(0.2, 0.26, 0.5, 16), M.paint, 0, 0.6, 0);
    for (const s of [-1, 1]) put(g, box(0.08, 0.7, 0.08), M.dark, s * 0.18, 1.15, 0);
    put(g, cyl(0.62, 0.62, 0.3, 32), M.motor, 0, 1.65, 0);
    put(g, head(0.62, 1), M.motor, 0, 1.8, 0);
    put(g, head(0.62, -1), M.motor, 0, 1.5, 0);
  },
  deck(g, c, M) {  // turbine-generator table on columns
    put(g, box(24, 1.2, 9.5), M.concrete, 0, 5.6, 0);
    for (const x of [-10.8, -3.6, 3.6, 10.8]) for (const z of [-3.9, 3.9]) put(g, box(1.1, 5.0, 1.1), M.concrete, x, 2.5, z);
    put(g, box(24.6, 0.3, 10.1), M.concrete, 0, 0.15, 0);
    railing(g, M, [[-1.5, 4.75], [-12, 4.75], [-12, -4.75], [12, -4.75], [12, 4.75], [3, 4.75]], 6.2);
    for (let i = 0; i < 18; i++) put(g, box(1.4, 0.12, 0.3), M.grating, 13.0, 0.34 * i + 0.2, 3.9 - i * 0.42);  // stair
    for (const s of [-1, 1]) between(g, V(12.3 + s * 0.65 + 0.65, 0, 3.9), V(12.3 + s * 0.65 + 0.65, 6.2, -3.6), 0.06, M.dark, 6);
  },
  turbine(g, c, M) {  // casing split at the axis, bearings, control valves, exhaust, turning shaft
    const r = (x) => 1.2 + ((x + 4.8) / 9.6) * 0.95;
    cylAxis(g, 'x', 2.15, 1.2, 9.6, M.clad, 0, 0, 0, 48);
    const slope = Math.atan2(0.95, 9.6);
    for (const s of [-1, 1]) {
      put(g, box(9.7, 0.16, 0.32), M.paint, 0, 0, s * (r(0) + 0.12), 0, -s * slope, 0);
      for (let x = -4.5; x <= 4.51; x += 0.5) put(g, cyl(0.05, 0.05, 0.34, 6), M.dark, x, 0.08, s * (r(x) + 0.2));
    }
    for (let x = -3.6; x <= 3.7; x += 2.4) cylAxis(g, 'x', r(x) + 0.03, r(x) + 0.03, 0.1, M.steel, x, 0, 0, 48);
    put(g, box(1.3, 1.2, 2.4), M.paint, -5.4, -1.2, 0);
    put(g, box(1.3, 1.5, 2.8), M.paint, 5.6, -1.05, 0);
    for (const x of [-3.5, -2.2]) {
      put(g, cyl(0.42, 0.42, 1.5, 20), M.clad, x, 1.95, 0);
      put(g, cyl(0.5, 0.5, 0.3, 24), M.motor, x, 2.85, 0);
    }
    cylAxis(g, 'x', 0.78, 0.78, 0.7, M.clad, -5.1, 0, 0, 28);
    put(g, box(2.6, 4.0, 4.9), M.clad, 3.9, -0.2, 0);
    cylAxis(g, 'z', 1.12, 1.12, 0.8, M.clad, 4.5, 0, 2.6, 32);
    const shaft = new THREE.Group();
    shaft.userData.keep = true;
    shaft.position.set(7.5, 0, 0);
    cylAxis(shaft, 'x', 0.26, 0.26, 5.4, M.steel, 0, 0, 0, 20);
    cylAxis(shaft, 'x', 0.62, 0.62, 0.32, M.dark, 0.3, 0, 0, 28);
    for (let i = 0; i < 6; i++) {
      const a = (i / 6) * Math.PI * 2;
      cylAxis(shaft, 'x', 0.05, 0.05, 0.42, M.steel, 0.3, Math.cos(a) * 0.48, Math.sin(a) * 0.48, 6);
    }
    put(shaft, box(4.6, 0.07, 0.1), M.yellow, 0, 0.27, 0);
    g.add(shaft);
    g.userData.shaft = shaft;
  },
  generator(g, c, M) {  // stator, end shields, air cooler, exciter, terminal box
    cylAxis(g, 'x', 1.7, 1.7, 4.6, M.motor, 0, 0, 0, 48);
    for (let i = -2; i <= 2; i++) cylAxis(g, 'x', 1.78, 1.78, 0.12, M.motor, i * 0.95, 0, 0, 48);
    for (const s of [-1, 1]) { const e = put(g, ball(1.7, 36, 16), M.motor, s * 2.3, 0, 0); e.scale.set(0.28, 1, 1); }
    put(g, box(5.2, 0.5, 3.6), M.dark, 0, -1.55, 0);
    for (const s of [-1, 1]) put(g, box(4.4, 1.5, 0.3), M.dark, 0, -1.05, s * 1.45);
    put(g, box(3.6, 1.1, 2.4), M.paint, 0, 2.05, 0);
    for (let i = 0; i < 9; i++) put(g, box(0.05, 0.9, 2.5), M.dark, -1.6 + i * 0.4, 2.05, 0);
    cylAxis(g, 'x', 0.75, 0.75, 1.3, M.motor, 3.1, -0.2, 0, 32);
    put(g, box(1.1, 1.0, 0.8), M.paint, 1.2, -0.6, -2.0);
  },
  grid(g, c, M) {  // step-up transformer (radiators, conservator, bushings) and the first pylon
    put(g, box(5, 0.4, 4), M.concrete, 0, 0.2, 0);
    put(g, box(3.4, 2.6, 2.2), M.paint, 0, 1.7, 0);
    for (const s of [-1, 1]) {
      for (let i = 0; i < 7; i++) put(g, box(0.06, 2.0, 0.9), M.paint, -1.5 + i * 0.5, 1.6, s * 1.6);
      put(g, box(3.3, 0.14, 0.14), M.dark, 0, 2.66, s * 1.6);
    }
    cylAxis(g, 'x', 0.34, 0.34, 2.2, M.paint, 0, 3.75, -0.6, 20);
    put(g, box(0.18, 0.75, 0.18), M.dark, 0.9, 3.3, -0.6);
    for (const x of [-1.0, 0, 1.0]) insulator(g, M, x, 3.0, 0.5, 1.5);
    for (const x of [-0.8, 0, 0.8]) insulator(g, M, x, 3.0, -0.75, 0.6);
    pylon(g, M, 12, -8);
  },
  tower(g, c, M) {  // mechanical draft wet tower, three cells
    const H = 9.4;
    put(g, box(31.2, 1.1, 13.2), M.concrete, 0, 0.55, 0);
    for (const x of [-15, -5, 5, 15]) for (const z of [-6, 6]) put(g, box(0.35, H, 0.35), M.paint, x, H / 2, z);
    for (const s of [-1, 1]) put(g, box(0.15, H - 1.1, 12), M.white, s * 15, 1.1 + (H - 1.1) / 2, 0);
    for (const s of [-1, 1]) put(g, box(30, H - 5.0, 0.15), M.white, 0, 5.0 + (H - 5.0) / 2, s * 6);
    put(g, box(29.6, 3.9, 11.4), M.fill, 0, 3.05, 0);
    for (const s of [-1, 1]) for (let i = 0; i < 10; i++) put(g, box(29.6, 0.09, 0.55), M.louver, 0, 1.35 + i * 0.38, s * 6.1, s * 0.6);
    put(g, box(30.3, 0.3, 12.3), M.paint, 0, H + 0.15, 0);
    g.userData.fans = [];
    for (const dx of [-10, 0, 10]) {
      put(g, cyl(3.0, 2.55, 3.2, 48, true), M.fanStack, dx, H + 1.9, 0);
      put(g, torus(3.0, 0.07, 48), M.steel, dx, H + 3.5, 0, Math.PI / 2);
      put(g, cyl(0.28, 0.28, 0.7, 12), M.motor, dx, H + 0.65, 0);
      const fan = new THREE.Group();
      fan.userData.keep = true;
      fan.position.set(dx, H + 1.15, 0);
      put(fan, cyl(0.42, 0.42, 0.45, 16), M.dark);
      for (let b = 0; b < 6; b++) {
        const arm = new THREE.Group();
        arm.rotation.y = (b * Math.PI) / 3;
        put(arm, box(2.15, 0.05, 0.55), M.dark, 1.3, 0, 0, 0.3, 0, 0);
        fan.add(arm);
      }
      g.add(fan);
      g.userData.fans.push(fan);
    }
    railing(g, M, [[-15.1, -6.1], [15.1, -6.1], [15.1, 6.1], [-15.1, 6.1]], H + 0.3, true);
    ladder(g, M, -15.45, 3.2, 0, H + 0.3, -1, 0);
    put(g, box(1.8, 1.0, 1.4), M.concrete, -4, 0.5, 6.9);
  },
  condenser_dc(g, c, M) {  // direct-contact condenser on a skirt
    put(g, cyl(2.45, 2.45, 1.4, 40, true), M.paint, 0, 0.7, 0);
    vesselV(g, M, 2.6, 1.6, 9.0);
    cylAxis(g, 'z', 1.15, 1.15, 0.8, M.clad, 0.5, 8.0, -2.5, 32);
    cylAxis(g, 'x', 0.5, 0.5, 0.6, M.clad, -2.6, 6, 0, 20);
    put(g, cyl(0.42, 0.42, 0.8, 20), M.clad, 0, 10.4, 0);
    cylAxis(g, 'z', 0.4, 0.4, 0.7, M.clad, 0, 0.7, 2.4, 20);
    ringPlatform(g, M, 9.0, 2.65, 3.6);
    ladder(g, M, 1.95, 1.95, 0, 9.0, 0.707, 0.707);
  },
  compressor(g, c, M) {  // NCG compressor on a skid: casing, coupling guard, motor
    put(g, box(5.6, 0.35, 2.8), M.dark, 0.4, 0.175, 0);
    put(g, box(1.6, 1.2, 1.6), M.dark, -0.2, 0.95, 0);
    cylAxis(g, 'x', 0.95, 0.95, 1.7, M.paint, -0.2, 1.6, 0, 32);
    for (const s of [-1, 1]) cylAxis(g, 'x', 1.05, 1.05, 0.12, M.dark, -0.2 + s * 0.85, 1.6, 0, 32);
    cylAxis(g, 'x', 0.45, 0.45, 0.6, M.yellow, 0.95, 1.35, 0, 16);
    cylAxis(g, 'x', 0.72, 0.72, 2.0, M.motor, 2.25, 1.35, 0, 32);
    for (let i = 0; i < 6; i++) cylAxis(g, 'x', 0.78, 0.78, 0.07, M.motor, 1.45 + i * 0.32, 1.35, 0, 32);
    put(g, box(2.0, 0.62, 1.4), M.dark, 2.25, 0.66, 0);
    put(g, cyl(0.38, 0.38, 1.2, 16), M.paint, -0.2, 2.9, 0);
    cylAxis(g, 'x', 0.32, 0.32, 1.3, M.paint, -1.6, 1.6, 0, 16);
  },
  stack(g, c, M) {  // vent stack: base, shell, stiffeners, platform, ladder
    put(g, box(2.6, 0.6, 2.6), M.concrete, 0, 0.3, 0);
    put(g, cyl(0.62, 0.8, 20, 32), M.paint, 0, 10.6, 0);
    put(g, cyl(0.75, 0.75, 0.4, 32), M.dark, 0, 20.6, 0);
    for (const y of [5, 10, 15]) put(g, torus(0.8 - ((y - 0.6) / 20) * 0.18 + 0.02, 0.05, 32), M.dark, 0, y, 0, Math.PI / 2);
    ringPlatform(g, M, 18.4, 0.7, 1.6);
    ladder(g, M, -0.98, 0, 0.6, 18.4, -1, 0);
    cylAxis(g, 'x', 0.42, 0.42, 0.5, M.paint, 0.75, 1.6, 0, 20);
  },
  pump(g, c, M) {  // vertical in-line pump: casing in the line, motor on top
    put(g, box(2.4, 0.22, 1.3), M.concrete, 0, 0.11, 0);
    put(g, box(0.9, 0.5, 0.9), M.paint, 0, 0.36, 0);
    cylAxis(g, 'x', 0.3, 0.3, 2.1, M.paint, 0, 0.7, 0, 20);
    put(g, ball(0.55, 24, 16), M.paint, 0, 0.72, 0);
    for (const s of [-1, 1]) cylAxis(g, 'x', 0.42, 0.42, 0.12, M.dark, s * 1.05, 0.7, 0, 24);
    put(g, cyl(0.34, 0.4, 0.45, 20), M.yellow, 0, 1.42, 0);
    put(g, cyl(0.42, 0.42, 1.15, 28), M.motor, 0, 2.22, 0);
    for (let i = 0; i < 10; i++) {
      const a = (i / 10) * Math.PI * 2;
      put(g, box(0.06, 0.95, 0.12), M.motor, Math.cos(a) * 0.45, 2.22, Math.sin(a) * 0.45, 0, Math.PI / 2 - a, 0);
    }
    put(g, cyl(0.44, 0.44, 0.22, 28), M.dark, 0, 2.9, 0);
    put(g, box(0.25, 0.3, 0.2), M.dark, 0.3, 2.3, 0.45);
  },
  building(g, c, M) {  // greenhouse of the heat users: glass, frame, plant beds
    const W = 12, Dp = 9, H = 3.2, rise = 2.0, half = Dp / 2;
    const slope = Math.atan2(rise, half), len = Math.hypot(rise, half);
    put(g, box(W + 0.4, 0.35, Dp + 0.4), M.concrete, 0, 0.175, 0);
    for (let x = -W / 2; x <= W / 2 + 1e-6; x += 2) {
      for (const s of [-1, 1]) {
        put(g, box(0.1, H, 0.1), M.steel, x, 0.35 + H / 2, s * half);
        put(g, box(0.08, 0.08, len), M.steel, x, 0.35 + H + rise / 2, (s * half) / 2, s * slope, 0, 0);
      }
    }
    for (const s of [-1, 1]) {
      put(g, box(W, 0.12, 0.12), M.steel, 0, 0.35 + H, s * half);
      put(g, box(W, 0.03, len), M.glass, 0, 0.35 + H + rise / 2, (s * half) / 2, s * slope, 0, 0);
      put(g, box(W, H, 0.03), M.glass, 0, 0.35 + H / 2, s * half);
      put(g, box(0.03, H, Dp), M.glass, (s * W) / 2, 0.35 + H / 2, 0);
      const tri = new THREE.Shape([new THREE.Vector2(-half, 0), new THREE.Vector2(half, 0), new THREE.Vector2(0, rise)]);
      put(g, new THREE.ShapeGeometry(tri), M.glass, (s * W) / 2, 0.35 + H, 0, 0, Math.PI / 2, 0);
    }
    put(g, box(W, 0.14, 0.14), M.steel, 0, 0.35 + H + rise, 0);
    for (let i = 0; i < 4; i++) {
      put(g, box(W - 1.4, 0.08, 1.2), M.steel, 0, 0.95, -3 + i * 2);
      put(g, box(W - 1.6, 0.45, 1.0), M.plant, 0, 1.22, -3 + i * 2);
    }
  },
  hx_shell(g, c, M) {  // shell-and-tube exchanger on saddles; tube side through the channel heads
    const L = c.length || 12, r = c.radius || 1.5, ground = -c.pos[1];
    cylAxis(g, 'x', r, r, L - 1.6, M.clad, 0, 0, 0, 40);
    for (const s of [-1, 1]) {
      cylAxis(g, 'x', r * 1.02, r * 1.02, 0.9, M.paint, s * (L / 2 - 0.35), 0, 0, 40);
      for (const x of [L / 2 - 0.82, L / 2 + 0.12]) {
        cylAxis(g, 'x', r * 1.14, r * 1.14, 0.16, M.dark, s * x, 0, 0, 40);
        for (let i = 0; i < 20; i++) {
          const a = (i / 20) * Math.PI * 2;
          cylAxis(g, 'x', 0.045, 0.045, 0.3, M.steel, s * x, Math.cos(a) * r * 1.08, Math.sin(a) * r * 1.08, 6);
        }
      }
      const cap = put(g, ball(r * 1.02, 32, 16), M.paint, s * (L / 2 + 0.2), 0, 0);
      cap.scale.set(0.3, 1, 1);
      cylAxis(g, 'x', 0.5, 0.5, 1.0, M.paint, s * (L / 2 + 0.7), 0, 0, 20);
      const sx = s * L * 0.3, top = -r * 0.55, h = top - ground;
      put(g, box(0.45, h, r * 1.7), M.paint, sx, ground + h / 2, 0);
      put(g, box(1.1, 0.3, r * 2.1), M.concrete, sx, ground + 0.15, 0);
    }
  },
  hx_plate(g, c, M) {  // plate exchanger: frame plate, pressure plate, plate pack, tie bolts
    const L = c.length || 10, ground = -c.pos[1], H = 3.2, W = 2.4;
    put(g, box(0.5, H, W + 0.2), M.motor, -L / 2, 0, 0);
    put(g, box(0.4, H - 0.2, W), M.motor, L / 2 - 1.2, 0, 0);
    put(g, box(0.3, H + 0.4, 0.4), M.motor, L / 2 + 0.2, 0, 0);
    put(g, box(L + 0.6, 0.18, 0.18), M.steel, 0.1, H / 2 + 0.1, 0);
    put(g, box(L + 0.6, 0.14, 0.14), M.steel, 0.1, -H / 2 - 0.05, 0);
    for (let i = 0; i < 40; i++) put(g, box(0.1, H - 0.4, W - 0.2), i % 2 ? M.steel : M.clad, -L / 2 + 0.45 + (i * (L - 1.9)) / 40, 0, 0);
    for (const y of [-1, 1]) for (const z of [-1, 1]) cylAxis(g, 'x', 0.05, 0.05, L, M.steel, 0, y * (H / 2 - 0.3), z * (W / 2 + 0.15), 8);
    const legH = -ground - H / 2;  // from the ground up to the bottom of the frame
    if (legH > 0.05) for (const x of [-L / 2, L / 2 + 0.2]) put(g, box(0.5, legH, 0.6), M.dark, x, ground + legH / 2, 0);
    for (const s of [-1, 1]) cylAxis(g, 'x', 0.5, 0.5, 1.0, M.paint, s * (L / 2 + 0.7), 0, 0, 20);
  },
};

function wellhead(g, M, production) {
  put(g, box(7, 0.35, 7), M.concrete, 0, 0.175, 0);
  put(g, box(2.6, 0.05, 2.6), M.grating, 0, 0.37, 0);
  put(g, cyl(0.55, 0.62, 0.5, 24), M.dark, 0, 0.62, 0);
  const gate = (x, y, horizontal) => {  // gate valve with flanges, stem and handwheel
    put(g, box(0.72, 0.62, 0.72), M.paint, x, y, 0);
    for (const s of [-1, 1]) {
      if (horizontal) cylAxis(g, 'x', 0.4, 0.4, 0.12, M.dark, x + s * 0.4, y, 0, 20);
      else put(g, cyl(0.4, 0.4, 0.12, 20), M.dark, x, y + s * 0.37, 0);
    }
    cylAxis(g, 'z', 0.05, 0.05, 0.6, M.steel, x, y, 0.6, 6);
    put(g, torus(0.32, 0.04, 24), M.red, x, y, 0.92);
  };
  if (production) {
    gate(0, 1.25, false);
    gate(0, 1.95, false);
    put(g, box(0.85, 0.75, 0.85), M.paint, 0, 2.6, 0);
    gate(1.0, 2.6, true);
    gate(0, 3.3, false);
    put(g, cyl(0.28, 0.34, 0.35, 16), M.dark, 0, 3.85, 0);
    put(g, cyl(0.04, 0.04, 0.4, 6), M.steel, 0, 4.2, 0);
    cylAxis(g, 'z', 0.16, 0.16, 0.06, M.white, 0, 4.42, 0.02, 16);
  } else {
    put(g, cyl(0.3, 0.3, 0.25, 16), M.dark, 0, 0.98, 0);
    put(g, box(0.75, 0.65, 0.75), M.paint, 0, 1.4, 0);
    gate(-1.0, 1.4, true);
    gate(0, 2.1, false);
    put(g, cyl(0.28, 0.34, 0.3, 16), M.dark, 0, 2.62, 0);
  }
  // the casings below the ground, shown with "wells underground"
  const ug = new THREE.Group();
  ug.userData.keep = true;
  ug.userData.underground = true;
  ug.visible = state.underground;
  const cm = new THREE.MeshStandardMaterial({ color: '#8da3b6', metalness: 0.6, roughness: 0.35, transparent: true, opacity: 0.8 });
  for (const [r, a, b] of [[0.5, 0, -9], [0.4, -9, -24], [0.3, -24, -46]]) {
    const m = put(ug, cyl(r, r, a - b, 20), cm, 0, (a + b) / 2, 0);
    m.castShadow = false;
    m.userData.noPick = true;
  }
  const end = put(ug, new THREE.ConeGeometry(0.3, 2.4, 20), cm, 0, -47.2, 0, Math.PI);
  end.castShadow = false;
  end.userData.noPick = true;
  g.add(ug);
  underground.push(ug);
}

const pickables = [];
const groups = {};      // component id -> group
const pipeGroups = {};  // pipe id -> group
const underground = []; // well casings below the ground

function buildComponents() {
  const jr = {};  // a junction is a fitting a little larger than its largest pipe
  for (const p of D.layout.pipes) for (const id of [p.from, p.to]) jr[id] = Math.max(jr[id] || 0, (p.radius || 0.3) * 1.3);
  for (const c of D.layout.components) {
    const g = new THREE.Group();
    g.position.set(c.pos[0], c.pos[1], c.pos[2]);
    (BUILD[c.kind] || BUILD.junction)(g, c, mats(), Math.max(jr[c.id] || 0.45, 0.3));
    mergeStatic(g);
    g.userData = { ...g.userData, sel: { type: 'component', id: c.id }, comp: c };
    g.traverse((o) => {
      if (o.isMesh && c.selectable !== false && !o.userData.noPick) {
        o.userData.sel = { type: 'component', id: c.id };
        pickables.push(o);
      }
    });
    scene.add(g);
    groups[c.id] = g;
  }
}

// ---------------------------------------------------------------- site (scenery)
const surfaceMats = [];
function siteBounds() {
  let x0 = Infinity, x1 = -Infinity, z0 = Infinity, z1 = -Infinity;
  for (const c of D.layout.components) {
    x0 = Math.min(x0, c.pos[0]); x1 = Math.max(x1, c.pos[0]); z0 = Math.min(z0, c.pos[2]); z1 = Math.max(z1, c.pos[2]);
  }
  return { x0: x0 - 13, x1: x1 + 13, z0: z0 - 13, z1: z1 + 13 };
}
function flat(x0, z0, x1, z1, y, material, tile) {  // a horizontal rectangle with its texture tiled every `tile` m
  const geo = new THREE.PlaneGeometry(x1 - x0, z1 - z0);
  const uv = geo.attributes.uv;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, (uv.getX(i) * (x1 - x0)) / tile, (uv.getY(i) * (z1 - z0)) / tile);
  const m = new THREE.Mesh(geo, material);
  m.rotation.x = -Math.PI / 2;
  m.position.set((x0 + x1) / 2, y, (z0 + z1) / 2);
  m.receiveShadow = true;
  scene.add(m);
  return m;
}
function site(b) {
  // meadow: the grass texture, lighter and darker patches over some hundred metres
  const geo = new THREE.RingGeometry(0.5, 3000, 160, 90), pos = geo.attributes.position, n = noise2(5), col = [];
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i), y = pos.getY(i), v = 0.65 * n(x / 170, y / 170) + 0.35 * n(x / 70 + 17, y / 70 - 9);
    col.push(0.84 + 0.3 * v, 0.88 + 0.22 * v, 0.95 - 0.12 * v);
  }
  geo.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  const groundMat = new THREE.MeshStandardMaterial({ map: TEX.grass, vertexColors: true, roughness: 1, metalness: 0 });
  const ground = new THREE.Mesh(geo, groundMat);
  ground.rotation.x = -Math.PI / 2;
  ground.receiveShadow = true;
  scene.add(ground);
  const yardMat = new THREE.MeshStandardMaterial({ map: TEX.gravel, roughness: 0.95, polygonOffset: true,
    polygonOffsetFactor: -1, polygonOffsetUnits: -1 });
  flat(b.x0, b.z0, b.x1, b.z1, 0.01, yardMat, 7);
  const roadMat = new THREE.MeshStandardMaterial({ map: TEX.asphalt, roughness: 0.9, polygonOffset: true,
    polygonOffsetFactor: -2, polygonOffsetUnits: -2 });
  const W = 5;
  flat(b.x0 - W, b.z0 - W, b.x1 + W, b.z0, 0.02, roadMat, 8);
  flat(b.x0 - W, b.z1, b.x1 + W, b.z1 + W, 0.02, roadMat, 8);
  flat(b.x0 - W, b.z0, b.x0, b.z1, 0.02, roadMat, 8);
  flat(b.x1, b.z0, b.x1 + W, b.z1, 0.02, roadMat, 8);
  flat(-W / 2, b.z1 + W, W / 2, 900, 0.02, roadMat, 8);
  surfaceMats.push(groundMat, yardMat, roadMat);
  fence(b);
}
function fence(b) {  // chain-link fence round the site, with the gate at the access road
  const off = 9, H = 2.2, gate = 6;
  const x0 = b.x0 - off, x1 = b.x1 + off, z0 = b.z0 - off, z1 = b.z1 + off;
  const runs = [[[x0, z0], [x1, z0]], [[x1, z0], [x1, z1]], [[x1, z1], [gate, z1]], [[-gate, z1], [x0, z1]],
    [[x0, z1], [x0, z0]]];
  const g = new THREE.Group(), M = mats(), posts = [];
  const wire = new THREE.MeshStandardMaterial({ map: TEX.chain, transparent: true, side: THREE.DoubleSide,
    depthWrite: false, metalness: 0.5, roughness: 0.5 });
  for (const [[ax, az], [bx, bz]] of runs) {
    const L = Math.hypot(bx - ax, bz - az), k = Math.max(1, Math.round(L / 3));
    for (let i = 0; i <= k; i++) posts.push([ax + ((bx - ax) * i) / k, az + ((bz - az) * i) / k]);
    between(g, V(ax, H, az), V(bx, H, bz), 0.035, M.steel, 5);
    between(g, V(ax, 0.12, az), V(bx, 0.12, bz), 0.02, M.steel, 5);
    const geo = new THREE.PlaneGeometry(L, H - 0.12), uv = geo.attributes.uv;
    for (let i = 0; i < uv.count; i++) uv.setXY(i, (uv.getX(i) * L) / 0.5, (uv.getY(i) * (H - 0.12)) / 0.5);
    const m = new THREE.Mesh(geo, wire);
    m.position.set((ax + bx) / 2, 0.12 + (H - 0.12) / 2, (az + bz) / 2);
    m.rotation.y = -Math.atan2(bz - az, bx - ax);
    scene.add(m);
  }
  for (const [x, z] of posts) between(g, V(x, 0, z), V(x, H + 0.15, z), 0.05, M.steel, 6);
  for (const s of [-1, 1]) {  // gate posts
    put(g, cyl(0.14, 0.14, 2.6, 12), M.dark, s * gate, 1.3, z1);
    put(g, box(0.5, 0.3, 0.5), M.concrete, s * gate, 0.15, z1);
  }
  mergeStatic(g);
  scene.add(g);
}
function trees(b, line) {
  const r = rng(2024), N = 260;
  const trunkGeo = new THREE.CylinderGeometry(0.16, 0.24, 1, 6);
  trunkGeo.translate(0, 0.5, 0);
  const coneGeo = new THREE.ConeGeometry(1, 1, 8);
  coneGeo.translate(0, 0.5, 0);
  const crownGeo = new THREE.IcosahedronGeometry(1, 1);
  const trunks = new THREE.InstancedMesh(trunkGeo, new THREE.MeshStandardMaterial({ color: '#6e5843', roughness: 0.95 }), N);
  const leaf = { color: '#ffffff', roughness: 0.9, flatShading: true };
  const cones = new THREE.InstancedMesh(coneGeo, new THREE.MeshStandardMaterial(leaf), N);
  const crowns = new THREE.InstancedMesh(crownGeo, new THREE.MeshStandardMaterial(leaf), N);
  const greens = ['#4d6b3c', '#5b7a44', '#3f5c35', '#6a8a4d', '#55703f', '#62804a'];
  const m = new THREE.Matrix4(), q = new THREE.Quaternion(), s = new THREE.Vector3(), p = new THREE.Vector3(), col = new THREE.Color();
  const cx = (b.x0 + b.x1) / 2, cz = (b.z0 + b.z1) / 2;
  const free = (x, z) => {
    if (x > b.x0 - 18 && x < b.x1 + 18 && z > b.z0 - 18 && z < b.z1 + 18) return false;
    if (z > b.z1 && Math.abs(x) < 11) return false;
    for (let i = 1; i < line.length; i++) {
      const a = line[i - 1], c = line[i], ab = c.clone().sub(a), t = Math.max(0, Math.min(1, V(x - a.x, 0, z - a.z).dot(ab) / ab.lengthSq()));
      if (Math.hypot(x - (a.x + ab.x * t), z - (a.z + ab.z * t)) < 13) return false;
    }
    return Math.hypot(x - cx, z - cz) < 520;
  };
  let n = 0, nc = 0, nb = 0;
  for (let grove = 0; grove < 400 && n < N; grove++) {
    const gx = cx + (r() - 0.5) * 1000, gz = cz + (r() - 0.5) * 1000;
    if (!free(gx, gz)) continue;
    const k = 3 + Math.floor(r() * 9);
    for (let i = 0; i < k && n < N; i++) {
      const x = gx + (r() - 0.5) * 34, z = gz + (r() - 0.5) * 34;
      if (!free(x, z)) continue;
      const h = 6 + r() * 9;
      trunks.setMatrixAt(n, m.compose(p.set(x, 0, z), q.identity(), s.set(1, h * 0.4, 1)));
      col.set(greens[Math.floor(r() * greens.length)]).offsetHSL(0, 0, (r() - 0.5) * 0.06);
      if (r() < 0.55) {
        cones.setMatrixAt(nc, m.compose(p.set(x, h * 0.22, z), q.identity(), s.set(h * 0.22, h * 0.8, h * 0.22)));
        cones.setColorAt(nc++, col);
      } else {
        crowns.setMatrixAt(nb, m.compose(p.set(x, h * 0.66, z), q.setFromAxisAngle(UP, r() * 6), s.set(h * 0.3, h * 0.27, h * 0.3)));
        crowns.setColorAt(nb++, col);
      }
      n++;
    }
  }
  trunks.count = n; cones.count = nc; crowns.count = nb;
  for (const t of [trunks, cones, crowns]) { t.castShadow = true; t.receiveShadow = true; scene.add(t); }
}
function hills() {  // a ring of low rolling hills on the horizon, fading into the haze
  const r0 = 1050, r1 = 2700, n = noise2(31);
  const geo = new THREE.RingGeometry(r0, r1, 288, 28), pos = geo.attributes.position, col = [];
  for (let i = 0; i < pos.count; i++) {
    const x = pos.getX(i), y = pos.getY(i), r = Math.hypot(x, y);
    const env = smooth(r0, r0 + 500, r) * (1 - smooth(r1 - 450, r1, r));
    pos.setZ(i, env * (30 + 190 * Math.pow(n(x / 460, y / 460), 1.7) + 30 * n(x / 130 + 5, y / 130)));
    const v = n(x / 160 + 40, y / 160 - 12);  // darker woods, lighter fields
    col.push(0.8 + 0.3 * v, 0.84 + 0.26 * v, 0.86 + 0.16 * v);
  }
  geo.setAttribute('color', new THREE.Float32BufferAttribute(col, 3));
  geo.computeVertexNormals();
  const m = new THREE.Mesh(geo, new THREE.MeshStandardMaterial({ color: '#7d8f6e', vertexColors: true, roughness: 1 }));
  m.rotation.x = -Math.PI / 2;
  m.position.y = -0.5;
  scene.add(m);
}
function clouds() {  // a few fair-weather clouds
  const r = rng(404);
  const mat = new THREE.SpriteMaterial({ map: puffTexture(0.62), color: '#ffffff', fog: false, depthWrite: false });
  for (let i = 0; i < 16; i++) {
    const a = r() * Math.PI * 2, d = 1300 + r() * 1900, y = 420 + r() * 420, w = 280 + r() * 380;
    const cx = Math.cos(a) * d, cz = Math.sin(a) * d;
    for (let k = 0; k < 6; k++) {
      const s = new THREE.Sprite(mat);
      s.position.set(cx + (r() - 0.5) * w * 0.9, y + (r() - 0.5) * 40, cz + (r() - 0.5) * w * 0.5);
      s.scale.set(w * (0.45 + r() * 0.5), w * (0.2 + r() * 0.14), 1);
      scene.add(s);
    }
  }
}
function controlBuilding(x, z) {  // control room and offices (scenery)
  const g = new THREE.Group();
  const M = mats();
  g.position.set(x, 0, z);
  put(g, box(15, 0.3, 9), M.concrete, 0, 0.15, 0);
  put(g, box(14, 4.4, 8), M.white, 0, 2.5, 0);
  put(g, box(14.4, 0.5, 8.4), M.dark, 0, 4.95, 0);
  for (let i = 0; i < 5; i++) put(g, box(1.7, 1.2, 0.08), M.glassDark, -5.2 + i * 2.3, 2.9, 4.02);
  put(g, box(1.3, 2.3, 0.08), M.dark, 5.6, 1.45, 4.02);
  for (const xx of [-3, 2]) put(g, box(1.4, 0.9, 1.1), M.paint, xx, 5.65, -1.5);
  const paints = ['#e9e9e6', '#2f4a6b', '#8d9296', '#9c2f2a'];
  [-5.5, -2.6, 0.3, 4.2].forEach((cx, i) => {  // parked cars, for the scale
    const body = new THREE.MeshStandardMaterial({ color: paints[i], metalness: 0.6, roughness: 0.35 });
    put(g, box(1.8, 0.62, 4.3), body, cx, 0.66, 8.2);
    put(g, box(1.62, 0.55, 2.2), body, cx, 1.24, 8.0);
    put(g, box(1.66, 0.42, 2.0), M.glassDark, cx, 1.26, 8.0);
    for (const sx of [-0.82, 0.82]) for (const sz of [-1.35, 1.4]) cylAxis(g, 'x', 0.34, 0.34, 0.24, M.dark, cx + sx, 0.34, 8.2 + sz, 16);
  });
  mergeStatic(g);
  scene.add(g);
}

// ---------------------------------------------------------------- pipes and flow
// Pulses on the pipe surface move with the fluid: short sharp pulses for liquid,
// bubbles for two-phase flow, long soft waves for vapour and gas.
const FLOW = { time: { value: 0 }, on: { value: 1 } };
const FLOW_HEAD = `
uniform float uTime;
uniform float uLen;
uniform float uSpeed;
uniform float uPhase;
uniform float uFlowOn;
float flowHash(vec2 p) { vec3 q = fract(vec3(p.xyx) * 0.1031); q += dot(q, q.yzx + 33.33); return fract((q.x + q.y) * q.z); }
`;
const FLOW_BODY = `
if (uFlowOn > 0.5) {
  float s = vUv.x * uLen - uTime * uSpeed;
  float glow;
  if (uPhase < 0.5) {
    float f = fract(s / 2.4);
    glow = pow(f, 5.0) * (1.0 - smoothstep(0.93, 1.0, f));
  } else if (uPhase < 1.5) {
    vec2 q = vec2(s / 0.7, vUv.y * 14.0);
    vec2 id = floor(q);
    vec2 o = vec2(flowHash(id + 7.1), flowHash(id + 3.7)) - 0.5;
    float d = length(fract(q) - 0.5 - o * 0.35);
    glow = step(0.45, flowHash(id)) * (1.0 - smoothstep(0.12, 0.3, d)) * 1.1;
    float f2 = fract(s / 4.0);
    glow += 0.25 * pow(f2, 4.0) * (1.0 - smoothstep(0.92, 1.0, f2));
  } else {
    float f = fract(s / 6.0);
    glow = 0.55 * smoothstep(0.0, 0.7, f) * (1.0 - smoothstep(0.85, 1.0, f));
  }
  totalEmissiveRadiance += mix(diffuseColor.rgb, vec3(1.0), 0.6) * glow * 0.85;
}
`;
function flowMaterial(length) {
  const m = new THREE.MeshPhysicalMaterial({ color: '#cccccc', metalness: 0.15, roughness: 0.42, clearcoat: 0.6,
    clearcoatRoughness: 0.25 });
  m.defines = { USE_UV: '' };
  const u = { uTime: FLOW.time, uFlowOn: FLOW.on, uLen: { value: length }, uSpeed: { value: 1 }, uPhase: { value: 0 } };
  m.userData.flow = u;
  m.onBeforeCompile = (sh) => {
    Object.assign(sh.uniforms, u);
    sh.fragmentShader = sh.fragmentShader
      .replace('#include <common>', `#include <common>\n${FLOW_HEAD}`)
      .replace('#include <emissivemap_fragment>', `#include <emissivemap_fragment>\n${FLOW_BODY}`);
  };
  m.customProgramCacheKey = () => 'flow-pipe-1';
  return m;
}

function roundedPath(pts, bend) {  // straight runs joined by elbows
  const path = new THREE.CurvePath();
  let prev = pts[0].clone();
  for (let i = 1; i < pts.length; i++) {
    const p = pts[i];
    if (i === pts.length - 1) {
      if (prev.distanceTo(p) > 1e-4) path.add(new THREE.LineCurve3(prev.clone(), p.clone()));
      break;
    }
    const d1 = p.clone().sub(pts[i - 1]), d2 = pts[i + 1].clone().sub(p);
    const l1 = d1.length(), l2 = d2.length();
    if (l1 < 1e-6 || l2 < 1e-6 || d1.angleTo(d2) < 1e-3) continue;
    const R = Math.min(bend, 0.45 * l1, 0.45 * l2);
    const a = p.clone().addScaledVector(d1.normalize(), -R), b = p.clone().addScaledVector(d2.normalize(), R);
    if (prev.distanceTo(a) > 1e-4) path.add(new THREE.LineCurve3(prev.clone(), a));
    path.add(new THREE.QuadraticBezierCurve3(a, p.clone(), b));
    prev = b;
  }
  return path;
}

function buildPipes() {
  for (const p of D.layout.pipes) {
    const r = p.radius || 0.3;
    const curve = roundedPath(p.path.map(v3), Math.max(1.0, 2.6 * r));
    const length = curve.getLength();
    const geo = new THREE.TubeGeometry(curve, Math.min(1200, Math.max(8, Math.ceil(length / 0.3))), r, 18, false);
    const material = flowMaterial(length);
    const mesh = new THREE.Mesh(geo, material);
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    mesh.userData.sel = { type: 'pipe', id: p.id };
    pickables.push(mesh);
    const g = new THREE.Group();
    g.add(mesh);
    g.userData = { pipe: p, material, curve, length };
    scene.add(g);
    pipeGroups[p.id] = g;
  }
}

// flanges where a pipe meets a machine, supports under the horizontal runs
function pipeFittings() {
  const steel = new THREE.MeshStandardMaterial({ ...PALETTE.steel });
  const conc = new THREE.MeshStandardMaterial({ color: PALETTE.concrete.color, roughness: 0.95, map: TEX.concrete });
  const paint = new THREE.MeshStandardMaterial({ ...PALETTE.paint });
  const kinds = Object.fromEntries(D.layout.components.map((c) => [c.id, c.kind]));
  const flanges = [], cols = [], beams = [], feet = [], sleepers = [];
  const q = new THREE.Quaternion();
  for (const p of D.layout.pipes) {
    const r = p.radius || 0.3, pts = p.path.map(v3);
    for (const [end, next, comp] of [[pts[0], pts[1], p.from], [pts[pts.length - 1], pts[pts.length - 2], p.to]]) {
      if (kinds[comp] === 'junction' || end.distanceTo(next) < 0.8) continue;
      const dir = next.clone().sub(end).normalize();
      flanges.push([end.clone().addScaledVector(dir, 0.32), q.clone().setFromUnitVectors(UP, dir), V(r * 1.45, 0.16, r * 1.45)]);
    }
    for (let i = 1; i < pts.length; i++) {
      const a = pts[i - 1], b = pts[i], d = b.clone().sub(a), horiz = Math.hypot(d.x, d.z);
      if (horiz < 6 || Math.abs(d.y) > 0.06 * horiz) continue;
      const n = Math.max(1, Math.round((horiz - 5) / 7));
      const ang = Math.atan2(d.x, d.z), rot = new THREE.Quaternion().setFromAxisAngle(UP, ang);
      for (let k = 0; k < n; k++) {
        const P = a.clone().lerp(b, (2.5 + ((horiz - 5) * (k + 0.5)) / n) / horiz);
        const under = P.y - r;
        if (under > 1.4) {
          cols.push([V(P.x, under / 2, P.z), rot, V(0.26, under, 0.26)]);
          beams.push([V(P.x, under - 0.09, P.z), rot, V(Math.max(1.4, 3 * r), 0.18, 0.3)]);
          feet.push([V(P.x, 0.12, P.z), rot, V(0.8, 0.24, 0.8)]);
        } else if (under > 0.05) {
          sleepers.push([V(P.x, under / 2, P.z), rot, V(Math.max(1.0, 3 * r), under, 0.45)]);
        }
      }
    }
  }
  const instanced = (geo, material, list) => {
    if (!list.length) return;
    const mesh = new THREE.InstancedMesh(geo, material, list.length);
    const m = new THREE.Matrix4();
    list.forEach(([pos, rot, scale], i) => mesh.setMatrixAt(i, m.compose(pos, rot, scale)));
    mesh.castShadow = true;
    mesh.receiveShadow = true;
    scene.add(mesh);
  };
  instanced(new THREE.CylinderGeometry(1, 1, 1, 24), steel, flanges);
  instanced(box(1, 1, 1), paint, cols);
  instanced(box(1, 1, 1), paint, beams);
  instanced(box(1, 1, 1), conc, feet);
  instanced(box(1, 1, 1), conc, sleepers);
}

// generator to transformer (bus duct) and the overhead line to the grid
function powerLines() {
  const gen = D.layout.components.find((c) => c.kind === 'generator');
  const tr = D.layout.components.find((c) => c.kind === 'grid');
  if (!gen || !tr) return [];
  const G = v3(gen.pos), T = v3(tr.pos);
  const M = mats();
  const g = new THREE.Group();
  const duct = [V(G.x + 1.2, G.y - 0.6, G.z - 2.4), V(G.x + 1.2, G.y - 0.6, G.z - 6), V(G.x + 1.2, 4.6, G.z - 6),
    V(G.x + 1.2, 4.6, T.z - 0.75), V(T.x + 0.8, 4.6, T.z - 0.75)];
  for (let i = 1; i < duct.length; i++) between(g, duct[i - 1], duct[i], 0.32, M.paint, 4);
  for (const [a, b] of [[duct[2], duct[3]], [duct[3], duct[4]]]) {
    const n = Math.floor(a.distanceTo(b) / 5);
    for (let k = 1; k <= n; k++) {
      const p = a.clone().lerp(b, k / (n + 1));
      between(g, V(p.x, 0, p.z), V(p.x, 4.3, p.z), 0.1, M.dark, 6);
    }
  }
  for (const x of [-0.8, 0, 0.8]) between(g, V(T.x + x, 4.4, T.z - 0.75), V(T.x + x, 3.85, T.z - 0.75), 0.05, M.dark, 6);
  const towers = [[T.x + 12, T.z - 8], [T.x + 19, T.z - 46], [T.x + 26, T.z - 84], [T.x + 33, T.z - 122], [T.x + 40, T.z - 160]];
  for (const [px, pz] of towers.slice(1)) pylon(g, M, px, pz);
  const wire = new THREE.MeshStandardMaterial({ color: '#2c2e30', metalness: 0.5, roughness: 0.5 });
  const span = (a, b) => {
    const pts = [];
    const sag = 0.035 * a.distanceTo(b);
    for (let i = 0; i <= 12; i++) { const t = i / 12; pts.push(a.clone().lerp(b, t).add(V(0, -4 * sag * t * (1 - t), 0))); }
    const m = new THREE.Mesh(new THREE.TubeGeometry(new THREE.CatmullRomCurve3(pts), 24, 0.035, 4), wire);
    scene.add(m);
  };
  const bushings = [-1.0, 0, 1.0].map((x) => V(T.x + x, 4.7, T.z + 0.5));
  let prev = bushings;
  for (const [px, pz] of towers) {
    const next = pylonPoints(px, pz);
    prev.forEach((a, i) => span(a, next[i]));
    prev = next;
  }
  mergeStatic(g);
  scene.add(g);
  return towers.map(([x, z]) => V(x, 0, z));
}

// ---------------------------------------------------------------- plumes
const PUFF = puffTexture();
const WIND = new THREE.Vector3(1.4, 0, -0.9);
const PLUME_SCALE = { value: 400 };
const plumes = [];
function makePlume(sources, o) {
  const n = sources.length * o.count;
  const pos = new Float32Array(n * 3), seed = new Float32Array(n * 4);
  const r = rng(o.seed);
  for (let i = 0; i < n; i++) {
    const s = sources[i % sources.length];
    pos.set([s.x, s.y, s.z], i * 3);
    seed.set([r(), r() * 2 - 1, r() * 2 - 1, r()], i * 4);
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
  geo.setAttribute('aSeed', new THREE.BufferAttribute(seed, 4));
  const u = { uTime: { value: 0 }, uLife: { value: o.life }, uRise: { value: o.rise }, uSpread: { value: o.spread },
    uSize: { value: o.size }, uWind: { value: WIND }, uIntensity: { value: 0.5 }, uScale: PLUME_SCALE,
    uColor: { value: new THREE.Color(o.color) }, map: { value: PUFF } };
  const material = new THREE.ShaderMaterial({
    uniforms: u, transparent: true, depthWrite: false,
    vertexShader: `attribute vec4 aSeed;
uniform float uTime;
uniform float uLife;
uniform float uRise;
uniform float uSpread;
uniform float uSize;
uniform float uIntensity;
uniform float uScale;
uniform vec3 uWind;
varying float vAlpha;
varying float vRot;
void main() {
  float life = uLife * (0.75 + 0.5 * aSeed.w);
  float age = fract(uTime / life + aSeed.x);
  float t = age * life;
  vec3 p = position;
  p.y += uRise * t * (1.0 - 0.3 * age);
  p += uWind * t * age;
  p.xz += aSeed.yz * uSpread * (0.35 + 1.4 * age);
  vec4 mv = modelViewMatrix * vec4(p, 1.0);
  gl_Position = projectionMatrix * mv;
  gl_PointSize = uSize * (0.5 + 2.0 * age) * uScale / max(-mv.z, 1.0);
  vAlpha = uIntensity * smoothstep(0.0, 0.1, age) * pow(1.0 - age, 1.4);
  vRot = aSeed.x * 6.2832;
}`,
    fragmentShader: `uniform sampler2D map;
uniform vec3 uColor;
varying float vAlpha;
varying float vRot;
void main() {
  vec2 c = gl_PointCoord - 0.5;
  float cs = cos(vRot), sn = sin(vRot);
  vec2 uv = vec2(cs * c.x - sn * c.y, sn * c.x + cs * c.y) + 0.5;
  float a = texture2D(map, uv).a * vAlpha;
  if (a < 0.004) discard;
  gl_FragColor = vec4(uColor, a);
  #include <colorspace_fragment>
}`,
  });
  const points = new THREE.Points(geo, material);
  points.frustumCulled = false;
  points.renderOrder = 2;
  scene.add(points);
  plumes.push({ points, u, source: o.source });
}
function buildPlumes() {
  const tower = D.layout.components.find((c) => c.kind === 'tower');
  if (tower) {
    const P = v3(tower.pos);
    makePlume([-10, 0, 10].map((dx) => V(P.x + dx, 13.2, P.z)), { count: 90, life: 8, rise: 3.0, spread: 2.4, size: 6.5,
      color: '#ffffff', source: 'tower', seed: 3 });
  }
  const stack = D.layout.components.find((c) => c.kind === 'stack');
  if (stack) {
    const P = v3(stack.pos);
    makePlume([V(P.x, 21, P.z)], { count: 50, life: 6, rise: 2.2, spread: 0.7, size: 2.6, color: '#eef1f3', source: 'stack', seed: 5 });
  }
}
let MAX = null;
function maxima() {
  let q = 0, ncg = 0, fan = 0, turb = 0;
  for (const cell of D.cells) {
    for (const v of cell.summary.Q_tower || []) q = Math.max(q, v || 0);
    for (const v of cell.summary.W_turb || []) turb = Math.max(turb, v || 0);
    if (cell.streams.ncg) for (const v of cell.streams.ncg.m) ncg = Math.max(ncg, v || 0);
    const f = ((cell.components.tower || {}).figures || []).find((x) => x[0] === 'Fan power');
    if (f) for (const v of f[1]) fan = Math.max(fan, v || 0);
  }
  return { q, ncg, fan, turb };
}
function updatePlumes() {
  const cell = D.cells[state.cell], k = state.year;
  for (const p of plumes) {
    let ratio = 0;
    if (p.source === 'tower') ratio = (at(cell.summary.Q_tower, k) || 0) / (MAX.q || 1);
    else if (cell.streams.ncg) ratio = (at(cell.streams.ncg.m, k) || 0) / (MAX.ncg || 1);
    p.u.uIntensity.value = p.source === 'tower' ? 0.2 + 0.6 * ratio : 0.12 + 0.35 * ratio;
    p.points.visible = state.flow && ratio > 0;
  }
}

// ---------------------------------------------------------------- labels
const labelEls = {};    // id -> label element ('s:<stream>' for the number badges)
const labelObjs = {};   // id -> CSS2DObject
const labelSel = {};    // id -> what clicking the label selects
function makeLabel(key, html, cls, sel, pos, parent) {
  const el = document.createElement('div');
  el.className = cls;
  el.innerHTML = html;
  el.addEventListener('click', (e) => { e.stopPropagation(); select(sel); });
  el.addEventListener('dblclick', (e) => { e.stopPropagation(); select(sel); focusOn(sel); });
  el.addEventListener('pointerenter', () => { state.hover = sel; refreshHighlights(); });
  el.addEventListener('pointerleave', () => { state.hover = null; refreshHighlights(); });
  const obj = new CSS2DObject(el);
  obj.position.copy(pos);
  parent.add(obj);
  labelEls[key] = el;
  labelObjs[key] = obj;
  labelSel[key] = sel;
  return el;
}

// Labels that would overlap a more important one are faded out (they come back as
// the view turns): the selection first, then the main machines, the stream
// numbers, and the small items.
const LABEL_RANK = { turbine: 0, generator: 1, tower: 1, condenser_dc: 1, hx_shell: 1, hx_plate: 1, separator: 1,
  cyclone: 2, valve: 2, building: 2, compressor: 3, stack: 3, pump: 4, grid: 4, prod_well: 4, inj_well: 4 };
let lastDeclutter = 0;
function declutter(now) {
  if (now - lastDeclutter < 100 || !state.labels) return;
  lastDeclutter = now;
  const selStream = state.sel && state.sel.type === 'pipe' ? pipeOf(state.sel.id).stream : null;
  const items = [];
  for (const [key, el] of Object.entries(labelEls)) {
    if (el.style.display === 'none') continue;
    const r = el.getBoundingClientRect();
    if (!r.width) continue;
    const badge = key.startsWith('s:');
    let rank = badge ? 3.5 : (LABEL_RANK[compOf(key).kind] ?? 4);
    if ((badge && key === 's:' + selStream) || same(labelSel[key], state.sel)) rank = -2;
    else if (same(labelSel[key], state.hover)) rank = -1;
    items.push({ el, r, rank });
  }
  items.sort((a, b) => a.rank - b.rank);
  const kept = [];
  for (const it of items) {
    const { r } = it;
    const hit = kept.some((k) => r.left < k.right + 3 && r.right > k.left - 3 && r.top < k.bottom + 2 && r.bottom > k.top - 2);
    it.el.classList.toggle('hid', hit);
    if (!hit) kept.push(r);
  }
}

const LABEL_HEIGHT = { cyclone: 9.4, separator: 15.4, turbine: 3.9, generator: 3.4, grid: 5.2, tower: 14.4,
  condenser_dc: 12.0, compressor: 4.0, stack: 22.4, pump: 3.6, building: 6.6, hx_plate: 2.8, prod_well: 5.0,
  inj_well: 3.4, valve: 2.8 };

function buildLabels() {
  for (const c of D.layout.components) {
    if (c.selectable === false || c.kind === 'junction') continue;
    const h = c.kind === 'hx_shell' ? (c.radius || 1.5) + 1.4 : (LABEL_HEIGHT[c.kind] ?? 3);
    makeLabel(c.id, '', 'lbl', { type: 'component', id: c.id }, new THREE.Vector3(0, h, 0), groups[c.id]);
  }
  const done = new Set();
  const pipes = [...D.layout.pipes].sort((a, b) => b.share - a.share);
  for (const p of pipes) {
    const st = D.cells[0].streams[p.stream];
    if (!st || st.number === null || st.number === undefined || done.has(p.stream)) continue;
    done.add(p.stream);
    const pos = pipeGroups[p.id].userData.curve.getPointAt(0.5);
    pos.y += (p.radius || 0.3) + 1.1;
    makeLabel('s:' + p.stream, st.number, 'badge', { type: 'pipe', id: p.id }, pos, scene);
  }
}

function wellDepthText() {
  const L = D.cells[state.cell].wellLength;
  return L ? `${Math.round(L).toLocaleString('en-US')} m` : '';
}

function updateLabels() {
  const cell = D.cells[state.cell], k = state.year;
  for (const c of D.layout.components) {
    const el = labelEls[c.id];
    if (!el) continue;
    const f = (cell.components[c.id] || {}).figures || [];
    let extra = '';
    if (c.kind === 'prod_well' || c.kind === 'inj_well') extra = wellDepthText() + ' well';
    else if (f.length) extra = (f[0][3] ? f[0][3] + ' ' : '') + fmt(at(f[0][1], k), f[0][2]);
    if (c.kind === 'prod_well' && c.total > c.drawn && c.id === 'pw0') extra += ` · ${c.total} wells, ${c.drawn} drawn`;
    el.innerHTML = `${c.label}${extra ? `<br><small>${extra}</small>` : ''}`;
  }
  for (const obj of Object.values(labelObjs)) obj.visible = state.labels;
}

// ---------------------------------------------------------------- colours and flow
function rampColor(ramp, t) {
  t = Math.max(0, Math.min(1, t));
  const x = t * (ramp.length - 1), i = Math.min(Math.floor(x), ramp.length - 2);
  return new THREE.Color(ramp[i]).lerp(new THREE.Color(ramp[i + 1]), x - i);
}
let RANGE = null;
function ranges() {
  const T = [Infinity, -Infinity], p = [Infinity, -Infinity];
  for (const cell of D.cells) for (const st of Object.values(cell.streams)) {
    for (const v of st.T || []) if (v !== null) { T[0] = Math.min(T[0], v); T[1] = Math.max(T[1], v); }
    for (const v of st.p || []) if (v !== null && v > 0) { p[0] = Math.min(p[0], v); p[1] = Math.max(p[1], v); }
  }
  return { T, p };
}
function streamColor(st, k) {
  if (state.color === 'fluid') return new THREE.Color(ROLE_COLORS[st.role] || '#999999');
  if (state.color === 'T') {
    const v = at(st.T, k);
    return v === null ? new THREE.Color('#bbbbbb') : rampColor(RAMPS.T, (v - RANGE.T[0]) / (RANGE.T[1] - RANGE.T[0] || 1));
  }
  const v = at(st.p, k);
  if (v === null || v <= 0) return new THREE.Color('#bbbbbb');
  const l0 = Math.log10(RANGE.p[0]), l1 = Math.log10(RANGE.p[1]);
  return rampColor(RAMPS.p, (Math.log10(v) - l0) / (l1 - l0 || 1));
}
function phaseCode(st, k) {  // 0 liquid, 1 two-phase, 2 vapour or gas
  if (st.fluid === 'ncg') return 2;
  const x = at(st.x, k);
  if (x === null || x <= 0) return 0;
  return x >= 1 ? 2 : 1;
}
function flowSpeed(st, k, p) {  // pulse speed [m/s]: the fluid velocity in the drawn pipe, slowed down
  const m = (at(st.m, k) || 0) * p.share, rho = at(st.rho, k), r = p.radius || 0.3;
  if (!(m > 0)) return 0;
  if (!(rho > 0)) return 4;
  return Math.max(0.4, Math.min(8, (0.3 * m) / (rho * Math.PI * r * r)));
}

function updateColors() {
  const cell = D.cells[state.cell], k = state.year;
  for (const p of D.layout.pipes) {
    const g = pipeGroups[p.id], st = cell.streams[p.stream];
    g.userData.material.color.copy(streamColor(st, k));
    const u = g.userData.material.userData.flow;
    u.uPhase.value = phaseCode(st, k);
    u.uSpeed.value = flowSpeed(st, k, p);
  }
  updatePlumes();
  legend();
}

function legend() {
  const el = document.getElementById('legend');
  const flow = state.flow ? '<div class="flowkey">Moving pulses show the flow: short for liquid, bubbles for two-phase, long waves for vapour and gas.</div>' : '';
  if (state.color === 'fluid') {
    const used = new Set(Object.values(D.cells[state.cell].streams).map((s) => s.role));
    el.innerHTML = '<b>Pipes: fluid</b><br>' + Object.keys(ROLE_COLORS).filter((r) => used.has(r))
      .map((r) => `<span class="sw" style="background:${ROLE_COLORS[r]}"></span>${ROLE_NAMES[r]}`).join('<br>') + flow;
    return;
  }
  const isT = state.color === 'T';
  const [a, b] = isT ? RANGE.T : RANGE.p;
  const mid = isT ? (a + b) / 2 : Math.sqrt(a * b);
  el.innerHTML = `<b>Pipes: ${isT ? 'temperature (°C)' : 'pressure (bar, log scale)'}</b>
    <div class="bar" style="background:linear-gradient(90deg,${RAMPS[isT ? 'T' : 'p'].join(',')})"></div>
    <div class="ticks"><span>${fmt(a, '')}</span><span>${fmt(mid, '')}</span><span>${fmt(b, '')}</span></div>${flow}`;
}

// ---------------------------------------------------------------- selection
function setEmissive(sel, color, intensity) {
  if (!sel) return;
  const g = sel.type === 'pipe' ? pipeGroups[sel.id] : groups[sel.id];
  if (!g) return;
  g.traverse((o) => {
    if (o.isMesh && o.material.emissive) {
      if (color) { o.material.emissive.copy(color); o.material.emissiveIntensity = intensity; }
      else { o.material.emissive.setRGB(0, 0, 0); o.material.emissiveIntensity = 1; }
    }
  });
}
function refreshHighlights() {
  for (const g of Object.values(pipeGroups)) setEmissive({ type: 'pipe', id: g.userData.pipe.id }, null);
  for (const id of Object.keys(groups)) setEmissive({ type: 'component', id }, null);
  if (state.hover && !same(state.hover, state.sel)) setEmissive(state.hover, ACCENT, 0.22);
  if (state.sel) setEmissive(state.sel, ACCENT, 0.5);
  for (const el of Object.values(labelEls)) el.classList.remove('sel');
  if (state.sel) {
    const el = state.sel.type === 'component' ? labelEls[state.sel.id] : labelEls['s:' + pipeOf(state.sel.id).stream];
    if (el) el.classList.add('sel');
  }
}
const same = (a, b) => a && b && a.type === b.type && a.id === b.id;
const pipeOf = (id) => D.layout.pipes.find((p) => p.id === id);
const compOf = (id) => D.layout.components.find((c) => c.id === id);

function select(sel) {
  state.sel = sel;
  state.plot = null;
  refreshHighlights();
  renderPanel();
}

function frame(sel, ms = 700) {  // fly to a machine or a pipe, keeping the direction of view
  const obj = sel.type === 'pipe' ? pipeGroups[sel.id] : groups[sel.id];
  if (!obj) return;
  const bb = new THREE.Box3();
  obj.traverse((o) => { if (o.isMesh && (state.underground || !(o.parent && o.parent.userData.underground))) bb.expandByObject(o); });
  if (!state.underground) bb.min.y = Math.max(bb.min.y, 0);
  const center = bb.getCenter(new THREE.Vector3());
  const size = Math.max(9, bb.getSize(new THREE.Vector3()).length());
  const dir = camera.position.clone().sub(controls.target).normalize();
  if (dir.y < 0.25) dir.setY(0.25).normalize();
  tween(center, center.clone().add(dir.multiplyScalar(size * 1.9)), ms);
}
function focusOn(sel) {
  setTour(false);
  frame(sel);
}
// camera moves: the target slides, the camera swings round it on an arc
let tweenState = null;
function tween(target, pos, ms = 700) {
  const from = new THREE.Spherical().setFromVector3(camera.position.clone().sub(controls.target));
  const to = new THREE.Spherical().setFromVector3(pos.clone().sub(target));
  let dTheta = to.theta - from.theta;
  dTheta -= Math.round(dTheta / (2 * Math.PI)) * 2 * Math.PI;  // the short way round
  tweenState = { t0: performance.now(), ms, target0: controls.target.clone(), target1: target.clone(), from, to, dTheta };
}
function tweenStep() {
  const T = tweenState, u = Math.min(1, (performance.now() - T.t0) / T.ms), e = u * u * (3 - 2 * u);
  controls.target.lerpVectors(T.target0, T.target1, e);
  const s = new THREE.Spherical(T.from.radius * Math.pow(T.to.radius / T.from.radius, e),
    T.from.phi + (T.to.phi - T.from.phi) * e, T.from.theta + T.dTheta * e);
  camera.position.setFromSpherical(s).add(controls.target);
  if (u >= 1) tweenState = null;
}
// guided tour: the machines in the order the fluid meets them, each with its
// balance in the panel, then back to the whole plant, turning slowly
const TOUR_IDS = ['pw0', 'filter', 'valve', 'separator', 'evaporator', 'turbine', 'generator', 'condenser',
  'compressor', 'stack', 'tower', 'users', 'grid', 'iw0'];
const TOUR_DWELL = 5.5;  // s at each stop
const tour = { step: -1, clock: 0 };
function setTour(on) {
  state.tour = on;
  tour.step = -1;
  tour.clock = TOUR_DWELL;
  controls.autoRotate = on;
  const b = document.getElementById('tour');
  if (b) b.textContent = on ? 'Stop tour' : 'Tour';
}
function tourStep(dt) {
  if (!state.tour || tweenState) return;
  tour.clock += dt;
  if (tour.clock < TOUR_DWELL) return;
  tour.clock = 0;
  const stops = TOUR_IDS.filter((id) => groups[id]);
  tour.step += 1;
  if (tour.step < stops.length) {
    const sel = { type: 'component', id: stops[tour.step] };
    select(sel);
    frame(sel, 1800);
  } else if (tour.step === stops.length) {
    select(null);
    fitHome();
    tween(HOME.target.clone(), HOME.pos.clone(), 2400);
    tour.clock = -Infinity;  // and keep turning round the plant
  }
}
function setUnderground(on) {
  state.underground = on;
  for (const g of underground) g.visible = on;
  for (const m of surfaceMats) {
    m.transparent = on;
    m.opacity = on ? 0.22 : 1;
    m.depthWrite = !on;
    m.needsUpdate = true;
  }
}

// ---------------------------------------------------------------- picking
const ray = new THREE.Raycaster();
const mouse = new THREE.Vector2();
function pick(ev) {
  const r = renderer.domElement.getBoundingClientRect();
  mouse.set(((ev.clientX - r.left) / r.width) * 2 - 1, -((ev.clientY - r.top) / r.height) * 2 + 1);
  ray.setFromCamera(mouse, camera);
  const hit = ray.intersectObjects(pickables, false)[0];
  return hit ? hit.object.userData.sel : null;
}
let down = null;
renderer.domElement.addEventListener('pointerdown', (e) => { down = [e.clientX, e.clientY]; setTour(false); tweenState = null; });
renderer.domElement.addEventListener('pointerup', (e) => {
  if (down && Math.hypot(e.clientX - down[0], e.clientY - down[1]) < 5 && e.button === 0) select(pick(e));
  down = null;
});
renderer.domElement.addEventListener('wheel', () => { tweenState = null; }, { passive: true });
renderer.domElement.addEventListener('dblclick', (e) => { const s = pick(e); if (s) { select(s); focusOn(s); } });
renderer.domElement.addEventListener('pointermove', (e) => {
  const s = pick(e);
  if (!same(s, state.hover)) { state.hover = s; refreshHighlights(); }
  if (s) {
    tip.style.display = 'block';
    tip.innerHTML = tipText(s);
    const r = view.getBoundingClientRect();
    tip.style.left = `${e.clientX - r.left + 14}px`;
    tip.style.top = `${e.clientY - r.top + 12}px`;
    renderer.domElement.style.cursor = 'pointer';
  } else {
    tip.style.display = 'none';
    renderer.domElement.style.cursor = '';
  }
});
renderer.domElement.addEventListener('pointerleave', () => { tip.style.display = 'none'; });

function streamTitle(st) { return `${st.number !== null && st.number !== undefined ? st.number + ' · ' : ''}${st.name}`; }
function tipText(s) {
  const cell = D.cells[state.cell], k = state.year;
  if (s.type === 'pipe') {
    const p = pipeOf(s.id), st = cell.streams[p.stream];
    const m = at(st.m, k) * p.share;
    return `<b>${streamTitle(st)}</b><br>${fmt(at(st.p, k), 'bar')} · ${fmt(at(st.T, k), '°C')} · ${fmt(m, 'kg/s')}<br>${phase(st, k)}`;
  }
  const c = compOf(s.id), f = (cell.components[c.id] || {}).figures || [];
  return `<b>${c.label}</b>${f.length ? `<br>${f[0][0]}: ${fmt(at(f[0][1], k), f[0][2])}` : ''}`;
}

// ---------------------------------------------------------------- panel
function el(html) { const d = document.createElement('div'); d.innerHTML = html; return d; }

function renderPanel() {
  const cell = D.cells[state.cell], k = state.year, S = cell.summary, year = D.years[k];
  const whole = S.plant;
  const eRes = whole ? Math.abs(at(whole.energy_residual, k)) : null;
  const mRes = whole ? Math.abs(at(whole.mass_residual, k)) : null;
  panel.innerHTML = '';
  panel.append(el(`<h1>${D.plantLabel}</h1><div class="sub">${D.subtitle || D.title}</div>`));
  const ctl = el(`
    <div class="row"><label>Cell</label><select id="cell">${D.cells.map((c, i) => `<option value="${i}" ${i === state.cell ? 'selected' : ''}>${c.label}</option>`).join('')}</select></div>
    <div class="row"><label>Year</label><input id="year" type="range" min="0" max="${D.years.length - 1}" value="${k}">
      <b id="yearv">${year}</b><button id="play">${state.playing ? 'Pause' : 'Play'}</button></div>
    <div class="row"><label>Pipes by</label><select id="color">
      <option value="T" ${state.color === 'T' ? 'selected' : ''}>temperature</option>
      <option value="p" ${state.color === 'p' ? 'selected' : ''}>pressure</option>
      <option value="fluid" ${state.color === 'fluid' ? 'selected' : ''}>fluid</option></select>
      <label><input id="showflow" type="checkbox" ${state.flow ? 'checked' : ''}> flow</label>
      <label><input id="showlabels" type="checkbox" ${state.labels ? 'checked' : ''}> labels</label></div>
    <div class="row"><button id="tour">${state.tour ? 'Stop tour' : 'Tour'}</button><button id="home">Reset view</button>
      <label><input id="showug" type="checkbox" ${state.underground ? 'checked' : ''}> wells underground (schematic)</label></div>`);
  panel.append(ctl);
  panel.append(el(`<div class="kpi">
    <div><b>${fmt(at(S.W_net, k), 'MW')}</b><span>net power to the grid, year ${year}</span></div>
    <div><b>${fmt(at(S.W_gen, k), 'MW')}</b><span>gross (generator)</span></div>
    <div><b>${fmt(at(S.W_aux, k), 'MW')}</b><span>pumps, fans and compressor</span></div>
    <div><b>${fmt(at(S.Q_tower, k), 'MW')}</b><span>heat to the air (cooling tower)</span></div></div>
    <div class="note ok">Plant balance this year: mass ${mRes !== null ? mRes.toExponential(1) : '–'} kg/s, energy ${eRes !== null ? eRes.toExponential(1) : '–'} MW (inflow minus outflow).</div>`));
  const det = document.createElement('div');
  panel.append(det);
  renderDetails(det);
  panel.append(el('<h2>All streams</h2>'));
  panel.append(streamTable());
  panel.querySelector('#cell').onchange = (e) => { state.cell = +e.target.value; refreshAll(); };
  panel.querySelector('#year').oninput = (e) => { state.year = +e.target.value; refreshAll(false); };
  panel.querySelector('#play').onclick = togglePlay;
  panel.querySelector('#color').onchange = (e) => { state.color = e.target.value; updateColors(); };
  panel.querySelector('#showflow').onchange = (e) => { state.flow = e.target.checked; FLOW.on.value = state.flow ? 1 : 0; updatePlumes(); legend(); };
  panel.querySelector('#showlabels').onchange = (e) => { state.labels = e.target.checked; updateLabels(); };
  panel.querySelector('#showug').onchange = (e) => setUnderground(e.target.checked);
  panel.querySelector('#tour').onclick = () => setTour(!state.tour);
  panel.querySelector('#home').onclick = () => { setTour(false); fitHome(); tween(HOME.target.clone(), HOME.pos.clone(), 900); };
}

const PROPS = [['p', 'Pressure', 'bar'], ['T', 'Temperature', '°C'], ['Tsat', 'Saturation temperature at p', '°C'],
  ['h', 'Specific enthalpy', 'kJ/kg'], ['s', 'Specific entropy', 'kJ/(kg·K)'], ['x', 'Vapour fraction', '-'],
  ['rho', 'Density', 'kg/m³'], ['e', 'Specific exergy (dead state: ambient)', 'kJ/kg']];

function renderDetails(det) {
  const cell = D.cells[state.cell], k = state.year;
  if (!state.sel) {
    det.innerHTML = '<h2>Selection</h2><div class="note">Click a pipe to read the fluid state there, or a machine to read its mass and energy balance. Double-click to fly to it.</div>';
    return;
  }
  if (state.sel.type === 'pipe') {
    const p = pipeOf(state.sel.id), st = cell.streams[p.stream];
    const from = compOf(p.from), to = compOf(p.to);
    const rows = PROPS.filter(([key]) => st[key]).map(([key, name, unit]) =>
      `<tr><td>${name}</td><td>${fmt(at(st[key], k), unit)}</td></tr>`).join('');
    const m = at(st.m, k) * p.share, h = at(st.h, k);
    det.innerHTML = `<h2>${streamTitle(st)}</h2>
      <div class="note">${phase(st, k)}${st.composition ? ` · ${st.composition}` : ''}</div>
      <table>${rows}
      <tr><td>Mass flow in this pipe</td><td>${fmt(m, 'kg/s')}</td></tr>
      ${p.share < 1 ? `<tr><td>Mass flow of the whole stream</td><td>${fmt(at(st.m, k), 'kg/s')}</td></tr>` : ''}
      ${h !== null && h !== undefined ? `<tr><td>Enthalpy flow ṁ·h</td><td>${fmt(m * h / 1000, 'MW')}</td></tr>` : ''}</table>
      <div class="note">From <span class="link" data-c="${from.id}">${from.label}</span> to <span class="link" data-c="${to.id}">${to.label}</span>.
      ${st.note ? ' ' + st.note : ''}</div>`;
    const keys = PROPS.filter(([key]) => st[key] && key !== 'Tsat').map(([key, name, unit]) => [key, name, unit]);
    keys.push(['m', 'Mass flow', 'kg/s']);
    sparkSection(det, keys.map(([key, name, unit]) => [name, st[key], unit, key === 'm' ? p.share : 1]));
  } else {
    const c = compOf(state.sel.id), info = cell.components[c.id] || {};
    const figs = (info.figures || []).map(([name, vals, unit]) => `<tr><td>${name}</td><td>${fmt(at(vals, k), unit)}</td></tr>`).join('');
    let bal = '';
    const b = info.balance;
    if (b) {
      const name = (lab) => (cell.streams[lab] && cell.streams[lab].number === lab ? streamTitle(cell.streams[lab]) : lab);
      const line = (dir, s) => `<tr><td>${dir} ${name(s[0])}</td><td>${fmt(at(s[1], k), 'kg/s')}</td><td>${fmt(at(s[2], k), 'kJ/kg')}</td></tr>`;
      const work = (name, vals) => (Math.abs(at(vals, k) || 0) > 0 ? `<tr><td>${name}</td><td colspan="2">${fmt(at(vals, k), 'MW')}</td></tr>` : '');
      bal = `<h2>Mass and energy balance (${b.component})</h2>
        <table><tr><th>stream</th><th>ṁ</th><th>h</th></tr>
        ${b.ins.map((s) => line('in:', s)).join('')}${b.outs.map((s) => line('out:', s)).join('')}
        ${work('Work in', b.work_in)}${work('Work out', b.work_out)}${work('Heat out', b.heat_out)}</table>
        <div class="note ok">Mass in − out: ${Math.abs(at(b.mass_residual, k)).toExponential(1)} kg/s · energy in − out: ${Math.abs(at(b.energy_residual, k)).toExponential(1)} MW${b.note ? ` · ${b.note}` : ''}</div>`;
    }
    const pipesIn = D.layout.pipes.filter((p) => p.to === c.id), pipesOut = D.layout.pipes.filter((p) => p.from === c.id);
    const links = (list) => list.map((p) => `<span class="link" data-p="${p.id}">${streamTitle(cell.streams[p.stream])}</span>`).join(', ');
    det.innerHTML = `<h2>${c.label}</h2>${figs ? `<table>${figs}</table>` : ''}
      ${pipesIn.length ? `<div class="note">In: ${links(pipesIn)}</div>` : ''}
      ${pipesOut.length ? `<div class="note">Out: ${links(pipesOut)}</div>` : ''}${bal}`;
    sparkSection(det, (info.figures || []).filter((f) => f[1].some((v, i) => v !== f[1][0])).map(([name, vals, unit]) => [name, vals, unit, 1]));
  }
  det.querySelectorAll('[data-c]').forEach((n) => { n.onclick = () => select({ type: 'component', id: n.dataset.c }); });
  det.querySelectorAll('[data-p]').forEach((n) => { n.onclick = () => select({ type: 'pipe', id: n.dataset.p }); });
}

function sparkSection(det, series) {
  if (!series.length || D.years.length < 2) return;
  const varies = (vals) => {
    const ok = vals.filter((v) => v !== null);
    return ok.length > 1 && Math.max(...ok) - Math.min(...ok) > 1e-6 * Math.max(1, ...ok.map(Math.abs));
  };
  // by default the first quantity that changes over the plant life
  const i = Math.min(state.plot ?? Math.max(0, series.findIndex((s) => varies(s[1]))), series.length - 1);
  const wrap = el(`<h2>Over the plant life</h2><div class="row"><select id="plot">${series.map((s, j) =>
    `<option value="${j}" ${j === i ? 'selected' : ''}>${s[0]}</option>`).join('')}</select></div>`);
  det.append(wrap);
  const [, vals, unit, share] = series[i];
  det.append(spark(vals.map((v) => (v === null ? null : v * share)), unit));
  wrap.querySelector('#plot').onchange = (e) => { state.plot = +e.target.value; renderPanel(); };
}

function spark(vals, unit) {
  const W = 340, H = 86, L = 46, R = 10, T = 8, B = 20;
  const ok = vals.filter((v) => v !== null);
  let lo = Math.min(...ok), hi = Math.max(...ok);
  if (hi - lo < 1e-9 * Math.max(1, Math.abs(hi))) { lo -= Math.abs(lo) * 0.05 || 1; hi += Math.abs(hi) * 0.05 || 1; }
  const n = vals.length;
  const X = (i) => L + (i / (n - 1)) * (W - L - R), Y = (v) => T + (1 - (v - lo) / (hi - lo)) * (H - T - B);
  const pts = vals.map((v, i) => (v === null ? null : `${X(i).toFixed(1)},${Y(v).toFixed(1)}`)).filter(Boolean).join(' ');
  const k = state.year, cur = vals[k];
  const ns = 'http://www.w3.org/2000/svg';
  const svg = document.createElementNS(ns, 'svg');
  svg.setAttribute('viewBox', `0 0 ${W} ${H}`);
  svg.setAttribute('class', 'spark');
  svg.innerHTML = `
    <line x1="${L}" y1="${H - B}" x2="${W - R}" y2="${H - B}" stroke="#bdbdbd"/>
    <line x1="${L}" y1="${T}" x2="${W - R}" y2="${T}" stroke="#e6e6e6"/>
    <text x="${L - 4}" y="${T + 4}" font-size="10" text-anchor="end" fill="#666">${fmt(hi, '')}</text>
    <text x="${L - 4}" y="${H - B}" font-size="10" text-anchor="end" fill="#666">${fmt(lo, '')}</text>
    <text x="${L}" y="${H - 6}" font-size="10" fill="#666">year ${D.years[0]}</text>
    <text x="${W - R}" y="${H - 6}" font-size="10" text-anchor="end" fill="#666">year ${D.years[n - 1]} · ${unit}</text>
    <polyline points="${pts}" fill="none" stroke="#257de0" stroke-width="2"/>
    ${cur !== null ? `<circle cx="${X(k)}" cy="${Y(cur)}" r="4" fill="#257de0" stroke="#fff" stroke-width="1.5"/>` : ''}`;
  return svg;
}

function streamTable() {
  const cell = D.cells[state.cell], k = state.year;
  const seen = new Set();
  const rows = [];
  for (const p of [...D.layout.pipes].sort((a, b) => b.share - a.share)) {
    if (seen.has(p.stream)) continue;
    seen.add(p.stream);
    rows.push(p);
  }
  const num = (p) => { const n = cell.streams[p.stream].number; return n === null || n === undefined ? 99 : +n; };
  rows.sort((a, b) => num(a) - num(b));
  const t = document.createElement('table');
  t.innerHTML = `<tr><th>stream</th><th>p bar</th><th>T °C</th><th>ṁ kg/s</th></tr>` + rows.map((p) => {
    const st = cell.streams[p.stream];
    const sel = state.sel && state.sel.type === 'pipe' && pipeOf(state.sel.id).stream === p.stream;
    return `<tr class="pick${sel ? ' sel' : ''}" data-p="${p.id}"><td>${streamTitle(st)}</td><td>${fmt(at(st.p, k), '')}</td><td>${fmt(at(st.T, k), '')}</td><td>${fmt(at(st.m, k), '')}</td></tr>`;
  }).join('');
  t.querySelectorAll('tr[data-p]').forEach((r) => {
    r.onclick = () => select({ type: 'pipe', id: r.dataset.p });
    r.ondblclick = () => { select({ type: 'pipe', id: r.dataset.p }); focusOn({ type: 'pipe', id: r.dataset.p }); };
  });
  return t;
}

function togglePlay() {
  if (state.playing) { clearInterval(state.playing); state.playing = null; renderPanel(); return; }
  if (state.year >= D.years.length - 1) state.year = 0;
  state.playing = setInterval(() => {
    if (state.year >= D.years.length - 1) { clearInterval(state.playing); state.playing = null; renderPanel(); return; }
    state.year += 1;
    refreshAll(false);
  }, 900);
  refreshAll(false);
}

function refreshAll(full = true) {
  updateColors();
  updateLabels();
  if (full) refreshHighlights();
  renderPanel();
}

// ---------------------------------------------------------------- animation
const clock = new THREE.Clock();
function figureSeries(id, name) {
  const f = ((D.cells[state.cell].components[id] || {}).figures || []).find((x) => x[0] === name);
  return f ? f[1] : null;
}
function animate() {
  requestAnimationFrame(animate);
  const dt = Math.min(clock.getDelta(), 0.1);
  if (state.flow) FLOW.time.value += dt;
  for (const p of plumes) p.u.uTime.value += dt;
  tourStep(dt);
  if (tweenState) tweenStep();
  controls.update(dt);
  const k = state.year;
  const tower = groups.tower;
  if (tower && tower.userData.fans) {
    const P = figureSeries('tower', 'Fan power');
    const w = P ? 3 * Math.sqrt(Math.max(at(P, k) || 0, 0) / (MAX.fan || 1)) : 2;
    for (const f of tower.userData.fans) f.rotation.y += w * dt;
  }
  const turbine = groups.turbine;
  if (turbine && turbine.userData.shaft) {
    const W = at(D.cells[state.cell].summary.W_turb, k) || 0;
    turbine.userData.shaft.rotation.x += 6 * Math.sqrt(Math.max(W, 0) / (MAX.turb || 1)) * dt;
  }
  renderer.render(scene, camera);
  labelRenderer.render(scene, camera);
  declutter(performance.now());
}

function resize() {
  const w = view.clientWidth, h = view.clientHeight;
  renderer.setSize(w, h);
  labelRenderer.setSize(w, h);
  camera.aspect = w / h;
  camera.updateProjectionMatrix();
  PLUME_SCALE.value = (h * renderer.getPixelRatio()) / (2 * Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)));
}
window.addEventListener('resize', resize);

function fitHome() {
  // the corners of every machine and pipe (above the ground: the well casings need
  // not fit) must be in the picture
  const bb = new THREE.Box3(), corners = [];
  for (const g of [...Object.values(groups), ...Object.values(pipeGroups)]) {
    const b = new THREE.Box3();
    g.traverse((o) => { if (o.isMesh && !(o.parent && o.parent.userData.underground)) b.expandByObject(o); });
    if (b.isEmpty()) continue;
    b.min.y = Math.max(b.min.y, 0);
    for (const x of [b.min.x, b.max.x]) for (const y of [b.min.y, b.max.y]) for (const z of [b.min.z, b.max.z]) {
      corners.push(new THREE.Vector3(x, y, z));
    }
    bb.union(b);
  }
  const center = bb.getCenter(new THREE.Vector3());
  const cam = camera.clone();
  const right = new THREE.Vector3(), up = new THREE.Vector3(), q = new THREE.Vector3();
  let d = bb.getSize(new THREE.Vector3()).length();
  for (let it = 0; it < 12; it++) {  // centre the picture, then scale it (room left for the labels)
    cam.position.copy(center).addScaledVector(VIEW_DIR, d);
    cam.lookAt(center);
    cam.updateMatrixWorld();
    let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
    for (const c of corners) {
      q.copy(c).project(cam);
      x0 = Math.min(x0, q.x); x1 = Math.max(x1, q.x); y0 = Math.min(y0, q.y); y1 = Math.max(y1, q.y);
    }
    const hh = d * Math.tan(THREE.MathUtils.degToRad(cam.fov / 2)), hw = hh * cam.aspect;
    right.setFromMatrixColumn(cam.matrixWorld, 0);
    up.setFromMatrixColumn(cam.matrixWorld, 1);
    center.addScaledVector(right, ((x0 + x1) / 2) * hw).addScaledVector(up, ((y0 + y1) / 2) * hh);
    d *= Math.max((x1 - x0) / 2 / 0.84, (y1 - y0) / 2 / 0.86);
  }
  HOME.target.copy(center);
  HOME.pos.copy(center).addScaledVector(VIEW_DIR, d);
}

// ---------------------------------------------------------------- start
for (const cell of D.cells) for (const st of Object.values(cell.streams)) st.role = st.role || 'geo';
RANGE = ranges();
MAX = maxima();
const bounds = siteBounds();
buildComponents();
buildPipes();
pipeFittings();
const line = powerLines();
site(bounds);
trees(bounds, line);
hills();
clouds();
controlBuilding(-4, bounds.z0 + 1);
buildPlumes();
buildLabels();
{
  const cx = (bounds.x0 + bounds.x1) / 2, cz = (bounds.z0 + bounds.z1) / 2;
  const half = Math.max(bounds.x1 - bounds.x0, bounds.z1 - bounds.z0) / 2 + 40;
  sun.target.position.set(cx, 0, cz);
  sun.position.set(cx + 85, 140, cz + 65);
  Object.assign(sun.shadow.camera, { left: -half, right: half, top: half, bottom: -half, near: 10, far: 520 });
  sun.shadow.camera.updateProjectionMatrix();
}
resize();
fitHome();
// arrive from further away and turn into the home view
const start = HOME.pos.clone().sub(HOME.target).applyAxisAngle(UP, -0.7).multiplyScalar(1.8).add(HOME.target);
camera.position.copy(start);
controls.target.copy(HOME.target);
tween(HOME.target.clone(), HOME.pos.clone(), 2600);
refreshAll();
animate();
window.PLANT_VIEW = { select, focusOn, state, refreshAll, pick, camera, controls, D, setUnderground, setTour };
