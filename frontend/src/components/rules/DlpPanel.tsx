"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { DLP_ACTIONS, DLP_DIRECTIONS, dlpApi, type DlpAction, type DlpDetector, type DlpDirection, type DlpOfficeView, type DlpRule } from "@/lib/dlpApi";
import { KEYWORDS_DETECTOR, MAX_NOTE, detectorLabels, dlpBody, dlpIssue, draftOfRule, emptyDlpDraft, newestFirst, toggleDetector, type DlpDraft } from "@/lib/dlpLogic";
import { btnDanger, btnGhost, btnPrimary, inputCls } from "../org/shared";

/** "Protección de datos" of a department: what an agent may not send to a connector (out) or take from its answer (in).
 *  The leader reads the rules of the department and the ones inherited from above (read-only: the strictest always wins);
 *  only whoever the server says (`can_change`) creates, edits or deletes. */
export function DlpPanel({ officeId }: { officeId: string }) {
  const { t } = useT();
  const [view, setView] = useState<DlpOfficeView | null>(null);
  const [detectors, setDetectors] = useState<DlpDetector[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<{ id?: string; draft: DlpDraft } | null>(null);
  const [delId, setDelId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    dlpApi.office(officeId).then((v) => { setView(v); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "dlp.err.load" })));
  }, [officeId]);
  useEffect(load, [load]);
  useEffect(() => { dlpApi.detectors().then((r) => setDetectors(r.detectors)).catch(() => setDetectors([])); }, []);

  if (!view) return error ? <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div> : null;

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); setForm(null); setDelId(null); load(); } catch (e) { setError(errorText(e, { fallbackKey: "dlp.err.save" })); } finally { setBusy(false); }
  };

  return (
    <section className="grid gap-3 rounded-lg border border-line px-3 py-3" data-testid="dlp-panel" aria-label={t("dlp.title")}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-semibold text-ink">{t("dlp.title")} <ConceptHelp id="dlp" className="ml-1.5" /></h3>
          <p className="mt-0.5 text-[12.5px] leading-snug text-mute">{t("dlp.intro")}</p>
        </div>
        {view.can_change && !form && <button type="button" data-testid="dlp-new" className={btnPrimary} onClick={() => setForm({ draft: emptyDlpDraft("office", officeId) })}>{t("dlp.new")}</button>}
      </div>
      <ul className="grid gap-0.5 text-[12px] leading-snug text-mute">
        <li><b className="text-ink2">{t("dlp.dir.out")}</b>: {t("dlp.dir.out.help")}</li>
        <li><b className="text-ink2">{t("dlp.dir.in")}</b>: {t("dlp.dir.in.help")}</li>
      </ul>
      <p className="text-[11.5px] leading-snug text-mute">{t("dlp.limits")}</p>

      {form && view.can_change && <RuleForm detectors={detectors} initial={form.draft} editing={!!form.id} busy={busy} onCancel={() => setForm(null)}
        onSave={(d) => void run(() => (form.id ? dlpApi.update(form.id, dlpBody(d)) : dlpApi.create(dlpBody(d))))} />}

      <div className="grid gap-1.5">
        <h4 className="text-[12.5px] font-semibold text-ink">{t("dlp.own")}</h4>
        {view.own.length === 0 && <p data-testid="dlp-empty" className="rounded-lg border border-dashed border-line px-3 py-3 text-center text-[12.5px] text-mute">{t("dlp.own.empty")}</p>}
        {newestFirst(view.own).map((r) => (
          <RuleRow key={r.id} rule={r} detectors={detectors}>
            {view.can_change && (
              delId === r.id ? (
                <span className="flex flex-wrap items-center gap-2 text-[12.5px] text-ink" role="alertdialog" aria-label={t("dlp.delete.ask")}>
                  {t("dlp.delete.ask")}
                  <button type="button" data-testid={`dlp-delete-yes-${r.id}`} disabled={busy} className={btnDanger} onClick={() => void run(() => dlpApi.remove(r.id))}>{t("dlp.delete.yes")}</button>
                  <button type="button" className={btnGhost} onClick={() => setDelId(null)}>{t("trg.cancel")}</button>
                </span>
              ) : (
                <span className="flex gap-2">
                  <button type="button" className={btnGhost} onClick={() => setForm({ id: r.id, draft: draftOfRule(r) })}>{t("trg.edit")}</button>
                  <button type="button" className={btnDanger} onClick={() => setDelId(r.id)}>{t("trg.delete")}</button>
                </span>
              )
            )}
          </RuleRow>
        ))}
      </div>

      {view.inherited.length > 0 && (
        <div className="grid gap-1.5" data-testid="dlp-inherited">
          <h4 className="text-[12.5px] font-semibold text-ink">{t("dlp.inherited")}</h4>
          <p className="text-[11.5px] text-mute">{t("dlp.inherited.note")}</p>
          {view.inherited.map((r) => <RuleRow key={r.id} rule={r} detectors={detectors} inherited />)}
        </div>
      )}
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
    </section>
  );
}

