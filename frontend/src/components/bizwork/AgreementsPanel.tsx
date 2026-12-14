"use client";
import { useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { bizworkApi, type Agreement, type CaptureResult } from "@/lib/bizworkApi";
import { splitLines, today } from "@/lib/bizworkLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { ErrorNote } from "../ui/ErrorNote";
import { Loading } from "../ui";
import { Card, Empty, Field, inputCls, PanelHead, Pill, useAction, useLoad, usePeople } from "./shared";

/** «Acuerdos»: what each meeting decided, who owes it and by when. The next meeting opens with what the last one left
 *  pending; people with something due are reminded by e-mail on weekdays. */
export function AgreementsPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const people = usePeople();
  const { data, err, reload } = useLoad(() => bizworkApi.pending(officeId), [officeId]);
  const act = useAction();
  const [f, setF] = useState({ title: "", date: today(), notes: "" });
  const [res, setRes] = useState<CaptureResult | null>(null);

  const rows = data?.agreements ?? [];
  const groups = useMemo(() => {
    const m = new Map<string, Agreement[]>();
    rows.forEach((a) => m.set(a.meeting_title || a.series_key, [...(m.get(a.meeting_title || a.series_key) ?? []), a]));
    return [...m.entries()];
  }, [rows]);

  const capture = () => act.run(async () => {
    const r = await bizworkApi.capture({ office_id: officeId, meeting_title: f.title, meeting_date: f.date, items: splitLines(f.notes).map((text) => ({ text })) });
    setRes(r); setF({ ...f, notes: "" }); reload();
  });
  const patch = (a: Agreement, p: { owner?: string; owner_id?: string; due?: string; status?: string }) => act.run(async () => { await bizworkApi.updateAgreement(a.id, p); reload(); });

  return (
    <div className="grid gap-6" data-testid="bz-agreements">
      <section>
        <PanelHead title={t("bz.ag.new.title")} hint={t("bz.ag.new.hint")} />
        <Card className="grid gap-2.5" testid="bz-ag-form">
          <div className="grid gap-2.5 sm:grid-cols-3">
            <div className="sm:col-span-2"><Field label={t("bz.ag.meeting")}><input value={f.title} onChange={(e) => setF({ ...f, title: e.target.value })} placeholder={t("bz.ag.meeting.ph")} className={inputCls} /></Field></div>
            <Field label={t("bz.ag.date")}><input type="date" value={f.date} onChange={(e) => setF({ ...f, date: e.target.value })} className={inputCls} /></Field>
          </div>
          <Field label={t("bz.ag.items")} hint={t("bz.ag.itemsHint")}><textarea data-testid="bz-ag-notes" rows={5} value={f.notes} onChange={(e) => setF({ ...f, notes: e.target.value })} placeholder={t("bz.ag.items.ph")} className={inputCls} /></Field>
          <div><button type="button" data-testid="bz-ag-add" className={btnPrimary} disabled={!f.title.trim() || !f.notes.trim() || act.busy} onClick={capture}>{t("bz.ag.add")}</button></div>
          <ErrorNote err={act.err} />
          {res && (
            <div className="grid gap-1.5 text-[12.5px]" data-testid="bz-ag-result">
              <p className="font-semibold text-ink">{t("bz.ag.result", { n: res.created.length, carried: res.repeated })}</p>
              {res.pending.length > 0 && <p className="text-amber-800">{t("bz.ag.previous", { n: res.pending.length })}</p>}
              {res.no_owner.length > 0 && <p className="text-mute">{t("bz.ag.noOwnerNote", { n: res.no_owner.length })}</p>}
            </div>
          )}
        </Card>
      </section>

      <section>
        <PanelHead title={t("bz.ag.title")} hint={t("bz.ag.hint")} />
        <ErrorNote err={err} onRetry={reload} />
        {!data && !err && <Loading rows={3} />}
        {data && rows.length === 0 && <Empty>{t("bz.ag.empty")}</Empty>}
        {groups.map(([title, list]) => (
          <div key={title} className="mb-4">
            <h3 className="mb-1.5 text-[12.5px] font-semibold uppercase tracking-wide text-mute">{title}</h3>
            <ul className="grid gap-2">
              {list.map((a) => (
                <li key={a.id}>
                  <Card testid="bz-ag-row" className="grid gap-2">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <p className="min-w-0 flex-1 text-[13.5px] text-ink">{a.text}</p>
                      <div className="flex flex-wrap gap-1.5">
                        {a.overdue && <Pill tone="bad">{t("bz.ag.overdue")}</Pill>}
                        {a.due ? <Pill tone={a.overdue ? "bad" : "info"}>{a.due}</Pill> : <Pill tone="warn">{t("bz.ag.noDate")}</Pill>}
                        {a.needs_owner ? <Pill tone="warn">{t("bz.ag.noOwner")}</Pill> : <Pill tone="mute">{a.owner}</Pill>}
                      </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                      {a.needs_owner && (
                        <select aria-label={t("bz.ag.assign")} defaultValue="" onChange={(e) => { const p = people.find((x) => x.id === e.target.value); if (p) patch(a, { owner: p.name, owner_id: p.id }); }} className={`${inputCls} max-w-[14rem]`}>
                          <option value="">{t("bz.ag.assign")}</option>{people.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
                        </select>
                      )}
                      <input type="date" aria-label={t("bz.ag.due")} defaultValue={a.due} onChange={(e) => e.target.value && patch(a, { due: e.target.value })} className={`${inputCls} max-w-[11rem]`} />
                      <button type="button" className={btnPrimary} disabled={act.busy} onClick={() => patch(a, { status: "done" })}>{t("bz.ag.done")}</button>
                      <button type="button" className={btnGhost} disabled={act.busy} onClick={() => patch(a, { status: "dropped" })}>{t("bz.ag.drop")}</button>
                    </div>
                  </Card>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>
    </div>
  );
}
