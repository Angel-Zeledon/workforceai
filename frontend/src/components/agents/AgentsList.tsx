"use client";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";
import { useT } from "@/lib/i18n";
import { useStore } from "@/lib/store";
import { stateMeta } from "@/lib/meta";
import { officesApi } from "@/lib/officesApi";
import type { DirectoryEntry, OfficesResponse } from "@/lib/officesLogic";
import { askers, baseOffice, groupByOffice, officeFilterChoices, officesSummary } from "@/lib/agentOfficesLogic";
import { useAgentOffices } from "@/lib/useAgentOffices";
import { Avatar } from "../chat/ChatThread";
import { inputCls } from "../org/shared";
import { useCurrentOffice } from "@/lib/currentOffice";
import { MOCK } from "@/lib/config";
import { toggleId, toggleMany } from "@/lib/agentBulkLogic";
import { BulkBar, BulkPanel, CloneBox } from "./AgentBulk";
import { ResponsibleLine, UnownedPanel } from "./ResponsibleBits";
import { CopiedLine, TemporaryLine } from "./TenureBits";
import { NO_RESPONSIBLE, filterByResponsible, responsibleChoices } from "@/lib/responsibleLogic";
import type { UnownedAgent } from "@/lib/officesLogic";
import { ControlPlaneHeader, ControlPlaneRow, useControlPlane } from "./ControlPlane";
import { InventoryPanel } from "./IntakeBits";
import { ExternalAgentsPanel } from "./ExternalAgentsPanel";
import { RetireAgentButton, RetiredAgentsList } from "./AgentLifecycle";
import { MoveAgentButton } from "./AgentMove";

/** "Agentes": every agent you can see in rows grouped by base office, with a search and an office filter. Each row says
 *  who the agent is, its office (and the others it also works in, pending ones marked), who may ask it, its state, and
 *  the two actions: talk to it and open its sheet. */
