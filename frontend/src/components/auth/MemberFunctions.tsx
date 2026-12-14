"use client";
import { ConceptHelp } from "@/components/concepts/ConceptHelp";
import { useState } from "react";
import { call } from "@/lib/api";
import { useT } from "@/lib/i18n";
import { Btn } from "../ui";
import { FUNCTIONS, toggleFunction } from "@/lib/functionsLogic";

/** The functions of direction of one administrator (Administración → Personas). The server decides who may change them;
 * this only presents the choice. The owner always holds all of them. */
const FUNC_HELP = { business: "dirBusiness", platform: "dirIT", compliance: "dirCompliance", finance: "dirFinance" } as const;

export function MemberFunctions({ userId, role, functions, canEdit, onSaved }: {
  userId: string; role: string; functions: string[]; canEdit: boolean; onSaved: () => void;
}) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<string[]>(functions);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(false);
  if (role !== "admin" && role !== "owner") return null;

  const names = role === "owner" ? t("func.owner") : functions.length ? functions.map((f) => t(`func.${f}`)).join(" · ") : t("func.none");
  const save = async () => {
    setBusy(true); setErr(false);
    try { await call("PUT", `/members/${userId}/functions`, { functions: draft }); setOpen(false); onSaved(); } catch { setErr(true); }
    setBusy(false);
  };
  return (
    <div className="basis-full text-[11.5px] text-mute" data-testid="member-functions">
      <span>{t("func.label")}: <b className="font-medium text-ink2">{names}</b></span>
      {canEdit && role === "admin" && !open && (
        <button type="button" className="ml-2 font-medium text-accent hover:underline" data-testid="member-functions-edit"
          onClick={() => { setDraft(functions); setOpen(true); }}>{t("func.edit")}</button>
      )}
      {open && (
        <div className="mt-2 space-y-1.5 rounded-lg border border-line bg-panel2 p-2.5" data-testid="member-functions-form">
          {FUNCTIONS.map((f) => (
            <label key={f} className="flex items-start gap-2 text-xs text-ink2">
              <input type="checkbox" className="mt-0.5" checked={draft.includes(f)} onChange={() => setDraft(toggleFunction(draft, f))} />
              <span><b className="text-ink">{t(`func.${f}`)}</b><ConceptHelp id={FUNC_HELP[f]} className="ml-1" /><span className="block text-[11px] text-mute">{t(`func.${f}.desc`)}</span></span>
            </label>
          ))}
          {err && <p role="alert" className="text-[11px] text-bad">{t("func.err")}</p>}
          <div className="flex gap-2 pt-1">
            <Btn kind="primary" disabled={busy} onClick={save} data-testid="member-functions-save">{t("func.save")}</Btn>
            <Btn onClick={() => setOpen(false)}>{t("func.cancel")}</Btn>
          </div>
        </div>
      )}
    </div>
  );
}
