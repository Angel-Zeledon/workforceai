"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { dlpApi, type DlpDetector, type DlpOfficeView, type DlpRule } from "@/lib/dlpApi";
import { officesApi } from "@/lib/officesApi";
import { agentDepartment, departmentRules, dlpBody, draftOfRule, emptyDlpDraft, newestFirst, rulesOfTarget, type DlpDraft } from "@/lib/dlpLogic";
import { btnDanger, btnGhost, btnPrimary } from "../org/shared";
import { RuleForm, RuleRow } from "./DlpPanel";

/** The data-protection section of an agent's sheet: the department is the agent's base office (from the directory), or the
 *  first office that lists it. */
export function AgentDlpPanel({ id }: { id: string }) {
  const [officeId, setOfficeId] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    Promise.allSettled([officesApi.directory(), officesApi.list()]).then(([d, o]) => {
      if (!live) return;
      const base = d.status === "fulfilled" ? d.value.agents.find((a) => a.id === id)?.office_id : undefined;
      setOfficeId(agentDepartment(base, o.status === "fulfilled" ? o.value.offices : [], id));
    });
    return () => { live = false; };
  }, [id]);
  if (officeId === null) return null;
  return <DlpScopePanel scope="agent" targetId={id} officeId={officeId} />;
}

/** "Protección de datos" of one connection or one agent: its own rules plus the ones that come down from its department
 *  (read-only here: the strictest always wins). The own rules come from the full list, which only platform administration
 *  and compliance (`can_change`) may read and change; everyone else sees the department's rules and a note. */
export function DlpScopePanel({ scope, targetId, officeId }: { scope: "connection" | "agent"; targetId: string; officeId: string }) {
  const { t } = useT();
  const [detectors, setDetectors] = useState<DlpDetector[]>([]);
  const [canChange, setCanChange] = useState(false);
  const [own, setOwn] = useState<DlpRule[]>([]);
  const [dept, setDept] = useState<DlpOfficeView | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<{ id?: string; draft: DlpDraft } | null>(null);
  const [delId, setDelId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const loadOwn = useCallback((allowed: boolean) => {
    if (!allowed) { setOwn([]); return; }
    dlpApi.rules().then((all) => { setOwn(rulesOfTarget(all, scope, targetId)); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "dlp.err.load" })));
  }, [scope, targetId]);

  useEffect(() => {
    let live = true;
    dlpApi.detectors().then((r) => { if (!live) return; setDetectors(r.detectors); setCanChange(r.can_change); loadOwn(r.can_change); })
      .catch(() => { if (live) { setDetectors([]); setCanChange(false); } });
    return () => { live = false; };
  }, [loadOwn]);
  useEffect(() => {
    let live = true;
    setDept(null);
    // Someone who may not open the department's rules simply does not see that block.
    if (officeId) dlpApi.office(officeId).then((v) => { if (live) setDept(v); }).catch(() => { if (live) setDept(null); });
    return () => { live = false; };
  }, [officeId]);

  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true); setError(null);
    try { await fn(); setForm(null); setDelId(null); loadOwn(canChange); } catch (e) { setError(errorText(e, { fallbackKey: "dlp.err.save" })); } finally { setBusy(false); }
  };
  const down = departmentRules(dept);

  return (
    <section className="grid gap-3 rounded-lg border border-line px-3 py-3" data-testid={`dlp-scope-${scope}`} aria-label={t("dlp.title")}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h3 className="text-[13px] font-semibold text-ink">{t("dlp.title")} <ConceptHelp id="dlp" className="ml-1.5" /></h3>
          <p className="mt-0.5 text-[12.5px] leading-snug text-mute">{t(`dlp.scope.${scope}.intro`)}</p>
        </div>
        {canChange && !form && <button type="button" data-testid="dlp-scope-new" className={btnPrimary} onClick={() => setForm({ draft: emptyDlpDraft(scope, targetId) })}>{t("dlp.new")}</button>}
      </div>

      {form && canChange && <RuleForm detectors={detectors} initial={form.draft} editing={!!form.id} busy={busy} onCancel={() => setForm(null)}
        onSave={(d) => void run(() => (form.id ? dlpApi.update(form.id, dlpBody(d)) : dlpApi.create(dlpBody(d))))} />}

      <div className="grid gap-1.5">
        <h4 className="text-[12.5px] font-semibold text-ink">{t(`dlp.scope.${scope}.own`)}</h4>
        {!canChange && <p data-testid="dlp-scope-note" className="rounded-lg border border-dashed border-line px-3 py-3 text-[12.5px] text-mute">{t(`dlp.scope.${scope}.note`)}</p>}
        {canChange && own.length === 0 && <p data-testid="dlp-scope-empty" className="rounded-lg border border-dashed border-line px-3 py-3 text-center text-[12.5px] text-mute">{t("dlp.scope.own.empty")}</p>}
        {canChange && newestFirst(own).map((r) => (
          <RuleRow key={r.id} rule={r} detectors={detectors}>
            {delId === r.id ? (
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
            )}
          </RuleRow>
        ))}
      </div>

      {down.length > 0 && (
        <div className="grid gap-1.5" data-testid="dlp-scope-dept">
          <h4 className="text-[12.5px] font-semibold text-ink">{t("dlp.scope.dept", { name: dept?.office_name ?? "" })}</h4>
          <p className="text-[11.5px] text-mute">{t("dlp.scope.dept.note")}</p>
          {down.map((r) => <RuleRow key={r.id} rule={r} detectors={detectors} inherited />)}
        </div>
      )}
      {error && <div role="alert" className="text-[12.5px] font-semibold text-red-600">{error}</div>}
    </section>
  );
}
