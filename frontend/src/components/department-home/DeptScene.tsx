"use client";
import dynamic from "next/dynamic";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { useOfficeStyle } from "@/lib/officeLayout";
import { useOfficeView } from "@/lib/officeView";
import { useCurrentOfficeStore } from "@/lib/currentOffice";
import { Avatar } from "../chat/ChatThread";

const loading = () => <div className="flex h-full items-center justify-center text-sm font-medium text-mute">…</div>;
// The same scenes the office uses (every design kept): they are loaded only when this card scrolls into view.
const OfficeScene = dynamic(() => import("../office/OfficeScene"), { ssr: false, loading });
const OfficeFlatScene = dynamic(() => import("../office/flat/OfficeFlatScene"), { ssr: false, loading });
const OfficeStudioScene = dynamic(() => import("../office/studio/OfficeStudioScene"), { ssr: false, loading });

function Stage() {
  const style = useOfficeStyle();
  if (style === "flat") return <OfficeFlatScene />;
  if (style === "studio") return <OfficeStudioScene />;
  return <OfficeScene />;
}

function hasWebgl(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") || c.getContext("webgl"));
  } catch { return false; }
}

/** The 3D office of this department in a small card (about 380 × 190). It points the scene at the department while it is on
 *  screen and puts the person's own choice back when it leaves. Without the 3D (turned off, or no graphics support) a quiet
 *  picture of who is in the office takes its place. Click opens the whole office. */
export function DeptScene({ officeId, name, agentIds }: { officeId: string; name: string; agentIds: string[] }) {
  const { t } = useT();
  const router = useRouter();
  const { view, ready } = useOfficeView();
  const host = useRef<HTMLDivElement>(null);
  const [seen, setSeen] = useState(false);
  const [gl, setGl] = useState(true);
  const keep = useRef(false);

  useEffect(() => { setGl(hasWebgl()); }, []);
  useEffect(() => {
    const el = host.current;
    if (!el) return;
    if (typeof IntersectionObserver === "undefined") { setSeen(true); return; }
    const io = new IntersectionObserver((es) => { if (es.some((e) => e.isIntersecting)) { setSeen(true); io.disconnect(); } }, { rootMargin: "120px" });
    io.observe(el);
    return () => io.disconnect();
  }, []);

  const live = ready && view === "3d" && gl && seen;
  useEffect(() => {
    if (!live) return;
    const cur = useCurrentOfficeStore.getState();
    const before = cur.stored;
    cur.choose(officeId);
    keep.current = false;
    return () => { if (!keep.current) useCurrentOfficeStore.getState().choose(before); };
  }, [live, officeId]);

  const open = () => { keep.current = true; router.push("/office"); };

  return (
    <div ref={host} data-testid="dept-scene" className="relative isolate h-[190px] w-full overflow-hidden rounded-[10px] border border-line bg-panel2 sm:w-[380px]">
      {live ? <Stage /> : <Static agentIds={agentIds} name={name} />}
      <button type="button" onClick={open} aria-label={t("dh.scene.open", { name })} data-testid="dept-scene-open"
        className="absolute inset-0 z-10 flex items-end justify-end rounded-[10px] bg-transparent p-2 outline-none focus-visible:ring-2 focus-visible:ring-accent">
        <span className="rounded-full border border-line bg-panel/95 px-2.5 py-1 text-[11.5px] font-semibold text-accent shadow-soft">{t("dh.scene.openShort")}</span>
      </button>
    </div>
  );
}

const BUSY = new Set(["working", "thinking", "talking", "reviewing"]);

/** The card without the 3D: the department's agents with a dot that says whether they are working. */
function Static({ agentIds, name }: { agentIds: string[]; name: string }) {
  const { t } = useT();
  const agents = useStore((s) => s.agents);
  const shown = agentIds.slice(0, 6);
  return (
    <div className="flex h-full flex-col justify-between p-3">
      <p className="truncate text-[12.5px] font-semibold text-ink">{name}</p>
      {shown.length === 0 ? <p className="text-[12.5px] text-mute">{t("dh.scene.empty")}</p> : (
        <ul className="flex flex-wrap gap-x-4 gap-y-2">
          {shown.map((id) => (
            <li key={id} className="flex min-w-0 items-center gap-2">
              <Avatar id={id} size={26} />
              <span className="min-w-0">
                <span className="block max-w-[96px] truncate text-[12px] font-semibold text-ink">{agents[id]?.name ?? id}</span>
                <span className="flex items-center gap-1 text-[11px] text-mute">
                  <span aria-hidden className={`h-1.5 w-1.5 rounded-full ${BUSY.has(agents[id]?.state ?? "") ? "bg-emerald-500" : "bg-line-strong"}`} />
                  {t(BUSY.has(agents[id]?.state ?? "") ? "dh.scene.working" : "dh.scene.idle")}
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
      <span aria-hidden className="h-4" />
    </div>
  );
}
