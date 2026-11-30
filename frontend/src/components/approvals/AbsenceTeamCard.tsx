"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { absenceApi } from "@/lib/absenceApi";
import { absenceDays, absenceStatus, memberLabel, openAbsences, upsertAbsence, type Absence, type AbsenceMember } from "@/lib/absenceLogic";
import { Btn, Card, Empty } from "../ui";
import { ErrorLine, inputCls, useViewer } from "../connections/shared";
import { AbsenceForm } from "./AbsenceForm";

/**
 * "Ausencias del equipo" (admins and owners only): every active or upcoming "Cuando no estoy" window of the
 * organization, with edit and remove, and a way to set one for another member. Same rules as the own card
 * (AbsenceForm / absenceLogic). Hidden for everyone else and when the server does not offer the list.
 */
export function AbsenceTeamCard() {
  const { t } = useT();
  const { isAdmin } = useViewer();
  const [loaded, setLoaded] = useState(false);
  const [offered, setOffered] = useState(true);
  const [all, setAll] = useState<Absence[]>([]);
  const [members, setMembers] = useState<AbsenceMember[]>([]);
  const [editing, setEditing] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [picked, setPicked] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [a, ms] = await Promise.all([absenceApi.all(), absenceApi.members().catch(() => [] as AbsenceMember[])]);
      setAll(a); setMembers(ms);
    } catch { setOffered(false); }
    setLoaded(true);
  }, []);
  useEffect(() => { if (isAdmin) void load(); }, [isAdmin, load]);

  if (!isAdmin || !loaded || !offered) return null;

  const name = (id: string) => memberLabel(members.find((m) => m.user_id === id), id);
  const rows = openAbsences(all);
  const people = [...members].sort((a, b) => (a.name || a.email).localeCompare(b.name || b.email));
  const openForm = (person: string | null) => { setEditing(person); setAdding(false); setErr(null); };
  const remove = async (person: string) => {
    setBusy(true); setErr(null);
    try { await absenceApi.clearFor(person); setAll((xs) => xs.filter((a) => a.user_id !== person)); }
    catch { setErr(t("absence.team.err.remove")); }
    setBusy(false);
  };

  return (
    <div data-testid="absence-team-card">
      <Card title={t("absence.team.title")}>
        <div className="space-y-3 text-xs">
          <p className="text-mute">{t("absence.team.help")}</p>
          {rows.length === 0 && !adding && <Empty>{t("absence.team.empty")}</Empty>}
          {rows.length > 0 && (
            <ul data-testid="absence-team-list" className="divide-y divide-line rounded-md border border-line">
              {rows.map((a) => {
                const status = absenceStatus(a);
                const days = absenceDays(a);
                return (
                  <li key={a.user_id} data-testid={`absence-team-row-${a.user_id}`} data-status={status} className="px-3 py-2.5">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="font-semibold">
                          {name(a.user_id)}{" "}
                          <span className={`ml-1 rounded-md border border-line-strong px-2 py-[1px] text-[10px] font-semibold ${status === "active" ? "text-accent" : "text-mute"}`}>
                            {t(`absence.team.${status}`)}
                          </span>
                        </div>
                        <div className="text-mute">{t("absence.team.period", { from: days.from, until: days.until })}</div>
                        <div className="text-ink2">{t("absence.team.substitute", { name: name(a.substitute_id) })}</div>
                      </div>
                      <div className="flex gap-2">
                        <Btn data-testid={`absence-team-edit-${a.user_id}`} disabled={busy} onClick={() => openForm(editing === a.user_id ? null : a.user_id)}>{t("absence.team.edit")}</Btn>
                        <Btn kind="danger" data-testid={`absence-team-remove-${a.user_id}`} disabled={busy} onClick={() => remove(a.user_id)}>{t("absence.team.remove")}</Btn>
                      </div>
                    </div>
                    {editing === a.user_id && (
                      <div className="mt-3">
                        <AbsenceForm
                          prefix="team-absence"
                          members={members}
                          excludeId={a.user_id}
                          initial={{ from: days.from, until: days.until, substitute: a.substitute_id }}
                          saveLabel={t("absence.save")}
                          onCancel={() => openForm(null)}
                          onSave={async (w) => {
                            const saved = await absenceApi.setFor(a.user_id, w);
                            setAll((xs) => upsertAbsence(xs, saved));
                            setEditing(null);
                          }}
                        />
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
          {adding ? (
            <div className="space-y-3 rounded-md border border-line p-3">
              <label className="block text-[11px] font-semibold uppercase tracking-wide text-mute">{t("absence.team.person")}
                <select data-testid="team-absence-person" className={`${inputCls} mt-1 font-normal normal-case`} value={picked} onChange={(e) => setPicked(e.target.value)}>
                  <option value="">{t("absence.team.pick")}</option>
                  {people.map((m) => <option key={m.user_id} value={m.user_id}>{m.name || m.email}</option>)}
                </select>
              </label>
              {picked && (
                <AbsenceForm
                  key={picked}
                  prefix="team-absence"
                  members={members}
                  excludeId={picked}
                  saveLabel={t("absence.save")}
                  onCancel={() => { setAdding(false); setPicked(""); }}
                  onSave={async (w) => {
                    const saved = await absenceApi.setFor(picked, w);
                    setAll((xs) => upsertAbsence(xs, saved));
                    setAdding(false); setPicked("");
                  }}
                />
              )}
            </div>
          ) : (
            <div>
              <Btn data-testid="absence-team-add" disabled={busy} onClick={() => { setAdding(true); setEditing(null); setErr(null); }}>{t("absence.team.add")}</Btn>
            </div>
          )}
          <ErrorLine msg={err} />
        </div>
      </Card>
    </div>
  );
}
