"use client";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { absenceApi } from "@/lib/absenceApi";
import { absenceProblem, dayInput, memberLabel, substituteChoices, windowOf, type Absence, type AbsenceMember } from "@/lib/absenceLogic";
import { Btn, Card } from "../ui";
import { ErrorLine, inputCls, useViewer } from "../connections/shared";

/**
 * "Cuando no estoy": while you are away, another person approves in your place (backend/internal/absences). Dates are
 * whole days; after the last day it stops by itself. The substitute must see the work of your offices: the server says
 * no otherwise. Hidden when the server does not offer it.
 */
export function AbsenceCard() {
  const { t } = useT();
  const { viewer } = useViewer();
  const me = viewer?.id ?? "";
  const [loaded, setLoaded] = useState(false);
  const [offered, setOffered] = useState(true);
  const [current, setCurrent] = useState<Absence | null>(null);
  const [members, setMembers] = useState<AbsenceMember[]>([]);
  const today = dayInput(new Date());
  const [from, setFrom] = useState(today);
  const [until, setUntil] = useState(today);
  const [sub, setSub] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [a, ms] = await Promise.all([absenceApi.mine(), absenceApi.members().catch(() => [] as AbsenceMember[])]);
      setCurrent(a); setMembers(ms);
    } catch { setOffered(false); }
    setLoaded(true);
  }, []);
  useEffect(() => { void load(); }, [load]);

  const choices = useMemo(() => substituteChoices(members, me), [members, me]);
  if (!loaded || !offered) return null;

  const name = (id: string) => memberLabel(members.find((m) => m.user_id === id), id);
  const problem = absenceProblem(from, until, sub);
  const save = async () => {
    const w = windowOf(from, until);
    if (!w || problem) return;
    setBusy(true); setErr(null);
    try { setCurrent(await absenceApi.set({ substitute_id: sub, ...w })); }
    catch { setErr(t("absence.err.save")); }
    setBusy(false);
  };
  const clear = async () => {
    setBusy(true); setErr(null);
    try { await absenceApi.clear(); setCurrent(null); } catch { setErr(t("absence.err.clear")); }
    setBusy(false);
  };
  // The server stores the end as the next midnight: show the last day included.
  const firstDay = (iso: string) => dayInput(new Date(iso));
  const lastDay = (iso: string) => dayInput(new Date(new Date(iso).getTime() - 1));

  return (
    <div data-testid="absence-card">
      <Card title={t("absence.title")}>
        <div className="space-y-3 text-xs">
          <p className="text-mute">{t("absence.help")}</p>
          {current && (
            <p data-testid="absence-current" data-active={current.active} className="rounded-md border border-line bg-panel2 px-3 py-2 text-[12.5px] text-ink2">
              {t(current.active ? "absence.current.active" : "absence.current.scheduled", { name: name(current.substitute_id), from: firstDay(current.from), until: lastDay(current.until) })}
            </p>
          )}
          <div className="grid gap-3 sm:grid-cols-3">
            <label className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("absence.from")}
              <input data-testid="absence-from" type="date" className={`${inputCls} mt-1 font-normal normal-case`} value={from} min={today} disabled={busy} onChange={(e) => setFrom(e.target.value)} />
            </label>
            <label className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("absence.until")}
              <input data-testid="absence-until" type="date" className={`${inputCls} mt-1 font-normal normal-case`} value={until} min={from || today} disabled={busy} onChange={(e) => setUntil(e.target.value)} />
            </label>
            <label className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("absence.substitute")}
              <select data-testid="absence-substitute" className={`${inputCls} mt-1 font-normal normal-case`} value={sub} disabled={busy} onChange={(e) => setSub(e.target.value)}>
                <option value="">{t("absence.substitute.ph")}</option>
                {choices.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
              </select>
            </label>
          </div>
          {problem && problem !== "substitute" && <p data-testid="absence-problem" className="text-mute">{t(`absence.problem.${problem}`)}</p>}
          <div className="flex flex-wrap items-center gap-2">
            <Btn kind="primary" data-testid="absence-save" disabled={busy || !!problem} onClick={save}>{t("absence.save")}</Btn>
            {current && <Btn data-testid="absence-clear" disabled={busy} onClick={clear}>{t("absence.clear")}</Btn>}
          </div>
          <ErrorLine msg={err} />
        </div>
      </Card>
    </div>
  );
}
