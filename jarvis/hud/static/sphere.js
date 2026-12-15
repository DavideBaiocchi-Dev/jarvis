// Sfera/reattore di Jarvis in Three.js. Usata dall'HUD e (piccola) dal pannello.
//
// Stati: hidden | boot | idle | wake | listening | thinking | speaking | dissolve
// - wake: lampo di accensione quando senti "Jarvis"
// - listening: pulsa piano
// - thinking: anelli veloci e particelle che orbitano
// - speaking: il nucleo vibra a tempo con la voce (livelli da setSpeech)
// - dissolve: sfuma fino a sparire, poi il disegno si ferma (niente GPU sprecata)
import * as THREE from "./vendor/three.module.min.js";

const CYAN = new THREE.Color(0x46dcff);
const WHITE = new THREE.Color(0xe8fbff);

function glowTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  const grad = g.createRadialGradient(64, 64, 0, 64, 64, 64);
  grad.addColorStop(0, "rgba(255,255,255,1)");
  grad.addColorStop(0.18, "rgba(150,240,255,0.9)");
  grad.addColorStop(0.45, "rgba(70,220,255,0.28)");
  grad.addColorStop(1, "rgba(70,220,255,0)");
  g.fillStyle = grad;
  g.fillRect(0, 0, 128, 128);
  return new THREE.CanvasTexture(c);
}

const lerp = (a, b, t) => a + (b - a) * t;

// Valori "obiettivo" per ogni stato: la sfera ci arriva con dolcezza
const TARGETS = {
  hidden:    { vis: 0,    spin: 0.2, pulse: 0,    spread: 1.0, core: 0.6, ring: 0.6 },
  idle:      { vis: 0.35, spin: 0.25, pulse: 0.02, spread: 1.0, core: 0.8, ring: 0.7 },
  boot:      { vis: 1,    spin: 0.6, pulse: 0.03, spread: 1.0, core: 1.0, ring: 1.0 },
  wake:      { vis: 1,    spin: 1.2, pulse: 0.06, spread: 1.05, core: 1.35, ring: 1.15 },
  listening: { vis: 1,    spin: 0.45, pulse: 0.05, spread: 1.0, core: 1.0, ring: 1.0 },
  thinking:  { vis: 1,    spin: 2.6, pulse: 0.02, spread: 1.25, core: 0.9, ring: 1.1 },
  speaking:  { vis: 1,    spin: 0.7, pulse: 0.0,  spread: 1.05, core: 1.0, ring: 1.0 },
  dissolve:  { vis: 0,    spin: 0.3, pulse: 0,    spread: 1.6, core: 0.5, ring: 1.3 },
};

