"use client";
import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { usePreferences } from "@/lib/preferences";
import { useCurrentOfficeStore } from "@/lib/currentOffice";
import { ALL_OFFICES } from "@/lib/currentOfficeLogic";
import { departmentPath } from "@/lib/navLogic";
import { Avatar } from "../chat/ChatThread";
import { AgentMark } from "../brand/AgentMark";

// The real 3D office of the department, loaded only when this component shows it (never in the first bundle).
const OfficeScene = dynamic(() => import("../office/OfficeScene"), { ssr: false, loading: () => <div className="h-full w-full bg-panel2" /> });

/** Whether this browser can draw WebGL at all (a context is asked for once, on a throwaway canvas). */
export function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch { return false; }
}

type Mode = "wait" | "3d" | "static";

/**
 * The empty state of the chat shows the person's own department as the office in 3D (small, not interactive). Without
 * WebGL, or when they asked for reduced motion, a still card with the department and its agents takes its place.
 */
export function DeptOffice() {
  const { t } = useT();
  const reduceSetting = usePreferences((s) => s.prefs.reduceMotion);
  const offices = useCurrentOfficeStore((s) => s.offices);
  const stored = useCurrentOfficeStore((s) => s.stored);
  const [mode, setMode] = useState<Mode>("wait");
  useEffect(() => {
    const osReduce = typeof window.matchMedia === "function" && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    // wait for the browser to be idle: the greeting and the composer come first
    const go = () => setMode(!reduceSetting && !osReduce && webglAvailable() ? "3d" : "static");
    const ric = (window as unknown as { requestIdleCallback?: (f: () => void) => number }).requestIdleCallback;
    const h = ric ? ric(go) : window.setTimeout(go, 150);
    return () => { if (!ric) window.clearTimeout(h); };
  }, [reduceSetting]);

  // the office of this person's department (not the whole company's) unless they picked another one on purpose
  const mine = (offices ?? []).filter((o) => !o.general && (o.is_member || o.is_lead) && o.can_enter);
  const home = [...mine].sort((a, b) => (b.depth ?? 1) - (a.depth ?? 1))[0];
  const homeId = home?.id ?? "";
  useEffect(() => {
    if (homeId && stored === ALL_OFFICES) useCurrentOfficeStore.getState().choose(homeId);
  }, [homeId, stored]);

  const label = departmentPath(offices, t("nav.company"));
  const agents = home?.agents ?? (offices ?? []).find((o) => o.general)?.agents ?? [];
  return (
    <div data-testid="dept-office" data-mode={mode} role="img" aria-label={`${t("chat.office.alt")}: ${label}`}
      className="relative h-[220px] w-full max-w-[420px] overflow-hidden rounded-[10px] border border-line bg-panel2">
      {mode === "3d" && <div className="pointer-events-none absolute inset-0" aria-hidden><OfficeScene /></div>}
      {mode !== "3d" && (
        <div data-testid="dept-office-static" className="flex h-full flex-col items-center justify-center gap-3 px-4 text-center">
          <AgentMark size={36} tone="dark" />
          <div className="text-[14px] font-semibold text-ink">{label}</div>
          {agents.length > 0 && (
            <>
              <div className="flex -space-x-1.5">{agents.slice(0, 6).map((id) => <span key={id} className="rounded-md ring-2 ring-panel2"><Avatar id={id} size={26} /></span>)}</div>
              <p className="text-[11.5px] text-mute">{t("chat.office.agents", { count: agents.length })}</p>
            </>
          )}
        </div>
      )}
    </div>
  );
}
