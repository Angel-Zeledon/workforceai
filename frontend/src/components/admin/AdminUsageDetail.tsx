"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { useMyFunctions } from "@/lib/useMyFunctions";
import { parseMinGroup, MIN_GROUP, MAX_GROUP } from "@/lib/chatPrivacyLogic";
import { outcomesApi } from "@/lib/outcomesApi";
import { Btn } from "../ui";
import { Field, Notice, Panel, useErrText, useLoad } from "./AdminParts";

/**
 * Use of the agents with the name of each person. Off by default: usage is measured per department, agent and kind of work.
 * To turn it on the company declares its legal basis or the agreement with the workers' representatives; the change is
 * audited and the employees see a notice in their assistant. While it is off, a department with fewer people than the
 * smallest group shown (5 at least) shows no figures of use at all. Changing it is Cumplimiento's.
 * Server: GET/PUT /settings/usage-detail (the function Cumplimiento).
 */
export function AdminUsageDetail() {
  const { t } = useT();
  const errText = useErrText();
  const held = useMyFunctions();
  const canManage = held === null || held.includes("compliance");
  const { data, err, reload } = useLoad(() => outcomesApi.usageDetail());
  const [enabled, setEnabled] = useState(false);
  const [basis, setBasis] = useState("");
  const [minGroup, setMinGroup] = useState(String(MIN_GROUP));
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  useEffect(() => { if (data) { setEnabled(data.enabled); setBasis(data.legal_basis ?? ""); setMinGroup(String(data.min_group ?? MIN_GROUP)); } }, [data]);

  const save = async () => {
    setMsg(null);
    if (enabled && basis.trim().length < 10) { setMsg({ kind: "err", text: t("outcome.detail.needBasis") }); return; }
    const g = parseMinGroup(minGroup);
    if (g === null) { setMsg({ kind: "err", text: t("outcome.detail.badGroup", { min: MIN_GROUP, max: MAX_GROUP }) }); return; }
    try { await outcomesApi.saveUsageDetail(enabled, basis.trim(), g); setMsg({ kind: "ok", text: t("outcome.detail.saved") }); reload(); } catch (e) { setMsg({ kind: "err", text: errText(e) }); }
  };
  return (
    <Panel title={t("outcome.detail.title")} body={t("outcome.detail.body")}>
      <div data-testid="adm-usage-detail" className="space-y-3">
        {err && <Notice kind="err">{err}</Notice>}
        {!canManage && <Notice kind="warn">{t("outcome.detail.complianceOnly")}</Notice>}
        <label className="flex items-center gap-2 text-[13px] text-ink">
          <input type="checkbox" data-testid="adm-usage-detail-enable" disabled={!canManage} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
          {t("outcome.detail.enable")}
        </label>
        {enabled && (
          <Field label={t("outcome.detail.basis")} hint={t("outcome.detail.basisHint")}>
            <textarea data-testid="adm-usage-detail-basis" rows={3} maxLength={500} disabled={!canManage} value={basis} onChange={(e) => setBasis(e.target.value)}
              className="w-full rounded-[10px] border border-line bg-panel px-2 py-1.5 text-[13px] text-ink" />
          </Field>
        )}
        <Field label={t("outcome.detail.minGroup")} hint={t("outcome.detail.minGroupHint", { min: MIN_GROUP })}>
          <input data-testid="adm-usage-detail-group" inputMode="numeric" disabled={!canManage} value={minGroup} onChange={(e) => setMinGroup(e.target.value)}
            className="w-24 rounded-[10px] border border-line bg-panel px-2 py-1.5 text-[13px] text-ink" />
        </Field>
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
        <div><Btn kind="primary" disabled={!canManage} data-testid="adm-usage-detail-save" onClick={() => void save()}>{t("outcome.detail.save")}</Btn></div>
      </div>
    </Panel>
  );
}
