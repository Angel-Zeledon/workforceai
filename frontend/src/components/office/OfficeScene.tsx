"use client";
import { Suspense, useEffect, useRef } from "react";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { OrbitControls } from "@react-three/drei";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { useStore } from "@/lib/store";
import { useCost } from "@/lib/cost";
import { OfficeEnv } from "./OfficeEnv";
import { Character } from "./Character";
import { Links } from "./Links";
import { Folders } from "./Folders";
import { startProjectsRealtime } from "@/lib/projects/store";
import { LabelLayer } from "./LabelLayer";
import { LabelSolver } from "./LabelSolver";
import { CoinFloats } from "./CoinFloats";
import { ShieldFloats } from "./ShieldFloats";
import { OfficeItems } from "./OfficeItems";
import { CoinAnnouncer } from "../shop/Coin";
import { EditorLayer } from "./EditorLayer";
import { useOfficeLayout, useOfficeStyle } from "@/lib/officeLayout";
import { useRewards } from "@/lib/rewards";
import { PeopleLayer } from "../presence/PeopleLayer";
import { HelperLayer } from "./HelperLayer";
import { OfficeFade, StyleAmbient, StyleVeil, ThemeApplier } from "./ThemeLayer";
import { FrameDriver } from "./FrameDriver";
import { placed } from "./editorActions";
import { PixelLayer } from "./PixelLayer";
import { lookOf } from "./officeTheme";
import { useSceneAgentIds } from "@/lib/currentOffice";

const VIEW = { pos: new THREE.Vector3(7, 16, 19), target: new THREE.Vector3(0.5, 0.4, -0.3) };
/** The editor looks down on the floor plan so the grid and the footprints read clearly. */
const EDIT = { pos: new THREE.Vector3(0, 25, 15), target: new THREE.Vector3(0, 0, 0.8) };

/** Cámara casi isométrica, ligeramente cenital, con zoom y rotación acotados (más abierta y cenital en modo edición). */
function Rig() {
  const ref = useRef<OrbitControlsImpl>(null);
  const editing = useOfficeLayout((s) => s.editing);
  const dragging = useOfficeLayout((s) => s.dragging);
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const aspect = useThree((s) => s.size.width / Math.max(1, s.size.height));
  const size = useThree((s) => s.size);
  // Pixel draws the office with an orthographic camera (whole-number zoom, see PixelLayer): zoom replaces distance
  const ortho = !!(camera as unknown as THREE.OrthographicCamera).isOrthographicCamera;
  // A phone held upright shows a narrow slice of the floor plan: back the camera off and widen the lens
  // so the office fits, and let one finger pan and two fingers pinch/rotate (rotating with one finger
  // fought the page and made the office impossible to move around).
  const narrow = aspect < 0.9;
  const back = narrow ? 1 + Math.min(0.55, (0.9 - aspect) * 1.2) : 1;
  useEffect(() => {
    if (!ortho) {
      const fov = narrow ? Math.min(52, 32 + (0.9 - aspect) * 40) : 32;
      if (camera.fov !== fov) { camera.fov = fov; camera.updateProjectionMatrix(); }
    }
    const c = ref.current;
    if (!c || editing) return;
    // frame the office for this aspect ratio (also when the phone is rotated)
    const dir = VIEW.pos.clone().sub(VIEW.target).multiplyScalar(back);
    c.object.position.copy(c.target.clone().add(dir));
    if (ortho) { // fit the whole floor plan: CSS pixels per meter from the canvas size
      c.object.zoom = Math.max(10, Math.min(size.width / 34, size.height / 21));
      c.object.updateProjectionMatrix();
    }
    c.update();
    // eslint-disable-next-line react-hooks/exhaustive-deps -- only a change of shape reframes the view
  }, [narrow]);
  const tween = useRef<{ t: number; fromPos: THREE.Vector3; fromTarget: THREE.Vector3; to: typeof VIEW } | null>(null);
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    const c = ref.current;
    if (!c) return;
    tween.current = { t: 0, fromPos: c.object.position.clone(), fromTarget: c.target.clone(), to: editing ? EDIT : { pos: VIEW.target.clone().add(VIEW.pos.clone().sub(VIEW.target).multiplyScalar(back)), target: VIEW.target } };
  }, [editing]);
  useFrame((_, dt) => {
    const c = ref.current;
    if (!c) return;
    const tw = tween.current;
    if (tw) {
      tw.t = Math.min(1, tw.t + dt / 0.9);
      const e = 1 - Math.pow(1 - tw.t, 3);
      c.object.position.lerpVectors(tw.fromPos, tw.to.pos, e);
      c.target.lerpVectors(tw.fromTarget, tw.to.target, e);
      if (tw.t >= 1) tween.current = null;
    } else {
      const t = c.target;
      const wide = useOfficeLayout.getState().editing || narrow;
      t.x = THREE.MathUtils.clamp(t.x, wide ? -10 : -7, wide ? 10 : 7);
      t.z = THREE.MathUtils.clamp(t.z, wide ? -8 : -5, wide ? 8 : 6);
      t.y = THREE.MathUtils.clamp(t.y, 0, 1.2);
    }
  });
  return (
    <OrbitControls
      ref={ref as never}
      makeDefault
      target={[0.5, 0.4, -0.3]}
      enabled={!dragging}
      enableDamping={!ortho} dampingFactor={0.08}
      minDistance={editing ? 8 : narrow ? 7 : 11} maxDistance={(editing ? 38 : 30) * back}
      minPolarAngle={editing ? 0.08 : 0.55} maxPolarAngle={editing ? 1.2 : 1.1}
      minAzimuthAngle={editing || narrow ? -1.4 : -0.7} maxAzimuthAngle={editing || narrow ? 1.4 : 0.7}
      panSpeed={narrow ? 1 : 0.7} rotateSpeed={0.45} zoomSpeed={0.7}
      screenSpacePanning={!narrow}
      touches={{ ONE: narrow ? THREE.TOUCH.PAN : THREE.TOUCH.ROTATE, TWO: THREE.TOUCH.DOLLY_ROTATE }}
    />
  );
}

