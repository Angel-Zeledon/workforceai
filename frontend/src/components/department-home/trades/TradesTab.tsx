"use client";
import type { ConceptId } from "@/lib/conceptRegistry";
import { useCallback, useEffect, useState } from "react";
import { useSearchParams, useRouter } from "next/navigation";
import { useT } from "@/lib/i18n";
import { tradesApi, SUMMARY_PATH } from "@/lib/tradesApi";
import { SECTIONS, resolveSection, tone, type Action, type Field, type Row, type SectionDef, type Trade, type Values } from "@/lib/tradesLogic";
import type { DeptOffice } from "@/lib/departmentHomeLogic";
import type { PersonRef } from "@/lib/officesLogic";
import { btnGhost } from "../../org/shared";
import { useAssistForm } from "@/lib/uiActions/useAssistForm";
import { InspectionCreate, PhotoInput, ScanReview } from "./TradesScreens";
import { Badge, FilePick, Notice, Section, card, field, useRun } from "../sales/shared";

/** The tab of «Mi departamento» for Tesorería, Cumplimiento/Riesgos/Auditoría interna and Calidad y EHS. One panel per
 *  section: what exists, what to do next, and a short form to add. The server decides who sees and who may act (a person who
 *  prepared a payment cannot approve it, an auditor cannot audit their own department); a refusal comes back as a code
 *  that errors.ts writes in plain words. */
export function TradesTab({ trade, office, base, people }: { trade: Trade; office: DeptOffice; base: string; people: PersonRef[] }) {
  const { t } = useT();
  const router = useRouter();
  const search = useSearchParams();
  const key = resolveSection(trade, search?.get("section"));
  const secs = SECTIONS[trade].filter((s) => !s.leader || office.can_manage);
  const def = secs.find((s) => s.key === key) ?? secs[0];
  return (
    <div data-testid={`tr-${trade}`}>
      <Summary trade={trade} office={office.id} />
      <div role="tablist" aria-label={t("tr.sections")} className="wf-hscroll mb-4 flex gap-1.5 overflow-x-auto">
        {secs.map((s) => (
          <button key={s.key} type="button" role="tab" aria-selected={def.key === s.key} data-testid={`tr-tab-${s.key}`}
            onClick={() => router.replace(`${base}?tab=${trade}&section=${s.key}`, { scroll: false })}
            className={`min-h-10 shrink-0 whitespace-nowrap rounded-full border px-3 text-[12.5px] font-medium sm:min-h-8 ${def.key === s.key ? "border-accent bg-accent/10 text-accent" : "border-line-strong bg-panel text-ink2 hover:bg-panel2"}`}>
            {t(`tr.sec.${s.key}`)}
          </button>
        ))}
      </div>
      <Panel key={def.key} def={def} office={office} people={people} />
    </div>
  );
}

function Summary({ trade, office }: { trade: Trade; office: string }) {
  const { t } = useT();
  const [s, setS] = useState<Record<string, unknown>>({});
  useEffect(() => { tradesApi.summary(SUMMARY_PATH[trade], office).then(setS).catch(() => setS({})); }, [trade, office]);
  const entries = Object.entries(s).filter(([, v]) => typeof v === "number") as [string, number][];
  if (!entries.length) return null;
  return (
    <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-4" data-testid="tr-summary">
      {entries.slice(0, 8).map(([k, v]) => (
        <div key={k} className={card}><div className="text-[18px] font-semibold text-ink">{v}</div><div className="text-[11.5px] text-mute">{t(`tr.sum.${k}`) }</div></div>
      ))}
    </div>
  );
}

const label = (t: (k: string) => string, k: string) => t(`tr.f.${k}`);

const TRADE_HELP: Partial<Record<string, ConceptId>> = {
  accounts: "authorityMatrix", batches: "paymentBatches", forecasts: "forecast13", risks: "risksControls", controls: "risksControls",
  ncs: "capa", docs: "sopCurrent",
};

