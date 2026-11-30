"use client";
import { useCallback, useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { absenceApi } from "@/lib/absenceApi";
import { absenceDays, memberLabel, type Absence, type AbsenceMember } from "@/lib/absenceLogic";
import { Btn, Card } from "../ui";
import { ErrorLine, useViewer } from "../connections/shared";
import { AbsenceForm } from "./AbsenceForm";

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

  if (!loaded || !offered) return null;

  const name = (id: string) => memberLabel(members.find((m) => m.user_id === id), id);
  const clear = async () => {
    setBusy(true); setErr(null);
    try { await absenceApi.clear(); setCurrent(null); } catch { setErr(t("absence.err.clear")); }
    setBusy(false);
  };
  // Shown with the last day included (the server stores the end as the next midnight).
  const days = current ? absenceDays(current) : null;

  return (
    <div data-testid="absence-card">
      <Card title={t("absence.title")}>
        <div className="space-y-3 text-xs">
          <p className="text-mute">{t("absence.help")}</p>
          {current && days && (
            <p data-testid="absence-current" data-active={current.active} className="rounded-md border border-line bg-panel2 px-3 py-2 text-[12.5px] text-ink2">
              {t(current.active ? "absence.current.active" : "absence.current.scheduled", { name: name(current.substitute_id), from: days.from, until: days.until })}
            </p>
          )}
          <AbsenceForm
            prefix="absence"
            members={members}
            excludeId={me}
            saveLabel={t("absence.save")}
            onSave={async (w) => { setCurrent(await absenceApi.set(w)); }}
            extra={current && <Btn data-testid="absence-clear" disabled={busy} onClick={clear}>{t("absence.clear")}</Btn>}
          />
          <ErrorLine msg={err} />
        </div>
      </Card>
    </div>
  );
}
