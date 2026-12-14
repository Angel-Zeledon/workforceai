"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { observabilityApi, type IdentityView } from "@/lib/observabilityApi";
import { identityStateKey, shortFingerprint } from "@/lib/observabilityLogic";
import { statusOf } from "@/lib/permissionsApi";
import { Btn, Card, Loading } from "../ui";
import { ErrorNote } from "../ui/ErrorNote";
import { inputCls } from "../org/shared";

/** The identity card of an agent: who it is, whose it is, where it works, what it may do, and the state of the signed
 *  credentials it carries to tools, connectors and other agents. Whoever manages the agent can revoke them at once.
 *  Contract: backend/internal/api/agent_identity.go. */
export function IdentitySection({ id }: { id: string }) {
  const { t } = useT();
  const [view, setView] = useState<IdentityView | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [absent, setAbsent] = useState(false);
  const [asking, setAsking] = useState(false);
  const [reason, setReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const load = useCallback(async () => {
    try { setView(await observabilityApi.identity(id)); setErr(null); } catch (e) { if (statusOf(e) === 404 || statusOf(e) === 503) setAbsent(true); else setErr(e); }
  }, [id]);
  useEffect(() => { void load(); }, [load]);

  if (absent) return null; // the platform does not issue identities (no signing key configured)
  if (err != null) return <Card title={t("ident.title")}><ErrorNote err={err} onRetry={() => void load()} context={{ fallbackKey: "ident.err.load" }} /></Card>;
  if (!view) return <Card title={t("ident.title")}><Loading rows={2} /></Card>;
  const c = view.card;

  const revoke = async () => {
    setBusy(true); setFailed(false);
    try { setView(await observabilityApi.revoke(id, reason.trim())); setAsking(false); setReason(""); } catch { setFailed(true); } finally { setBusy(false); }
  };

  return (
    <Card title={t("ident.title")} help="agentIdentity" right={<span data-testid="ident-state" className="rounded-full bg-panel2 px-2 py-0.5 text-[11.5px] font-medium text-ink2">{t(identityStateKey(c.state))}</span>}>
      <div data-testid="agent-identity" className="grid gap-3 text-[13px] text-ink2">
        <p>{t("ident.intro")}</p>
        <dl className="grid grid-cols-[8.5rem_1fr] gap-y-1.5">
          <dt>{t("ident.who")}</dt><dd className="text-ink">{c.name}</dd>
          <dt>{t("ident.owner")}</dt><dd className="text-ink">{c.owner_name || "-"}</dd>
          <dt>{t("ident.office")}</dt><dd className="text-ink">{c.office_name || t("obs.general")}</dd>
          {c.purpose && <><dt>{t("ident.purpose")}</dt><dd className="text-ink">{c.purpose}</dd></>}
          <dt>{t("ident.version")}</dt><dd className="text-ink">{c.version || "-"}</dd>
          <dt>{t("ident.fingerprint")}</dt><dd className="font-mono text-ink">{shortFingerprint(c.fingerprint) || "-"}</dd>
          <dt>{t("ident.issued")}</dt><dd className="text-ink">{c.last_issued ? t("ident.issued.line", { when: fmtDateTime(c.last_issued), n: c.issued_24h }) : t("ident.issued.none")}</dd>
          {c.permissions.length > 0 && <><dt>{t("ident.permissions")}</dt><dd className="text-ink">{c.permissions.slice(0, 12).join(", ")}</dd></>}
        </dl>
        {c.state === "revoked" && c.revoked_at && <p className="text-err" data-testid="ident-revoked">{t("ident.revoked.line", { when: fmtDateTime(c.revoked_at) })}</p>}
        {view.can_revoke && !asking && (
          <div><Btn kind="danger" onClick={() => setAsking(true)} data-testid="ident-revoke">{t("ident.revoke")}</Btn></div>
        )}
        {view.can_revoke && asking && (
          <div className="grid gap-2 rounded-[10px] border border-line p-3" data-testid="ident-revoke-form">
            <p>{t("ident.revoke.help")}</p>
            <input className={inputCls} value={reason} maxLength={200} onChange={(e) => setReason(e.target.value)} placeholder={t("ident.revoke.reason")} />
            {failed && <p role="alert" className="text-xs text-err">{t("ident.revoke.error")}</p>}
            <div className="flex gap-2">
              <Btn kind="danger" disabled={busy} onClick={() => void revoke()} data-testid="ident-revoke-confirm">{t("ident.revoke.confirm")}</Btn>
              <Btn onClick={() => setAsking(false)}>{t("common.close")}</Btn>
            </div>
          </div>
        )}
      </div>
    </Card>
  );
}
