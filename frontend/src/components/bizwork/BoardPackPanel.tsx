"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { bizworkApi, type BoardPack, type Figure, type PackInput } from "@/lib/bizworkApi";
import { splitLines, today } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad, usePeople } from "./shared";

/** One line per figure: «texto | fuente» (the source is what lets the board trace it). */
const figures = (s: string): Figure[] => splitLines(s).map((l) => { const [text, src] = l.split("|").map((x) => x.trim()); return { text, source: src ? { title: src } : undefined, traceable: !!src }; });

/** «Material del consejo»: a sealed folder. Only the people named (and the secretary, who writes it) read it, only after the
 *  secretary releases it; nothing of the meeting itself is recorded or transcribed. */
export function BoardPackPanel() {
  const { t } = useT();
  const people = usePeople();
  const { data, err, reload } = useLoad(() => bizworkApi.boardPacks());
  const act = useAction();
  const [open, setOpen] = useState<BoardPack | null>(null);
  const [f, setF] = useState({ title: "", date: today(), members: [] as string[], sections: "", facts: "", risks: "", decisions: "" });

  const sections = () => splitLines(f.sections).map((l) => { const [title, ...rest] = l.split(":"); return { title: title.trim(), body: rest.join(":").trim() }; }).filter((s) => s.title);
  const input = (): PackInput => ({ title: f.title, meeting_date: f.date, members: f.members, sections: sections(), one_pager: { facts: figures(f.facts), risks: figures(f.risks), decisions: figures(f.decisions) } });
  const create = () => act.run(async () => { const p = await bizworkApi.createPack(input()); setOpen(p); setF({ ...f, title: "", sections: "", facts: "", risks: "", decisions: "" }); reload(); });
  const show = (id: string) => act.run(async () => setOpen(await bizworkApi.boardPack(id)));
  const release = (p: BoardPack) => act.run(async () => { setOpen(await bizworkApi.releasePack(p.id)); reload(); });
  const revise = (p: BoardPack) => act.run(async () => { setOpen(await bizworkApi.revisePack(p.id)); reload(); });
  const toggle = (id: string) => setF({ ...f, members: f.members.includes(id) ? f.members.filter((m) => m !== id) : [...f.members, id] });

  return (
    <div className="grid gap-5" data-testid="bz-board">
      <PanelHead title={t("bz.bp.title")} help="boardPack" hint={t("bz.bp.hint")} />
      <p className="rounded-lg border border-accent/30 bg-accent-soft px-3 py-2 text-[12.5px] text-ink2">{t("bz.bp.sealed", { days: data?.draft_retention_days ?? 30 })}</p>
      <ErrorNote err={err} onRetry={reload} />
      {!data && !err && <Loading rows={2} />}
      {data && data.packs.length === 0 && <Empty>{t("bz.bp.empty")}</Empty>}
      <ul className="grid gap-2">
        {(data?.packs ?? []).map((p) => (
          <li key={p.id}>
            <Card testid="bz-bp-row" className="flex flex-wrap items-center justify-between gap-2">
              <div className="min-w-0"><p className="text-[13.5px] font-medium text-ink">{p.title}</p><p className="text-[12px] text-mute">{p.meeting_date ?? ""} · {t("bz.bp.members", { n: p.members.length })} · v{p.version}</p></div>
              <div className="flex flex-wrap items-center gap-1.5">
                <Pill tone={p.status === "released" ? "ok" : p.status === "expired" ? "mute" : "warn"}>{t(`bz.bp.status.${p.status}`)}</Pill>
                {p.status === "draft_for_secretary" && p.unsourced > 0 && <Pill tone="warn">{t("bz.bp.unsourced", { n: p.unsourced })}</Pill>}
                <button type="button" className={btnGhost} onClick={() => show(p.id)}>{t("bz.bp.open")}</button>
              </div>
            </Card>
          </li>
        ))}
      </ul>
      <ErrorNote err={act.err} />
      {open && (
        <Card testid="bz-bp-detail" className="grid gap-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2"><h3 className="text-[14px] font-semibold text-ink">{open.title}</h3><Pill tone={open.status === "released" ? "ok" : "warn"}>{t(`bz.bp.status.${open.status}`)}</Pill></div>
          {open.one_pager && (
            <div className="grid gap-2 sm:grid-cols-3" data-testid="bz-bp-onepager">
              {(["facts", "risks", "decisions"] as const).map((k) => (
                <div key={k}><p className="mb-1 text-[12px] font-semibold uppercase tracking-wide text-mute">{t(`bz.bp.${k}`)}</p>
                  <ul className="grid gap-1 text-[12.5px] text-ink2">{open.one_pager![k].map((x, i) => <li key={i}>{x.text}{x.traceable ? <span className="text-mute"> ({x.source?.title})</span> : <span className="text-amber-700"> ({t("bz.bp.noSource")})</span>}</li>)}</ul>
                </div>
              ))}
            </div>
          )}
          {open.sections.map((s, i) => <div key={i}><p className="text-[13px] font-semibold text-ink">{s.title}</p><p className="whitespace-pre-wrap text-[12.5px] text-ink2">{s.body}</p></div>)}
          <div className="flex flex-wrap gap-2">
            {open.status === "draft_for_secretary" && <button type="button" data-testid="bz-bp-release" className={btnPrimary} disabled={act.busy} onClick={() => release(open)}>{t("bz.bp.release")}</button>}
            {open.status === "released" && <button type="button" className={btnGhost} disabled={act.busy} onClick={() => revise(open)}>{t("bz.bp.revise")}</button>}
            <button type="button" className={btnGhost} onClick={() => setOpen(null)}>{t("bz.close")}</button>
          </div>
        </Card>
      )}
      <Card className="grid gap-2.5" testid="bz-bp-form">
        <h3 className="text-[13px] font-semibold text-ink">{t("bz.bp.new")}</h3>
        <div className="grid gap-2.5 sm:grid-cols-3">
          <div className="sm:col-span-2"><Field label={t("bz.bp.name")}><input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} className={inputCls} /></Field></div>
          <Field label={t("bz.bp.date")}><input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} className={inputCls} /></Field>
        </div>
        <fieldset className="grid gap-1"><legend className="mb-1 text-[12.5px] font-semibold text-ink2">{t("bz.bp.who")}</legend>
          <div className="grid max-h-40 gap-1 overflow-y-auto sm:grid-cols-2">{people.map((p) => <label key={p.id} className="flex items-center gap-2 text-[12.5px] text-ink2"><input type="checkbox" checked={f.members.includes(p.id)} onChange={() => toggle(p.id)} />{p.name}</label>)}</div>
          <p className="text-[11.5px] text-mute">{t("bz.bp.whoHint")}</p>
        </fieldset>
        <Field label={t("bz.bp.sections")} hint={t("bz.bp.sectionsHint")}><textarea rows={3} value={f.sections} onChange={(e) => setF({ ...f, sections: e.target.value })} className={inputCls} /></Field>
        <div className="grid gap-2.5 sm:grid-cols-3">
          {(["facts", "risks", "decisions"] as const).map((k) => <Field key={k} label={t(`bz.bp.${k}`)} hint={t("bz.bp.figHint")}><textarea rows={3} value={f[k]} onChange={(e) => setF({ ...f, [k]: e.target.value })} className={inputCls} /></Field>)}
        </div>
        <div><button type="button" data-testid="bz-bp-create" className={btnPrimary} disabled={!f.title.trim() || act.busy} onClick={create}>{t("bz.bp.create")}</button></div>
      </Card>
    </div>
  );
}
