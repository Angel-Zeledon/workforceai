"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { erpProfilesApi, type ErpProfile, type ErpReport } from "@/lib/erpProfilesApi";
import { conflictLines, profileName } from "@/lib/erpLogic";
import { Field, inputCls } from "./shared";

/** Optional "ERP profile" of an MCP connection (SAP, NetSuite, Dynamics, Odoo). With one, the server knows which tools
 *  write, asks a person for every write and marks accounting, payments and suppliers as sensitive. */
export function ErpProfileSelect({ value, onChange }: { value: string; onChange: (id: string) => void }) {
  const { t } = useT();
  const [profiles, setProfiles] = useState<ErpProfile[]>([]);
  useEffect(() => { erpProfilesApi.list().then(setProfiles).catch(() => setProfiles([])); }, []);
  if (profiles.length === 0 && !value) return null;
  return (
    <Field label={t("erp.profile")} hint={t("erp.profile.hint")}>
      <select data-testid="conn-mcp-profile" className={inputCls} value={value} onChange={(e) => onChange(e.target.value)}>
        <option value="">{t("erp.profile.none")}</option>
        {profiles.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
      </select>
    </Field>
  );
}

/** The saved connection with a profile: its live tools against what the profile expects. Nothing is called on the ERP. */
export function ErpReportSection({ connectionId, profile }: { connectionId: string; profile: string }) {
  const { t } = useT();
  const [report, setReport] = useState<ErpReport | null>(null);
  const [profiles, setProfiles] = useState<ErpProfile[]>([]);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    erpProfilesApi.list().then(setProfiles).catch(() => setProfiles([]));
    erpProfilesApi.report(connectionId).then((r) => { setReport(r); setError(null); }).catch((e) => setError(errorText(e, { fallbackKey: "erp.err.report" })));
  }, [connectionId, profile]);

  const conflicts = report ? conflictLines(report) : [];
  return (
    <div data-testid="conn-erp-report" className="space-y-2 rounded-xl border border-line bg-panel2 px-2.5 py-2.5 text-xs">
      <div className="text-[11px] font-semibold uppercase tracking-wide text-mute">{t("erp.report.title", { name: profileName(profiles, profile) || profile })}</div>
      <p className="text-mute">{t("erp.report.rule")}</p>
      {error && <p role="alert" className="font-medium text-err">{error}</p>}
      {!report && !error && <p className="text-mute">{t("org.loading")}</p>}
      {conflicts.length > 0 && <p data-testid="conn-erp-conflict" className="rounded-lg border border-amber-300 bg-amber-50 px-2.5 py-2 font-medium text-amber-800">{t("erp.report.conflict", { list: conflicts.map((l) => l.name).join(", ") })}</p>}
      {report && report.lines.length === 0 && <p className="text-mute">{t("erp.report.empty")}</p>}
      {report && report.lines.length > 0 && (
        <ul className="max-h-64 space-y-1 overflow-y-auto">
          {report.lines.map((l) => (
            <li key={l.name} className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
              <b className="break-all font-mono text-[12px]">{l.name}</b>
              <span className={`rounded-full px-2 text-[10px] font-semibold ${l.kind === "write" ? "bg-amber-50 text-amber-700" : l.kind === "read" ? "bg-emerald-50 text-emerald-700" : "bg-panel text-mute"}`}>{t(`erp.kind.${l.kind}`)}</span>
              {l.critical && <span className="rounded-full bg-red-50 px-2 text-[10px] font-semibold text-red-700">{t("erp.sensitive")}</span>}
            </li>
          ))}
        </ul>
      )}
      {report && report.missing.length > 0 && <p data-testid="conn-erp-missing" className="text-mute">{t("erp.report.missing", { list: report.missing.join(", ") })}</p>}
    </div>
  );
}
