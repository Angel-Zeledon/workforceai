"use client";
import { useEffect, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { accessBadge, kindKey, showKind, ymd, type Profile, type Tone } from "@/lib/structureLogic";

export const field = "w-full rounded-lg border border-line-strong bg-panel px-3 py-2 text-[13px] text-ink";
const TONE: Record<Tone, string> = { ok: "bg-ok/10 text-ok", warn: "bg-warn/10 text-warn", err: "bg-err/10 text-err", mute: "bg-panel2 text-ink2" };

/** Today as "2026-12-09" (re-read when the tab comes back, so a screen left open overnight does not validate against yesterday). */
export function useToday(): string {
  const [d, setD] = useState(() => ymd(new Date()));
  useEffect(() => {
    const f = () => setD(ymd(new Date()));
    window.addEventListener("focus", f);
    return () => window.removeEventListener("focus", f);
  }, []);
  return d;
}

/** «Contratista» for who is not a plain employee; nothing for an employee. */
export function KindChip({ p }: { p: Pick<Profile, "kind"> | null | undefined }) {
  const { t } = useT();
  if (!p || !showKind(p)) return null;
  return <span data-testid="kind-chip" className="rounded-full bg-accent/10 px-2 py-0.5 text-[11px] font-semibold text-accent">{t(kindKey(p.kind))}</span>;
}

/** «Acceso hasta 31 mar 2027»: warns in the last week, says «Acceso terminado» after. */
export function AccessBadge({ p }: { p: Pick<Profile, "kind" | "ends_at" | "days_left" | "ended"> | null | undefined }) {
  const { t } = useT();
  const b = accessBadge(p);
  if (!b) return null;
  return <span data-testid="access-badge" data-tone={b.tone} className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${TONE[b.tone]}`}>{t(b.key, b.vars)}</span>;
}

export function Labeled({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block min-w-0 text-[12px] font-medium text-ink2">
      <span className="mb-1 block">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-[11px] font-normal text-mute">{hint}</span>}
    </label>
  );
}

export function TabBar<T extends string>({ tabs, tab, set, id }: { tabs: { id: T; label: string; n?: number }[]; tab: T; set: (t: T) => void; id: string }) {
  return (
    <div role="tablist" className="mb-3 flex flex-wrap gap-1.5">
      {tabs.map((x) => (
        <button key={x.id} role="tab" aria-selected={tab === x.id} data-testid={`${id}-tab-${x.id}`} onClick={() => set(x.id)}
          className={`min-h-10 rounded-full border px-3 text-[12.5px] font-medium sm:min-h-8 ${tab === x.id ? "border-accent bg-accent/10 text-accent" : "border-line-strong bg-panel text-ink2 hover:bg-panel2"}`}>
          {x.label}{x.n ? ` (${x.n})` : ""}
        </button>
      ))}
    </div>
  );
}
