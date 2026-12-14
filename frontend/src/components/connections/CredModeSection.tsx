"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { credModeOf, myConnectionsApi, type CredMode } from "@/lib/myConnectionsApi";
import { ErrorLine, inputCls } from "./shared";

const MODES: CredMode[] = ["company", "person", "person_required"];

/** Administrator's choice for a connection that logs in with OAuth: whose login serves a call. Texts: myconn.mode.* */
export function CredModeSection({ c, canEdit, onChanged }: { c: { id: string; source?: unknown }; canEdit: boolean; onChanged?: () => void }) {
  const { t } = useT();
  const [mode, setMode] = useState<CredMode>(credModeOf(c));
  const [err, setErr] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const change = async (m: CredMode) => {
    setErr(null); setNote(null);
    try { await myConnectionsApi.setMode(c.id, m); setMode(m); setNote(t("myconn.mode.saved")); onChanged?.(); } catch { setErr(t("myconn.mode.err")); }
  };
  return (
    <section data-testid="conn-cred-mode">
      <h3 className="mb-1 text-[11px] font-semibold uppercase tracking-wide text-mute">{t("myconn.mode.title")}</h3>
      <select data-testid="conn-cred-mode-select" className={inputCls} disabled={!canEdit} value={mode} onChange={(e) => change(e.target.value as CredMode)}>
        {MODES.map((m) => <option key={m} value={m}>{t(`myconn.mode.${m}`)}</option>)}
      </select>
      <p className="mt-1 text-[11px] text-mute">{t(`myconn.mode.${mode}Help`)}</p>
      <ErrorLine msg={err} />
      {note && <p role="status" className="text-xs font-medium text-ok">{note}</p>}
    </section>
  );
}
