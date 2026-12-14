"use client";
import type { ConceptId } from "@/lib/conceptRegistry";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { findingKey, findingNote, orderFindings, type Finding, type Tone } from "@/lib/opsitLogic";
import { orgChartApi } from "@/lib/orgChartApi";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";

export const toneCls: Record<Tone, string> = { ok: "bg-accent-soft text-accent", warn: "bg-amber-500/10 text-amber-700", bad: "bg-err/10 text-err", mute: "bg-panel2 text-ink2" };

export function Pill({ tone, children }: { tone: Tone; children: ReactNode }) {
  return <span className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-semibold ${toneCls[tone]}`}>{children}</span>;
}

export function Card({ title, hint, children, testid, help }: { title: string; hint?: string; children: ReactNode; testid?: string; help?: ConceptId }) {
  return (
    <section className="rounded-[10px] border border-line bg-panel p-3" data-testid={testid}>
      <h3 className="text-[13px] font-semibold text-ink">{title}{help && <ConceptHelp id={help} className="ml-1.5" />}</h3>
      {hint && <p className="mt-0.5 text-[12px] text-mute">{hint}</p>}
      <div className="mt-2 grid gap-2">{children}</div>
    </section>
  );
}

/** Loads something once and on demand; shows the plain error with «Reintentar». */
export function useLoad<T>(fn: () => Promise<T>, deps: unknown[]): { data: T | null; err: unknown; reload: () => void; setErr: (e: unknown) => void } {
  const [data, setData] = useState<T | null>(null);
  const [err, setErr] = useState<unknown>(null);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const reload = useCallback(() => { setErr(null); fn().then(setData).catch(setErr); }, deps);
  useEffect(reload, [reload]);
  return { data, err, reload, setErr };
}

export function Loaded<T>({ s, children }: { s: { data: T | null; err: unknown; reload: () => void }; children: (d: T) => ReactNode }) {
  if (!s.data) return s.err ? <ErrorNote err={s.err} onRetry={s.reload} /> : <Loading />;
  return <>{s.err ? <ErrorNote err={s.err} onRetry={s.reload} /> : null}{children(s.data)}</>;
}

export function Findings({ list, labels = {} }: { list: Finding[]; labels?: Record<string, string> }) {
  const { t } = useT();
  if (!list.length) return null;
  return (
    <ul className="grid gap-1" data-testid="oi-findings">
      {orderFindings(list).map((f, i) => (
        <li key={i} className={`rounded-md px-2 py-1 text-[12.5px] ${f.level === "error" ? "bg-err/10 text-err" : f.level === "warn" ? "bg-amber-500/10 text-amber-800" : "bg-panel2 text-ink2"}`}>
          {t(findingKey(f.code))}{findingNote(f, labels)}
        </li>
      ))}
    </ul>
  );
}

export const when = (iso: string | undefined, locale: string): string => (iso ? new Intl.DateTimeFormat(locale, { dateStyle: "medium", timeStyle: "short" }).format(new Date(iso)) : "");
export const dayOf = (iso: string | undefined, locale: string): string => (iso ? new Intl.DateTimeFormat(locale, { dateStyle: "medium" }).format(new Date(iso)) : "");

/** The people of the company, from the org chart (the server still checks every person it is given). */
export function PersonSelect({ value, onChange, label }: { value: string; onChange: (id: string) => void; label: string }) {
  const [people, setPeople] = useState<{ id: string; name: string }[]>([]);
  useEffect(() => {
    orgChartApi.chart().then((c) => {
      const out: { id: string; name: string }[] = [];
      const walk = (ds: typeof c.roots) => ds.forEach((d) => { d.members.forEach((m) => m.kind === "person" && out.push({ id: m.id, name: m.name })); walk(d.children); });
      walk(c.roots); c.unassigned.forEach((m) => m.kind === "person" && out.push({ id: m.id, name: m.name }));
      setPeople(out);
    }).catch(() => setPeople([]));
  }, []);
  return (
    <select className="w-full rounded-lg border border-line-strong bg-panel px-3 py-2 text-sm text-ink outline-none focus:border-accent" value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
      <option value="">{label}</option>
      {people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
    </select>
  );
}
