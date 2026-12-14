"use client";
import { countsLine } from "@/lib/counts";
import dynamic from "next/dynamic";
import { useEffect, useRef, useState } from "react";
import { useT } from "@/lib/i18n";
import { go } from "@/lib/navBridge";
import { useOffice3d, useOffice3dReady } from "@/lib/preferences";
import { useOfficeStyle } from "@/lib/officeLayout";
import { useNeedsYou } from "@/lib/needsYou";
import { titleRef } from "@/lib/needsYouLogic";
import { decisionItems, traceHref } from "@/lib/companyHomeLogic";
import type { DirectionRow } from "@/lib/directionLogic";
import { Btn } from "../ui";
import { Icon } from "../icons";

// The real office scenes (the same ones of the office page), loaded only when the card is on screen and 3D is on.
const OfficeScene = dynamic(() => import("../office/OfficeScene"), { ssr: false });
const OfficeFlatScene = dynamic(() => import("../office/flat/OfficeFlatScene"), { ssr: false });
const OfficeStudioScene = dynamic(() => import("../office/studio/OfficeStudioScene"), { ssr: false });

function Scene() {
  const style = useOfficeStyle();
  if (style === "flat") return <OfficeFlatScene />;
  if (style === "studio") return <OfficeStudioScene />;
  return <OfficeScene />;
}

/** True once the element has been on screen (the scene is not loaded before, so the page stays light). */
function useSeen<T extends Element>(): [React.RefObject<T | null>, boolean] {
  const ref = useRef<T>(null);
  const [seen, setSeen] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el || seen) return;
    if (typeof IntersectionObserver === "undefined") { setSeen(true); return; }
    const io = new IntersectionObserver((e) => { if (e.some((x) => x.isIntersecting)) { setSeen(true); io.disconnect(); } });
    io.observe(el);
    return () => io.disconnect();
  }, [seen]);
  return [ref, seen];
}

/** A small view of the whole company: the real 3D office when it is on, otherwise a static plan of the departments. */
function MiniOffice({ rows }: { rows: DirectionRow[] | null }) {
  const { t } = useT();
  const ready = useOffice3dReady();
  const on = useOffice3d();
  const [ref, seen] = useSeen<HTMLDivElement>();
  const agents = rows?.reduce((n, r) => n + r.agents, 0) ?? 0;
  const depts = rows?.length ?? 0;
  return (
    <div ref={ref} data-testid="company-mini-office" data-mode={ready && on ? "3d" : "static"} className="relative h-44 overflow-hidden rounded-[10px] border border-line bg-panel2">
      {ready && on && seen
        ? <div className="pointer-events-none absolute inset-0 isolate"><Scene /></div>
        : (
          <div className="absolute inset-0 flex flex-wrap content-center items-center justify-center gap-2 p-3" aria-hidden>
            {(rows ?? []).slice(0, 12).map((r) => (
              <span key={r.id} className="flex h-9 min-w-[3.5rem] max-w-[6rem] items-center justify-center truncate rounded-[10px] border border-line bg-panel px-2 text-[11px] font-medium text-ink2 shadow-sm">
                {r.general ? t("offices.general") : r.name}
              </span>
            ))}
            {!rows && <Icon name="office" size={28} className="text-mute" />}
          </div>
        )}
      {rows && (
        <p className="pointer-events-none absolute inset-x-0 bottom-0 bg-panel/90 px-3 py-1.5 text-[11.5px] font-medium text-ink2">
          {countsLine(t, [["departments", depts], ["agents", agents]])}
        </p>
      )}
      <button type="button" data-testid="company-open-office" onClick={() => go("/")} aria-label={t("co.side.open")} className="absolute inset-0 rounded-[10px] outline-none focus-visible:ring-2 focus-visible:ring-accent" />
    </div>
  );
}

/** «Para decidir»: what waits for the direction (budget overruns, pilots, wave decisions), each with its way to what happened. */
function Decide({ canTrace }: { canTrace: boolean }) {
  const { t } = useT();
  const result = useNeedsYou((s) => s.result);
  useEffect(() => useNeedsYou.getState().watch(), []);
  const items = result ? decisionItems(result.items) : [];
  return (
    <section data-testid="company-decide" aria-label={t("co.decide.title")}>
      <h2 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-mute">{t("co.decide.title")}</h2>
      {result && items.length === 0 && <p className="text-[12.5px] text-mute">{t("co.decide.none")}</p>}
      <ul className="space-y-2">
        {items.map((it) => {
          const ref = titleRef(it);
          const kindKey = ["overage", "pilot", "quota", "exceptional"].includes(it.kind) ? `co.kind.${it.kind}` : "co.kind.other";
          return (
            <li key={`${it.kind}-${it.id}`} data-testid={`company-decide-${it.kind}`} className="rounded-[10px] border border-line bg-panel p-3">
              <p className="text-[11px] font-semibold uppercase tracking-wide text-accent">{t(kindKey)}</p>
              <p className="mt-0.5 text-[13px] font-medium text-ink">{"text" in ref ? ref.text : t(ref.key)}</p>
              {it.office_name && <p className="text-[12px] text-mute">{it.office_name}</p>}
              <div className="mt-2 flex flex-wrap gap-2">
                <Btn kind="primary" onClick={() => go(it.target)}>{t("co.decide.open")}</Btn>
                {canTrace && <Btn data-testid={`company-decide-trace-${it.id}`} onClick={() => go(traceHref(it.office_name))}>{t("co.trace.cta")}</Btn>}
              </div>
            </li>
          );
        })}
      </ul>
      <button type="button" onClick={() => go("/needs-you")} className="mt-2 text-[12.5px] font-medium text-accent hover:underline">{t("co.decide.all")}</button>
    </section>
  );
}

/** The side card of Empresa: the company in a small office and what to decide. */
export function CompanySideCard({ rows, canTrace }: { rows: DirectionRow[] | null; canTrace: boolean }) {
  const { t } = useT();
  return (
    <aside data-testid="company-side" className="space-y-5 rounded-[10px] border border-line bg-panel p-4">
      <section>
        <h2 className="mb-2 text-[11px] font-semibold uppercase tracking-[0.08em] text-mute">{t("co.side.title")}</h2>
        <MiniOffice rows={rows} />
      </section>
      <Decide canTrace={canTrace} />
    </aside>
  );
}
