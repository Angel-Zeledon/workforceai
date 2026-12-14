"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { call } from "@/lib/api";
import { usePreferences } from "@/lib/preferences";
import { useT } from "@/lib/i18n";
import type { Approval } from "@/lib/types";
import { currentSubscription, disablePush, enablePush, getPushConfig, pushSupported, sendLabels, type PushConfig } from "@/lib/push";
import { useCan, useSession } from "@/lib/session";
import { behalfLine, decidersLine, itemDecidable } from "@/lib/inboxLogic";
import { OrgIndicator } from "../auth/OrgIndicator";
import { Progress } from "../ui";
import { ApprovalReason } from "./ApprovalReason";
import { PendingCard } from "./PendingCard";
import { RememberApproval } from "./RememberApproval";
import { ConceptHelp } from "../concepts/ConceptHelp";
import { useAssistForm } from "@/lib/uiActions/useAssistForm";

type PushState = "loading" | "unsupported" | "unavailable" | "denied" | "off" | "on";

function PushControl() {
  const { t } = useT();
  const [state, setState] = useState<PushState>("loading");
  const [cfg, setCfg] = useState<PushConfig | null>(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(false);

  useEffect(() => {
    let live = true;
    (async () => {
      if (!pushSupported()) { if (live) setState("unsupported"); return; }
      let c: PushConfig = { enabled: false };
      try { c = await getPushConfig(); } catch { /* treated as unavailable */ }
      if (!live) return;
      setCfg(c);
      if (!c.enabled || !c.public_key) { setState("unavailable"); return; }
      if (Notification.permission === "denied") { setState("denied"); return; }
      const sub = await currentSubscription().catch(() => null);
      if (live) setState(sub && Notification.permission === "granted" ? "on" : "off");
    })();
    return () => { live = false; };
  }, []);

  // Keep the worker's notification texts in the user's language.
  useEffect(() => {
    sendLabels({
      risk_low: t("risk.low"), risk_medium: t("risk.medium"), risk_high: t("risk.high"), fallbackTitle: t("approvals.push.fallbackTitle"),
      request_done: t("push.request.done"), request_failed: t("push.request.failed"), request_body: t("push.request.body"),
      help_one: t("push.help.one"), help_many: t("push.help.many"), help_body: t("push.help.body"),
    }).catch(() => {});
  }, [t]);

  const toggle = async (on: boolean) => {
    if (!cfg?.public_key) return;
    setBusy(true); setErr(false);
    try {
      if (on) setState((await enablePush(cfg.public_key)) === "granted" ? "on" : "denied");
      else { await disablePush(); setState("off"); }
    } catch { setErr(true); }
    setBusy(false);
  };

  if (state === "loading") return null;
  const note: Partial<Record<PushState, string>> = {
    unsupported: t("approvals.push.unsupported"), unavailable: t("approvals.push.unavailable"),
    denied: t("approvals.push.denied"), on: t("approvals.push.on"), off: t("approvals.push.hint"),
  };
  return (
    <section className="rounded-lg border border-line bg-panel p-3" data-testid="push-control">
      <p className="text-[13px] text-ink2" data-testid="push-status">{note[state]}</p>
      {(state === "off" || state === "on") && (
        <button type="button" data-testid={state === "off" ? "enable-notifications" : "disable-notifications"} disabled={busy}
          onClick={() => toggle(state === "off")}
          className="mt-2 min-h-[44px] w-full rounded-md border border-accent bg-accent px-4 text-sm font-semibold text-white disabled:opacity-50 data-[on=true]:border-line-strong data-[on=true]:bg-panel data-[on=true]:text-ink"
          data-on={state === "on"}>
          {state === "off" ? t("approvals.push.enable") : t("approvals.push.disable")}
        </button>
      )}
      {err && <p role="alert" className="mt-2 text-[12px] text-err">{t("approvals.push.error")}</p>}
    </section>
  );
}

function ApprovalItem({ a, focused, onDone }: { a: Approval; focused: boolean; onDone: () => void }) {
  const { t } = useT();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState(false);
  // D3: an office's approvals are decided by its responsibles (the server says so per approval), whatever the role
  const roleCan = useCan("approvals:decide");
  const can = itemDecidable(a, roleCan);
  const deciders = can ? "" : decidersLine(a);
  const [reason, setReason] = useState("");
  const selfOnly = !!a.self_only;
  const needReason = selfOnly && reason.trim().length < 10;
  const decide = async (d: "approve" | "reject", scope?: "session" | "project") => {
    setBusy(true); setErr(false);
    try { await call("POST", `/approvals/${encodeURIComponent(a.id)}/decision`, { decision: d, ...(scope ? { scope } : {}), ...(selfOnly && d === "approve" ? { note: reason.trim() } : {}) }); onDone(); }
    catch { setErr(true); setBusy(false); }
  };
  // voice / typed control: only the approval the person opened (focused); approving or rejecting is always confirmed first,
  // «approve all» is not an action the assistant runs
  const hi = useAssistForm("approval-decision", {
    enabled: focused && can && a.status === "pending",
    values: { reason },
    set: { reason: setReason },
    locked: selfOnly ? [] : ["reason"],
    actions: { approve: async () => { if (!needReason) await decide("approve"); }, reject: () => decide("reject") },
  });
  // Only internal, reversible actions of a project can be remembered (the server checks it again).
  const canRemember = !!a.standing_eligible && !!a.project_id;
  const total = a.required_approvals ?? 1;
  const done = a.decisions?.length ?? 0;
  return (
    <PendingCard kind="approval" variant="full" as="li" testId={`approval-card-${a.id}`} agentId={a.agent_id} title={a.title} action={a.action} risk={a.risk}
      border={focused ? "border-accent ring-2 ring-accent/30" : "border-line"}
      rootProps={{ "aria-current": focused ? "true" : undefined }}
      context={focused ? <span className="font-medium text-accent">{t("approvals.mobile.focused")}</span> : undefined}
      body={<>
        {a.details && <p className="mt-2 text-[13px] leading-snug text-ink2 [overflow-wrap:anywhere]">{a.details}</p>}
        {a.decisions?.some((d) => d.self_approved_no_other) && <p data-testid={`approval-self-flag-${a.id}`} className="mt-1.5 rounded-md border border-warn/30 bg-warn/5 px-2 py-1.5 text-[12px] text-warn">{t("doa.selfFlag", { note: a.decisions.find((d) => d.self_approved_no_other)?.note ?? "" })}</p>}
        {a.required_role && <p data-testid={`approval-role-${a.id}`} className="mt-1 text-[12px] text-mute">{t("approvals.mobile.requiredRole", { role: a.required_role })}</p>}
      </>}
      why={a.status === "pending" ? <ApprovalReason a={a} className="mt-2 bg-panel2" /> : null}
      actions={<>
        {total > 1 && (
          <div className="mb-3" data-testid={`approval-progress-${a.id}`}>
            <div className="mb-1 flex justify-between text-[12px] text-ink2">
              <span>{t("approvals.mobile.progress", { done, total })}</span>
              <span className="text-mute">{t("approvals.mobile.doubleApproval")}</span>
            </div>
            <Progress value={(done / total) * 100} />
          </div>
        )}
        {!can && <p data-testid={`approval-deciders-${a.id}`} className="rounded-md border border-line bg-panel2 px-3 py-2 text-[12.5px] text-ink2">{deciders ? t("approvalInbox.decidedBy", { names: deciders }) : t("approvals.noPermission")}</p>}
        {can && behalfLine(a) && <p data-testid={`approval-on-behalf-${a.id}`} className="mb-3 rounded-md border border-line bg-panel2 px-3 py-2 text-[12.5px] text-ink2">{t("approvalInbox.onBehalf", { names: behalfLine(a) })}</p>}
        {can && selfOnly && (
          <div className="mb-3 rounded-md border border-accent/30 bg-accent/5 px-3 py-2 text-[12.5px] text-accent" data-testid={`approval-self-only-${a.id}`}>
            <p>{t("doa.selfOnly")}</p>
            <label className="mt-2 block text-[11.5px] font-medium text-ink2">{t("doa.selfReason")}
              <textarea data-testid={`approval-self-reason-${a.id}`} rows={2} value={reason} onChange={(e) => setReason(e.target.value)} className={`mt-1 w-full rounded-md border border-line bg-panel px-2 py-1.5 text-[13px] text-ink ${hi("reason")}`} />
            </label>
            {needReason && <p className="mt-1 text-[11.5px] text-mute">{t("doa.selfReasonHelp")}</p>}
          </div>
        )}
        {can && <div className="grid grid-cols-2 gap-3">
          <button type="button" data-testid={`approval-approve-${a.id}`} disabled={busy || needReason} onClick={() => decide("approve")}
            className="min-h-[48px] rounded-md border border-accent bg-accent text-sm font-semibold text-white hover:bg-accent-hover disabled:opacity-40">{canRemember && !selfOnly ? t("approvals.approveOnce") : t("approvals.approve")}</button>
          <button type="button" data-testid={`approval-reject-${a.id}`} disabled={busy} onClick={() => decide("reject")}
            className="min-h-[48px] rounded-md border border-line-strong bg-panel text-sm font-semibold text-ink hover:bg-panel2 disabled:opacity-40">{t("approvals.reject")}</button>
        </div>}
        {can && canRemember && !selfOnly && (
          <div className="mt-3 grid grid-cols-2 gap-3">
            <button type="button" data-testid={`approval-session-${a.id}`} disabled={busy} onClick={() => decide("approve", "session")}
              className="min-h-[44px] rounded-md border border-line-strong text-[13px] font-semibold text-ink hover:bg-panel2 disabled:opacity-40">{t("approvals.approveSession")}</button>
            <button type="button" data-testid={`approval-project-${a.id}`} disabled={busy} onClick={() => decide("approve", "project")}
              className="min-h-[44px] rounded-md border border-line-strong text-[13px] font-semibold text-ink hover:bg-panel2 disabled:opacity-40">{t("approvals.approveProject")}</button>
          </div>
        )}
        {can && roleCan && <div className="mt-2 flex flex-wrap justify-center"><RememberApproval a={a} busy={busy} setBusy={setBusy} onDone={() => { setBusy(false); onDone(); }} /></div>}
        {err && <p role="alert" className="mt-2 text-[12px] text-err">{t("approvals.decideError")}</p>}
      </>} />
  );
}

/** An approval that is no longer pending: the same card, read-only, with its outcome. */
function ResolvedItem({ a }: { a: Approval }) {
  const { t } = useT();
  const approved = a.status === "approved";
  return (
    <PendingCard kind="approval" variant="full" testId={`approval-resolved-${a.id}`} agentId={a.agent_id} title={a.title} action={a.action} risk={a.risk}
      body={a.details ? <p className="mt-2 text-[13px] leading-snug text-ink2 [overflow-wrap:anywhere]">{a.details}</p> : null}
      actions={<p data-testid={`approval-outcome-${a.id}`} data-status={a.status} className="rounded-md border border-line bg-panel2 px-3 py-2 text-[12.5px] font-medium text-ink">{approved ? t("approvals.mobile.outcome.approved") : t("approvals.mobile.outcome.rejected")}</p>} />
  );
}

/** Mobile-first list of pending approvals. `focusId` comes from a notification link. */
export function ApprovalsMobile({ focusId }: { focusId?: string }) {
  const { t } = useT();
  const hydrate = usePreferences((s) => s.hydrate);
  const signedIn = useSession((s) => s.status === "authenticated");
  const [items, setItems] = useState<Approval[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [resolved, setResolved] = useState<Approval | null>(null);
  useEffect(() => { hydrate(); }, [hydrate]);

  const load = useCallback(async () => {
    try {
      const r = await call<Approval[] | { items: Approval[] }>("GET", "/approvals?status=pending");
      const list = Array.isArray(r) ? r : r.items ?? [];
      setItems(list.filter((a) => a.status === "pending"));
      setFailed(false);
    } catch { setFailed(true); }
  }, []);
  useEffect(() => {
    load();
    const id = setInterval(load, 15000);
    const onVis = () => { if (document.visibilityState === "visible") load(); };
    document.addEventListener("visibilitychange", onVis);
    return () => { clearInterval(id); document.removeEventListener("visibilitychange", onVis); };
  }, [load]);

  const sorted = (items ?? []).slice().sort((a, b) => (a.id === focusId ? -1 : b.id === focusId ? 1 : +new Date(b.created_at) - +new Date(a.created_at)));
  const focusGone = !!focusId && items !== null && !items.some((a) => a.id === focusId);
  // the opened approval is no longer pending: look it up among all of them to show it read-only with its result
  useEffect(() => {
    if (!focusId || !focusGone) { setResolved(null); return; }
    let live = true;
    call<Approval[] | { items: Approval[] }>("GET", "/approvals").then((r) => {
      const all = Array.isArray(r) ? r : r.items ?? [];
      if (live) setResolved(all.find((a) => a.id === focusId && a.status !== "pending") ?? null);
    }).catch(() => undefined);
    return () => { live = false; };
  }, [focusId, focusGone]);
  return (
    <main className="mx-auto min-h-full max-w-xl space-y-3 bg-bg px-4 pb-[max(2.5rem,env(safe-area-inset-bottom))] pt-5" data-testid="approvals-page">
      <header>
        <div className="flex items-center gap-1.5"><h1 className="text-[18px] sm:text-xl font-bold text-ink">{t("approvals.mobile.title")}</h1><ConceptHelp concept="pending" /></div>
        <p className="text-[13px] text-mute">{t("approvals.mobile.subtitle")}</p>
        {signedIn && <OrgIndicator className="mt-1 text-[12px] font-medium text-ink2" />}
        <Link href="/approvals/inbox" data-testid="approvals-fast-mode" className="mt-2 inline-flex min-h-[40px] items-center rounded-md border border-accent/40 px-3 text-[13px] font-semibold text-accent">{t("approvalInbox.fastMode")}</Link>
      </header>
      <PushControl />
      {failed && (
        <div role="alert" className="flex items-center justify-between gap-3 rounded-lg border border-err/40 bg-err/10 p-3 text-[13px] text-err">
          <span>{t("approvals.mobile.loadError")}</span>
          <button type="button" data-testid="approvals-retry" onClick={load} className="min-h-[44px] rounded-md border border-err/40 px-3 font-semibold">{t("approvals.mobile.retry")}</button>
        </div>
      )}
      {focusGone && (
        <section data-testid="approval-not-pending" className="space-y-2">
          <p role="status" className="rounded-lg border border-line bg-panel p-3 text-[13px] text-ink2">{t("approvals.mobile.notPending")}</p>
          {resolved && <ResolvedItem a={resolved} />}
          {sorted.length > 0 && <h2 className="pt-2 text-[12px] font-semibold uppercase tracking-wide text-mute">{t("approvals.mobile.others")}</h2>}
        </section>
      )}
      {items && items.length === 0 && !failed && <p data-testid="approvals-empty" className="py-8 text-center text-[14px] text-mute">{t("approvals.mobile.empty")}</p>}
      <ul className="space-y-3" aria-label={t("approvals.mobile.title")}>
        {sorted.map((a) => <ApprovalItem key={a.id} a={a} focused={a.id === focusId} onDone={load} />)}
      </ul>
      <Link href="/" className="block min-h-[44px] pt-3 text-center text-[13px] font-medium text-accent underline">{t("approvals.mobile.openOffice")}</Link>
    </main>
  );
}
