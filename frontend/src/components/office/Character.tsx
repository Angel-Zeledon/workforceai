"use client";
import { useVisitKey } from "@/lib/visitDesks";
import { useMemo, useRef } from "react";
import { useFrame } from "@react-three/fiber";
import { Billboard } from "@react-three/drei";
import * as THREE from "three";
import { useStore } from "@/lib/store";
import { usePreferences, useAgentView } from "@/lib/preferences";
import { roleMeta } from "@/lib/meta";
import { cafeCenter, cafeParts, meetingFocus, meetingRoom, nearUser, userFrame, userPos } from "./zones";
import type { AgentState } from "@/lib/types";
import {
  EVENT_GESTURES, GESTURE_DURATION, KEYS, WALK_SPEED, applyGesture, blinkDelay, clamp, computePose, createRng, fidgetDelay,
  hashSeed, holdsMug, pickFidget, propFor, smooth, wrapAngle as wrap, zeroPose, type GestureKind,
} from "./gestures";
import { approvalsSpot, cafeSpot, meetingPlace, zoneFor } from "./officeState";
import { getSignals } from "./officeSignals";
import { BodyWear, Buddy, HeadWear, OutfitWear, suppressesAccessory, useOutfit, useWorn } from "./Worn";
import { AISLE_Z, deskOf, feetPos, headPos, seatOf, standOf, visitorOf } from "./registry";
import { effective, getOfficeStyle, useOfficeLayout, useOfficeStyle } from "@/lib/officeLayout";
import { bodySquash, lookOf, stopMotionTick, stylePose } from "./officeTheme";
import { sceneAgentIds } from "@/lib/currentOffice";

const SEATED = new Set<AgentState>(["thinking", "working", "waiting", "reviewing", "blocked", "awaiting_approval"]);
const ACTIVE_TASK = new Set(["pending", "running", "awaiting_approval"]);
/** Where the assistant hands the finished report to the user (in front of the approvals desk, clear of furniture; it follows the desk). */
const deliverPos = (): [number, number] => { const p = nearUser(-1.6, -1.1); return [p[0], p[2]]; };
/** Place key of a spot: a seat or counter that is moved re-routes the agent. */
const spotKey = (p: readonly [number, number]) => `${p[0].toFixed(2)},${p[1].toFixed(2)}`;
const BODY_SCALE = 1.2;
/** Beyond this squared camera distance fidgets and event gestures are skipped (cheap LOD). */
const FAR_D2 = 24 * 24;

function route(cur: [number, number], dest: [number, number], toSeat: boolean, own: { seat: [number, number]; stand: [number, number] }) {
  const pts: [number, number][] = [];
  const d = (a: [number, number], b: [number, number]) => Math.hypot(a[0] - b[0], a[1] - b[1]);
  let from = cur;
  if (d(cur, own.seat) < 0.3) { pts.push(own.stand); from = own.stand; }
  const target = toSeat ? own.stand : dest;
  if (d(from, target) > 3.2) {
    pts.push([from[0], AISLE_Z]);
    pts.push([target[0], AISLE_Z]);
  }
  pts.push(target);
  if (toSeat) pts.push(own.seat);
  return pts;
}

function Ico({ kind }: { kind: "check" | "alert" | "warn" }) {
  const c = kind === "check" ? "#5fcf86" : kind === "warn" ? "#ffb02e" : "#ff6b6b";
  return (
    <Billboard>
      <mesh rotation={[Math.PI / 2, 0, 0]}>
        <cylinderGeometry args={[0.2, 0.2, 0.05, 24]} />
        <meshStandardMaterial color={c} emissive={c} emissiveIntensity={0.35} />
      </mesh>
      {kind === "check" ? (
        <>
          <mesh position={[-0.065, -0.03, 0.04]} rotation={[0, 0, -0.78]}><boxGeometry args={[0.09, 0.035, 0.02]} /><meshBasicMaterial color="#fff" /></mesh>
          <mesh position={[0.03, 0.02, 0.04]} rotation={[0, 0, 0.78]}><boxGeometry args={[0.18, 0.035, 0.02]} /><meshBasicMaterial color="#fff" /></mesh>
        </>
      ) : (
        <>
          <mesh position={[0, 0.045, 0.04]}><boxGeometry args={[0.045, 0.14, 0.02]} /><meshBasicMaterial color="#fff" /></mesh>
          <mesh position={[0, -0.095, 0.04]}><sphereGeometry args={[0.028, 8, 8]} /><meshBasicMaterial color="#fff" /></mesh>
        </>
      )}
    </Billboard>
  );
}

function startGesture(sm: Sim, kind: GestureKind, aimWorld: number | null, canTurn: boolean, blocked: boolean) {
  if (blocked) return;
  sm.gKind = kind; sm.gStart = sm.t; sm.gDur = GESTURE_DURATION[kind]; sm.gEvent = EVENT_GESTURES.has(kind);
  if (aimWorld !== null) {
    sm.aimWorld = aimWorld; sm.hasAim = true;
    if (canTurn) { sm.turnYaw = aimWorld; sm.turnUntil = sm.t + sm.gDur * 0.9; }
  } else sm.hasAim = false;
}

function makeSim(id: string, seat: [number, number]) {
  const seed = hashSeed(id);
  const rng = createRng(seed);
  return {
    pos: new THREE.Vector2(seat[0], seat[1]),
    yaw: Math.PI, t: rng() * 40, pose: zeroPose(), target: zeroPose(), place: "", pts: [] as [number, number][],
    rng, phase: rng() * Math.PI * 2, rate: 0.85 + rng() * 0.3,
    blinkAt: 2, inited: false, prev: "", pop: 0,
    taskSrc: null as unknown, hasTask: false,
    // movement
    speed: 0, stride: 0, turn: 0, mode: "", blend: 1,
    // gestures
    gKind: null as GestureKind | null, gStart: 0, gDur: 1, gEvent: false, hasAim: false, aimWorld: 0,
    turnYaw: 0, turnUntil: 0, nextFid: 5, wasSel: false,
    leaveAt: 0, curDest: [0, 0] as [number, number], curFace: null as number | null,
    linkSrc: null as unknown, linkTs: 0, apprSrc: null as unknown, seenAppr: new Set<string>(),
    debTurn: "", // last debate turn this character reacted to (B5)
    stopAcc: [0] as [number], // stop-motion clock (Pixel)
    vel: zeroPose(), // joint velocities of the spring that moves the pose (Maqueta)
  };
}

