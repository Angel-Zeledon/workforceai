"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { errorText } from "@/lib/errors";
import { call } from "@/lib/api";
import { MOCK } from "@/lib/config";
import { allowProblem, parseAllow, parsePorts, sortCosts, type DeptCost, type NetPolicy } from "@/lib/extNetLogic";
import { usd } from "@/lib/extAgentsLogic";
import { btnPrimary, inputCls } from "../org/shared";

/** «Permitir red interna» for external agents (platform administration changes it) and what they cost, department by department. */
export function ExtNetPanel() {
  const { t } = useT();
  const [pol, setPol] = useState<{ policy: NetPolicy; can_change: boolean } | null>(null);
  const [costs, setCosts] = useState<{ departments: DeptCost[]; total_usd: number } | null>(null);
  const [enabled, setEnabled] = useState(false);
  const [allow, setAllow] = useState("");
  const [ports, setPorts] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    if (MOCK) return;
    call<{ policy: NetPolicy; can_change: boolean }>("GET", "/external-agents/network-policy").then((r) => { setPol(r); setEnabled(r.policy.enabled); setAllow((r.policy.allow ?? []).join("\n")); setPorts((r.policy.ports ?? []).join(", ")); }).catch(() => setPol(null));
    call<{ departments: DeptCost[]; total_usd: number }>("GET", "/external-agents/costs").then(setCosts).catch(() => setCosts(null));
  }, []);
  if (!pol && !costs) return null;
  const save = async () => {
    const list = parseAllow(allow), p = parsePorts(ports);
    const problem = p.bad ? "extnet.err.ports" : allowProblem(list, enabled);
    if (problem) { setMsg({ ok: false, text: t(problem) }); return; }
    if (enabled && !window.confirm(t("extnet.confirm"))) return;
    try {
      const r = await call<{ policy: NetPolicy; can_change: boolean }>("PUT", "/external-agents/network-policy", { enabled, allow: list, ports: p.ports });
      setPol(r); setMsg({ ok: true, text: t("adm.saved") });
    } catch (e) { setMsg({ ok: false, text: errorText(e) }); }
  };
  return (
    <section className="grid gap-2 rounded-[10px] border border-line bg-panel px-3 py-2.5" data-testid="ext-net">
      {pol && (
        <div className="grid gap-2">
          <h2 className="text-[13px] font-semibold">{t("extnet.title")}</h2>
          <p className="text-[12px] text-mute">{t("extnet.help")}</p>
          <label className="flex items-center gap-2 text-[12.5px]"><input type="checkbox" disabled={!pol.can_change} checked={enabled} onChange={(e) => setEnabled(e.target.checked)} data-testid="extnet-enabled" />{t("extnet.enable")}</label>
          <label className="grid gap-1 text-[12px] font-semibold">{t("extnet.allow")}<textarea rows={3} disabled={!pol.can_change} value={allow} onChange={(e) => setAllow(e.target.value)} placeholder="10.20.0.0/16" className={inputCls} /><span className="text-[11px] font-normal text-mute">{t("extnet.allow.hint")}</span></label>
          <label className="grid gap-1 text-[12px] font-semibold">{t("extnet.ports")}<input disabled={!pol.can_change} value={ports} onChange={(e) => setPorts(e.target.value)} className={inputCls} /></label>
          {pol.can_change ? <div><button type="button" className={btnPrimary} onClick={save} data-testid="extnet-save">{t("adm.ret.save")}</button></div> : <p className="text-[12px] text-mute">{t("extnet.platformOnly")}</p>}
          {msg && <p role={msg.ok ? "status" : "alert"} className={`text-[12px] ${msg.ok ? "text-emerald-700" : "text-red-600"}`}>{msg.text}</p>}
        </div>
      )}
      {costs && costs.departments.length > 0 && (
        <div className="grid gap-1" data-testid="ext-costs">
          <h3 className="text-[12.5px] font-semibold">{t("extnet.costs")}</h3>
          <ul className="grid gap-1">{sortCosts(costs.departments).map((d) => <li key={d.office_id} className="flex justify-between text-[12.5px]"><span>{d.office_name}</span><span className="text-mute">{t("extnet.calls", { n: d.calls })} · <b className="text-ink">{usd(d.cost_usd)}</b></span></li>)}</ul>
          <p className="text-[12px] text-mute">{t("extnet.total")}: {usd(costs.total_usd)}</p>
        </div>
      )}
    </section>
  );
}