export function AgentsList() {
  const { t } = useT();
  const [entries, setEntries] = useState<DirectoryEntry[] | null>(null);
  const [offices, setOffices] = useState<OfficesResponse | null>(null);
  const [error, setError] = useState(false);
  const [q, setQ] = useState("");
  const [officeLocal, setOffice] = useState("");
  const [resp, setResp] = useState("");
  const [unowned, setUnowned] = useState<UnownedAgent[]>([]);
  const [tick, setTick] = useState(0); // reloads of the list: «Dados de baja» follows them
  // the office in the header wins over this screen's own filter
  const { current, hasSelector } = useCurrentOffice();
  const office = hasSelector && current !== "all" ? current : officeLocal;
  const agents = useStore((s) => s.agents);
  const general = t("offices.general");
  const plane = useControlPlane();
  // "Cambiar varios" and "Clonar" (P7): marks, the panel and the clone box. The server decides who may; the marks only
  // appear on the agents the person can edit.
  const [marking, setMarking] = useState(false);
  const [sel, setSel] = useState<string[]>([]);
  const [panel, setPanel] = useState(false);
  const [cloneFor, setCloneFor] = useState<string | null>(null);

  const load = useCallback(() => {
    setError(false);
    setTick((n) => n + 1);
    Promise.all([officesApi.directory(), officesApi.list()]).then(([d, o]) => { setEntries(d.agents); setOffices(o); }).catch(() => setError(true));
    officesApi.unowned().then(setUnowned).catch(() => setUnowned([])); // the list is an extra: never blocks the screen
  }, []);
  useEffect(load, [load]);

  const ids = useMemo(() => (entries ?? []).map((e) => e.id), [entries]);
  const multi = useAgentOffices(ids);

  const others = useMemo(() => {
    const out: Record<string, ReturnType<typeof officesSummary>["others"]> = {};
    for (const e of entries ?? []) out[e.id] = officesSummary(baseOffice(e), multi.views[e.id], general).others;
    return out;
  }, [entries, multi.views, general]);

  if (error) return <div role="alert" className="text-sm font-semibold text-red-600">{t("offices.error.load")} <button type="button" onClick={load} className="underline">{t("org.retry")}</button></div>;
  if (!entries || !offices) return <div className="text-sm text-mute">{t("org.loading")}</div>;

  const respChoices = responsibleChoices(entries);
  const groups = groupByOffice(filterByResponsible(entries, resp), { query: q, office, generalLabel: general, others });
  const choices = officeFilterChoices(entries, general);
  const showFilter = choices.length > 1 && !(hasSelector && current !== "all");

  const canBulk = !MOCK && entries.some((e) => e.rights.edit);
  const stopMarking = () => { setMarking(false); setSel([]); setPanel(false); };
  return (
    <div className="grid gap-4" data-testid="agent-directory">
      <ControlPlaneHeader />
      <UnownedPanel items={unowned} offices={offices.offices} onChanged={load} />
      <InventoryPanel admin={offices.me.admin} />
      <ExternalAgentsPanel offices={offices.offices.map((o) => ({ id: o.id, name: o.name }))} />
      <div className="flex flex-col gap-2 sm:flex-row sm:items-center">
        <input type="search" data-testid="agent-directory-search" aria-label={t("ag.search")} value={q} onChange={(e) => setQ(e.target.value)} placeholder={t("ag.search")} className={`${inputCls} w-full min-w-0 sm:flex-1`} />
        {(respChoices.length > 0 || entries.some((e) => e.responsible_missing)) && (
          <select data-testid="agent-directory-resp" aria-label={t("resp.filter.label")} value={resp} onChange={(e) => setResp(e.target.value)} className={`${inputCls} w-full sm:w-auto sm:min-w-[11rem] sm:max-w-xs`}>
            <option value="">{t("resp.filter.all")}</option>
            <option value={NO_RESPONSIBLE}>{t("resp.filter.none")}</option>
            {respChoices.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        )}
        {showFilter && (
          <select data-testid="agent-directory-office" aria-label={t("ag.filter.office")} value={officeLocal} onChange={(e) => setOffice(e.target.value)} className={`${inputCls} w-full sm:w-auto sm:min-w-[13rem] sm:max-w-xs`}>
            <option value="">{t("ag.filter.all")}</option>
            {choices.map((c) => <option key={c.id} value={c.id}>{c.label}</option>)}
          </select>
        )}
        {canBulk && <button type="button" data-testid="bulk-toggle" aria-pressed={marking} onClick={() => (marking ? stopMarking() : setMarking(true))} className="min-h-9 shrink-0 rounded-lg border border-line px-3 text-[12.5px] font-semibold text-ink2 hover:text-accent sm:min-h-0 sm:py-2">{t(marking ? "agbulk.close" : "agbulk.open")}</button>}
      </div>
      {marking && <BulkBar entries={entries} selected={sel} general={general} onSelect={setSel} onClear={() => setSel([])} onOpen={() => setPanel(true)} />}
      {marking && panel && sel.length > 0 && <BulkPanel ids={sel} onClose={() => setPanel(false)} onDone={load} />}
      {groups.length === 0 && <p className="text-[13px] text-mute" data-testid="agent-directory-empty">{t(q.trim() || office ? "ag.empty" : "offices.dir.none")}</p>}
      {groups.map((g) => (
        <section key={g.office.id} data-testid={`agent-directory-${g.office.id}`} aria-labelledby={`ag-grp-${g.office.id}`}>
          <h3 id={`ag-grp-${g.office.id}`} className="mb-1 flex items-baseline gap-2 border-b border-line pb-1 text-[13px] font-semibold text-ink">
            {marking && g.items.some((e) => e.rights.edit) && (
              <input type="checkbox" data-testid={`bulk-group-${g.office.id}`} aria-label={t("agbulk.group")} className="h-4 w-4 self-center accent-[#0A66C2]"
                checked={g.items.filter((e) => e.rights.edit).every((e) => sel.includes(e.id))}
                onChange={() => setSel(toggleMany(sel, g.items.filter((e) => e.rights.edit).map((e) => e.id)))} />
            )}
            {g.label}<span className="text-[12px] font-normal text-mute">{g.items.length}</span>
          </h3>
          <ul>
            {g.items.map((e) => {
              const view = multi.views[e.id];
              const who = askers(e, view);
              const state = agents[e.id]?.state;
              const meta = state ? stateMeta(state) : null;
              const extra = [...(others[e.id] ?? [])];
              return (
                <li key={e.id} data-testid={`agent-dir-row-${e.id}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-line/70 py-2.5">
                  {marking && (e.rights.edit
                    ? <input type="checkbox" data-testid={`bulk-mark-${e.id}`} aria-label={t("agbulk.row.mark", { name: e.name })} checked={sel.includes(e.id)} onChange={() => setSel(toggleId(sel, e.id))} className="h-4 w-4 accent-[#0A66C2]" />
                    : <span aria-hidden className="inline-block h-4 w-4" />)}
                  <Link href={`/agents/${encodeURIComponent(e.id)}`} prefetch={false} className="flex min-w-0 flex-1 basis-56 items-center gap-2.5 hover:text-accent">
                    <Avatar id={e.id} size={30} />
                    <span className="min-w-0">
                      <span className="block truncate text-[13.5px] font-semibold">{e.name}</span>
                      <span className="block truncate text-[12px] text-mute">{e.title}</span>
                    </span>
                  </Link>
                  <div className="min-w-0 flex-1 basis-56 text-[12px] leading-snug text-mute">
                    <div data-testid={`agent-dir-office-${e.id}`}><span className="text-ink2">{officesSummary(baseOffice(e), null, general).baseLabel}</span>
                      {extra.length > 0 && (
                        <span data-testid={`agent-dir-also-${e.id}`}> · {t("ag.row.alsoIn")} {extra.map((o, i) => (
                          <span key={o.id}>{i > 0 && ", "}{o.pending ? t("ag.row.pending", { name: o.label }) : o.label}</span>
                        ))}</span>
                      )}
                    </div>
                    <div data-testid={`agent-dir-resp-${e.id}`}><ResponsibleLine e={e} /></div>
                    {(e.temporary || e.copied_from) && <div data-testid={`agent-dir-tenure-${e.id}`}><TemporaryLine id={e.id} temporary={e.temporary} />{e.temporary && e.copied_from && " · "}<CopiedLine id={e.id} from={e.copied_from} /></div>}
                    <div data-testid={`agent-dir-asks-${e.id}`}>
                      {t("ag.row.asks")}: {t(`ag.asks.${who.kind}`, { n: who.people })}{who.extra.length > 0 && ` + ${who.extra.join(", ")}`}
                      {e.departed && <span className="ml-2 font-semibold text-amber-700">{t("offices.dir.departed")}</span>}
                    </div>
                  </div>
                  {meta && <span className="inline-flex items-center gap-1.5 text-[12px] text-ink2" data-testid={`agent-dir-state-${e.id}`}><span aria-hidden className="h-2 w-2 rounded-full" style={{ background: meta.color }} />{meta.label}</span>}
                  <span className="flex items-center gap-3 text-[12px] font-semibold">
                    {e.rights.use ? <Link href={`/chats/${encodeURIComponent(e.id)}`} prefetch={false} data-testid={`agent-dir-chat-${e.id}`} className="min-h-9 content-center text-accent hover:underline sm:min-h-0">{t("ag.row.talk")}</Link>
                      : <span className="text-[11px] font-normal text-mute">{t("offices.dir.onlySee")}</span>}
                    <Link href={`/agents/${encodeURIComponent(e.id)}`} prefetch={false} data-testid={`agent-dir-sheet-${e.id}`} className="min-h-9 content-center text-ink2 hover:text-accent hover:underline sm:min-h-0">{t("ag.row.sheet")}</Link>
                    {!MOCK && e.rights.edit && <button type="button" data-testid={`agent-dir-clone-${e.id}`} aria-expanded={cloneFor === e.id} onClick={() => setCloneFor(cloneFor === e.id ? null : e.id)} className="min-h-9 content-center text-ink2 hover:text-accent hover:underline sm:min-h-0">{t("agbulk.clone")}</button>}
                  </span>
                  {e.can_set_responsible && <RetireAgentButton id={e.id} name={e.name} onDone={load} />}
                  {e.can_set_responsible && e.owner_kind === "office" && <MoveAgentButton id={e.id} name={e.name} officeId={baseOffice(e).id} onDone={load} />}
                  <ControlPlaneRow id={e.id} autonomy={agents[e.id]?.autonomy} last={plane.last[e.id]} spend={plane.spend[e.id]} />
                  {cloneFor === e.id && <CloneBox entry={e} offices={offices.offices} admin={offices.me.admin} onClose={() => setCloneFor(null)} onDone={() => { setCloneFor(null); load(); }} />}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      <RetiredAgentsList refreshKey={tick} onChanged={load} />
    </div>
  );
}