type Sim = ReturnType<typeof makeSim>;

export function Character({ id, index }: { id: string; index: number }) {
  const agent0 = useStore((s) => s.agents[id]);
  const selected = useStore((s) => s.selectedAgentId === id);
  const select = useStore((s) => s.select);
  const view = useAgentView(id);
  // Role defaults overridden by the user's per-employee customization (color, skin, hairstyle, accessory).
  const meta = { ...roleMeta(agent0?.role), color: view.color, skin: view.skin, hairStyle: view.hairStyle, accessory: view.accessory };
  // a desk moved in the office editor: the character walks to its new place
  const deskCfg = useOfficeLayout((s) => effective(s).desks[id]);
  const visitKey = useVisitKey(id); // "" unless the agent visits the office on screen
  const desk = useMemo(() => deskOf({ id, role: agent0?.role || "" }, index), [id, agent0?.role, index, deskCfg?.x, deskCfg?.z, visitKey]); // eslint-disable-line react-hooks/exhaustive-deps
  const own = useMemo(() => ({ seat: seatOf(desk), stand: standOf(desk) }), [desk]);

  const root = useRef<THREE.Group>(null!);
  const pelvis = useRef<THREE.Group>(null!);
  const torso = useRef<THREE.Group>(null!);
  const head = useRef<THREE.Group>(null!);
  const lSh = useRef<THREE.Group>(null!); const lEl = useRef<THREE.Group>(null!);
  const rSh = useRef<THREE.Group>(null!); const rEl = useRef<THREE.Group>(null!);
  const lHip = useRef<THREE.Group>(null!); const rHip = useRef<THREE.Group>(null!);
  const lKnee = useRef<THREE.Group>(null!); const rKnee = useRef<THREE.Group>(null!);
  const mouth = useRef<THREE.Mesh>(null!);
  const brows = useRef<THREE.Group>(null!);
  const eyes = useRef<THREE.Group>(null!);
  const docRef = useRef<THREE.Mesh>(null!);
  const dots = useRef<THREE.Group>(null!);
  const icoWrap = useRef<THREE.Group>(null!);
  const body = useRef<THREE.Group>(null!);
  const checkG = useRef<THREE.Group>(null!);
  const alertG = useRef<THREE.Group>(null!);
  const warnG = useRef<THREE.Group>(null!);
  const ringRef = useRef<THREE.Mesh>(null!);

  const mug = useRef<THREE.Group>(null!);
  const phone = useRef<THREE.Mesh>(null!);

  // Per-character seed (from the id): phase/tempo/timers differ so the office never moves in unison.
  const sim = useRef<Sim | null>(null);
  if (!sim.current) sim.current = makeSim(id, own.seat);
  const ownSeen = useRef(own);

  const worn = useWorn(id);
  const skin = meta.skin, hair = meta.hair;
  // The cut of the outfit decides which parts show the jacket color and which the shirt (vest, overalls) and the trousers.
  const outfit = useOutfit(worn, meta.color);
  const blazer = outfit.style === "overalls" ? outfit.shirt : outfit.color;
  const sleeve = outfit.style === "vest" || outfit.style === "overalls" ? outfit.shirt : outfit.color;
  const pants = outfit.pants, shoe = "#6b4a36";
  const showShirt = outfit.style === "blazer" || outfit.style === "cardigan" || outfit.style === "vest" || outfit.style === "trench";
  const noseCol = useMemo(() => "#" + new THREE.Color(skin).multiplyScalar(0.9).getHexString(), [skin]);
  // the office style: toy figures get a stud on top of the head (the rest of the restyle is ThemeLayer's)
  const officeStyle = useOfficeStyle();
  // body proportions of the style: chubby clay figures, slimmer realistic people (all 1 in classic)
  const bp = lookOf(officeStyle).body;

  useFrame((state, dtRaw) => {
    const dt = Math.min(dtRaw, 0.05);
    const S = useStore.getState();
    const ag = S.agents[id];
    if (!ag || !root.current) return;
    const sm = sim.current!;
    if (ownSeen.current !== own) { ownSeen.current = own; sm.place = ""; } // the desk moved: plan a new route
    if (!sm.inited) {
      sm.inited = true;
      const start = SEATED.has(ag.state) ? own.seat : own.stand;
      sm.pos.set(start[0], start[1]);
      sm.yaw = SEATED.has(ag.state) ? Math.PI : 0.35;
      sm.place = SEATED.has(ag.state) ? "seat" : "stand";
      sm.wasSel = selected; sm.linkTs = Date.now(); sm.linkSrc = S.links; sm.apprSrc = S.approvals;
      sm.nextFid = sm.t + 2 + sm.rng() * 8; sm.blinkAt = sm.t + 1 + sm.rng() * 3;
    }
    sm.t += dt;
    const now = Date.now();
    const st = ag.state;
    const reduce = usePreferences.getState().prefs.reduceMotion;
    // how this office style moves (identity in "classic")
    const mo = lookOf(getOfficeStyle()).motion;
    const walkSpeed = WALK_SPEED * mo.speed;

    // Real assigned work: any non-terminal task of this agent in the store (task.created/started/... events).
    if (sm.taskSrc !== S.tasks) {
      sm.taskSrc = S.tasks;
      sm.hasTask = Object.values(S.tasks).some((tk) => tk.agent_id === id && ACTIVE_TASK.has(tk.status));
    }

    // --- desired placement (derived from agent state + real consult messages) ---
    let visit: string | null = null;
    if (st === "talking") {
      for (let i = S.links.length - 1; i >= 0; i--) {
        const l = S.links[i];
        if (l.kind === "consult" && l.from === id && now - l.ts < 20000 && S.agents[l.to] && l.to !== id) { visit = l.to; break; }
      }
    }
    const sig = getSignals();
    const USER_POS = userPos();
    const zone = zoneFor({
      state: st, budgetPaused: sig.cafeSlot.has(id), planning: sig.meetingSlot.has(id), approvalPending: sig.apprSlot.has(id),
      debating: !!sig.debate?.seats.includes(id) && sig.meetingSlot.has(id),
    });
    let place = "stand";
    let dest: [number, number] = own.stand;
    let face: number | null = null;
    let meetSit = true; // false: no seat left in the meeting room for this agent (it stands around the table)
    if (visit) {
      place = `visit:${visit}`;
      const td = deskOf(S.agents[visit], Math.max(0, sceneAgentIds().indexOf(visit)));
      dest = visitorOf(td);
      const tgt = standOf(td);
      face = Math.atan2(tgt[0] - dest[0], tgt[1] - dest[1]);
    } else if (zone === "cafeteria") {
      // budget cap reached: waits for the cap to be raised with a coffee (the agent is paused, not failing)
      const cs = cafeSpot(sig.cafeSlot.get(id) ?? 0, cafeCenter(), cafeParts());
      place = `cafe:${sig.cafeSlot.get(id)}:${spotKey(cs.pos)}`; dest = cs.pos; face = cs.yaw;
    } else if (zone === "meeting") {
      // the k-th seat still in the room, wherever it was moved; standing around the table when there is none left
      const ms = meetingPlace(meetingRoom(), sig.meetingSlot.get(id) ?? 0);
      place = `meeting:${sig.meetingSlot.get(id)}:${spotKey(ms.pos)}`; dest = ms.pos; face = ms.yaw; meetSit = ms.sit;
    } else if (zone === "approvals") {
      const rot = userFrame().rot;
      dest = approvalsSpot(USER_POS, sig.apprSlot.get(id) ?? 0, rot);
      place = `appr:${sig.apprSlot.get(id)}:${spotKey(dest)}`; face = rot;
    } else if (SEATED.has(st) || (st === "idle" && sm.hasTask)) { place = "seat"; dest = own.seat; }
    else if (st === "completed" && ag.role === "assistant") {
      // the final report is handed to the user (request.completed -> assistant "completed")
      place = "deliver"; dest = deliverPos();
      face = Math.atan2(USER_POS[0] - dest[0], USER_POS[2] - dest[1]);
    }

    // counterpart to face when conversing
    if (face === null && st === "talking") {
      for (let i = S.links.length - 1; i >= 0; i--) {
        const l = S.links[i];
        if (now - l.ts > 14000) break;
        if (l.from !== id && l.to !== id) continue;
        const other = l.from === id ? l.to : l.from;
        let ox: number | undefined, oz: number | undefined;
        if (other === "user") { ox = USER_POS[0]; oz = USER_POS[2]; }
        else { const h = feetPos.get(other); if (h) { ox = h.x; oz = h.z; } }
        if (ox !== undefined && oz !== undefined) { face = Math.atan2(ox - sm.pos.x, oz - sm.pos.y); break; }
      }
    }

    // after a decision the agent stays at the approvals desk long enough for the nod / head shake, then walks back
    if (sm.place.startsWith("appr:") && !place.startsWith("appr:") && !reduce) {
      if (sm.leaveAt === 0) sm.leaveAt = sm.t + 2;
      if (sm.t < sm.leaveAt) { place = sm.place; dest = sm.curDest; face = sm.curFace; }
    }
    if (place !== sm.place) {
      sm.place = place; sm.leaveAt = 0; sm.curDest = dest; sm.curFace = face;
      sm.pts = route([sm.pos.x, sm.pos.y], dest, place === "seat", own);
      // reduce motion: no walking, snap straight to the destination
      if (reduce) { sm.pts = [dest]; sm.pos.set(dest[0], dest[1]); sm.pts = []; }
    }

    // --- movement (speed eases in/out; stride phase advances with distance so arms/legs match the pace) ---
    let walking = false;
    let moveYaw: number | null = null;
    const wp = sm.pts[0];
    let speedTarget = 0;
    if (wp) {
      const dx = wp[0] - sm.pos.x, dz = wp[1] - sm.pos.y;
      const d = Math.hypot(dx, dz);
      if (d < 0.05) { sm.pos.set(wp[0], wp[1]); sm.pts.shift(); }
      else {
        speedTarget = sm.pts.length === 1 ? clamp(d * 2.6, 0.7, walkSpeed) : walkSpeed;
        sm.speed += (speedTarget - sm.speed) * Math.min(1, dt * 7);
        if (sm.speed < 0.5) sm.speed = 0.5;
        const step = Math.min(d, sm.speed * dt);
        sm.pos.x += (dx / d) * step; sm.pos.y += (dz / d) * step;
        sm.stride += sm.speed * dt * 3.6;
        walking = true; moveYaw = Math.atan2(dx, dz);
      }
    }
    if (!walking) sm.speed = 0;

    const far = ((state.camera.position.x - sm.pos.x) ** 2 + (state.camera.position.z - sm.pos.y) ** 2) > FAR_D2;
    const atZone = place.startsWith("cafe:") ? "cafe" : place.startsWith("meeting:") ? "meeting" : place.startsWith("appr:") ? "appr" : "";
    const mode = walking ? "walk"
      : atZone === "cafe" ? "stand:cafe"
      : atZone === "meeting" ? (meetSit ? "seat:meeting" : "stand:idle")
      : atZone === "appr" ? (st === "awaiting_approval" ? "stand:awaiting_approval" : "stand:idle")
      : place === "seat" ? `seat:${st}` : `stand:${visit ? "talking" : st}`;

    // --- gestures: event reactions (selection, approvals, delegation, user messages) and idle fidgets ---
    const standing = place !== "seat" && !(atZone === "meeting" && meetSit);
    const canTurn = standing && face === null;
    if (!reduce && !far) {
      if (selected && !sm.wasSel) {
        // greets whoever just opened them: face the camera when standing
        const c = state.camera.position;
        startGesture(sm, "wave", Math.atan2(c.x - sm.pos.x, c.z - sm.pos.y), canTurn, reduce || walking);
      }
      if (sm.linkSrc !== S.links) {
        sm.linkSrc = S.links;
        for (let i = S.links.length - 1; i >= 0 && S.links[i].ts > sm.linkTs; i--) {
          const l = S.links[i];
          const other = l.from === id ? l.to : l.from;
          if (l.kind === "delegation" && (l.from === id || l.to === id)) {
            let aw: number | null = null;
            if (other === "user") aw = Math.atan2(USER_POS[0] - sm.pos.x, USER_POS[2] - sm.pos.y);
            else { const h = feetPos.get(other); if (h) aw = Math.atan2(h.x - sm.pos.x, h.z - sm.pos.y); }
            if (aw !== null) startGesture(sm, l.from === id ? "point" : "lookAt", aw, canTurn, reduce || walking);
          } else if (l.from === "user" && l.to === id && !l.chat) startGesture(sm, "nod", null, canTurn, reduce || walking);
        }
        if (S.links.length) sm.linkTs = Math.max(sm.linkTs, S.links[S.links.length - 1].ts);
      }
      // team debate (B5): at each new turn the listeners look at the speaker and sometimes nod; the speaker
      // gestures toward the table. One string compare per frame; nothing at all with reduced motion or far away.
      const deb = sig.debate;
      if (deb && atZone === "meeting" && !walking && deb.speaker && deb.seats.includes(id)) {
        const turnKey = `${deb.id}:${deb.turn}`;
        if (sm.debTurn !== turnKey) {
          sm.debTurn = turnKey;
          if (deb.speaker !== id) {
            const h = feetPos.get(deb.speaker);
            if (sm.rng() < 0.35) startGesture(sm, "nod", null, false, false);
            else if (h) startGesture(sm, "lookAt", Math.atan2(h.x - sm.pos.x, h.z - sm.pos.y), false, false);
          } else if (sm.rng() < 0.6) {
            const mc = meetingFocus();
            startGesture(sm, "point", Math.atan2(mc[0] - sm.pos.x, mc[1] - sm.pos.y), false, false);
          }
        }
      }
      if (sm.apprSrc !== S.approvals) {
        sm.apprSrc = S.approvals;
        for (const a of Object.values(S.approvals)) {
          if (a.agent_id !== id || a.status === "pending" || sm.seenAppr.has(a.id)) continue;
          sm.seenAppr.add(a.id);
          const at = a.resolved_at ? Date.parse(a.resolved_at) : NaN;
          if (!Number.isNaN(at) && Math.abs(now - at) < 15000) startGesture(sm, a.status === "approved" ? "nod" : "headShake", null, canTurn, reduce || walking);
        }
      }
    }
    sm.wasSel = selected;
    if (reduce || walking) sm.gKind = null;
    else if (sm.gKind && sm.t - sm.gStart >= sm.gDur) sm.gKind = null;
    if (!sm.gKind && !reduce && !walking && !far && sm.t >= sm.nextFid) {
      const k = pickFidget(mode, sm.rng());
      if (k) startGesture(sm, k, null, canTurn, reduce || walking);
      sm.nextFid = sm.t + fidgetDelay(mode, sm.rng()) / mo.fidget;
    }
    const gu = sm.gKind ? (sm.t - sm.gStart) / sm.gDur : 0;

    // --- orientation: smooth turn toward walking direction / conversation partner / greeting target ---
    let targetYaw: number;
    if (moveYaw !== null) targetYaw = moveYaw;
    else if (place === "seat") targetYaw = Math.PI;
    else if (face !== null) targetYaw = face;
    else if (sm.t < sm.turnUntil) targetYaw = sm.turnYaw;
    else targetYaw = 0.35;
    const dyaw = wrap(targetYaw - sm.yaw);
    sm.yaw += dyaw * Math.min(1, dt * (walking ? 9 : 5) * mo.turn);
    sm.turn += (clamp(dyaw, -1, 1) - sm.turn) * Math.min(1, dt * 6); // lean into the turn

    // --- pose: base target + gesture layer, blended with easing ---
    if (mode !== sm.mode) { sm.mode = mode; sm.blend = 0; }
    sm.blend = Math.min(1, sm.blend + dt / 0.45);
    const target = computePose(sm.target, mode, reduce ? 0 : sm.t, sm.phase, sm.rate, sm.stride, sm.speed / WALK_SPEED);
    if (walking) target.torsoZ += -sm.turn * 0.12;
    stylePose(target, mo, walking, mode.startsWith("seat"), reduce ? 0 : sm.t, sm.phase, sm.stride, mode);
    if (sm.gKind) {
      const aim = sm.hasAim ? wrap(sm.aimWorld - sm.yaw) : (sm.gKind === "wave" ? (place === "seat" ? 0.6 : 0) : 0);
      applyGesture(target, sm.gKind, gu, sm.t, aim);
    }
    const k = Math.min(1, dt * (walking ? 14 : 8) * (0.4 + 0.6 * smooth(sm.blend)));
    const c = sm.pose;
    if (mo.spring && !reduce) {
      // Maqueta: every joint follows its pose through a lightly under-damped spring (a little anticipation and follow-through,
      // never a jitter). Sub-steps keep it stable on a slow frame.
      const sdt = Math.min(dt, 0.1), steps = Math.max(1, Math.ceil(sdt * 120)), h = sdt / steps, stiff = 150, damp = 2 * Math.sqrt(stiff) * 0.78;
      for (const key of KEYS) {
        let x = c[key], v = sm.vel[key];
        for (let i = 0; i < steps; i++) { v += (stiff * (target[key] - x) - damp * v) * h; x += v * h; }
        c[key] = x; sm.vel[key] = v;
      }
    } else for (const key of KEYS) c[key] += (target[key] - c[key]) * k;

    // --- apply --- (the Pixel style poses in stop-motion: the body only takes a new pose a few times per second)
    root.current.position.set(sm.pos.x, 0, sm.pos.y); // where it stands moves smoothly; only the poses step in Pixel
    if (reduce || stopMotionTick(sm.stopAcc, dt, mo.stopFps)) {
      root.current.rotation.y = mo.stopFps ? Math.round(sm.yaw / (Math.PI / 4)) * (Math.PI / 4) : sm.yaw; // sprites face 8 directions
      pelvis.current.position.y = c.pelvisY;
      torso.current.rotation.set(c.torsoX, c.torsoY, c.torsoZ);
      head.current.rotation.set(c.headX, c.headY, c.headZ);
      lSh.current.rotation.set(c.lShX, 0, c.lShZ); lEl.current.rotation.x = c.lElX;
      rSh.current.rotation.set(c.rShX, 0, -c.rShZ); rEl.current.rotation.x = c.rElX;
      lHip.current.rotation.x = c.lHipX; rHip.current.rotation.x = c.rHipX;
      lKnee.current.rotation.x = c.lKneeX; rKnee.current.rotation.x = c.rKneeX;
    }

    // face details: blink (double-blinks sometimes), tired eyes when blocked, wider smile when done
    const talking = st === "talking" || (!reduce && sig.debate?.speaker === id && atZone === "meeting");
    const eyeOpen = st === "blocked" ? 0.6 : 1;
    mouth.current.scale.y = talking ? 0.5 + Math.abs(Math.sin(sm.t * 13)) * 1.2 : st === "completed" ? 0.7 : st === "error" ? 0.9 : 0.45;
    mouth.current.scale.x = st === "completed" ? 2.3 : st === "error" ? 1.0 : 1.6;
    // eyebrows follow the mood: lifted when done, drawn together and down when blocked or failing
    const browLift = st === "completed" ? 0.012 : st === "blocked" || st === "error" ? -0.004 : st === "awaiting_approval" ? 0.008 : 0;
    const browTilt = st === "blocked" || st === "error" ? 0.28 : st === "thinking" ? -0.1 : 0;
    brows.current.position.y += (browLift - brows.current.position.y) * Math.min(1, dt * 8);
    brows.current.children.forEach((b, i) => { const t = (i ? -1 : 1) * browTilt; b.rotation.z += (t + (i ? 0.05 : -0.05) - b.rotation.z) * Math.min(1, dt * 8); });
    if (reduce) eyes.current.scale.y = eyeOpen;
    else if (sm.t > sm.blinkAt) {
      eyes.current.scale.y = 0.1;
      if (sm.t > sm.blinkAt + 0.12) {
        eyes.current.scale.y = eyeOpen;
        sm.blinkAt = sm.rng() < 0.2 ? sm.t + 0.15 : sm.t + blinkDelay(mode, sm.rng());
      }
    } else eyes.current.scale.y = eyeOpen;
    const prop = propFor(sm.gKind, gu);
    mug.current.visible = prop === 1 || (!walking && holdsMug(mode)); phone.current.visible = prop === 2;
    docRef.current.visible = st === "reviewing" && !walking;
    dots.current.visible = st === "thinking" && !walking;
    if (dots.current.visible) dots.current.children.forEach((m, i) => { m.position.y = Math.sin(sm.t * 4 + i * 0.9) * 0.04; (m as THREE.Mesh).scale.setScalar(0.8 + 0.25 * Math.sin(sm.t * 4 + i * 0.9)); });
    checkG.current.visible = st === "completed" && !walking;
    alertG.current.visible = (st === "blocked" || st === "error") && !walking && atZone !== "cafe";
    warnG.current.visible = st === "awaiting_approval" && !walking;
    const bob = reduce ? 0 : Math.sin(sm.t * 3) * 0.03;
    icoWrap.current.position.y = (c.pelvisY + 0.87) * BODY_SCALE + 0.28 + bob;
    // rebote suave (squash & stretch) cuando cambia el estado real del agente
    if (sm.prev !== st) { if (sm.prev) sm.pop = 1; sm.prev = st; }
    sm.pop = reduce ? 0 : Math.max(0, sm.pop - dt * 1.4);
    const sq = Math.sin((1 - sm.pop) * Math.PI * 3) * sm.pop * 0.09;
    // style: clay / cartoon squash and stretch, the cartoon smear along the run, flat paper cut-outs (all 1 in classic)
    const [qx, qy] = reduce ? [1, 1] : bodySquash(mo, walking, sm.t, sm.phase, sm.stride, mode);
    const smear = walking && mo.smear && !reduce ? 1 + 0.14 * mo.smear * Math.min(1, sm.speed / walkSpeed) : 1;
    body.current.scale.set(BODY_SCALE * (1 - sq * 0.6) * qx, BODY_SCALE * (1 + sq) * qy / Math.sqrt(smear), BODY_SCALE * (1 - sq * 0.6) * mo.depth * qx * smear);
    ringRef.current.visible = selected;

    // registry (head + feet world positions)
    let h = headPos.get(id); if (!h) { h = new THREE.Vector3(); headPos.set(id, h); }
    h.set(sm.pos.x, (c.pelvisY + 0.58) * BODY_SCALE, sm.pos.y);
    let f = feetPos.get(id); if (!f) { f = new THREE.Vector3(); feetPos.set(id, f); }
    f.set(sm.pos.x, 0, sm.pos.y);
  });

  const f = meta.female;
  const dark = "#4a3626";
  return (
    <group ref={root} userData={{ noStuds: true, figure: true }}>
      <mesh rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.025, 0]}>
        <circleGeometry args={[0.5, 24]} />
        <meshBasicMaterial map={blobTexture()} transparent opacity={0.55} depthWrite={false} toneMapped={false} />
      </mesh>
      <mesh ref={ringRef} rotation={[-Math.PI / 2, 0, 0]} position={[0, 0.03, 0]} visible={false}>
        <ringGeometry args={[0.62, 0.74, 40]} />
        <meshBasicMaterial color={meta.color} transparent opacity={0.95} />
      </mesh>
      {/* click target */}
      <mesh
        position={[0, 0.8, 0]}
        onClick={(e) => { e.stopPropagation(); select(id); }}
        onPointerOver={() => { document.body.style.cursor = "pointer"; }}
        onPointerOut={() => { document.body.style.cursor = ""; }}
      >
        <cylinderGeometry args={[0.5, 0.5, 1.6, 8]} />
        <meshBasicMaterial transparent opacity={0} depthWrite={false} />
      </mesh>

      <group ref={body} scale={BODY_SCALE}>
      <group ref={pelvis}>
        <mesh castShadow position={[0, -0.02, 0]} scale={[(f ? 1.0 : 1.08) * bp.torsoW, 1, bp.torsoW]}><sphereGeometry args={[0.19, 16, 12]} /><meshStandardMaterial color={pants} roughness={0.85} /></mesh>

        {/* piernas cortas y redondas */}
        {([[0.1, lHip, lKnee], [-0.1, rHip, rKnee]] as const).map(([x, hipRef, kneeRef], i) => (
          <group key={i} ref={hipRef} position={[x * bp.torsoW, -0.02, 0]} scale={[bp.limb, 1, bp.limb]}>
            {/* round joints hide the seam between the stacked limb pieces: the leg reads as one soft limb */}
            <mesh position={[0, 0, 0]}><sphereGeometry args={[0.085, 12, 10]} /><meshStandardMaterial color={pants} roughness={0.85} /></mesh>
            <mesh castShadow position={[0, -0.1, 0]}><capsuleGeometry args={[0.085, 0.06, 4, 10]} /><meshStandardMaterial color={pants} roughness={0.85} /></mesh>
            <group ref={kneeRef} position={[0, -0.2, 0]}>
              <mesh position={[0, 0, 0]}><sphereGeometry args={[0.076, 12, 10]} /><meshStandardMaterial color={pants} roughness={0.85} /></mesh>
              <mesh castShadow position={[0, -0.06, 0]}><capsuleGeometry args={[0.075, 0.03, 4, 10]} /><meshStandardMaterial color={pants} roughness={0.85} /></mesh>
              <mesh castShadow position={[0, -0.12, 0.04]} scale={[1, 0.7, 1.5]}><sphereGeometry args={[0.09, 12, 10]} /><meshStandardMaterial color={shoe} roughness={0.6} /></mesh>
              {/* darker sole and a lighter toe cap: the shoe stops being a plain ball */}
              <mesh position={[0, -0.168, 0.042]} scale={[1.04, 0.26, 1.5]}><sphereGeometry args={[0.09, 12, 8]} /><meshStandardMaterial color="#3f2c21" roughness={0.9} /></mesh>
              <mesh position={[0, -0.13, 0.118]} scale={[1, 0.65, 0.8]}><sphereGeometry args={[0.052, 10, 8]} /><meshStandardMaterial color="#8c6448" roughness={0.55} /></mesh>
            </group>
          </group>
        ))}

        {/* torso */}
        <group ref={torso}>
          <mesh castShadow position={[0, 0.16 * bp.torsoH, 0]} scale={[(f ? 1.0 : 1.08) * bp.torsoW, bp.torsoH, 0.9 * bp.torsoW]}>
            <capsuleGeometry args={[0.2, 0.04, 6, 14]} />
            <meshStandardMaterial color={blazer} roughness={0.8} />
          </mesh>
          {showShirt && <mesh position={[0, 0.14, 0.165]} scale={[1, 1.25, 0.3]}><sphereGeometry args={[0.1, 12, 10]} /><meshStandardMaterial color={outfit.shirt} roughness={0.9} /></mesh>}
          <OutfitWear o={outfit} fallback={meta.color} />
          {/* neck: hides the gap between the head and the collar */}
          <mesh position={[0, 0.33 * bp.torsoH, 0]}><cylinderGeometry args={[0.05, 0.06, 0.07, 12]} /><meshStandardMaterial color={skin} roughness={0.8} /></mesh>
          {meta.tie && outfit.style === "blazer" && (
            <group position={[0, 0.3, 0.19]}>
              <mesh><sphereGeometry args={[0.03, 8, 8]} /><meshStandardMaterial color={blazer} /></mesh>
              <mesh position={[0.05, 0, 0]} scale={[1.4, 1, 0.6]}><sphereGeometry args={[0.04, 8, 8]} /><meshStandardMaterial color={blazer} /></mesh>
              <mesh position={[-0.05, 0, 0]} scale={[1.4, 1, 0.6]}><sphereGeometry args={[0.04, 8, 8]} /><meshStandardMaterial color={blazer} /></mesh>
            </group>
          )}
          {meta.accessory === "lanyard" && (
            <>
              <mesh position={[0, 0.27, 0.19]}><boxGeometry args={[0.025, 0.2, 0.01]} /><meshStandardMaterial color={meta.color} /></mesh>
              <mesh position={[0, 0.13, 0.19]}><boxGeometry args={[0.1, 0.12, 0.012]} /><meshStandardMaterial color="#ffffff" /></mesh>
            </>
          )}

          {/* brazos redondos */}
          {([[0.24, lSh, lEl], [-0.24, rSh, rEl]] as const).map(([x, shRef, elRef], i) => (
            <group key={i} ref={shRef} position={[x * bp.torsoW, 0.28 * bp.torsoH, 0]} scale={[bp.limb, 1, bp.limb]}>
              <mesh position={[0, 0, 0]}><sphereGeometry args={[0.072, 12, 10]} /><meshStandardMaterial color={sleeve} roughness={0.8} /></mesh>
              <mesh castShadow position={[0, -0.1, 0]}><capsuleGeometry args={[0.07, 0.1, 4, 10]} /><meshStandardMaterial color={sleeve} roughness={0.8} /></mesh>
              <group ref={elRef} position={[0, -0.2, 0]}>
                <mesh position={[0, 0, 0]}><sphereGeometry args={[0.064, 12, 10]} /><meshStandardMaterial color={sleeve} roughness={0.8} /></mesh>
                <mesh castShadow position={[0, -0.1, 0]}><capsuleGeometry args={[0.062, 0.06, 4, 10]} /><meshStandardMaterial color={sleeve} roughness={0.8} /></mesh>
                {/* shirt cuff and a thumb: the hand reads as a hand without losing its round shape */}
                <mesh position={[0, -0.166, 0]} rotation={[Math.PI / 2, 0, 0]}><torusGeometry args={[0.066, 0.013, 8, 18]} /><meshStandardMaterial color="#fffaf0" roughness={0.9} /></mesh>
                <mesh castShadow position={[0, -0.215, 0]}><sphereGeometry args={[0.075, 12, 10]} /><meshStandardMaterial color={skin} roughness={0.8} /></mesh>
                <mesh position={[x > 0 ? -0.062 : 0.062, -0.2, 0.038]} scale={[0.8, 1.15, 0.9]}><sphereGeometry args={[0.032, 10, 8]} /><meshStandardMaterial color={skin} roughness={0.8} /></mesh>
                {i === 1 && (
                  <group ref={mug} position={[0, -0.27, 0.07]} visible={false}>
                    <mesh><cylinderGeometry args={[0.05, 0.043, 0.1, 12]} /><meshStandardMaterial color="#f4efe6" roughness={0.6} /></mesh>
                    <mesh position={[0, 0.045, 0]}><cylinderGeometry args={[0.042, 0.042, 0.012, 12]} /><meshStandardMaterial color="#5a3a24" /></mesh>
                    <mesh position={[0.06, 0, 0]} rotation={[0, 0, Math.PI / 2]}><torusGeometry args={[0.025, 0.007, 6, 10]} /><meshStandardMaterial color="#f4efe6" /></mesh>
                  </group>
                )}
                {i === 1 && (
                  <mesh ref={phone} position={[0, -0.28, 0.07]} rotation={[0.2, 0, 0]} visible={false}>
                    <boxGeometry args={[0.07, 0.13, 0.012]} /><meshStandardMaterial color="#22262e" emissive="#3a6ea5" emissiveIntensity={0.5} />
                  </mesh>
                )}
                {i === 1 && (
                  <mesh ref={docRef} position={[0.06, -0.26, 0.12]} rotation={[0.3, 0, 0.1]} visible={false}>
                    <boxGeometry args={[0.22, 0.28, 0.015]} />
                    <meshStandardMaterial color="#ffffff" emissive="#f5e9d0" emissiveIntensity={0.3} />
                  </mesh>
                )}
              </group>
            </group>
          ))}

          {/* cabeza grande */}
          <group ref={head} position={[0, 0.32 * bp.torsoH, 0]} scale={1.75 * bp.head}>
            <mesh castShadow position={[0, 0.15, 0]} userData={{ brick: "cyl" }}><sphereGeometry args={[0.165, 24, 18]} /><meshStandardMaterial color={skin} roughness={0.75} /></mesh>
            <group ref={eyes} position={[0, 0.17, 0]}>
              <mesh position={[0.058, 0, 0.145]} scale={[1, 1.35, 0.5]}><sphereGeometry args={[0.022, 10, 8]} /><meshBasicMaterial color={dark} /></mesh>
              <mesh position={[-0.058, 0, 0.145]} scale={[1, 1.35, 0.5]}><sphereGeometry args={[0.022, 10, 8]} /><meshBasicMaterial color={dark} /></mesh>
              {/* catchlights: a tiny highlight makes the eyes look alive */}
              <mesh position={[0.065, 0.012, 0.159]}><sphereGeometry args={[0.0075, 8, 6]} /><meshBasicMaterial color="#ffffff" /></mesh>
              <mesh position={[-0.051, 0.012, 0.159]}><sphereGeometry args={[0.0075, 8, 6]} /><meshBasicMaterial color="#ffffff" /></mesh>
            </group>
            <group ref={brows}>
              <mesh position={[0.058, 0.208, 0.15]} rotation={[0.2, 0, -0.05]} scale={[1.7, 0.5, 0.6]}><capsuleGeometry args={[0.011, 0.02, 4, 6]} /><meshStandardMaterial color={hair} roughness={0.9} /></mesh>
              <mesh position={[-0.058, 0.208, 0.15]} rotation={[0.2, 0, 0.05]} scale={[1.7, 0.5, 0.6]}><capsuleGeometry args={[0.011, 0.02, 4, 6]} /><meshStandardMaterial color={hair} roughness={0.9} /></mesh>
            </group>
            <mesh position={[0, 0.128, 0.162]} scale={[1, 0.85, 0.8]}><sphereGeometry args={[0.019, 10, 8]} /><meshStandardMaterial color={noseCol} roughness={0.8} /></mesh>
            <mesh position={[0.163, 0.145, -0.005]} scale={[0.45, 1, 0.8]}><sphereGeometry args={[0.04, 10, 8]} /><meshStandardMaterial color={skin} roughness={0.8} /></mesh>
            <mesh position={[-0.163, 0.145, -0.005]} scale={[0.45, 1, 0.8]}><sphereGeometry args={[0.04, 10, 8]} /><meshStandardMaterial color={skin} roughness={0.8} /></mesh>
            <mesh position={[0.1, 0.1, 0.12]} scale={[1.2, 0.8, 0.4]}><sphereGeometry args={[0.025, 8, 6]} /><meshBasicMaterial color="#ff9fa8" transparent opacity={0.65} /></mesh>
            <mesh position={[-0.1, 0.1, 0.12]} scale={[1.2, 0.8, 0.4]}><sphereGeometry args={[0.025, 8, 6]} /><meshBasicMaterial color="#ff9fa8" transparent opacity={0.65} /></mesh>
            <mesh ref={mouth} position={[0, 0.095, 0.155]} scale={[1.6, 0.45, 0.5]}><sphereGeometry args={[0.02, 10, 8]} /><meshBasicMaterial color="#8a3b3b" /></mesh>
            <Hair style={meta.hairStyle} color={hair} />
            <Accessory kind={suppressesAccessory(worn, meta.accessory) ? "none" : meta.accessory} color={meta.color} />
            <HeadWear worn={worn} />
          </group>
          <BodyWear worn={worn} />
          <Buddy worn={worn} />
        </group>
      </group>
      </group>

      {/* glifos de estado */}
      <group ref={icoWrap}>
        <group ref={dots}>
          {[-0.14, 0, 0.14].map((x, i) => (
            <mesh key={i} position={[x, 0, 0]}><sphereGeometry args={[0.055, 12, 10]} /><meshStandardMaterial color="#d6c6ff" emissive="#b49bff" emissiveIntensity={0.6} /></mesh>
          ))}
        </group>
        <group ref={checkG} visible={false}><Ico kind="check" /></group>
        <group ref={alertG} visible={false}><Ico kind="alert" /></group>
        <group ref={warnG} visible={false}><Ico kind="warn" /></group>
      </group>
    </group>
  );
}