export function RuleRow({ rule, detectors, inherited, children }: { rule: DlpRule; detectors: DlpDetector[]; inherited?: boolean; children?: React.ReactNode }) {
  const { t } = useT();
  const labels = detectorLabels(rule.detectors, detectors);
  return (
    <div className={`grid gap-1 rounded-lg border border-line px-3 py-2 ${inherited ? "bg-panel2/60" : "bg-panel"}`} data-testid={`dlp-rule-${rule.id}`}>
      <div className="flex flex-wrap items-center gap-2 text-[12.5px]">
        <span className="rounded-full bg-panel2 px-2 py-0.5 text-[11px] font-semibold text-ink2">{t(`dlp.dir.${rule.direction}`)}</span>
        <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${rule.action === "block" ? "bg-red-50 text-red-700" : "bg-blue-50 text-[#0A66C2]"}`}>{t(`dlp.action.${rule.action}`)}</span>
        {inherited && rule.origin && <span className="text-[11.5px] text-mute">{t("dlp.origin", { origin: rule.origin })}</span>}
      </div>
      <p className="text-[12.5px] text-ink">{labels.join(", ")}{rule.keywords?.length ? `: ${rule.keywords.join(", ")}` : ""}</p>
      {rule.note && <p className="text-[12px] text-mute">{rule.note}</p>}
      {children}
    </div>
  );
}

export function RuleForm({ detectors, initial, editing, busy, onSave, onCancel }: {
  detectors: DlpDetector[]; initial: DlpDraft; editing: boolean; busy: boolean; onSave: (d: DlpDraft) => void; onCancel: () => void;
}) {
  const { t } = useT();
  const [d, setD] = useState(initial);
  const [shown, setShown] = useState(false);
  const set = (p: Partial<DlpDraft>) => setD((x) => ({ ...x, ...p }));
  const issue = dlpIssue(d);
  return (
    <div className="grid gap-2 rounded-lg border border-[#0A66C2]/40 bg-panel2/40 px-3 py-3" data-testid="dlp-form">
      <fieldset className="grid gap-1">
        <legend className="text-[12.5px] font-semibold text-ink">{t("dlp.f.direction")}</legend>
        {DLP_DIRECTIONS.map((x: DlpDirection) => (
          <label key={x} className="flex items-start gap-2 text-[12.5px] text-ink">
            <input type="radio" name="dlp-dir" className="mt-1" checked={d.direction === x} onChange={() => set({ direction: x })} />
            <span>{t(`dlp.dir.${x}`)}<span className="block text-[11.5px] text-mute">{t(`dlp.dir.${x}.help`)}</span></span>
          </label>
        ))}
      </fieldset>
      <fieldset className="grid gap-1">
        <legend className="text-[12.5px] font-semibold text-ink">{t("dlp.f.detectors")} <ConceptHelp id="pii" className="ml-1.5" /></legend>
        {detectors.map((x) => (
          <label key={x.id} className="flex items-center gap-2 text-[12.5px] text-ink">
            <input type="checkbox" data-testid={`dlp-det-${x.id}`} checked={d.detectors.includes(x.id)} onChange={() => set({ detectors: toggleDetector(d.detectors, x.id) })} />{x.label}
          </label>
        ))}
      </fieldset>
      {d.detectors.includes(KEYWORDS_DETECTOR) && (
        <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("dlp.f.keywords")}
          <textarea className={`${inputCls} resize-y`} rows={2} value={d.keywords} data-testid="dlp-keywords" placeholder={t("dlp.f.keywords.ph")} onChange={(e) => set({ keywords: e.target.value })} />
        </label>
      )}
      <fieldset className="grid gap-1">
        <legend className="text-[12.5px] font-semibold text-ink">{t("dlp.f.action")}</legend>
        {DLP_ACTIONS.map((x: DlpAction) => (
          <label key={x} className="flex items-start gap-2 text-[12.5px] text-ink">
            <input type="radio" name="dlp-act" className="mt-1" checked={d.action === x} onChange={() => set({ action: x })} />
            <span>{t(`dlp.action.${x}`)}<span className="block text-[11.5px] text-mute">{t(`dlp.action.${x}.help`)}</span></span>
          </label>
        ))}
      </fieldset>
      <label className="grid gap-1 text-[12.5px] font-semibold text-ink">{t("dlp.f.note")}
        <input className={inputCls} value={d.note} maxLength={MAX_NOTE} onChange={(e) => set({ note: e.target.value })} />
      </label>
      {shown && issue && <div role="alert" data-testid="dlp-issue" className="text-[12.5px] font-semibold text-red-600">{t(`dlp.err.${issue}`)}</div>}
      <div className="flex gap-2">
        <button type="button" data-testid="dlp-save" disabled={busy} className={btnPrimary} onClick={() => { setShown(true); if (!issue) onSave(d); }}>{busy ? t("rules.saving") : editing ? t("trg.save") : t("dlp.create")}</button>
        <button type="button" disabled={busy} className={btnGhost} onClick={onCancel}>{t("trg.cancel")}</button>
      </div>
    </div>
  );
}