export function createSphere(canvas, { fps = 30 } = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, premultipliedAlpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.setClearColor(0x000000, 0);
  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(40, 1, 0.1, 100);
  camera.position.set(0, 0, 7.6); // abbastanza lontana da non tagliare gli anelli inclinati

  const add = (obj) => { scene.add(obj); return obj; };
  const additive = { transparent: true, blending: THREE.AdditiveBlending, depthWrite: false };

  // Nucleo luminoso
  const glowTex = glowTexture();
  const core = add(new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color: WHITE, ...additive })));
  core.scale.setScalar(1.5);
  const halo = add(new THREE.Sprite(new THREE.SpriteMaterial({ map: glowTex, color: CYAN, opacity: 0.55, ...additive })));
  halo.scale.setScalar(3.6);

  // Guscio geodetico in fil di ferro
  const shell = add(new THREE.LineSegments(
    new THREE.WireframeGeometry(new THREE.IcosahedronGeometry(1.35, 2)),
    new THREE.LineBasicMaterial({ color: CYAN, opacity: 0.32, ...additive }),
  ));
  const shellBase = shell.geometry.attributes.position.array.slice();

  // Reattore: segmenti attorno al nucleo
  const reactor = new THREE.Group();
  for (let i = 0; i < 12; i++) {
    const seg = new THREE.Mesh(new THREE.BoxGeometry(0.12, 0.32, 0.02),
      new THREE.MeshBasicMaterial({ color: CYAN, opacity: 0.75, ...additive }));
    const a = (i / 12) * Math.PI * 2;
    seg.position.set(Math.cos(a) * 0.62, Math.sin(a) * 0.62, 0);
    seg.rotation.z = a + Math.PI / 2;
    reactor.add(seg);
  }
  add(reactor);

  // Anelli inclinati (uno tratteggiato)
  const rings = [];
  const ringSpec = [[1.75, 0.012, 1.2, 0.2], [2.0, 0.008, -0.6, 0.9], [2.25, 0.006, 0.3, -0.7]];
  for (const [r, tube, rx, ry] of ringSpec) {
    const ring = add(new THREE.Mesh(new THREE.TorusGeometry(r, tube, 6, 160),
      new THREE.MeshBasicMaterial({ color: CYAN, opacity: 0.55, ...additive })));
    ring.rotation.set(rx, ry, 0);
    rings.push(ring);
  }
  const dashed = new THREE.Group();
  for (let i = 0; i < 48; i++) {
    if (i % 4 === 3) continue;
    const arc = new THREE.Mesh(new THREE.RingGeometry(1.55, 1.6, 6, 1, (i / 48) * Math.PI * 2, (Math.PI * 2) / 48 * 0.7),
      new THREE.MeshBasicMaterial({ color: CYAN, opacity: 0.6, side: THREE.DoubleSide, ...additive }));
    dashed.add(arc);
  }
  add(dashed);

  // Particelle su un guscio
  const N = 700;
  const pos = new Float32Array(N * 3);
  const dirs = new Float32Array(N * 3);
  for (let i = 0; i < N; i++) {
    const u = Math.random() * 2 - 1, t = Math.random() * Math.PI * 2, s = Math.sqrt(1 - u * u);
    const r = 1.6 + Math.random() * 0.9;
    dirs.set([s * Math.cos(t), s * Math.sin(t), u], i * 3);
    pos.set([dirs[i * 3] * r, dirs[i * 3 + 1] * r, dirs[i * 3 + 2] * r], i * 3);
  }
  const pgeo = new THREE.BufferGeometry();
  pgeo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const radii = Float32Array.from({ length: N }, () => 1.6 + Math.random() * 0.9);
  const particles = add(new THREE.Points(pgeo, new THREE.PointsMaterial({
    color: CYAN, size: 0.035, opacity: 0.8, map: glowTex, ...additive,
  })));

  // ------------------------------------------------------------------ //
  let state = "hidden";
  const cur = { ...TARGETS.hidden };
  let speech = null;             // { levels, fps, start }
  let wakeFlash = 0;
  let running = false;
  let last = 0;
  let frameMs = 1000 / fps;
  let suppressed = false;
  const clock = new THREE.Clock();

  function resize() {
    const w = canvas.clientWidth || 300, h = canvas.clientHeight || 300;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }

  function speechLevel() {
    if (!speech) return 0;
    const t = (performance.now() - speech.start) / 1000;
    const i = Math.floor(t * speech.fps);
    if (i >= speech.levels.length) { speech = null; return 0; }
    return speech.levels[i] || 0;
  }

  function frame(now) {
    if (!running) return;
    requestAnimationFrame(frame);
    if (now - last < frameMs) return;      // limite di fotogrammi
    last = now;
    const dt = Math.min(clock.getDelta(), 0.1);
    const time = clock.elapsedTime;
    const tgt = TARGETS[state] || TARGETS.idle;
    const k = 1 - Math.pow(0.02, dt);       // velocita di avvicinamento all'obiettivo
    for (const key of Object.keys(cur)) cur[key] = lerp(cur[key], tgt[key], k);
    wakeFlash = Math.max(0, wakeFlash - dt * 1.6);

    const level = speechLevel();
    const pulse = 1 + Math.sin(time * 3.2) * cur.pulse;
    const voice = state === "speaking" ? level : 0;
    const vis = cur.vis;

    core.scale.setScalar((1.2 + voice * 0.9 + wakeFlash * 0.8) * cur.core * pulse);
    core.material.opacity = Math.min(1, vis * (0.85 + voice * 0.3 + wakeFlash));
    halo.scale.setScalar((3.2 + voice * 1.6 + wakeFlash * 1.5) * pulse);
    halo.material.opacity = vis * (0.4 + voice * 0.35 + wakeFlash * 0.4);

    // Guscio che "respira" con la voce: ogni vertice si sposta un po' lungo la sua direzione
    const arr = shell.geometry.attributes.position.array;
    const wob = voice * 0.16;
    for (let i = 0; i < arr.length; i += 3) {
      const n = Math.sin(time * 9 + shellBase[i] * 3 + shellBase[i + 1] * 5) * wob;
      const f = pulse * (1 + n);
      arr[i] = shellBase[i] * f; arr[i + 1] = shellBase[i + 1] * f; arr[i + 2] = shellBase[i + 2] * f;
    }
    shell.geometry.attributes.position.needsUpdate = true;
    shell.material.opacity = vis * (0.28 + voice * 0.3);
    shell.rotation.y += dt * 0.25 * cur.spin;
    shell.rotation.x += dt * 0.08 * cur.spin;

    reactor.rotation.z -= dt * 0.6 * cur.spin;
    reactor.scale.setScalar(1 + voice * 0.25 + wakeFlash * 0.3);
    reactor.children.forEach((seg, i) => {
      seg.material.opacity = vis * (0.45 + 0.45 * Math.max(0, Math.sin(time * 4 - i * 0.6)) + voice * 0.3);
    });

    rings.forEach((ring, i) => {
      ring.rotation.z += dt * (0.3 + i * 0.25) * cur.spin * (i % 2 ? -1 : 1);
      ring.scale.setScalar(cur.ring * (1 + voice * 0.06));
      ring.material.opacity = vis * 0.5;
    });
    dashed.rotation.z += dt * 0.9 * cur.spin;
    dashed.scale.setScalar(cur.ring);
    dashed.children.forEach((a) => { a.material.opacity = vis * 0.55; });

    // Particelle: orbitano, si allargano quando pensa o si dissolve
    const p = particles.geometry.attributes.position.array;
    const swirl = time * 0.15 * cur.spin;
    for (let i = 0; i < N; i++) {
      const r = radii[i] * cur.spread + (state === "thinking" ? Math.sin(time * 2 + i) * 0.08 : 0);
      const dx = dirs[i * 3], dy = dirs[i * 3 + 1], dz = dirs[i * 3 + 2];
      const c = Math.cos(swirl + i * 0.0007), s = Math.sin(swirl + i * 0.0007);
      p[i * 3] = (dx * c - dz * s) * r; p[i * 3 + 1] = dy * r; p[i * 3 + 2] = (dx * s + dz * c) * r;
    }
    particles.geometry.attributes.position.needsUpdate = true;
    particles.material.opacity = vis * 0.75;

    renderer.render(scene, camera);

    // Sparita del tutto: si smette di disegnare finche non arriva un nuovo stato
    if ((state === "hidden" || state === "dissolve") && cur.vis < 0.01) {
      running = false;
      renderer.clear();
    }
  }

  function start() {
    if (running || suppressed) return;
    running = true;
    clock.getDelta();
    requestAnimationFrame(frame);
  }

  resize();
  window.addEventListener("resize", resize);

  return {
    setState(next) {
      if (!TARGETS[next]) return;
      if (next === "wake") wakeFlash = 1;
      state = next;
      if (next !== "hidden") start();
    },
    get state() { return state; },
    setSpeech(levels, fpsIn) { speech = { levels: levels || [], fps: fpsIn || 30, start: performance.now() }; },
    setFps(n) { frameMs = 1000 / Math.max(10, Math.min(60, n)); },
    setSuppressed(on) {
      suppressed = on;
      if (on) running = false; else if (state !== "hidden") start();
    },
    resize,
  };
}