let _blob: THREE.CanvasTexture | null = null;
/** Sombra circular suave bajo cada personaje (textura radial generada en canvas). */
function blobTexture() {
  if (_blob) return _blob;
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const g = c.getContext("2d")!;
  const gr = g.createRadialGradient(32, 32, 2, 32, 32, 32);
  gr.addColorStop(0, "rgba(90,60,30,0.9)"); gr.addColorStop(1, "rgba(90,60,30,0)");
  g.fillStyle = gr; g.fillRect(0, 0, 64, 64);
  _blob = new THREE.CanvasTexture(c);
  return _blob;
}

function Blob({ p, s, children }: { p: [number, number, number]; s: [number, number, number]; children: React.ReactNode }) {
  return <mesh castShadow position={p} scale={s}><sphereGeometry args={[0.5, 14, 12]} />{children}</mesh>;
}

function Hair({ style, color }: { style: string; color: string }) {
  if (style === "bald") return null;
  const m = <meshStandardMaterial color={color} roughness={0.9} />;
  return (
    <group position={[0, 0.15, 0]}>
      <mesh castShadow rotation={[-0.35, 0, 0]} position={[0, 0.02, -0.01]}>
        <sphereGeometry args={[0.178, 20, 14, 0, Math.PI * 2, 0, Math.PI * 0.52]} />
        {m}
      </mesh>
      {style === "long" && (
        <>
          <Blob p={[0, -0.09, -0.09]} s={[0.34, 0.4, 0.14]}>{m}</Blob>
          <Blob p={[0.15, -0.04, -0.02]} s={[0.07, 0.26, 0.2]}>{m}</Blob>
          <Blob p={[-0.15, -0.04, -0.02]} s={[0.07, 0.26, 0.2]}>{m}</Blob>
        </>
      )}
      {style === "bob" && (
        <>
          <Blob p={[0, -0.04, -0.07]} s={[0.36, 0.26, 0.18]}>{m}</Blob>
          <Blob p={[0.16, -0.04, 0.0]} s={[0.07, 0.22, 0.2]}>{m}</Blob>
          <Blob p={[-0.16, -0.04, 0.0]} s={[0.07, 0.22, 0.2]}>{m}</Blob>
        </>
      )}
      {style === "bun" && (
        <>
          <mesh castShadow position={[0, 0.2, -0.08]}><sphereGeometry args={[0.08, 12, 10]} />{m}</mesh>
          <Blob p={[0, -0.02, -0.11]} s={[0.32, 0.22, 0.1]}>{m}</Blob>
        </>
      )}
      {style === "ponytail" && (
        <>
          <mesh castShadow position={[0, 0.0, -0.17]} rotation={[0.5, 0, 0]}><capsuleGeometry args={[0.055, 0.2, 4, 10]} />{m}</mesh>
          <mesh castShadow position={[0, 0.07, -0.14]}><sphereGeometry args={[0.04, 10, 8]} /><meshStandardMaterial color="#5a95e8" /></mesh>
        </>
      )}
      {style === "short" && (
        <Blob p={[0, -0.02, -0.1]} s={[0.33, 0.18, 0.12]}>{m}</Blob>
      )}
    </group>
  );
}

