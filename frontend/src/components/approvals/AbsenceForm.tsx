"use client";
import { useMemo, useState, type ReactNode } from "react";
import { useT } from "@/lib/i18n";
import { absenceProblem, dayInput, substituteChoices, windowOf, type AbsenceMember } from "@/lib/absenceLogic";
import { Btn } from "../ui";
import { ErrorLine, inputCls } from "../connections/shared";

export interface AbsenceDraft { from: string; until: string; substitute: string }

/**
 * The dates and substitute of one "Cuando no estoy" window (shared by the own card and the admin's team list).
 * `onSave` receives the window as ISO instants; if it throws, the form shows the save error and keeps the values.
 */
export function AbsenceForm({ prefix, members, excludeId, initial, saveLabel, onSave, onCancel, extra }: {
  /** data-testid prefix: "absence" for the own card, "team-absence" for the admin list */
  prefix: string;
  members: AbsenceMember[];
  /** the person who is away: never offered as their own substitute */
  excludeId: string;
  initial?: AbsenceDraft;
  saveLabel: string;
  onSave: (w: { substitute_id: string; from: string; until: string }) => Promise<void>;
  onCancel?: () => void;
  /** more buttons next to save (e.g. "Ya volvi") */
  extra?: ReactNode;
}) {
  const { t } = useT();
  const today = dayInput(new Date());
  const [from, setFrom] = useState(initial?.from ?? today);
  const [until, setUntil] = useState(initial?.until ?? today);
  const [sub, setSub] = useState(initial?.substitute ?? "");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const choices = useMemo(() => substituteChoices(members, excludeId), [members, excludeId]);
  const problem = absenceProblem(from, until, sub);
  const save = async () => {
    const w = windowOf(from, until);
    if (!w || problem) return;
    setBusy(true); setErr(null);
    try { await onSave({ substitute_id: sub, ...w }); }
    catch { setErr(t("absence.err.save")); }
    setBusy(false);
  };

  return (
    <div className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-3">
        <label className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("absence.from")}
          <input data-testid={`${prefix}-from`} type="date" className={`${inputCls} mt-1 font-normal normal-case`} value={from} min={today} disabled={busy} onChange={(e) => setFrom(e.target.value)} />
        </label>
        <label className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("absence.until")}
          <input data-testid={`${prefix}-until`} type="date" className={`${inputCls} mt-1 font-normal normal-case`} value={until} min={from || today} disabled={busy} onChange={(e) => setUntil(e.target.value)} />
        </label>
        <label className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("absence.substitute")}
          <select data-testid={`${prefix}-substitute`} className={`${inputCls} mt-1 font-normal normal-case`} value={sub} disabled={busy} onChange={(e) => setSub(e.target.value)}>
            <option value="">{t("absence.substitute.ph")}</option>
            {choices.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
          </select>
        </label>
      </div>
      {problem && problem !== "substitute" && <p data-testid={`${prefix}-problem`} className="text-mute">{t(`absence.problem.${problem}`)}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <Btn kind="primary" data-testid={`${prefix}-save`} disabled={busy || !!problem} onClick={save}>{saveLabel}</Btn>
        {onCancel && <Btn data-testid={`${prefix}-cancel`} disabled={busy} onClick={onCancel}>{t("absence.team.cancel")}</Btn>}
        {extra}
      </div>
      <ErrorLine msg={err} />
    </div>
  );
}
