"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { downloadInventory, intakeApi } from "@/lib/intakeApi";
import { DATA_CATEGORIES, PURPOSE_MAX, ficheIssue, reasonKey, statusKey, toggleData, type Intake, type RiskLevel } from "@/lib/intakeLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

const RISK_TONE: Record<RiskLevel, string> = { low: "text-emerald-700", medium: "text-amber-700", high: "text-red-600" };

/** What the person writes in the ficha: the purpose and the data the agent uses. Shared by the hire wizard and the sheet. */
export function FichaFields({ purpose, data, onPurpose, onData, disabled, showIssue }: {
  purpose: string; data: string[]; onPurpose: (v: string) => void; onData: (v: string[]) => void; disabled?: boolean; showIssue?: boolean;
}) {
  const { t } = useT();
  const issue = showIssue ? ficheIssue(purpose, data) : null;
  return (
    <div className="grid gap-3" data-testid="ficha-fields">
      <label className="grid gap-1 text-[12px] font-semibold">
        {t("intake.purpose")}
        <textarea value={purpose} rows={3} maxLength={PURPOSE_MAX} disabled={disabled} onChange={(e) => onPurpose(e.target.value)} data-testid="ficha-purpose"
          placeholder={t("intake.purpose.placeholder")} className={`${inputCls} font-normal`} />
        <span className="text-[11.5px] font-normal text-mute">{t("intake.purpose.hint")}</span>
        {issue === "purpose" && <span role="alert" className="text-[12px] font-semibold text-red-600">{t("intake.issue.purpose")}</span>}
      </label>
      <fieldset className="grid gap-1">
        <legend className="mb-1 text-[12px] font-semibold">{t("intake.data")}</legend>
        {DATA_CATEGORIES.map((c) => (
          <label key={c} className="flex cursor-pointer items-start gap-2 text-[13px]">
            <input type="checkbox" className="mt-0.5 accent-[#0A66C2]" disabled={disabled} checked={data.includes(c)} onChange={() => onData(toggleData(data, c))} data-testid={`ficha-data-${c}`} />
            <span><span className="font-semibold">{t(`intake.data.${c}`)}</span><span className="block text-[12px] text-mute">{t(`intake.data.${c}.hint`)}</span></span>
          </label>
        ))}
        {issue === "data" && <p role="alert" className="text-[12px] font-semibold text-red-600">{t("intake.issue.data")}</p>}
      </fieldset>
    </div>
  );
}

/** Group «Ficha» of «Configurar agente»: purpose, responsible, data, systems and outside actions (derived), the level of
 *  risk with its reason in words, and who approves. The server decides who may edit and who may decide. */
