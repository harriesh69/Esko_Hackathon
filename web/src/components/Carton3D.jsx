// The carton folded in 3D from the detected dieline, printed with the before or after proof.
// Panel sizes and hinges come from the server (esko_brief/preview/carton.py); every child panel turns 90 degrees
// about the edge it shares with its parent. Sides fold first, then the top and bottom flaps close.
import { useEffect, useRef, useState } from "react";
import * as THREE from "three";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";

const BOARD = "#d8cdb8"; // unprinted board on the inside
const EPS = 0.006; // flaps that close on one face sit this far apart so they do not flicker

const ease = (t) => (t < 0.5 ? 2 * t * t : 1 - (-2 * t + 2) ** 2 / 2);
const clamp01 = (t) => Math.max(0, Math.min(1, t));

function pinTexture(text, colour, ink) {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const g = c.getContext("2d");
  g.beginPath();
  g.arc(64, 64, 54, 0, Math.PI * 2);
  g.fillStyle = colour;
  g.fill();
  g.lineWidth = 9;
  g.strokeStyle = "#ffffff";
  g.stroke();
  g.fillStyle = ink || "#ffffff";
  g.font = "700 60px Archivo, Arial, sans-serif";
  g.textAlign = "center";
  g.textBaseline = "middle";
  g.fillText(String(text), 64, 68);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

export default function Carton3D({ carton, page, items, tones, active, onPick, srcBefore, srcAfter }) {
  const mount = useRef(null);
  const world = useRef(null);
  const [fold, setFold] = useState(0);
  const [face, setFace] = useState("after");
  const [pins, setPins] = useState(true);
  const [failed, setFailed] = useState(null);
  const anim = useRef(null);

  // build the scene once per carton
  useEffect(() => {
    const el = mount.current;
    if (!el) return undefined;
    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    } catch {
      setFailed("This browser cannot draw 3D (WebGL is off). The flat proofs show the same changes.");
      return undefined;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.setSize(el.clientWidth, el.clientHeight);
    el.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(32, el.clientWidth / el.clientHeight, 0.05, 200);
    const controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.enablePan = false;

    scene.add(new THREE.HemisphereLight(0xffffff, 0xd9dde3, 2.2));
    const sun = new THREE.DirectionalLight(0xffffff, 1.4);
    sun.position.set(3, 5, 6);
    scene.add(sun);

    const nodes = carton.nodes;
    const root = nodes[0];
    const s = 2.4 / (root.bbox[3] - root.bbox[1]); // the display panel is 2.4 units tall
    const loader = new THREE.TextureLoader();
    const tex = {};
    for (const [k, src] of [
      ["before", srcBefore],
      ["after", srcAfter],
    ]) {
      tex[k] = loader.load(src);
      tex[k].colorSpace = THREE.SRGBColorSpace;
      tex[k].anisotropy = renderer.capabilities.getMaxAnisotropy();
    }
    const printed = new THREE.MeshStandardMaterial({ map: tex.after, roughness: 0.75, metalness: 0 });
    const inside = new THREE.MeshStandardMaterial({ color: BOARD, roughness: 0.95, side: THREE.BackSide });

    const frames = {};
    const hinges = [];
    const centre = (b) => [(b[0] + b[2]) / 2, (b[1] + b[3]) / 2];
    for (const n of nodes) {
      const [x0, y0, x1, y1] = n.bbox;
      const w = (x1 - x0) * s;
      const h = (y1 - y0) * s;
      const geo = new THREE.PlaneGeometry(w, h);
      const uv = geo.attributes.uv; // vertices: top-left, top-right, bottom-left, bottom-right
      const u0 = x0 / page.width;
      const u1 = x1 / page.width;
      const v0 = 1 - y0 / page.height;
      const v1 = 1 - y1 / page.height;
      [
        [u0, v0],
        [u1, v0],
        [u0, v1],
        [u1, v1],
      ].forEach(([u, v], i) => uv.setXY(i, u, v));
      const frame = new THREE.Group();
      frame.add(new THREE.Mesh(geo, printed), new THREE.Mesh(geo, inside));
      frames[n.id] = frame;
      if (!n.parent) {
        scene.add(frame);
        continue;
      }
      const p = nodes.find((m) => m.id === n.parent);
      const [pcx, pcy] = centre(p.bbox);
      const [ccx, ccy] = centre(n.bbox);
      const pivot = new THREE.Group();
      const lift = EPS * (2 - n.layer);
      if (n.side === "right" || n.side === "left") {
        const hx = ((n.side === "right" ? p.bbox[2] : p.bbox[0]) - pcx) * s;
        pivot.position.set(hx, (pcy - ccy) * s, 0);
        frame.position.set(n.side === "right" ? w / 2 : -w / 2, 0, 0);
      } else {
        const hy = (pcy - (n.side === "top" ? p.bbox[1] : p.bbox[3])) * s;
        pivot.position.set((ccx - pcx) * s, n.side === "top" ? hy - lift : hy + lift, 0);
        frame.position.set(0, n.side === "top" ? h / 2 : -h / 2, 0);
      }
      pivot.add(frame);
      frames[p.id].add(pivot);
      const sides = n.side === "right" || n.side === "left";
      hinges.push({ pivot, axis: sides ? "y" : "x", sign: n.side === "right" || n.side === "bottom" ? 1 : -1, sides });
    }

    // the folded box: front panel at z = 0, the tube behind it
    const sheet = new THREE.Box3();
    nodes.forEach((n) => {
      const [x0, y0, x1, y1] = n.bbox;
      const [rcx, rcy] = centre(root.bbox);
      sheet.expandByPoint(new THREE.Vector3((x0 - rcx) * s, (rcy - y0) * s, 0));
      sheet.expandByPoint(new THREE.Vector3((x1 - rcx) * s, (rcy - y1) * s, 0));
    });
    const sheetCentre = sheet.getCenter(new THREE.Vector3());
    const sideNode = nodes.find((n) => n.parent === root.id && (n.side === "right" || n.side === "left"));
    const depth = sideNode ? (sideNode.bbox[2] - sideNode.bbox[0]) * s : 0.8;
    const width = (root.bbox[2] - root.bbox[0]) * s;
    const fit = (w, h) => {
      // distance at which a w x h rectangle fills about 85% of the canvas
      const v = Math.tan((camera.fov * Math.PI) / 360);
      return Math.max(h / (2 * v), w / (2 * v * camera.aspect)) / 0.85;
    };
    const views = () => {
      const sw = sheet.max.x - sheet.min.x;
      const sh = sheet.max.y - sheet.min.y;
      const target = new THREE.Vector3(width * 0.1, -0.05, -depth / 2);
      const dir = new THREE.Vector3(0.42, 0.28, 1).normalize();
      const reach = fit(width + depth, 2.4 + depth * 0.6);
      return {
        flat: { pos: new THREE.Vector3(sheetCentre.x, sheetCentre.y, fit(sw, sh)), target: sheetCentre.clone() },
        folded: { pos: target.clone().addScaledVector(dir, reach), target },
      };
    };

    const pinGroup = [];
    for (const it of items) {
      if (!it.face || !frames[it.face.panel]) continue;
      const tone = tones[it.tone];
      const mat = new THREE.SpriteMaterial({ map: pinTexture(it.id, tone.colour, tone.text), depthTest: true });
      const sprite = new THREE.Sprite(mat);
      sprite.position.set(it.face.x * s, it.face.y * s, 0.035);
      sprite.scale.setScalar(0.2);
      sprite.userData.id = it.id;
      sprite.renderOrder = 2;
      frames[it.face.panel].add(sprite);
      pinGroup.push(sprite);
    }

    const ray = new THREE.Raycaster();
    const ptr = new THREE.Vector2();
    let down = null;
    const onDown = (e) => {
      down = [e.clientX, e.clientY];
    };
    const onUp = (e) => {
      if (!down || Math.hypot(e.clientX - down[0], e.clientY - down[1]) > 5) return; // a drag, not a click
      const r = renderer.domElement.getBoundingClientRect();
      ptr.set(((e.clientX - r.left) / r.width) * 2 - 1, -((e.clientY - r.top) / r.height) * 2 + 1);
      ray.setFromCamera(ptr, camera);
      const hit = ray.intersectObjects(pinGroup.filter((p) => p.visible), false)[0];
      if (hit) world.current.onPick(hit.object.userData.id);
    };
    renderer.domElement.addEventListener("pointerdown", onDown);
    renderer.domElement.addEventListener("pointerup", onUp);

    const setFoldNow = (t) => {
      const sides = ease(clamp01(t * 1.8));
      const flaps = ease(clamp01(t * 1.8 - 0.8));
      for (const h of hinges) h.pivot.rotation[h.axis] = h.sign * (Math.PI / 2) * (h.sides ? sides : flaps);
      const v = views();
      camera.position.lerpVectors(v.flat.pos, v.folded.pos, ease(t));
      controls.target.lerpVectors(v.flat.target, v.folded.target, ease(t));
      world.current && (world.current.t = t);
    };

    let frame;
    const loop = () => {
      frame = requestAnimationFrame(loop);
      controls.update();
      renderer.render(scene, camera);
    };
    loop();

    const ro = new ResizeObserver(() => {
      const w = el.clientWidth;
      const h = el.clientHeight;
      if (!w || !h) return;
      renderer.setSize(w, h);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      if (world.current) setFoldNow(world.current.t ?? 0);
    });
    ro.observe(el);

    world.current = { setFoldNow, printed, tex, pinGroup, onPick };
    setFoldNow(0);

    // one opening move: the sheet folds itself up, unless the reader prefers no motion
    const reduce = window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
    if (reduce) setFold(1);
    else {
      const t0 = performance.now() + 400;
      const tick = (now) => {
        const t = clamp01((now - t0) / 2200);
        setFold(t);
        if (t < 1) anim.current = requestAnimationFrame(tick);
      };
      anim.current = requestAnimationFrame(tick);
    }

    return () => {
      cancelAnimationFrame(frame);
      cancelAnimationFrame(anim.current);
      ro.disconnect();
      renderer.domElement.removeEventListener("pointerdown", onDown);
      renderer.domElement.removeEventListener("pointerup", onUp);
      controls.dispose();
      scene.traverse((o) => {
        o.geometry?.dispose();
        o.material?.map?.dispose?.();
        o.material?.dispose?.();
      });
      Object.values(tex).forEach((t) => t.dispose());
      renderer.dispose();
      renderer.domElement.remove();
      world.current = null;
    };
    // the scene depends on the carton and the proof images only; items/tones change with them
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [carton, page, srcBefore, srcAfter]);

  useEffect(() => {
    world.current?.setFoldNow(fold);
  }, [fold]);

  useEffect(() => {
    const w = world.current;
    if (!w) return;
    w.printed.map = w.tex[face];
    w.printed.needsUpdate = true;
  }, [face]);

  useEffect(() => {
    const w = world.current;
    if (!w) return;
    w.onPick = onPick;
    for (const p of w.pinGroup) {
      p.visible = pins;
      p.scale.setScalar(p.userData.id === active ? 0.3 : 0.2);
    }
  }, [pins, active, onPick]);

  const go = (target) => {
    cancelAnimationFrame(anim.current);
    const from = fold;
    const t0 = performance.now();
    const tick = (now) => {
      const k = clamp01((now - t0) / 900);
      setFold(from + (target - from) * k);
      if (k < 1) anim.current = requestAnimationFrame(tick);
    };
    anim.current = requestAnimationFrame(tick);
  };

  if (failed) return <p className="notice">{failed}</p>;
  const onPack = items.filter((i) => i.face).length;

  return (
    <div className="carton">
      <div className="carton-bar">
        <div className="seg" role="group" aria-label="Printed with">
          <button aria-pressed={face === "before"} onClick={() => setFace("before")}>
            Before
          </button>
          <button aria-pressed={face === "after"} onClick={() => setFace("after")}>
            After
          </button>
        </div>
        <div className="seg" role="group" aria-label="Shape">
          <button aria-pressed={fold === 0} onClick={() => go(0)}>
            Flat sheet
          </button>
          <button aria-pressed={fold === 1} onClick={() => go(1)}>
            Folded
          </button>
        </div>
        <label className="fold">
          Fold
          <input
            type="range"
            min="0"
            max="1"
            step="0.01"
            value={fold}
            onChange={(e) => {
              cancelAnimationFrame(anim.current);
              setFold(parseFloat(e.target.value));
            }}
          />
        </label>
        <label className="check">
          <input type="checkbox" checked={pins} onChange={(e) => setPins(e.target.checked)} />
          Instruction numbers
        </label>
        <button className="btn small" onClick={() => world.current?.setFoldNow(fold)}>
          Reset view
        </button>
      </div>
      <div className="carton-stage" ref={mount} />
      <p className="faint" style={{ marginTop: "0.5rem" }}>
        Drag to turn the carton, scroll to zoom. {onPack} of {items.length} instructions sit on a panel; click a
        number to select it below. Panel sizes come from the dieline, so the box has the pack's real proportions.
      </p>
    </div>
  );
}
