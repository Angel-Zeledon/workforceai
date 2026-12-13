"use client";
import { useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { riskApi, type AllowanceList } from "@/lib/riskApi";
import { allowableCapabilities, effectiveAllowance, type CapabilityClass } from "@/lib/riskLogic";
import { Btn } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";

/**
 * Compliance: which actions that change something (WRITE) may run without a person approving them, per department,
 * with a reason that stays in the audit log. It goes down the department tree; a refusal anywhere wins. Irreversible
 * actions (DESTRUCTIVE) are never on this list: a person always approves them.
 */
export function WriteAllowances({ departments }: { departments: { id: string; name: string }[] }) {
  const { t } = useT();
  const [caps, setCaps] = useState<CapabilityClass[]>([]);
  const [data, setData] = useState<AllowanceList | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [cap, setCap] = useState("");
  const [dept, setDept] = useState("");
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    riskApi.classes().then((c) => { const a = allowableCapabilities(c); setCaps(a); setCap(a[0]?.capability ?? ""); }).catch(setErr);
    riskApi.allowances().then(setData).catch(setErr);
  }, []);
  const nameOf = useMemo(() => new Map(departments.map((d) => [d.id, d.name])), [departments]);
  const run = async (f: () => Promise<AllowanceList>) => { setBusy(true); try { setData(await f()); setErr(null); setReason(""); } catch (e) { setErr(e); } finally { setBusy(false); } };
  if (err != null && !data) return <ErrorNote err={err} context={{ fallbackKey: "risk.allow.err" }} />;
  if (!data) return null;
  return (
    <section data-testid="write-allowances" className="space-y-3">
      <h2 className="text-[15px] font-semibold text-ink">{t("risk.allow.title")}</h2>
      <p className="text-[13px] text-ink2">{t("risk.allow.intro")}</p>
      {data.allowances.length === 0 ? <p className="text-[13px] text-mute">{t("risk.allow.none")}</p> : (
        <ul className="divide-y divide-line rounded-[10px] border border-line bg-panel">
          {data.allowances.map((a) => (
            <li key={`${a.dept_id}|${a.capability}`} className="flex flex-wrap items-center gap-2 px-3 py-2 text-[13px]">
              <span className="font-semibold">{caps.find((c) => c.capability === a.capability) ? t(`conn.capShort.${a.capability.split("/")[1]}`) : a.capability}</span>
              <span className="text-mute">{a.dept_id ? nameOf.get(a.dept_id) ?? a.dept_id : t("risk.allow.company")}</span>
              <span className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${a.allow ? "bg-ok/10 text-ok" : "bg-err/10 text-err"}`}>{t(a.allow ? "risk.allow.yes" : "risk.allow.no")}</span>
              <span className="min-w-0 flex-1 truncate text-ink2">{a.reason}</span>
              {data.can_edit && <Btn disabled={busy} onClick={() => void run(() => riskApi.clearAllowance(a.dept_id, a.capability))}>{t("risk.allow.remove")}</Btn>}
            </li>
          ))}
        </ul>
      )}
      {err != null && <ErrorNote err={err} context={{ fallbackKey: "risk.allow.err" }} />}
      {data.can_edit && caps.length > 0 && (
        <div className="grid gap-2 rounded-[10px] border border-line bg-panel p-3 sm:grid-cols-2">
          <select data-testid="allow-cap" value={cap} onChange={(e) => setCap(e.target.value)} className="rounded-[10px] border border-line bg-panel px-2 py-2 text-[13px]">
            {caps.map((c) => <option key={c.capability} value={c.capability}>{t(`conn.capShort.${c.name}`)}</option>)}
          </select>
          <select data-testid="allow-dept" value={dept} onChange={(e) => setDept(e.target.value)} className="rounded-[10px] border border-line bg-panel px-2 py-2 text-[13px]">
            <option value="">{t("risk.allow.company")}</option>
            {departments.map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}
          </select>
          <input data-testid="allow-reason" value={reason} onChange={(e) => setReason(e.target.value)} placeholder={t("risk.allow.reason")}
            className="rounded-[10px] border border-line bg-panel px-3 py-2 text-[13px] sm:col-span-2" />
          <div className="flex flex-wrap gap-2 sm:col-span-2">
            <Btn data-testid="allow-save" kind="primary" disabled={busy || reason.trim().length < 3 || !cap} onClick={() => void run(() => riskApi.setAllowance({ dept_id: dept, capability: cap, allow: true, reason }))}>{t("risk.allow.allow")}</Btn>
            <Btn data-testid="allow-deny" disabled={busy || reason.trim().length < 3 || !cap} onClick={() => void run(() => riskApi.setAllowance({ dept_id: dept, capability: cap, allow: false, reason }))}>{t("risk.allow.deny")}</Btn>
          </div>
          {effectiveAllowance(data.allowances, cap, dept ? [dept] : []) && <p className="text-[12px] text-mute sm:col-span-2">{t("risk.allow.inherit")}</p>}
        </div>
      )}
    </section>
  );
}