export function IntakeSection({ id }: { id: string }) {
  const { t } = useT();
  const [ficha, setFicha] = useState<Intake | null>(null);
  const [purpose, setPurpose] = useState("");
  const [data, setData] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [showIssue, setShowIssue] = useState(false);
  const [note, setNote] = useState("");
  const [returning, setReturning] = useState(false);

  const apply = (f: Intake) => { setFicha(f); setPurpose(f.purpose); setData(f.data); };
  const load = () => { intakeApi.get(id).then(apply).catch((e) => setError(errorText(e))); };
  useEffect(() => { load(); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, [id]);

  const run = async (fn: () => Promise<Intake>) => {
    setBusy(true); setError("");
    try { apply(await fn()); setReturning(false); setNote(""); setShowIssue(false); } catch (e) { setError(errorText(e)); } finally { setBusy(false); }
  };
  const send = () => { if (ficheIssue(purpose, data)) { setShowIssue(true); return; } void run(() => intakeApi.save(id, purpose.trim(), data)); };

  if (!ficha) return error ? <p role="alert" className="text-[13px] font-semibold text-red-600">{error}</p> : <p className="text-[13px] text-mute">{t("org.loading")}</p>;
  const f = ficha;
  const changed = purpose.trim() !== f.purpose.trim() || data.join() !== f.data.join();
  const hasData = f.exists && f.data.length > 0;

  return (
    <div className="grid gap-4" data-testid="sheet-intake">
      <p className="text-[12.5px] text-ink2">{t("intake.help")}</p>

      <div className={`rounded-[10px] border px-3 py-2.5 text-[13px] ${f.held ? "border-amber-400/60 bg-amber-500/10" : "border-line bg-panel"}`} data-testid="ficha-status" data-status={f.status} data-held={f.held ? "1" : "0"}>
        <p className="font-semibold">{t(statusKey(f))}</p>
        {f.held && <p className="mt-0.5 text-[12.5px] text-ink2">{t("intake.held", { who: t(`intake.approver.${f.route}`) })}</p>}
        {!f.exists && <p className="mt-0.5 text-[12.5px] text-ink2">{t("intake.legacy")}</p>}
        {f.exists && f.legacy && f.status !== "approved" && <p className="mt-0.5 text-[12.5px] text-ink2">{t("intake.legacy.working")}</p>}
        {f.self_approved && <p className="mt-0.5 text-[12.5px] text-ink2" data-testid="ficha-self-approved">{t("intake.self_approved", { note: f.decision_note ?? "" })}</p>}
        {f.status === "returned" && f.decision_note && <p className="mt-0.5 text-[12.5px] text-ink2" data-testid="ficha-note">{t("intake.returned.note", { note: f.decision_note })}</p>}
        {f.status === "review" && f.review_reason === "changed" && <p className="mt-0.5 text-[12.5px] text-ink2">{t("intake.rereview")}</p>}
      </div>

      {hasData && (
        <section aria-labelledby="ficha-risk" data-testid="ficha-risk" data-level={f.level}>
          <h2 id="ficha-risk" className="text-[14px] font-semibold">{t("intake.risk")}</h2>
          <p className={`text-[13px] font-semibold ${RISK_TONE[f.level]}`}>{t(`intake.level.${f.level}`)}</p>
          <ul className="mt-1 list-disc pl-5 text-[12.5px] text-ink2">{f.reasons.map((r) => <li key={r}>{t(reasonKey(r))}</li>)}</ul>
          <p className="mt-1 text-[12.5px] text-mute">{t(f.route === "leader" ? "intake.approves.low" : "intake.approves", { who: t(`intake.approver.${f.route}`) })}</p>
        </section>
      )}

      <section aria-labelledby="ficha-derived" className="grid gap-2">
        <h2 id="ficha-derived" className="text-[14px] font-semibold">{t("intake.systems")}</h2>
        {f.systems.length === 0 ? <p className="text-[12.5px] text-mute">{t("intake.systems.none")}</p> : (
          <ul className="grid gap-0.5 text-[13px]">{f.systems.map((s) => (
            <li key={s.connection_id}><span className="font-semibold">{s.label}</span>{s.actions.length > 0 && <span className="text-[12px] text-mute"> · {s.actions.map((a) => t(`intake.action.${a}`)).join(", ")}</span>}</li>
          ))}</ul>
        )}
        <h3 className="mt-1 text-[13px] font-semibold">{t("intake.actions")}</h3>
        <p className="text-[12.5px] text-ink2" data-testid="ficha-actions">{f.actions.length === 0 ? t("intake.actions.none") : f.actions.map((a) => t(`intake.action.${a}`)).join(", ")}</p>
        <p className="text-[12px] text-mute">{t("intake.derived.hint")}</p>
      </section>

      <p className="text-[12.5px] text-ink2"><span className="font-semibold">{t("intake.responsible")}:</span> {f.responsible || t("intake.responsible.none")}</p>

      {f.can_edit ? (
        <>
          <FichaFields purpose={purpose} data={data} onPurpose={setPurpose} onData={setData} disabled={busy} showIssue={showIssue} />
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy || (f.exists && f.status === "review" && !changed)} onClick={send} data-testid="ficha-send" className={btnPrimary}>
              {t(f.status === "approved" ? "intake.save.changes" : "intake.send")}
            </button>
          </div>
          {f.status === "approved" && <p className="text-[12px] text-mute">{t("intake.change.warn")}</p>}
        </>
      ) : f.purpose ? (
        <section><h2 className="text-[14px] font-semibold">{t("intake.purpose")}</h2><p className="text-[13px] text-ink2">{f.purpose}</p>
          <p className="mt-1 text-[12.5px] text-ink2">{f.data.map((c) => t(`intake.data.${c}`)).join(", ")}</p></section>
      ) : null}

      {f.can_decide && (
        <section className="grid gap-2 rounded-[10px] border border-line bg-panel px-3 py-2.5" data-testid="ficha-decide">
          <h2 className="text-[14px] font-semibold">{t("intake.decide")}</h2>
          {f.sole_approver && !returning && (
            <>
              <p className="text-[12.5px] text-ink2">{t("intake.sole.help")}</p>
              <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder={t("intake.sole.placeholder")} data-testid="ficha-sole-note" className={inputCls} />
            </>
          )}
          {returning && <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder={t("intake.return.placeholder")} data-testid="ficha-return-note" className={inputCls} />}
          <div className="flex flex-wrap gap-2">
            <button type="button" disabled={busy || (!!f.sole_approver && [...note.trim()].length < 10)} onClick={() => void run(() => intakeApi.decide(id, true, f.sole_approver ? note.trim() : ""))} data-testid="ficha-approve" className={btnPrimary}>{t(f.registered ? "intake.seen" : "intake.approve")}</button>
            {returning
              ? <button type="button" disabled={busy || !note.trim()} onClick={() => void run(() => intakeApi.decide(id, false, note.trim()))} data-testid="ficha-return-send" className={btnGhost}>{t("intake.return.send")}</button>
              : <button type="button" disabled={busy} onClick={() => setReturning(true)} data-testid="ficha-return" className={btnGhost}>{t("intake.return")}</button>}
          </div>
        </section>
      )}
      {error && <p role="alert" className="text-[12px] font-semibold text-red-600">{error}</p>}
    </div>
  );
}

/** For the direction (and the leaders): how many fichas wait, and the inventory of AI systems as a CSV for auditors. */
export function InventoryPanel({ admin }: { admin: boolean }) {
  const { t } = useT();
  const [counts, setCounts] = useState<{ pending: number; review: number; returned: number } | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  useEffect(() => {
    let live = true;
    intakeApi.list().then((l) => { if (live) setCounts({ pending: l.counts.pending ?? 0, review: l.counts.review ?? 0, returned: l.counts.returned ?? 0 }); }).catch(() => { /* the panel just stays quiet */ });
    return () => { live = false; };
  }, []);
  if (!admin) return null;
  const go = async () => { setBusy(true); setError(""); try { await downloadInventory(); } catch (e) { setError(errorText(e)); } finally { setBusy(false); } };
  return (
    <section className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-[10px] border border-line bg-panel px-3 py-2.5" data-testid="intake-inventory">
      <div className="min-w-0">
        <h2 className="text-[13px] font-semibold">{t("intake.inventory.title")}</h2>
        <p className="text-[12px] text-mute">{counts ? t("intake.inventory.counts", counts) : t("intake.inventory.help")}</p>
        {error && <p role="alert" className="text-[12px] font-semibold text-red-600">{error}</p>}
      </div>
      <button type="button" onClick={() => void go()} disabled={busy} data-testid="intake-export" className={btnGhost}>{t("intake.inventory.export")}</button>
    </section>
  );
}
