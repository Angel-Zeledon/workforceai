"use client";
import { Suspense, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { useT } from "@/lib/i18n";
import { oauthApi, type ConsentQuery } from "@/lib/channelsApi";
import { Btn, Card } from "@/components/ui";

const SCOPE_LABEL: Record<string, string> = {
  "requests:read": "api.scope.requestsRead", "requests:write": "api.scope.requestsWrite", "chat:write": "api.scope.chatWrite",
  "deliverables:read": "api.scope.deliverablesRead", "files:read": "api.scope.filesRead", "files:write": "api.scope.filesWrite",
  "approvals:decide": "api.scope.approvalsDecide", "traces:read": "api.scope.tracesRead", "agents:read": "api.scope.agentsRead", "usage:read": "api.scope.usageRead",
};

function Consent() {
  const { t } = useT();
  const p = useSearchParams();
  const q: ConsentQuery = {
    client_id: p.get("client_id") ?? "", redirect_uri: p.get("redirect_uri") ?? "", scope: p.get("scope") ?? "", state: p.get("state") ?? "",
    code_challenge: p.get("code_challenge") ?? "", code_challenge_method: p.get("code_challenge_method") ?? "",
  };
  const [info, setInfo] = useState<{ app_name: string; scopes: string[] } | null>(null);
  const [bad, setBad] = useState(false);
  const [busy, setBusy] = useState(false);
  useEffect(() => { oauthApi.consent(q).then(setInfo).catch(() => setBad(true)); /* eslint-disable-next-line react-hooks/exhaustive-deps */ }, []);
  const decide = async (approve: boolean) => {
    setBusy(true);
    try { window.location.assign((await oauthApi.decide({ ...q, scope: info?.scopes.join(" ") ?? q.scope }, approve)).redirect); } catch { setBad(true); setBusy(false); }
  };
  return (
    <div className="mx-auto max-w-md px-4 py-10" data-testid="oauth-consent">
      <Card title={t("oauth.title")}>
        {bad ? <p role="alert" className="text-[13px] text-err">{t("oauth.invalid")}</p> : !info ? <p className="text-[13px] text-mute">{t("oauth.loading")}</p> : (
          <div className="space-y-3 text-[13px] text-ink2">
            <p>{t("oauth.ask", { app: info.app_name })}</p>
            <ul className="list-disc space-y-0.5 pl-5">{info.scopes.map((s) => <li key={s}>{SCOPE_LABEL[s] ? t(SCOPE_LABEL[s]) : s}</li>)}</ul>
            <p className="text-mute">{t("oauth.note")}</p>
            <div className="flex gap-2">
              <Btn kind="primary" disabled={busy} data-testid="oauth-approve" onClick={() => decide(true)}>{t("oauth.approve")}</Btn>
              <Btn disabled={busy} data-testid="oauth-deny" onClick={() => decide(false)}>{t("oauth.deny")}</Btn>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}

/** Pantalla de consentimiento OAuth: la persona (ya con sesión) decide si una aplicación de su empresa actúa en su nombre. */
export default function Page() {
  return <Suspense fallback={null}><Consent /></Suspense>;
}