function Accessory({ kind, color }: { kind: string; color: string }) {
  if (kind === "glasses" || kind === "roundglasses") {
    const c = kind === "glasses" ? "#4a3626" : "#d9a84a";
    return (
      <group position={[0, 0.17, 0.155]}>
        {[0.058, -0.058].map((x) => (
          <mesh key={x} position={[x, 0, 0]}><torusGeometry args={[0.04, 0.007, 8, 18]} /><meshStandardMaterial color={c} /></mesh>
        ))}
        <mesh><boxGeometry args={[0.04, 0.008, 0.008]} /><meshStandardMaterial color={c} /></mesh>
      </group>
    );
  }
  if (kind === "headphones") {
    return (
      <group position={[0, 0.15, 0]}>
        <mesh><torusGeometry args={[0.185, 0.016, 8, 24, Math.PI]} /><meshStandardMaterial color="#fffaf0" /></mesh>
        {[0.185, -0.185].map((x) => (
          <mesh key={x} position={[x, 0, 0]} rotation={[0, 0, Math.PI / 2]}><cylinderGeometry args={[0.065, 0.065, 0.05, 16]} /><meshStandardMaterial color={color} /></mesh>
        ))}
      </group>
    );
  }
  if (kind === "headset") {
    return (
      <group position={[0, 0.15, 0]}>
        <mesh><torusGeometry args={[0.185, 0.012, 8, 24, Math.PI]} /><meshStandardMaterial color="#fffaf0" /></mesh>
        <mesh position={[0.185, 0, 0]} rotation={[0, 0, Math.PI / 2]}><cylinderGeometry args={[0.05, 0.05, 0.04, 14]} /><meshStandardMaterial color={color} /></mesh>
        <mesh position={[0.17, -0.1, 0.1]} rotation={[0, 0.5, -0.5]}><boxGeometry args={[0.015, 0.015, 0.14]} /><meshStandardMaterial color="#fffaf0" /></mesh>
        <mesh position={[0.1, -0.13, 0.17]}><sphereGeometry args={[0.02, 8, 6]} /><meshStandardMaterial color={color} /></mesh>
      </group>
    );
  }
  if (kind === "hardhat") {
    return (
      <group position={[0, 0.2, 0]}>
        <mesh castShadow><sphereGeometry args={[0.19, 20, 12, 0, Math.PI * 2, 0, Math.PI * 0.5]} /><meshStandardMaterial color="#ffd04d" roughness={0.6} /></mesh>
        <mesh position={[0, 0.02, 0.12]} scale={[1, 0.3, 1]}><sphereGeometry args={[0.13, 14, 8]} /><meshStandardMaterial color="#ffd04d" roughness={0.6} /></mesh>
        <mesh position={[0, 0.1, 0]}><boxGeometry args={[0.04, 0.03, 0.34]} /><meshStandardMaterial color="#f0b830" /></mesh>
      </group>
    );
  }
  return null;
}
