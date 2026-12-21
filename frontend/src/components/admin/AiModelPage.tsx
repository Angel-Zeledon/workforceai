"use client";
import { useEffect, useState } from "react";
import { useT } from "@/lib/i18n";
import { go } from "@/lib/navBridge";
import { companyHref } from "@/lib/companyHomeLogic";
import { modelRoutingApi } from "@/lib/modelRoutingApi";
import { personQuotaApi } from "@/lib/personQuotaApi";
import type { RoutingView } from "@/lib/modelRoutingLogic";
import { ModelProviderSettings } from "../settings/ModelProviderSettings";
import { Btn, Loading } from "../ui";
import { AdminModelRouting } from "./AdminModelRouting";
import { DeptModelsList } from "./DeptModelsList";
import { Notice, Panel, useErrText, useLoad } from "./AdminParts";

/**
 * «Modelo de IA» (Empresa › Seguridad): where the models run (in the cloud with the company's key, or on its own servers),
 * and what the accounts of each department may use and spend. The rules follow the account, not the assistant. Only an
 * administrator account changes anything: the server decides, everyone else reads.
 */
export function AiModelPage() {
  const { t } = useT();
  const errText = useErrText();
  const { data, err, reload } = useLoad(() => modelRoutingApi.get());
  const quota = useLoad(() => personQuotaApi.people().catch(() => null));
  const [view, setView] = useState<RoutingView | null>(null);
  const [busy, setBusy] = useState(false);
  const [n, setN] = useState(0); // remounts the rows after a refused change, so they show what is saved
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  useEffect(() => { if (data) setView(data); }, [data]);
  const fail = (e: unknown) => setMsg({ kind: "err", text: errText(e) });
  const run = async (f: () => Promise<RoutingView>) => {
    setBusy(true); setMsg(null);
    try { setView(await f()); setMsg({ kind: "ok", text: t("adm.saved") }); } catch (e) { fail(e); setN((x) => x + 1); } finally { setBusy(false); }
  };
  return (
    <div className="space-y-5" data-testid="ai-model-page">
      <ModelProviderSettings onChanged={reload} />
      <Panel title={t("dmodel.title")} body={t("dmodel.body")} testid="dept-models-panel">
        {view && !view.can_edit && <Notice kind="warn">{t("mrt.readOnly")}</Notice>}
        {err && <Notice kind="err">{err}</Notice>}
        {msg && <Notice kind={msg.kind}>{msg.text}</Notice>}
        {!view && !err && <Loading rows={3} />}
        {view && <DeptModelsList key={n} view={view} quota={quota.data} busy={busy} run={run} onError={fail}
          onQuota={() => { setMsg({ kind: "ok", text: t("adm.saved") }); quota.reload(); }} />}
        <Btn onClick={() => go(companyHref("budget", "spend"))}>{t("dmodel.budget")}</Btn>
      </Panel>
      <details data-testid="ai-model-advanced" className="rounded-xl border border-line bg-panel p-5">
        <summary className="cursor-pointer text-[14px] font-semibold text-ink">{t("dmodel.advanced")}</summary>
        <div className="mt-4"><AdminModelRouting /></div>
      </details>
    </div>
  );
}
