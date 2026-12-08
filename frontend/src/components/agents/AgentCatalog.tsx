"use client";
import { useCallback, useEffect, useState } from "react";
import { fmtDateTime, useT } from "@/lib/i18n";
import { agentCatalogApi } from "@/lib/agentCatalogApi";
import {
  CATALOG_SUMMARY_MAX, catalogErrKey, groupItems, proposableAgents, reasonKeys, statusKey, statusTone, testRatio,
  type CatItem, type CatalogData, type Tone,
} from "@/lib/agentCatalogLogic";
import { btnGhost, btnPrimary } from "../org/shared";
import { copyNotice } from "@/lib/tenureLogic";

const TONE: Record<Tone, string> = {
  good: "border-emerald-300 bg-emerald-50 text-emerald-800",
  mixed: "border-amber-300 bg-amber-50 text-amber-800",
  bad: "border-red-300 bg-red-50 text-red-700",
  plain: "border-line bg-panel2 text-mute",
};

/**
 * "Catálogo": the agents the company shares between departments. Everybody reads it; leaders propose an agent of their
 * department (only if its employee test passed), the direction approves it (never its own proposal) and a department
 * uses it by hiring its own copy: no memory, files or conversations travel.
 */
export function AgentCatalog() {
  const { t } = useT();
  const [data, setData] = useState<CatalogData | null>(null);
  const [loadError, setLoadError] = useState(false);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [propose, setPropose] = useState(false);
  const [using, setUsing] = useState<string | null>(null);
  const [notice, setNotice] = useState("");

  const load = useCallback(() => {
    setLoadError(false);
    agentCatalogApi.list().then(setData).catch(() => setLoadError(true));
  }, []);
  useEffect(load, [load]);

  const act = async (key: string, fn: () => Promise<unknown>, done = "") => {
    setBusy(key); setError(""); setNotice("");
    try { await fn(); setNotice(done); setUsing(null); setPropose(false); load(); }
    catch (e) { setError(t(catalogErrKey(e))); }
    finally { setBusy(""); }
  };

  if (loadError) return <div role="alert" data-testid="catalog-error" className="text-sm font-semibold text-red-600">{t("catalog.error.load")} <button type="button" onClick={load} className="underline">{t("org.retry")}</button></div>;
  if (!data) return <div className="text-sm text-mute">{t("org.loading")}</div>;

  const g = groupItems(data.items);
  const options = proposableAgents(data);

  return (
    <div className="grid min-w-0 grid-cols-1 gap-4" data-testid="agent-catalog">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <p className="max-w-2xl text-[13px] text-mute">{t("catalog.intro")}</p>
        {options.length > 0 && <button type="button" data-testid="catalog-propose-open" onClick={() => setPropose((v) => !v)} className={btnPrimary}>{t("catalog.propose.open")}</button>}
      </div>
      {error && <div role="alert" data-testid="catalog-action-error" className="rounded-[10px] border border-red-300 bg-red-50 px-3 py-2 text-[13px] font-semibold text-red-700">{error}</div>}
      {notice && <div role="status" className="rounded-[10px] border border-emerald-300 bg-emerald-50 px-3 py-2 text-[13px] font-semibold text-emerald-800">{notice}</div>}
      {propose && <ProposePanel options={options} busy={busy === "propose"} minCases={data.min_cases}
        onCancel={() => setPropose(false)} onSend={(agent, summary) => act("propose", () => agentCatalogApi.propose(agent, summary), t("catalog.proposed"))} />}

      <section aria-label={t("catalog.section.published")} className="grid min-w-0 grid-cols-1 gap-2">
        <h2 className="text-[13px] font-semibold">{t("catalog.section.published")}</h2>
        {g.published.length === 0 && <p className="text-[13px] text-mute" data-testid="catalog-empty">{t("catalog.empty")}</p>}
        <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2" data-testid="catalog-published">
          {g.published.map((i) => (
            <Card key={i.id} item={i} offices={data.offices} busy={busy} using={using === i.id}
              onUse={() => setUsing(using === i.id ? null : i.id)}
              onConfirmUse={(office) => act(`use:${i.id}`, () => agentCatalogApi.use(i.id, office), t("catalog.used"))}
              onWithdraw={() => act(`withdraw:${i.id}`, () => agentCatalogApi.withdraw(i.id), t("catalog.withdrawn"))}
              onResubmit={() => act(`resubmit:${i.id}`, () => agentCatalogApi.resubmit(i.id), t("catalog.proposed"))}
              onApprove={() => undefined} onReject={() => undefined} />
          ))}
        </ul>
      </section>

      {g.pending.length > 0 && (
        <section aria-label={t("catalog.section.pending")} className="grid min-w-0 grid-cols-1 gap-2">
          <h2 className="text-[13px] font-semibold">{t("catalog.section.pending")}</h2>
          <ul className="grid grid-cols-1 gap-3 sm:grid-cols-2" data-testid="catalog-pending">
            {g.pending.map((i) => (
              <Card key={i.id} item={i} offices={data.offices} busy={busy} using={false} onUse={() => undefined} onConfirmUse={() => undefined}
                onWithdraw={() => act(`withdraw:${i.id}`, () => agentCatalogApi.withdraw(i.id), t("catalog.withdrawn"))}
                onResubmit={() => undefined}
                onApprove={() => act(`approve:${i.id}`, () => agentCatalogApi.approve(i.id), t("catalog.approved"))}
                onReject={() => act(`reject:${i.id}`, () => agentCatalogApi.reject(i.id), t("catalog.rejected"))} />
            ))}
          </ul>
        </section>
      )}

      {g.closed.length > 0 && (
        <details className="rounded-[10px] border border-line bg-panel px-3 py-2" data-testid="catalog-closed">
          <summary className="cursor-pointer text-[13px] font-semibold">{t("catalog.section.closed", { n: g.closed.length })}</summary>
          <ul className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
            {g.closed.map((i) => (
              <Card key={i.id} item={i} offices={data.offices} busy={busy} using={false} onUse={() => undefined} onConfirmUse={() => undefined}
                onWithdraw={() => undefined} onApprove={() => undefined} onReject={() => undefined}
                onResubmit={() => act(`resubmit:${i.id}`, () => agentCatalogApi.resubmit(i.id), t("catalog.proposed"))} />
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

function ProposePanel({ options, busy, minCases, onSend, onCancel }: {
  options: { agent_id: string; name: string; title: string; office_name: string }[]; busy: boolean; minCases: number;
  onSend: (agentId: string, summary: string) => void; onCancel: () => void;
}) {
  const { t } = useT();
  const [agent, setAgent] = useState(options[0]?.agent_id ?? "");
  const [summary, setSummary] = useState("");
  return (
    <div className="grid gap-3 rounded-[10px] border border-accent/30 bg-accent-soft/40 p-3" data-testid="catalog-propose">
      <p className="text-[12.5px] text-ink2">{t("catalog.propose.gate", { n: minCases })}</p>
      <label className="grid gap-1 text-[12px] font-semibold">{t("catalog.propose.agent")}
        <select value={agent} onChange={(e) => setAgent(e.target.value)} data-testid="catalog-propose-agent" className="min-h-10 rounded-md border border-line bg-panel px-2 text-[13px] font-normal sm:min-h-0 sm:py-1.5">
          {options.map((o) => <option key={o.agent_id} value={o.agent_id}>{o.name} · {o.title} · {o.office_name}</option>)}
        </select>
      </label>
      <label className="grid gap-1 text-[12px] font-semibold">{t("catalog.propose.summary")}
        <textarea value={summary} maxLength={CATALOG_SUMMARY_MAX} rows={3} onChange={(e) => setSummary(e.target.value)} data-testid="catalog-propose-summary"
          placeholder={t("catalog.propose.summary.hint")} className="rounded-md border border-line bg-panel px-2 py-1.5 text-[13px] font-normal" />
      </label>
      <div className="flex flex-wrap gap-2">
        <button type="button" disabled={busy || !agent} data-testid="catalog-propose-send" onClick={() => onSend(agent, summary)} className={btnPrimary}>{t("catalog.propose.send")}</button>
        <button type="button" onClick={onCancel} className={btnGhost}>{t("catalog.cancel")}</button>
      </div>
    </div>
  );
}

function Card({ item: i, offices, busy, using, onUse, onConfirmUse, onWithdraw, onResubmit, onApprove, onReject }: {
  item: CatItem; offices: { id: string; name: string }[]; busy: string; using: boolean;
  onUse: () => void; onConfirmUse: (office: string) => void; onWithdraw: () => void; onResubmit: () => void; onApprove: () => void; onReject: () => void;
}) {
  const { t } = useT();
  const [office, setOffice] = useState(offices[0]?.id ?? "");
  const reasons = reasonKeys(i.review_reasons);
  const owners = i.owners.length > 0 ? i.owners.map((o) => o.name).join(", ") : i.proposed_by_name;
  const working = busy.endsWith(`:${i.id}`);
  // using it creates a COPY in the chosen department: said before confirming, with the department's name
  const notice = copyNotice(offices.find((o) => o.id === office)?.name ?? "");
  return (
    <li data-testid={`catalog-card-${i.source_agent_id}`} data-status={i.status} className="grid min-w-0 grid-cols-1 content-start gap-2 rounded-[10px] border border-line bg-panel p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0"><div className="text-[14px] font-semibold">{i.name}</div><div className="text-[12px] text-mute">{i.title}</div></div>
        <span className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${TONE[statusTone(i.status)]}`}>{t(statusKey(i.status))}</span>
      </div>
      <p className="text-[13px] text-ink2">{i.summary}</p>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-[12px]">
        <dt className="text-mute">{t("catalog.origin")}</dt><dd>{i.office_name}</dd>
        <dt className="text-mute">{t("catalog.owner")}</dt><dd>{owners || "–"}</dd>
        <dt className="text-mute">{t("catalog.test")}</dt><dd data-testid="catalog-test">{t("catalog.test.value", { ratio: testRatio(i), score: i.test_score })}</dd>
        <dt className="text-mute">{t("catalog.usedBy")}</dt>
        <dd>{i.used_by.length === 0 ? t("catalog.usedBy.none") : [...new Set(i.used_by.map((u) => u.office_name))].join(", ")}</dd>
        {i.decided_at && i.status === "published" && (<><dt className="text-mute">{t("catalog.approvedBy")}</dt><dd>{t("catalog.approvedBy.value", { who: i.decided_by_name || t("catalog.direction"), when: fmtDateTime(i.decided_at) })}</dd></>)}
        {i.note && (<><dt className="text-mute">{t("catalog.note")}</dt><dd>{i.note}</dd></>)}
      </dl>
      {i.status === "in_review" && (
        <div className="rounded-md border border-amber-300 bg-amber-50 px-2 py-1.5 text-[12px] text-amber-900" data-testid="catalog-review-reasons">
          <div className="font-semibold">{t("catalog.review.title")}</div>
          <ul className="list-disc pl-4">{reasons.map((k) => <li key={k}>{t(k)}</li>)}</ul>
        </div>
      )}
      <div className="flex flex-wrap gap-2">
        {i.can_use && (offices.length > 0
          ? <button type="button" data-testid={`catalog-use-${i.source_agent_id}`} onClick={onUse} className={btnPrimary}>{t("catalog.use")}</button>
          : <span className="text-[12px] text-mute">{t("catalog.use.noOffice")}</span>)}
        {i.can_review && <button type="button" disabled={working} data-testid={`catalog-approve-${i.source_agent_id}`} onClick={onApprove} className={btnPrimary}>{t("catalog.approve")}</button>}
        {i.can_review && <button type="button" disabled={working} data-testid={`catalog-reject-${i.source_agent_id}`} onClick={onReject} className={btnGhost}>{t("catalog.reject")}</button>}
        {i.status === "pending" && !i.can_review && <span className="text-[12px] text-mute">{t("catalog.waiting")}</span>}
        {i.can_resubmit && <button type="button" disabled={working} data-testid={`catalog-resubmit-${i.source_agent_id}`} onClick={onResubmit} className={btnGhost}>{t("catalog.resubmit")}</button>}
        {i.can_withdraw && <button type="button" disabled={working} data-testid={`catalog-withdraw-${i.source_agent_id}`} onClick={onWithdraw} className={btnGhost}>{t("catalog.withdraw")}</button>}
      </div>
      {using && (
        <div className="grid gap-2 rounded-md border border-line bg-panel2 p-2" data-testid="catalog-use-panel">
          <p className="rounded-md border border-accent/30 bg-accent-soft/40 px-2 py-1.5 text-[12px] font-semibold text-ink2" data-testid="catalog-copy-notice">{t(notice.key, notice.vars)}</p>
          <label className="grid gap-1 text-[12px] font-semibold">{t("catalog.use.office")}
            <select value={office} onChange={(e) => setOffice(e.target.value)} data-testid="catalog-use-office" className="min-h-10 rounded-md border border-line bg-panel px-2 text-[13px] font-normal sm:min-h-0 sm:py-1.5">
              {offices.map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          </label>
          <div><button type="button" disabled={working || !office} data-testid="catalog-use-confirm" onClick={() => onConfirmUse(office)} className={btnPrimary}>{t("catalog.use.confirm")}</button></div>
        </div>
      )}
    </li>
  );
}
