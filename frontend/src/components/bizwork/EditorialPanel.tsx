"use client";
import { useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { intlLocale } from "@/lib/i18n-core";
import { bizworkApi, type CalendarEntry, type EditorialStatus } from "@/lib/bizworkApi";
import { editorialKey, groupByDate, monthGrid, monthRange, nextStates, today, weekOf } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad } from "./shared";

const CHANNELS = ["email", "linkedin", "redes", "prensa", "interno"] as const;
const TONE: Record<string, "ok" | "warn" | "info" | "mute"> = { idea: "mute", borrador: "warn", revision: "info", aprobado: "ok", publicado: "ok", retirado: "mute" };

/** «Calendario editorial»: what is published where and when, by month or by week; a piece moves idea → borrador → revisión →
 *  aprobado → publicado and nobody publishes without an approval. The dates of the commercial calendar are loaded as
 *  «confirma fechas». */
export function EditorialPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const now = new Date();
  const [ym, setYm] = useState({ y: now.getUTCFullYear(), m: now.getUTCMonth() });
  const [mode, setMode] = useState<"month" | "week">("month");
  const [anchor, setAnchor] = useState(today());
  const [from, to] = monthRange(ym.y, ym.m);
  const { data, err, reload } = useLoad(() => bizworkApi.calendar(from, to, officeId), [from, to, officeId]);
  const act = useAction();
  const [open, setOpen] = useState<CalendarEntry | null>(null);
  const [form, setForm] = useState({ title: "", channel: "redes", publish_at: today(), owner: "", embargo: false, embargo_until: "", every: "" });
  const [country, setCountry] = useState("MX");

  const entries = data?.entries ?? [];
  const byDay = useMemo(() => new Map(groupByDate(entries).map((g) => [g.date, g.entries])), [entries]);
  const monthName = new Intl.DateTimeFormat(intlLocale(), { month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(Date.UTC(ym.y, ym.m, 1)));
  const shift = (n: number) => { const d = new Date(Date.UTC(ym.y, ym.m + n, 1)); setYm({ y: d.getUTCFullYear(), m: d.getUTCMonth() }); };

  const create = () => act.run(async () => {
    await bizworkApi.createItem({
      office_id: officeId, title: form.title, channel: form.channel, publish_at: form.publish_at, owner: form.owner || undefined,
      embargo: form.embargo, embargo_until: form.embargo ? form.embargo_until || undefined : undefined,
      recurrence: form.every ? { every: form.every as "weekly" | "monthly", interval: 1 } : undefined,
    });
    setForm({ ...form, title: "" }); reload();
  });
  const move = (to: EditorialStatus) => open && act.run(async () => { const it = await bizworkApi.move(open.item.id, to); setOpen({ ...open, item: it }); reload(); });
  const confirm = () => open && act.run(async () => { const it = await bizworkApi.confirmDates(open.item.id); setOpen({ ...open, item: it }); reload(); });
  const lift = () => open && act.run(async () => { const it = await bizworkApi.liftEmbargo(open.item.id); setOpen({ ...open, item: it }); reload(); });
  const preload = () => act.run(async () => { await bizworkApi.preloadMarketDates(officeId, country, ym.y); reload(); });

  const chip = (e: CalendarEntry) => (
    <button key={e.key} type="button" data-testid="bz-ed-item" onClick={() => setOpen(e)} title={e.item.title}
      className={`block w-full truncate rounded px-1.5 py-0.5 text-left text-[11.5px] font-medium ${e.item.status === "publicado" ? "bg-emerald-50 text-emerald-800" : e.item.confirm_dates ? "border border-dashed border-amber-400 bg-amber-50 text-amber-900" : "bg-accent-soft text-accent"}`}>
      {e.item.embargo ? `${t("bz.ed.embargo")}: ` : ""}{e.item.title}
    </button>
  );

  return (
    <div className="grid gap-5" data-testid="bz-editorial">
      <PanelHead title={t("bz.ed.title")} hint={t("bz.ed.hint")} actions={
        <>
          <div role="group" className="flex overflow-hidden rounded-md border border-line text-[12px] font-semibold">
            {(["month", "week"] as const).map((k) => <button key={k} type="button" aria-pressed={mode === k} onClick={() => setMode(k)} className={`px-3 py-1.5 ${mode === k ? "bg-accent text-white" : "bg-panel text-ink2"}`}>{t(`bz.ed.${k}`)}</button>)}
          </div>
          <button type="button" className={btnGhost} onClick={() => shift(-1)} aria-label={t("bz.prev")}>‹</button>
          <span className="min-w-[8.5rem] text-center text-[13px] font-semibold capitalize text-ink">{monthName}</span>
          <button type="button" className={btnGhost} onClick={() => shift(1)} aria-label={t("bz.next")}>›</button>
        </>
      } />
      <ErrorNote err={err} onRetry={reload} />
      {!data && !err && <Loading rows={4} />}
      {data && mode === "month" && (
        <div className="overflow-x-auto"><div className="grid min-w-[640px] grid-cols-7 gap-px rounded-[10px] border border-line bg-line text-[12px]">
          {[0, 1, 2, 3, 4, 5, 6].map((i) => <div key={i} className="bg-panel2 px-2 py-1 text-center font-semibold text-mute">{new Intl.DateTimeFormat(intlLocale(), { weekday: "short", timeZone: "UTC" }).format(new Date(Date.UTC(2026, 0, 5 + i)))}</div>)}
          {monthGrid(ym.y, ym.m).flat().map((d, i) => (
            <div key={i} className={`min-h-[84px] bg-panel p-1 ${d === today() ? "ring-1 ring-inset ring-accent" : ""}`}>
              {d && <><div className="mb-0.5 text-[11px] text-mute">{Number(d.slice(8))}</div><div className="grid gap-0.5">{(byDay.get(d) ?? []).map(chip)}</div></>}
            </div>
          ))}
        </div></div>
      )}
      {data && mode === "week" && (
        <div className="grid gap-1.5">
          <div className="flex items-center gap-2"><input type="date" value={anchor} onChange={(e) => setAnchor(e.target.value)} className={`${inputCls} max-w-[11rem]`} /></div>
          {weekOf(anchor).map((d) => (
            <div key={d} className="grid grid-cols-[6.5rem_1fr] gap-2 rounded-lg border border-line bg-panel px-2 py-1.5">
              <span className="text-[12px] font-semibold text-ink2">{new Intl.DateTimeFormat(intlLocale(), { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" }).format(new Date(`${d}T00:00:00Z`))}</span>
              <div className="grid gap-0.5">{(byDay.get(d) ?? []).map(chip)}</div>
            </div>
          ))}
          <p className="text-[11.5px] text-mute">{t("bz.ed.weekNote")}</p>
        </div>
      )}
      {data && entries.length === 0 && <Empty>{t("bz.ed.empty")}</Empty>}

      {open && (
        <Card testid="bz-ed-detail" className="grid gap-2">
          <div className="flex flex-wrap items-start justify-between gap-2">
            <div><h3 className="text-[14px] font-semibold text-ink">{open.item.title}</h3><p className="text-[12px] text-mute">{open.date} · {t(`bz.ch.${open.item.channel}`)}{open.item.owner ? ` · ${open.item.owner}` : ""}</p></div>
            <div className="flex gap-1.5"><Pill tone={TONE[open.item.status] ?? "mute"}>{t(editorialKey(open.item.status))}</Pill>{open.item.embargo && <Pill tone="warn">{t("bz.ed.embargo")}</Pill>}</div>
          </div>
          {open.item.confirm_dates && <p className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-1.5 text-[12.5px] text-amber-900">{t("bz.ed.confirmDates")} <button type="button" onClick={confirm} className="font-semibold underline">{t("bz.ed.confirmBtn")}</button></p>}
          {(open.item.approvals?.length ?? 0) > 0 && <p className="text-[12px] text-mute">{t("bz.ed.approvals", { n: open.item.approvals!.length })}</p>}
          <div className="flex flex-wrap gap-2">
            {nextStates(open.item.status).map((s) => <button key={s} type="button" data-testid={`bz-ed-to-${s}`} disabled={act.busy} onClick={() => move(s)} className={s === "aprobado" || s === "publicado" ? btnPrimary : btnGhost}>{t(`bz.ed.to.${s}`)}</button>)}
            {open.item.embargo && <button type="button" className={btnGhost} onClick={lift} disabled={act.busy}>{t("bz.ed.lift")}</button>}
            <button type="button" className={btnGhost} onClick={() => setOpen(null)}>{t("bz.close")}</button>
          </div>
          <ErrorNote err={act.err} />
        </Card>
      )}

      <Card className="grid gap-2.5" testid="bz-ed-form">
        <h3 className="text-[13px] font-semibold text-ink">{t("bz.ed.new")}</h3>
        <div className="grid gap-2.5 sm:grid-cols-4">
          <div className="sm:col-span-2"><Field label={t("bz.ed.name")}><input value={form.title} onChange={(e) => setForm({ ...form, title: e.target.value })} className={inputCls} /></Field></div>
          <Field label={t("bz.channel")}><select value={form.channel} onChange={(e) => setForm({ ...form, channel: e.target.value })} className={inputCls}>{CHANNELS.map((c) => <option key={c} value={c}>{t(`bz.ch.${c}`)}</option>)}</select></Field>
          <Field label={t("bz.ed.date")}><input type="date" value={form.publish_at} onChange={(e) => setForm({ ...form, publish_at: e.target.value })} className={inputCls} /></Field>
          <Field label={t("bz.ed.owner")}><input value={form.owner} onChange={(e) => setForm({ ...form, owner: e.target.value })} className={inputCls} /></Field>
          <Field label={t("bz.ed.repeat")}><select value={form.every} onChange={(e) => setForm({ ...form, every: e.target.value })} className={inputCls}><option value="">{t("bz.ed.repeat.none")}</option><option value="weekly">{t("bz.ed.repeat.weekly")}</option><option value="monthly">{t("bz.ed.repeat.monthly")}</option></select></Field>
          <label className="flex items-end gap-2 pb-2 text-[12.5px] font-semibold text-ink2"><input type="checkbox" checked={form.embargo} onChange={(e) => setForm({ ...form, embargo: e.target.checked })} />{t("bz.ed.embargoOn")}</label>
          {form.embargo && <Field label={t("bz.ed.embargoUntil")}><input type="date" value={form.embargo_until} onChange={(e) => setForm({ ...form, embargo_until: e.target.value })} className={inputCls} /></Field>}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <button type="button" data-testid="bz-ed-add" disabled={!form.title.trim() || act.busy} onClick={create} className={btnPrimary}>{t("bz.ed.add")}</button>
          <span className="mx-2 h-5 w-px bg-line" aria-hidden />
          <select value={country} onChange={(e) => setCountry(e.target.value)} aria-label={t("bz.ed.country")} className={`${inputCls} max-w-[9rem]`}><option value="MX">México</option><option value="ES">España</option></select>
          <button type="button" className={btnGhost} disabled={act.busy} onClick={preload}>{t("bz.ed.preload", { year: ym.y })}</button>
        </div>
        <p className="text-[11.5px] text-mute">{t("bz.ed.preloadHint")}</p>
        <ErrorNote err={open ? null : act.err} />
      </Card>
    </div>
  );
}