function Cast() {
  const order = useSceneAgentIds();
  return <>{order.map((id, i) => <Character key={id} id={id} index={i} />)}</>;
}

export default function OfficeScene() {
  const select = useStore((s) => s.select);
  const pixel = !!lookOf(useOfficeStyle()).pixel;
  // project summaries / planning phases feed the meeting room (reference-counted with the Projects screen)
  useEffect(() => startProjectsRealtime(), []);
  // the organization's own layout (walls, floor, light, desks, furniture) and the catalog its pieces come from
  useEffect(() => { void useRewards.getState().load(); void useOfficeLayout.getState().load(); }, []);
  // remaining budget per agent (energy bars): refreshed here because spend changes without a budget.* event
  useEffect(() => {
    const { loadStatus } = useCost.getState();
    void loadStatus();
    const i = setInterval(() => void useCost.getState().loadStatus(), 20000);
    return () => clearInterval(i);
  }, []);
  return (
    <div className="relative h-full w-full">
      <Canvas
        key={pixel ? "pixel" : "3d"} /* the camera changes kind, so the canvas starts over */
        shadows={pixel ? "basic" : "soft"}
        dpr={pixel && typeof window !== "undefined" ? window.devicePixelRatio || 1 : [1, 1.75]}
        orthographic={pixel}
        frameloop="never" /* FrameDriver draws the frames: paused off screen, 30 fps when idle, adaptive quality */
        camera={pixel ? { position: [7, 16, 19], zoom: 30, near: 0.1, far: 90 } : { position: [7, 16, 19], fov: 32, near: 0.5, far: 160 }}
        gl={{ antialias: !pixel, powerPreference: "high-performance" }}
        onPointerMissed={() => {
          const ed = useOfficeLayout.getState();
          if (ed.editing) { if (!ed.placing && !ed.dragging && performance.now() - placed.at > 400) ed.select(null); } else select(null);
        }}
      >
        <Suspense fallback={null}>
          <OfficeEnv />
          <Cast />
          <Links />
          <Folders />
          <OfficeItems />
          <EditorLayer />
          <CoinFloats />
          <ShieldFloats /> {/* B10: a shield over the agent whose read content tried to give it orders */}
          <HelperLayer /> {/* temporary helpers next to their owner's desk (nothing mounted while there are none) */}
          <PeopleLayer /> {/* human presence: the people of the office walk next to the agents */}
          <StyleAmbient /> {/* the office style's extras: drifting paper, reflections, texture sets, post-processing */}
          <ThemeApplier /> {/* restyles every lit mesh for the office style (classic: untouched) */}
        </Suspense>
        <LabelSolver />
        <Rig />
        <FrameDriver />
        {pixel && <PixelLayer />} {/* Pixel: draws small and enlarges by whole pixels (takes over the render) */}
      </Canvas>
      <StyleVeil /> {/* short dissolve while the office switches style */}
      <OfficeFade /> {/* and while the office on screen changes */}
      <LabelLayer />
      <CoinAnnouncer />
    </div>
  );
}
