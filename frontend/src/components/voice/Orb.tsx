"use client";
import type { OrbState } from "@/lib/voiceModeLogic";

/** The calm brand-blue orb of the voice mode. It breathes slowly; it never flashes. With reduced motion it only changes size and
 *  brightness between states (the CSS in globals.css turns the animation off). */
export function Orb({ state }: { state: OrbState }) {
  return (
    <span className="vm-orb" data-state={state} aria-hidden="true">
      <span className="vm-orb-ring" />
      <span className="vm-orb-core" />
    </span>
  );
}