function Panel({ def, office, people }: { def: SectionDef; office: DeptOffice; people: PersonRef[] }) {
  const { t, locale } = useT();
  const [rows, setRows] = useState<Row[] | null>(null);
  const [open, setOpen] = useState(false);
  const { busy, err, setErr, run } = useRun();
  const load = useCallback(() => { tradesApi.list(def.list, office.id, def.listKey).then(setRows).catch((e) => { setRows([]); setErr(e); }); }, [def.list, def.listKey, office.id, setErr]);
  useEffect(load, [load]);
  const show = (r: Row, names: string[]) => names.map((n) => (r[n] == null || r[n] === "" ? "" : String(r[n]))).filter(Boolean);
  return (
    <Section title={t(`tr.sec.${def.key}`)} help={TRADE_HELP[def.key]} hint={t(`tr.hint.${def.key}`)} actions={(def.create || def.custom === "inspections") && <button type="button" className={btnGhost} data-testid="tr-new" onClick={() => setOpen(!open)}>{t("tr.new")}</button>}>
      <Notice err={err} onRetry={load} />
      {open && def.create && (
        <Form assistId={def.key === "incidents" ? "incident-report" : undefined} fields={def.create.fields} people={people} office={office.id} submitLabel={t("tr.save")} busy={busy === "create"}
          onSubmit={(v, done) => run("create", () => tradesApi.post(def.create!.path, def.create!.build(v, office.id)), () => { done(); setOpen(false); load(); })} />
      )}
      {open && def.custom === "inspections" && <InspectionCreate office={office.id} people={people} done={() => { setOpen(false); load(); }} />}
      {def.custom === "scans" && rows && rows.length > 0 ? <ScanReview rows={rows} reload={load} locale={locale} /> : rows === null ? <p className="text-[13px] text-mute">{t("tr.loading")}</p> : rows.length === 0 ? <p className="text-[13px] text-mute" data-testid="tr-empty">{t(`tr.empty.${def.key}`)}</p> : (
        <ul className="grid gap-2">
          {rows.map((r, i) => (
            <li key={String(r.id ?? i)} className={card} data-testid="tr-row">
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-[13.5px] font-medium text-ink">{show(r, def.title).join(" · ") || t("tr.untitled")}</span>
                {def.status && r[def.status] != null && <Badge tone={tone(String(r[def.status]))}>{t(`tr.s.${String(r[def.status])}`)}</Badge>}
              </div>
              <div className="mt-0.5 text-[12px] text-mute">{show(r, def.meta).join(" · ")}</div>
              <div className="mt-2 flex flex-wrap gap-2">
                {(def.actions ?? []).filter((a) => (!a.when || a.when(r)) && (!a.lead || office.can_manage)).map((a) => (
                  <ActionButton key={a.key} a={a} r={r} people={people} busy={busy} run={run} reload={load} />
                ))}
              </div>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}

function ActionButton({ a, r, people, busy, run, reload }: { a: Action; r: Row; people: PersonRef[]; busy: string; run: ReturnType<typeof useRun>["run"]; reload: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const k = `${a.key}:${String(r.id)}`;
  const go = (v: Values) => run(k, async () => {
    if (a.download) return tradesApi.download(a.path(r), `${a.key}.xlsx`);
    await tradesApi.post(a.path(r), a.build ? a.build(v) : {});
  }, () => { setOpen(false); reload(); });
  return (
    <>
      <button type="button" className={btnGhost} disabled={busy === k} data-testid={`tr-act-${a.key}`} onClick={() => (a.fields ? setOpen(!open) : go({}))}>{t(`tr.a.${a.key}`)}</button>
      {open && a.fields && <div className="w-full"><Form fields={a.fields} people={people} submitLabel={t(`tr.a.${a.key}`)} busy={busy === k} onSubmit={(v, done) => { go(v); done(); }} /></div>}
    </>
  );
}

function Form({ fields, people, office, onSubmit, submitLabel, busy, assistId }: { assistId?: string; fields: Field[]; people: PersonRef[]; office?: string; onSubmit: (v: Values, done: () => void) => void; submitLabel: string; busy: boolean }) {
  const { t } = useT();
  const [v, setV] = useState<Values>({});
  const set = (n: string, x: unknown) => setV((p) => ({ ...p, [n]: x }));
  const ok = fields.every((f) => !f.required || (v[f.name] != null && v[f.name] !== ""));
  // voice / typed control (the incident report): only plain fields (text, area, number, date, select); saving is a confirmed action
  const plain = fields.filter((f) => ["text", "area", "number", "date", "select"].includes(f.kind));
  const hi = useAssistForm("incident-report", {
    enabled: assistId === "incident-report",
    values: Object.fromEntries(plain.map((f) => [f.name, v[f.name] == null ? "" : String(v[f.name])])),
    set: Object.fromEntries(plain.map((f) => [f.name, (x: string) => set(f.name, x)])),
    options: Object.fromEntries(plain.filter((f) => f.kind === "select").map((f) => [f.name, (f.options ?? []).map((o) => ({ value: o, label: t(`tr.o.${o}`) }))])),
    actions: { save: () => { if (ok && !busy) onSubmit(v, () => setV({})); } },
  });
  return (
    <form className={`${card} mb-3 grid gap-2 sm:grid-cols-2`} onSubmit={(e) => { e.preventDefault(); if (ok) onSubmit(v, () => setV({})); }}>
      {fields.map((f) => (
        <label key={f.name} className={`grid gap-1 text-[12px] text-ink2 ${f.kind === "area" || f.kind === "photo" ? "sm:col-span-2" : ""}`}>
          <span>{label(t, f.name)}{f.required ? " *" : ""}</span>
          <span className={`block rounded-[10px] ${hi(f.name)}`}><Input f={f} value={v[f.name]} set={(x) => set(f.name, x)} people={people} office={office} /></span>
        </label>
      ))}
      <div className="sm:col-span-2"><button type="submit" disabled={!ok || busy} className="min-h-10 rounded-lg bg-accent px-4 text-[13px] font-semibold text-white disabled:opacity-50">{submitLabel}</button></div>
    </form>
  );
}

function Input({ f, value, set, people, office }: { f: Field; value: unknown; set: (x: unknown) => void; people: PersonRef[]; office?: string }) {
  const { t } = useT();
  const [opts, setOpts] = useState<{ id: string; label: string }[]>([]);
  useEffect(() => {
    if (f.kind === "pick" && f.from) {
      const from = f.from;
      tradesApi.list(from.path, "", from.key).then((rs) => setOpts(rs.map((r) => ({ id: String(r.id), label: String(r[from.label] ?? r.id) })))).catch(() => setOpts([]));
    }
  }, [f]);
  const s = String(value ?? "");
  if (f.kind === "file") return <FilePick label={s ? (value as { file_name: string }).file_name : t("tr.chooseFile")} onFile={set} />;
  if (f.kind === "photo") return <PhotoInput office={office ?? ""} value={value} set={set} />;
  if (f.kind === "check") return <input type="checkbox" checked={!!value} onChange={(e) => set(e.target.checked)} className="h-4 w-4" />;
  if (f.kind === "area") return <textarea className={field} rows={3} value={s} onChange={(e) => set(e.target.value)} />;
  if (f.kind === "select") return (
    <select className={field} value={s} onChange={(e) => set(e.target.value)}><option value="" />{f.options?.map((o) => <option key={o} value={o}>{t(`tr.o.${o}`)}</option>)}</select>
  );
  if (f.kind === "person") return (
    <select className={field} value={s} onChange={(e) => set(e.target.value)}><option value="" />{people.map((p) => <option key={p.user_id} value={p.user_id}>{p.name}</option>)}</select>
  );
  if (f.kind === "pick") return (
    <select className={field} value={s} onChange={(e) => set(e.target.value)}><option value="" />{opts.map((o) => <option key={o.id} value={o.id}>{o.label}</option>)}</select>
  );
  return <input className={field} type={f.kind === "date" ? "date" : f.kind === "number" || f.kind === "money" ? "number" : "text"} inputMode={f.kind === "money" ? "decimal" : undefined} value={s} onChange={(e) => set(e.target.value)} />;
}
