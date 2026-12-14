"use client";
import type { ConceptId } from "@/lib/conceptRegistry";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { orgChartApi } from "@/lib/orgChartApi";
import { inputCls } from "../org/shared";

export { inputCls };

/** Loads something once and again on demand; `err` goes to <ErrorNote/>. */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const reload = useCallback(() => {
    setErr(null);
    fnRef.current().then(setData).catch((e) => { setErr(e); setData(null); });
  }, []);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(reload, [reload, ...deps]);
  return { data, err, reload, setData };
}

/** Runs an action with a busy flag and an error to show. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const run = useCallback(async <R,>(f: () => Promise<R>): Promise<R | undefined> => {
    setBusy(true); setErr(null);
    try { return await f(); } catch (e) { setErr(e); return undefined; } finally { setBusy(false); }
  }, []);
  return { busy, err, run, clear: () => setErr(null) };
}

export interface PersonOpt { id: string; name: string }

/** The people of the company, for pickers (names only). */
export function usePeople(): PersonOpt[] {
  const [people, setPeople] = useState<PersonOpt[]>([]);
  useEffect(() => {
    orgChartApi.chart().then((c) => {
      const out: PersonOpt[] = [];
      const walk = (ds: typeof c.roots) => ds.forEach((d) => { d.members.forEach((m) => m.kind === "person" && out.push({ id: m.id, name: m.name })); walk(d.children); });
      walk(c.roots); c.unassigned.forEach((m) => m.kind === "person" && out.push({ id: m.id, name: m.name }));
      setPeople(out);
    }).catch(() => setPeople([]));
  }, []);
  return people;
}

export function Field({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <label className="grid gap-1 text-[12.5px] font-semibold text-ink2">
      {label}
      {children}
      {hint && <span className="text-[11.5px] font-normal text-mute">{hint}</span>}
    </label>
  );
}

export function Card({ children, className = "", testid }: { children: ReactNode; className?: string; testid?: string }) {
  return <div data-testid={testid} className={`rounded-[10px] border border-line bg-panel p-3.5 ${className}`}>{children}</div>;
}

const PILL: Record<string, string> = {
  ok: "border-emerald-300 bg-emerald-50 text-emerald-800",
  warn: "border-amber-300 bg-amber-50 text-amber-800",
  bad: "border-red-300 bg-red-50 text-red-700",
  info: "border-accent/30 bg-accent-soft text-accent",
  mute: "border-line bg-panel2 text-ink2",
};
export function Pill({ tone = "mute", children }: { tone?: keyof typeof PILL; children: ReactNode }) {
  return <span className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[11.5px] font-semibold ${PILL[tone]}`}>{children}</span>;
}

export function Empty({ children }: { children: ReactNode }) {
  return <p className="rounded-[10px] border border-dashed border-line px-4 py-6 text-center text-[13px] text-mute">{children}</p>;
}

export function PanelHead({ title, hint, actions, help }: { title: string; hint?: string; actions?: ReactNode; help?: ConceptId }) {
  return (
    <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <h2 className="text-[15px] font-semibold text-ink">{title}{help && <ConceptHelp id={help} className="ml-1.5" />}</h2>
        {hint && <p className="mt-0.5 max-w-2xl text-[12.5px] text-mute">{hint}</p>}
      </div>
      {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
    </div>
  );
}
