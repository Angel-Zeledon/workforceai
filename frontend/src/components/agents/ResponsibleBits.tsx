"use client";
import { useState } from "react";
import { useT } from "@/lib/i18n";
import { officesApi } from "@/lib/officesApi";
import type { DirectoryEntry, OfficeView, PersonRef, UnownedAgent } from "@/lib/officesLogic";
import { assignable, responsibleErrorKey } from "@/lib/responsibleLogic";
import { btnGhost, btnPrimary, inputCls } from "../org/shared";

/** The line "Responsable: X" of a row (amber "Sin responsable" when the person left or lost the office). */
export function ResponsibleLine({ e }: { e: Pick<DirectoryEntry, "id" | "responsible_id" | "responsible_name" | "responsible_missing" | "responsible_deputy" | "previous_responsible_name"> }) {
  const { t } = useT();
  if (e.responsible_missing) {
    return (
      <span data-testid={`resp-${e.id}`} className="font-semibold text-amber-700">
        {t("resp.none")}{e.previous_responsible_name ? ` · ${t("resp.was", { name: e.previous_responsible_name })}` : ""}
      </span>
    );
  }
  if (!e.responsible_id) return null;
  return (
    <span data-testid={`resp-${e.id}`}>{t("resp.label")}: <span className="text-ink2">{e.responsible_name || e.responsible_id}</span>
      {e.responsible_deputy && <span className="ml-1 font-semibold text-amber-700">({t("agretire.deputy.tag")})</span>}
    </span>
  );
}

/** Picks a person and assigns them; the server decides who may and who is valid. */
function Picker({ agent, candidates, current, onDone, compact }: { agent: string; candidates: PersonRef[]; current?: string; onDone: () => void; compact?: boolean }) {
  const { t } = useT();
  const [pick, setPick] = useState(current && candidates.some((c) => c.user_id === current) ? current : "");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const go = async () => {
    setBusy(true); setError("");
    try { await officesApi.setResponsible(agent, pick); onDone(); }
    catch (e) { setError(t(responsibleErrorKey(e))); }
    finally { setBusy(false); }
  };
  return (
    <div className="flex flex-wrap items-center gap-2">
      <select data-testid={`resp-select-${agent}`} aria-label={t("resp.pick")} value={pick} onChange={(e) => setPick(e.target.value)} className={`${inputCls} w-auto max-w-full`}>
        <option value="">{t("resp.pick")}</option>
        {candidates.map((c) => <option key={c.user_id} value={c.user_id}>{c.name}</option>)}
      </select>
      <button type="button" disabled={!pick || busy} data-testid={`resp-save-${agent}`} onClick={() => void go()} className={compact ? btnPrimary : btnGhost}>{t("resp.save")}</button>
      {error && <p role="alert" className="w-full text-[12px] font-semibold text-red-600">{error}</p>}
    </div>
  );
}

/** Section of the agent's sheet: who answers for it and, for the direction and the office's leader, how to change it. */
export function ResponsibleSection({ entry, office, people, onChanged }: { entry: DirectoryEntry; office?: OfficeView; people: PersonRef[]; onChanged: () => void }) {
  const { t } = useT();
  const [open, setOpen] = useState(false);
  if (entry.responsible_id === undefined && !entry.responsible_missing) return null; // an older server
  const candidates = office && !office.general ? assignable(office) : people;
  return (
    <section aria-labelledby="where-resp" className="border-b border-line pb-4" data-testid="where-responsible">
      <h2 id="where-resp" className="text-[14px] font-semibold">{t("resp.label")}</h2>
      <p className="text-[12px] text-mute">{t("resp.hint")}</p>
      <p className="mt-1 text-[13px]"><ResponsibleLine e={entry} /></p>
      {entry.can_set_responsible && (open
        ? <div className="mt-2"><Picker agent={entry.id} candidates={candidates} current={entry.responsible_id} onDone={() => { setOpen(false); onChanged(); }} /></div>
        : <button type="button" data-testid="resp-change" onClick={() => setOpen(true)} className={`${btnGhost} mt-2`}>{t("resp.change")}</button>)}
    </section>
  );
}

/** "Agentes sin responsable": the agents of the viewer's offices nobody answers for, with the reassignment in one step. */
export function UnownedPanel({ items, offices, onChanged }: { items: UnownedAgent[]; offices: OfficeView[]; onChanged: () => void }) {
  const { t } = useT();
  if (items.length === 0) return null;
  return (
    <section data-testid="unowned-panel" aria-labelledby="unowned-h" className="rounded-[10px] border border-amber-300 bg-amber-50/60 px-3 py-3">
      <h2 id="unowned-h" className="text-[14px] font-semibold text-amber-900">{t("resp.unowned.title")} · {items.length}</h2>
      <p className="text-[12px] text-ink2">{t("resp.unowned.hint")}</p>
      <ul className="mt-2">
        {items.map((u) => {
          const o = offices.find((x) => x.id === u.office_id);
          return (
            <li key={u.agent_id} data-testid={`unowned-${u.agent_id}`} className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-amber-200 py-2">
              <span className="min-w-0 flex-1 basis-48 text-[13px]"><span className="font-semibold">{u.name}</span><span className="block text-[12px] text-mute">{u.office_name}{u.previous_name ? ` · ${t("resp.was", { name: u.previous_name })}` : ""}</span>{u.deputy && u.now_name && <span data-testid={`unowned-deputy-${u.agent_id}`} className="block text-[12px] text-ink2">{t("agretire.deputy.line", { name: u.now_name })}</span>}</span>
              <Picker agent={u.agent_id} candidates={assignable(o)} onDone={onChanged} compact />
            </li>
          );
        })}
      </ul>
    </section>
  );
}
